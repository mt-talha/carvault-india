#!/usr/bin/env python3
"""Localhost DevOps web console backend for CarVault India re-ingestion, model audit, and deploy."""

from __future__ import annotations

import argparse
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    from crawlers import CRAWLER_REGISTRY
    _REGISTERED_SITES = list(CRAWLER_REGISTRY.keys())
except Exception:
    _REGISTERED_SITES = [
        "kamdhenucars", "navinmotors", "bestmotors", "jollymotors", "carmax", "hariramcars",
        "rkmotors", "carstreet", "autobest", "luxuryride", "autolounge", "cherishcars",
        "elitecarz", "newfairdealcarbazar", "mycar", "luxurymotorz", "luxemoto",
        "harmanmotors", "ascars", "bigboytoyz", "spinny", "cars24", "carwale",
    ]

try:
    from backend.taxonomy import AGGREGATOR_SOURCES
    _AGGREGATOR_SITES = sorted(AGGREGATOR_SOURCES)
except Exception:
    _AGGREGATOR_SITES = ["cars24", "carwale", "spinny"]

try:
    from scripts.audit_inventory import collect_audit
except Exception:
    collect_audit = None  # type: ignore[assignment]


def _get_audit_safe() -> dict[str, Any]:
    if collect_audit is not None:
        try:
            return collect_audit(db_url=DEFAULT_DB_URL)
        except Exception as local_exc:
            last_err = str(local_exc)
    else:
        last_err = "psycopg not installed in host Python"

    try:
        out = subprocess.check_output(
            ["docker", "exec", "carvault_backend", "python3", "scripts/audit_inventory.py", "--json"],
            stderr=subprocess.STDOUT,
            text=True,
            timeout=15,
        )
        return json.loads(out)
    except Exception as docker_exc:
        return {
            "ok": False,
            "error": f"{last_err}; Docker fallback failed: {docker_exc}",
            "needs_ai_reingest": False,
            "unmapped_not_in_reference": [],
        }

DEFAULT_DB_URL = os.getenv(
    "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5433/carvault"
).strip()
UI_HTML_PATH = ROOT_DIR / "scripts" / "devops_ui.html"

_JOB_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_ACTIVE_JOB_ID: str | None = None


def _check_gateway_health() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:17000/health", timeout=1.5) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def _get_local_docker_status() -> list[dict[str, Any]]:
    try:
        out = subprocess.check_output(
            ["docker", "compose", "ps", "--format", "json"],
            cwd=str(ROOT_DIR),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        items: list[dict[str, Any]] = []
        for line in out.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                if isinstance(parsed, list):
                    items.extend(parsed)
                elif isinstance(parsed, dict):
                    items.append(parsed)
            except json.JSONDecodeError:
                continue
        return [
            {
                "service": x.get("Service") or x.get("Name"),
                "name": x.get("Name"),
                "state": x.get("State"),
                "health": x.get("Health") or "",
                "status": x.get("Status") or "",
            }
            for x in items
        ]
    except Exception:
        return []


def _get_prod_status() -> dict[str, Any]:
    pass_file = Path(os.getenv("CARVAULT_SSH_PASS_FILE", str(Path.home() / ".ssh/.pass")))
    remote_host = os.getenv("CARVAULT_DEPLOY_HOST", "deploy@your-server-ip")
    remote_dir = os.getenv("CARVAULT_DEPLOY_DIR", "~/carvault")
    if not pass_file.exists():
        return {"ok": False, "error": f"SSH password file not found: {pass_file}"}
    remote_cmd = (
        f"cd {remote_dir} && docker compose ps --format json && "
        "echo '---API---' && "
        "docker exec carvault_backend python3 -c \"import urllib.request, json; "
        "print(json.dumps({'health': json.loads(urllib.request.urlopen('http://127.0.0.1:8100/api/health', timeout=5).read()), "
        "'highlights': json.loads(urllib.request.urlopen('http://127.0.0.1:8100/api/highlights?limit=1', timeout=5).read())['stats']}))\""
    )
    try:
        out = subprocess.check_output(
            [
                "sshpass",
                "-f",
                str(pass_file),
                "ssh",
                "-o",
                "ConnectTimeout=8",
                "-o",
                "StrictHostKeyChecking=accept-new",
                remote_host,
                remote_cmd,
            ],
            stderr=subprocess.STDOUT,
            text=True,
            timeout=20,
        )
        parts = out.split("---API---", 1)
        containers: list[dict[str, Any]] = []
        for line in parts[0].strip().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    containers.append(
                        {
                            "service": parsed.get("Service"),
                            "name": parsed.get("Name"),
                            "state": parsed.get("State"),
                            "health": parsed.get("Health") or "",
                            "status": parsed.get("Status") or "",
                        }
                    )
            except json.JSONDecodeError:
                pass
        api_stats = json.loads(parts[1].strip()) if len(parts) > 1 and parts[1].strip() else {}
        return {"ok": True, "host": remote_host, "containers": containers, **api_stats}
    except subprocess.CalledProcessError as exc:
        return {"ok": False, "error": exc.output.strip() or str(exc)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _build_job_command(action: str, opts: dict[str, Any]) -> tuple[list[str], dict[str, str], str]:
    env = os.environ.copy()
    env.setdefault("DATABASE_URL", DEFAULT_DB_URL)
    allowed_sites = set(_REGISTERED_SITES)
    raw_sites = opts.get("sites") or []
    sites = [str(s) for s in raw_sites if str(s) in allowed_sites]
    mode = str(opts.get("mode") or "auto")
    if mode not in ("auto", "docker", "local"):
        mode = "auto"

    try:
        site_workers = max(1, min(16, int(opts.get("site_workers") or 8)))
    except (TypeError, ValueError):
        site_workers = 8

    detail_limit_raw = opts.get("detail_limit")
    detail_limit: int | None = None
    if detail_limit_raw not in (None, "", 0, "0"):
        try:
            detail_limit = max(1, min(100000, int(detail_limit_raw)))
        except (TypeError, ValueError):
            detail_limit = None

    if action in ("reingest_full", "crawl_only", "prune_and_reingest"):
        cmd = ["bash", "./reingest.sh", f"--{mode}" if mode != "auto" else "--docker" if _is_backend_up() else "--local"]
        if action == "crawl_only":
            cmd.extend(["--skip-mileage", "--skip-index"])
        elif action == "reingest_full":
            if opts.get("skip_crawl"):
                cmd.append("--skip-crawl")
            if opts.get("skip_mileage"):
                cmd.append("--skip-mileage")
            if opts.get("skip_index"):
                cmd.append("--skip-index")
        if action == "prune_and_reingest" or opts.get("prune_db"):
            cmd.append("--prune-db")
        if opts.get("prune_sessions"):
            cmd.append("--prune-sessions")
        if opts.get("clear_mileage_cache"):
            cmd.append("--clear-mileage-cache")
        if opts.get("force_mileage"):
            cmd.append("--force-mileage")
        if opts.get("refresh_ai"):
            cmd.append("--refresh-ai")
        if opts.get("refresh_spinny"):
            cmd.append("--refresh-spinny")
        cmd.extend(["--site-workers", str(site_workers)])
        if detail_limit is not None:
            cmd.extend(["--detail-limit", str(detail_limit)])
        if opts.get("hard_delete"):
            cmd.append("--hard-delete-removed")
        if sites and len(sites) < len(allowed_sites):
            cmd.extend(["--sites", *sites])
        label = (
            "Prune DB & Full Re-Ingest"
            if action == "prune_and_reingest"
            else ("Crawl Only" if action == "crawl_only" else "Re-Ingest Pipeline")
        )
        return cmd, env, label

    if action == "prune_only":
        flag = "--docker" if (mode == "docker" or (mode == "auto" and _is_backend_up())) else "--db-url"
        cmd = [sys.executable, "scripts/prune_db.py", flag]
        if flag == "--db-url":
            cmd.append(DEFAULT_DB_URL)
        if opts.get("prune_sessions"):
            cmd.append("--include-sessions")
        if opts.get("clear_mileage_cache"):
            cmd.append("--clear-mileage-cache")
        return cmd, env, "Prune PostgreSQL Database Only"

    if action == "mileage_ai":
        cmd = [
            "bash",
            "./reingest.sh",
            f"--{mode}" if mode != "auto" else "--docker" if _is_backend_up() else "--local",
            "--skip-crawl",
        ]
        if opts.get("skip_index"):
            cmd.append("--skip-index")
        if opts.get("force_mileage"):
            cmd.append("--force-mileage")
        if opts.get("refresh_ai"):
            cmd.append("--refresh-ai")
        if opts.get("refresh_spinny"):
            cmd.append("--refresh-spinny")
        lbl = "Force Refresh AI Mileage & EV Range" if (opts.get("refresh_ai") or opts.get("force_mileage")) else "Incremental AI Mileage & EV Range"
        return cmd, env, lbl

    if action == "rebuild_index":
        flag = "--docker" if (mode == "docker" or (mode == "auto" and _is_backend_up())) else "--db-url"
        cmd = [sys.executable, "scripts/rebuild_index.py", flag]
        if flag == "--db-url":
            cmd.append(DEFAULT_DB_URL)
        return cmd, env, "Rebuild PostgreSQL Normalization & Cohort Index"

    if action == "run_tests":
        env["DATABASE_URL"] = DEFAULT_DB_URL
        return [sys.executable, "-m", "unittest", "test_etl.py", "test_backend.py", "-v"], env, "Run PostgreSQL Unit & API Tests"

    if action == "deploy_code":
        svc = str(opts.get("service") or "")
        cmd = ["bash", "./deploy.sh"]
        if svc in ("backend", "frontend", "postgres"):
            cmd.append(svc)
        return cmd, env, f"Deploy Code Only ({svc or 'all services'})"

    if action == "deploy_with_db":
        return ["bash", "./deploy.sh", "--with-db"], env, "Deploy Code + Sync PostgreSQL Database"

    if action == "deploy_db_only":
        return ["bash", "./scripts/deploy_db.sh"], env, "Push PostgreSQL Database Snapshot Only"

    if action == "docker_up_local":
        return ["docker", "compose", "up", "-d", "--build"], env, "Build & Start Local Docker Compose"

    raise ValueError(f"Unsupported action: {action}")


def _is_backend_up() -> bool:
    try:
        out = subprocess.check_output(
            ["docker", "ps", "--format", "{{.Names}}"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        )
        return "carvault_backend" in out.splitlines()
    except Exception:
        return False


def _start_job(action: str, opts: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    global _ACTIVE_JOB_ID
    cmd, env, label = _build_job_command(action, opts)
    with _JOB_LOCK:
        if _ACTIVE_JOB_ID is not None:
            active = _JOBS.get(_ACTIVE_JOB_ID)
            if active and active["status"] == "running":
                return None, f"Another job is already running: {active['label']} ({active['job_id']})"

        job_id = uuid.uuid4().hex[:10]
        job: dict[str, Any] = {
            "job_id": job_id,
            "action": action,
            "label": label,
            "cmd": " ".join(cmd),
            "status": "running",
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "finished_at": None,
            "exit_code": None,
            "lines": deque(maxlen=2500),
            "subscribers": set(),
            "proc": None,
        }
        _JOBS[job_id] = job
        _ACTIVE_JOB_ID = job_id

    def _broadcast(event: str, payload: dict[str, Any]) -> None:
        msg = f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with _JOB_LOCK:
            subs = list(job["subscribers"])
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass

    def _runner() -> None:
        global _ACTIVE_JOB_ID
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT_DIR),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            with _JOB_LOCK:
                job["proc"] = proc

            _broadcast("line", {"line": f"$ {' '.join(cmd)}"})
            with _JOB_LOCK:
                job["lines"].append(f"$ {' '.join(cmd)}")

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                with _JOB_LOCK:
                    job["lines"].append(line)
                _broadcast("line", {"line": line})

            rc = proc.wait()
            final_status = "completed" if rc == 0 else ("stopped" if rc in (-15, 130, 143) else "failed")
        except Exception as exc:
            rc = 1
            final_status = "failed"
            err_line = f"[devops_console error] {exc}"
            with _JOB_LOCK:
                job["lines"].append(err_line)
            _broadcast("line", {"line": err_line})

        with _JOB_LOCK:
            job["status"] = final_status
            job["exit_code"] = rc
            job["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            job["proc"] = None
            if _ACTIVE_JOB_ID == job_id:
                _ACTIVE_JOB_ID = None

        _broadcast(
            "done",
            {
                "job_id": job_id,
                "status": final_status,
                "exit_code": rc,
                "finished_at": job["finished_at"],
            },
        )

    threading.Thread(target=_runner, daemon=True).start()
    return {
        "job_id": job_id,
        "action": action,
        "label": label,
        "cmd": " ".join(cmd),
        "status": "running",
        "started_at": job["started_at"],
    }, None


class DevOpsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            html_bytes = UI_HTML_PATH.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        if path == "/api/overview":
            audit = _get_audit_safe()

            with _JOB_LOCK:
                recent_jobs = [
                    {
                        "job_id": j["job_id"],
                        "action": j["action"],
                        "label": j["label"],
                        "cmd": j["cmd"],
                        "status": j["status"],
                        "started_at": j["started_at"],
                        "finished_at": j["finished_at"],
                        "exit_code": j["exit_code"],
                    }
                    for j in reversed(list(_JOBS.values())[-12:])
                ]
                active_job = _ACTIVE_JOB_ID

            self._send_json(
                {
                    "audit": audit,
                    "docker": _get_local_docker_status(),
                    "gateway_up": _check_gateway_health(),
                    "registered_sites": list(_REGISTERED_SITES),
                    "aggregator_sites": list(_AGGREGATOR_SITES),
                    "supported_actions": [
                        "reingest_full",
                        "crawl_only",
                        "prune_and_reingest",
                        "prune_only",
                        "mileage_ai",
                        "rebuild_index",
                        "run_tests",
                        "deploy_code",
                        "deploy_with_db",
                        "deploy_db_only",
                        "docker_up_local",
                    ],
                    "active_job_id": active_job,
                    "recent_jobs": recent_jobs,
                }
            )
            return

        if path == "/api/prod-status":
            self._send_json(_get_prod_status())
            return

        if path.startswith("/api/jobs/") and path.endswith("/stream"):
            job_id = path.split("/")[3]
            with _JOB_LOCK:
                job = _JOBS.get(job_id)
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                backlog = list(job["lines"])
                status = job["status"]
                exit_code = job["exit_code"]
                finished_at = job["finished_at"]
                q: queue.Queue[str] = queue.Queue(maxsize=500)
                if status == "running":
                    job["subscribers"].add(q)

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()

            try:
                for line in backlog:
                    msg = f"event: line\ndata: {json.dumps({'line': line}, ensure_ascii=False)}\n\n"
                    self.wfile.write(msg.encode("utf-8"))
                self.wfile.flush()

                if status != "running":
                    done_msg = f"event: done\ndata: {json.dumps({'job_id': job_id, 'status': status, 'exit_code': exit_code, 'finished_at': finished_at})}\n\n"
                    self.wfile.write(done_msg.encode("utf-8"))
                    self.wfile.flush()
                    return

                while True:
                    try:
                        chunk = q.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        with _JOB_LOCK:
                            if job["status"] != "running":
                                break
                        continue
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
                    if chunk.startswith("event: done\n"):
                        break
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                with _JOB_LOCK:
                    job["subscribers"].discard(q)
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        origin = self.headers.get("Origin")
        if origin:
            parsed_origin = urlparse(origin)
            if parsed_origin.hostname not in ("127.0.0.1", "localhost", "::1"):
                self._send_json({"error": "Cross-origin POST rejected"}, status=403)
                return

        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/jobs/run":
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                self._send_json({"error": "Invalid JSON body"}, status=400)
                return

            action = str(payload.get("action") or "")
            opts = payload.get("options") if isinstance(payload.get("options"), dict) else {}
            try:
                job_info, err = _start_job(action, opts)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            if err:
                self._send_json({"error": err}, status=409)
                return
            self._send_json(job_info, status=200)
            return

        if path.startswith("/api/jobs/") and path.endswith("/stop"):
            job_id = path.split("/")[3]
            with _JOB_LOCK:
                job = _JOBS.get(job_id)
                proc = job.get("proc") if job else None
            if not job:
                self._send_json({"error": "Job not found"}, status=404)
                return
            if proc is not None and proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except Exception:
                    proc.terminate()
                self._send_json({"ok": True, "stopped": True})
                return
            self._send_json({"ok": True, "stopped": False})
            return

        self._send_json({"error": "Not found"}, status=404)


def main() -> None:
    parser = argparse.ArgumentParser(description="CarVault Local DevOps Web Console")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="Port (default 8787)")
    args = parser.parse_args()

    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer((args.host, args.port), DevOpsHandler)
    print(f"CarVault Local DevOps Console running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down DevOps console...")
        server.shutdown()


if __name__ == "__main__":
    main()
