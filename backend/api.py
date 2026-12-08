"""FastAPI application for the AI Used-Car Concierge & Showroom."""

from __future__ import annotations

from contextlib import asynccontextmanager
import hmac
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.db import DbConnection, acquire_from_pool, connect_postgres, create_pg_pool
from backend.finance import calculate_emi_breakdown
from backend.gateway_client import GatewayClient
from backend.orchestrator import stream_chat
from backend.search_engine import (
    SearchFilters,
    compare_cars,
    get_car_details,
    get_highlights,
    search_cars,
    suggest_similar,
)
from backend.search_index import ensure_search_index
from backend.state_store import (
    delete_chat_history,
    ensure_session_tables,
    get_chat_history_thread,
    get_messages,
    get_or_create_session,
    get_shortlist,
    list_chat_history,
    save_session_state,
    save_shortlist,
    toggle_shortlist,
)

settings = get_settings()
gateway_client: GatewayClient | None = None
pg_pool: Any = None


def _get_conn() -> DbConnection:
    if pg_pool is not None:
        return acquire_from_pool(pg_pool)
    return connect_postgres(settings.database_url)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global gateway_client, pg_pool
    pg_pool = create_pg_pool(settings.database_url)
    gateway_client = GatewayClient(settings)
    conn = _get_conn()
    try:
        ensure_search_index(conn)
        ensure_session_tables(conn)
    finally:
        conn.close()
    yield
    if gateway_client is not None:
        await gateway_client.close()
    if pg_pool is not None:
        pg_pool.close()
        pg_pool = None


app = FastAPI(title="CarVault AI Showroom API", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def _verify_internal_secret(request: Request, call_next: Any):
    secret = settings.internal_api_secret
    if secret and request.url.path != "/api/health" and request.method != "OPTIONS":
        provided = request.headers.get("X-Internal-Secret", "")
        if not hmac.compare_digest(provided, secret):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)


_cors_origins = list(settings.cors_origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins or ["*"],
    allow_credentials=bool(_cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(..., min_length=1, max_length=2000)
    active_filters: dict[str, Any] | None = None
    focused_ref: str | None = None


class CompareRequest(BaseModel):
    refs: list[str] = Field(..., min_length=1, max_length=4)


class EmiRequest(BaseModel):
    price_inr: int = Field(..., gt=0)
    down_payment_inr: int | None = Field(default=None, ge=0)
    annual_rate_pct: float = Field(default=9.75, ge=0, le=30)
    tenure_months: int = Field(default=60, ge=6, le=120)


class ShortlistRequest(BaseModel):
    refs: list[str] = Field(default_factory=list, max_length=40)


class ShortlistToggleRequest(BaseModel):
    ref: str = Field(..., min_length=3, max_length=120)


@app.get("/api/health")
def health() -> dict[str, Any]:
    conn = _get_conn()
    try:
        total = conn.execute("SELECT COUNT(*) FROM car_search_index").fetchone()[0]
        last_etl = None
        has_etl = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'etl_runs'"
        ).fetchone()
        if has_etl:
            row = conn.execute(
                "SELECT finished_at FROM etl_runs WHERE finished_at IS NOT NULL ORDER BY run_id DESC LIMIT 1"
            ).fetchone()
            if row:
                last_etl = row[0]
    finally:
        conn.close()
    return {
        "status": "ok",
        "db_engine": "postgresql",
        "indexed_listings": total,
        "provider": settings.active_provider,
        "last_etl_sync_at": last_etl,
        "gateway": settings.gateway_base_url,
    }


@app.get("/api/cars")
def list_cars(
    makes: str | None = None,
    models: str | None = None,
    body_types: str | None = None,
    fuels: str | None = None,
    transmissions: str | None = None,
    cities: str | None = None,
    metros: str | None = None,
    dealer_types: str | None = None,
    min_price_inr: int | None = None,
    max_price_inr: int | None = None,
    max_emi_inr: int | None = None,
    min_year: int | None = None,
    max_kms: int | None = None,
    max_owners: int | None = None,
    min_efficiency: float | None = None,
    min_user_efficiency: float | None = None,
    colors: str | None = None,
    unregistered_only: bool = False,
    seven_seater_only: bool = False,
    has_price_drop_only: bool = False,
    great_deals_only: bool = False,
    certified_only: bool = False,
    include_reserved: bool = True,
    include_sold: bool = False,
    include_duplicates: bool = False,
    text_query: str | None = None,
    sort_by: str = "relevance",
    sources: str | None = None,
    rto_states: str | None = None,
    max_year: int | None = None,
    limit: int = Query(default=24, ge=0, le=100),
    offset: int = Query(default=0, ge=0),
    session_id: str | None = None,
) -> dict[str, Any]:
    def _split(v: str | None) -> list[str]:
        return [x.strip() for x in v.split(",") if x.strip()] if v else []

    filters = SearchFilters(
        makes=_split(makes),
        models=_split(models),
        body_types=_split(body_types),
        fuels=_split(fuels),
        transmissions=_split(transmissions),
        cities=_split(cities),
        metros=_split(metros),
        dealer_types=_split(dealer_types),
        sources=_split(sources),
        rto_states=_split(rto_states),
        min_price_inr=min_price_inr,
        max_price_inr=max_price_inr,
        max_emi_inr=max_emi_inr,
        min_year=min_year,
        max_year=max_year,
        max_kms=max_kms,
        max_owners=max_owners,
        min_efficiency=min_efficiency,
        min_user_efficiency=min_user_efficiency,
        colors=_split(colors),
        unregistered_only=unregistered_only,
        seven_seater_only=seven_seater_only,
        has_price_drop_only=has_price_drop_only,
        great_deals_only=great_deals_only,
        certified_only=certified_only,
        include_reserved=include_reserved,
        include_sold=include_sold,
        include_duplicates=include_duplicates,
        text_query=text_query,
        sort_by=sort_by,
    )
    conn = _get_conn()
    try:
        res = search_cars(conn, filters, limit=limit, offset=offset)
        if session_id:
            save_session_state(conn, session_id, filters.model_dump())
        return res
    finally:
        conn.close()


@app.get("/api/cars/{source}/{listing_id}/similar")
def get_similar_cars(
    source: str,
    listing_id: str,
    same_city: bool = False,
    limit: int = Query(default=6, ge=1, le=20),
) -> dict[str, Any]:
    conn = _get_conn()
    try:
        items = suggest_similar(conn, f"{source}:{listing_id}", same_city=same_city, limit=limit)
        return {"items": items, "same_city": same_city}
    finally:
        conn.close()


@app.get("/api/cars/{source}/{listing_id}")
def get_car(source: str, listing_id: str) -> dict[str, Any]:
    conn = _get_conn()
    try:
        items = get_car_details(conn, [f"{source}:{listing_id}"])
        if not items:
            raise HTTPException(status_code=404, detail="Listing not found")
        return items[0]
    finally:
        conn.close()


@app.get("/api/facets")
def facets() -> dict[str, Any]:
    conn = _get_conn()
    try:
        res = search_cars(conn, SearchFilters(), limit=0, offset=0, include_facets=True)
        return {"total_active": res["total_matches"], "facets": res["facets"]}
    finally:
        conn.close()


@app.post("/api/compare")
def compare(req: CompareRequest) -> dict[str, Any]:
    conn = _get_conn()
    try:
        return compare_cars(conn, req.refs)
    finally:
        conn.close()


@app.post("/api/emi")
def emi(req: EmiRequest) -> dict[str, Any]:
    return calculate_emi_breakdown(
        price_inr=req.price_inr,
        down_payment_inr=req.down_payment_inr,
        annual_rate_pct=req.annual_rate_pct,
        tenure_months=req.tenure_months,
    )


@app.get("/api/highlights")
def highlights(limit: int = Query(default=12, ge=1, le=30)) -> dict[str, Any]:
    conn = _get_conn()
    try:
        return get_highlights(conn, limit=limit)
    finally:
        conn.close()


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str, limit: int = Query(default=200, ge=1, le=5000)) -> dict[str, Any]:
    conn = _get_conn()
    try:
        sess = get_or_create_session(conn, session_id)
        sess["messages"] = get_messages(conn, session_id, limit=limit)
        return sess
    finally:
        conn.close()


@app.get("/api/sessions/{session_id}/shortlist")
def get_session_shortlist(session_id: str) -> dict[str, Any]:
    conn = _get_conn()
    try:
        refs = get_shortlist(conn, session_id)
        items = get_car_details(conn, refs) if refs else []
        return {"session_id": session_id, "refs": refs, "items": items}
    finally:
        conn.close()


@app.put("/api/sessions/{session_id}/shortlist")
def put_session_shortlist(session_id: str, req: ShortlistRequest) -> dict[str, Any]:
    conn = _get_conn()
    try:
        refs = save_shortlist(conn, session_id, req.refs)
        items = get_car_details(conn, refs) if refs else []
        return {"session_id": session_id, "refs": refs, "items": items}
    finally:
        conn.close()


@app.post("/api/sessions/{session_id}/shortlist/toggle")
def toggle_session_shortlist(session_id: str, req: ShortlistToggleRequest) -> dict[str, Any]:
    conn = _get_conn()
    try:
        res = toggle_shortlist(conn, session_id, req.ref)
        refs = res["shortlist_refs"]
        items = get_car_details(conn, refs) if refs else []
        return {"session_id": session_id, "refs": refs, "saved": res["saved"], "items": items}
    finally:
        conn.close()


@app.get("/api/history")
def list_history(limit: int = Query(default=100, ge=1, le=1000)) -> dict[str, Any]:
    conn = _get_conn()
    try:
        return {"items": list_chat_history(conn, limit=limit)}
    finally:
        conn.close()


@app.get("/api/history/{session_id}")
def get_history_thread(session_id: str) -> dict[str, Any]:
    conn = _get_conn()
    try:
        thread = get_chat_history_thread(conn, session_id)
        if not thread:
            raise HTTPException(status_code=404, detail="Chat history not found")
        return thread
    finally:
        conn.close()


@app.delete("/api/history/{session_id}")
def remove_history_thread(session_id: str) -> dict[str, Any]:
    conn = _get_conn()
    try:
        deleted = delete_chat_history(conn, session_id)
        return {"ok": True, "deleted": deleted}
    finally:
        conn.close()


@app.post("/api/chat")
async def chat(
    req: ChatRequest,
    x_api_key: str | None = Header(default=None),
) -> StreamingResponse:
    assert gateway_client is not None

    async def event_gen():
        async for chunk in stream_chat(
            conn_factory=_get_conn,
            gateway=gateway_client,
            session_id=req.session_id,
            user_message=req.message,
            ui_filters=req.active_filters,
            focused_ref=req.focused_ref,
            api_key=x_api_key,
        ):
            yield chunk

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
