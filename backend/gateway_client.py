"""Async LLM client supporting Anthropic Messages API (Claude Haiku 5.5) and OpenAI-compatible gateways."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from backend.config import Settings

logger = logging.getLogger("backend.gateway")
_ANTHROPIC_VERSION = "2023-06-01"
_TRANSIENT_STATUS_CODES = frozenset({429, 502, 503, 529})


def _to_blocks(content: str | list[dict[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(content, list):
        return content
    return [{"type": "text", "text": content}]


def _split_anthropic_messages(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract system prompt (with ephemeral cache_control) and normalize alternating turns."""
    sys_parts: list[str] = []
    turns: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role", "user")
        raw_content = m.get("content")
        if not raw_content:
            continue
        if role == "system":
            if isinstance(raw_content, str):
                sys_parts.append(raw_content)
            continue
        norm_role = "assistant" if role == "assistant" else "user"
        if isinstance(raw_content, str):
            content_val: str | list[dict[str, Any]] = raw_content
        elif isinstance(raw_content, list):
            content_val = raw_content
        else:
            content_val = str(raw_content)

        if turns and turns[-1]["role"] == norm_role:
            turns[-1]["content"] = _to_blocks(turns[-1]["content"]) + _to_blocks(content_val)
        else:
            turns.append({"role": norm_role, "content": content_val})

    if not turns or turns[0]["role"] != "user":
        turns.insert(0, {"role": "user", "content": "Proceed."})

    system_blocks: list[dict[str, Any]] = []
    if sys_parts:
        system_blocks.append(
            {
                "type": "text",
                "text": "\n\n".join(sys_parts),
                "cache_control": {"type": "ephemeral"},
            }
        )
    return system_blocks, turns


def _to_anthropic_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not tools:
        return []
    out: list[dict[str, Any]] = []
    for t in tools:
        fn = t.get("function") or t
        out.append(
            {
                "name": fn["name"],
                "description": fn.get("description", ""),
                "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
            }
        )
    if out:
        out[-1]["cache_control"] = {"type": "ephemeral"}
    return out


def _is_claude_5_plus(model: str) -> bool:
    return bool(re.search(r"claude-(?:[a-z]+-)?5(?:\b|-)|^claude-5", model.strip().lower()))


async def _raise_with_body(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    try:
        await resp.aread()
        detail = resp.text[:400]
    except Exception:
        detail = ""
    if detail:
        logger.warning("LLM upstream HTTP %s: %s", resp.status_code, detail)
    resp.raise_for_status()


class GatewayClient:
    """Calls Anthropic Messages API or an OpenAI-compatible gateway."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = httpx.AsyncClient(
            timeout=settings.request_timeout_s,
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _use_anthropic(self, api_key: str | None = None) -> bool:
        if api_key and api_key.startswith("sk-ant-"):
            return True
        return self.settings.active_provider == "anthropic"

    def _headers(self, task_tag: str, trace_id: str | None = None, api_key: str | None = None) -> dict[str, str]:
        key = api_key or self.settings.gateway_api_key
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "X-Client-Id": self.settings.client_id,
            "X-Task-Tag": task_tag,
            "X-Trace-Id": trace_id or str(uuid.uuid4()),
        }

    def _anthropic_headers(self, api_key: str | None = None) -> dict[str, str]:
        key = api_key if (api_key and api_key.startswith("sk-ant-")) else self.settings.anthropic_api_key
        return {
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": _ANTHROPIC_VERSION,
        }

    def _build_anthropic_payload(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None,
        tools: list[dict[str, Any]] | None = None,
        temperature: float,
        max_tokens: int,
        stream: bool,
    ) -> dict[str, Any]:
        chosen_model = model or self.settings.anthropic_model
        system_blocks, turns = _split_anthropic_messages(messages)
        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": turns,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if system_blocks:
            payload["system"] = system_blocks
        ant_tools = _to_anthropic_tools(tools)
        if ant_tools:
            payload["tools"] = ant_tools
        if _is_claude_5_plus(chosen_model):
            # Claude 5+ deprecates temperature and supports disabling thinking for minimal cost/latency
            payload["thinking"] = {"type": "disabled"}
        else:
            payload["temperature"] = temperature
        return payload

    async def chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
        task_tag: str = "advisor-turn",
        trace_id: str | None = None,
        api_key: str | None = None,
    ) -> dict[str, Any]:
        if self._use_anthropic(api_key):
            url = f"{self.settings.anthropic_base_url.rstrip('/')}/v1/messages"
            payload = self._build_anthropic_payload(
                messages,
                model=model,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=False,
            )
            resp = await self._post_with_retry(
                url,
                headers=self._anthropic_headers(api_key=api_key),
                json_payload=payload,
            )
            data = resp.json()
            blocks = data.get("content") or []
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            tool_calls = [
                {
                    "id": b.get("id") or f"call_{i}",
                    "type": "function",
                    "function": {
                        "name": b.get("name"),
                        "arguments": b.get("input") or {},
                    },
                }
                for i, b in enumerate(blocks)
                if b.get("type") == "tool_use"
            ]
            return {
                "choices": [{"message": {"content": text, "tool_calls": tool_calls}}],
                "anthropic_content": blocks,
                "stop_reason": data.get("stop_reason"),
                "usage": data.get("usage", {}),
            }

        payload = {
            "model": model or self.settings.advisor_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"

        url = f"{self.settings.gateway_base_url.rstrip('/')}/chat/completions"
        resp = await self._post_with_retry(
            url,
            headers=self._headers(task_tag, trace_id=trace_id, api_key=api_key),
            json_payload=payload,
        )
        return resp.json()

    async def _post_with_retry(
        self,
        url: str,
        *,
        headers: dict[str, str],
        json_payload: dict[str, Any],
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = await self._client.post(url, headers=headers, json=json_payload)
                if resp.status_code in _TRANSIENT_STATUS_CODES and attempt < 2:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                await _raise_with_body(resp)
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout) as exc:
                last_exc = exc
                if attempt < 2:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    async def stream_chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.25,
        max_tokens: int = 1000,
        task_tag: str = "advisor-stream",
        trace_id: str | None = None,
        api_key: str | None = None,
    ) -> AsyncIterator[str]:
        if self._use_anthropic(api_key):
            url = f"{self.settings.anthropic_base_url.rstrip('/')}/v1/messages"
            payload = self._build_anthropic_payload(
                messages,
                model=model,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )
            async with self._client.stream(
                "POST",
                url,
                headers=self._anthropic_headers(api_key=api_key),
                json=payload,
            ) as resp:
                await _raise_with_body(resp)
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        evt = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if evt.get("type") == "content_block_delta":
                        delta = evt.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield delta["text"]
            return

        payload = {
            "model": model or self.settings.advisor_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        url = f"{self.settings.gateway_base_url.rstrip('/')}/chat/completions"
        async with self._client.stream(
            "POST",
            url,
            headers=self._headers(task_tag, trace_id=trace_id, api_key=api_key),
            json=payload,
        ) as resp:
            await _raise_with_body(resp)
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    yield content

    async def stream_anthropic_turn(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        api_key: str | None = None,
    ) -> AsyncIterator[tuple[str, Any]]:
        """Stream an Anthropic Messages turn, yielding ('text', delta) and final ('done', parsed_result)."""
        url = f"{self.settings.anthropic_base_url.rstrip('/')}/v1/messages"
        payload = self._build_anthropic_payload(
            messages,
            model=model,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        headers = self._anthropic_headers(api_key=api_key)
        blocks_by_idx: dict[int, dict[str, Any]] = {}
        input_json_bufs: dict[int, list[str]] = {}
        text_parts: list[str] = []
        stop_reason: str | None = None

        for attempt in range(3):
            try:
                async with self._client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code in _TRANSIENT_STATUS_CODES and attempt < 2:
                        await resp.aread()
                        await asyncio.sleep(1.0 * (attempt + 1))
                        continue
                    await _raise_with_body(resp)
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            evt = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        etype = evt.get("type")
                        if etype == "content_block_start":
                            idx = int(evt.get("index", 0))
                            cb = dict(evt.get("content_block") or {})
                            blocks_by_idx[idx] = cb
                            if cb.get("type") == "tool_use":
                                input_json_bufs[idx] = []
                        elif etype == "content_block_delta":
                            idx = int(evt.get("index", 0))
                            delta = evt.get("delta") or {}
                            dtype = delta.get("type")
                            if dtype == "text_delta" and delta.get("text"):
                                chunk = delta["text"]
                                text_parts.append(chunk)
                                if idx in blocks_by_idx:
                                    blocks_by_idx[idx]["text"] = blocks_by_idx[idx].get("text", "") + chunk
                                yield ("text", chunk)
                            elif dtype == "input_json_delta" and delta.get("partial_json"):
                                input_json_bufs.setdefault(idx, []).append(delta["partial_json"])
                        elif etype == "content_block_stop":
                            idx = int(evt.get("index", 0))
                            if idx in input_json_bufs:
                                raw_json = "".join(input_json_bufs[idx]).strip()
                                try:
                                    parsed_in = json.loads(raw_json) if raw_json else {}
                                except json.JSONDecodeError:
                                    parsed_in = {}
                                if idx in blocks_by_idx:
                                    blocks_by_idx[idx]["input"] = parsed_in
                        elif etype == "message_delta":
                            md = evt.get("delta") or {}
                            if md.get("stop_reason"):
                                stop_reason = md["stop_reason"]
                break
            except (httpx.ConnectError, httpx.ReadTimeout):
                if attempt < 2 and not text_parts and not blocks_by_idx:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise

        ordered_blocks = [blocks_by_idx[i] for i in sorted(blocks_by_idx.keys())]
        tool_calls = [
            {
                "id": b.get("id") or f"call_{i}",
                "type": "function",
                "function": {"name": b.get("name"), "arguments": b.get("input") or {}},
            }
            for i, b in enumerate(ordered_blocks)
            if b.get("type") == "tool_use"
        ]
        yield (
            "done",
            {
                "content": "".join(text_parts),
                "anthropic_content": ordered_blocks,
                "tool_calls": tool_calls,
                "stop_reason": stop_reason,
            },
        )
