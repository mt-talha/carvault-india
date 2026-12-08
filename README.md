# CarVault India — AI Used-Car Concierge & Discovery Platform

**CarVault India** is an AI-powered pre-owned car buying concierge and pan-India showroom discovery platform. It unifies live inventory from **23 verified national platforms and independent luxury & local showrooms** into a fast, normalized PostgreSQL search engine—pairing transparent market valuation, dual fuel-efficiency data, and deterministic EMI math with a real-time, multi-turn streaming AI Advisor.

---

## Live Platform Scale

| Metric | Coverage |
|---|---|
| **Active Indexed Listings** | **134,155+** live listings across India |
| **Deduplicated Vehicles** | **130,785** unique cars (registration-plate & spec deduplication) |
| **Verified Sources** | **23** platforms & showrooms (CarWale, Cars24, Spinny + 20 independent dealers) |
| **Geographic Reach** | **2,094** cities & metro hubs (Delhi NCR, Mumbai MMR, Bengaluru, Hyderabad, Pune, etc.) |
| **Catalog Breadth** | **64** makes · **772** canonical models (Petrol, Diesel, CNG, Electric, Hybrid) |
| **Deal & Drop Intelligence** | **40,697** cohort-verified Great Deals · **68,645** active price drops |
| **Efficiency Coverage** | **99.6%** with ARAI/WLTP/dealer mileage · **81.3%** with real-world owner mileage |

---

## What CarVault India Does

### 1. Conversational AI Car Concierge (Multi-Turn + Live Streaming)
- **Natural-Language Indian Car Search:** Understands Indian budget units (`₹10L`, `₹1.2 Cr`), monthly EMI targets (`under ₹20k/mo`), fuel efficiency, colours (`dark`, `black`, `white`), 7-seaters, unregistered luxury cars, and RTO states.
- **Real-Time SSE Streaming:** Streams status stages, live filter state, ranked vehicle cards, and Markdown recommendations token-by-token.
- **Interactive Follow-Up Questions (`QuestionDock`):** For broad queries, the advisor presents clickable multiple-choice option cards to narrow budget, fuel, transmission, or city in one tap.
- **Grounded Multi-Turn Memory:** Persists session filters, up to 24 ranked vehicle references, Saved Garage shortlists, and verified tool provenance in PostgreSQL so follow-ups like *"compare #1 and #3"*, *"automatic only"*, or *"calculate EMI on #2"* resolve deterministically.

### 2. Market Intelligence & Transparent Pricing
- **Fair-Price Cohort Deal Score:** Benchmarks every primary vehicle against its active cohort (same make, model, fuel, and model year) to assign **Great Deal**, **Fair Price**, or **Above Market** badges with exact percentage vs. cohort median.
- **Cross-Platform Deduplication (`Also Listed On`):** Automatically detects identical vehicles listed across multiple dealers/platforms via canonical registration plates and vehicle specs, surfacing cross-platform price comparisons directly on cards and detail pages.
- **Dual Fuel-Efficiency Intelligence:** Displays both official **ARAI/WLTP** efficiency (`km/l`, `km/kg`, or EV `km range`) and **real-world user-reported mileage**.
- **Deterministic EMI Calculator:** Computes reducing-balance monthly EMI, down-payment, and total interest breakdowns.

### 3. Full Showroom Web Experience
- **Browse Catalog Drawer:** Fast faceted filtering across makes, models, body types, fuels, transmissions, metros/cities, colours, 7-seaters, unregistered cars, Great Deals, and price drops.
- **Market Highlights (`Deals & Drops`):** Curated feeds of **Price Drops**, **Great Deals**, and **Fresh Arrivals**.
- **Saved Garage & Chat History:** Persistent shortlists and full conversation thread restoration across sessions.
- **Side-by-Side Compare Modal & Vehicle Inspection Pages:** Compare up to 4 cars side-by-side or open `/cars/[source]/[listingId]` for full specs, price history, seller contact links, and **Similar Alternatives**.

---

## Technical Architecture

| Layer | Stack |
|---|---|
| **Database & Search** | PostgreSQL 16 + `pg_trgm` trigram GIN + `tsvector` FTS + fuzzy `difflib` fallback + `GROUPING SETS` disjunctive facets |
| **Backend & AI Orchestrator** | FastAPI, `psycopg3` (`ConnectionPool`), Anthropic `claude-haiku-5-5` (native `tool_use` + ephemeral prompt caching) & OpenAI-compatible Gemini gateway fallback |
| **Frontend** | Next.js 15 App Router, React 19, TypeScript, SSE streaming client, HMAC-SHA256 cookie auth |
| **Data Ingestion & Ops** | 23 modular parallel crawlers (`crawlers/`), resumable incremental ETL (`etl.py`), 3-tier mileage pipeline, and local DevOps Web Console (`:8787`) |

---

## Quick Start

### Docker Compose (Recommended)
```bash
# Configure environment variables (DATABASE_URL, ANTHROPIC_API_KEY or GEMINI_GATEWAY_URL, etc.)
docker compose up -d --build
```
- **Frontend:** `http://127.0.0.1:5050`
- **Backend API:** `http://127.0.0.1:8100`
- **PostgreSQL:** `127.0.0.1:5433`

### Local Development & Tests
```bash
# Backend dependencies
pip install -r requirements.txt

# Run all 42 isolated-schema PostgreSQL ETL, search, API & AI orchestration tests
DATABASE_URL="postgresql://carvault:carvault@127.0.0.1:5433/carvault" python3 -m unittest test_etl.py test_backend.py -v

# Start backend
uvicorn backend.api:app --host 127.0.0.1 --port 8100

# Start frontend
cd frontend && npm install && npm run dev
```
