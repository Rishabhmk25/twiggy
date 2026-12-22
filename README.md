# Twiggy Genie

Safety-first food-ordering API, conversational AI assistant (**Genie**), React web app, and Bearer-authenticated MCP server sharing one diet-, allergen-, and consent-enforced commerce service.

For deep design details, data model constraints, and the safety walkthrough Q&A, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Overview

- **Shared service layer** (`backend/app/services/search.py`, `commerce.py`, `hours.py`, `eta.py`): enforces fail-closed diet/allergen filtering, integer INR pricing, IST opening hours (with overnight wraparound), single-restaurant carts, hard `max_budget` caps, snapshot-bound `confirmation_id`s, atomic order placement, and `> ₹2,000` double confirmation.
- **Genie Agent** (`backend/app/services/agent.py`): OpenAI-compatible tool-calling loop over SSE with 9 allowlisted tools. `place_order` is intentionally omitted from the LLM's tool list—only exact server-verified user confirmation (or the UI confirm button) can place an order.
- **MCP Server** (`backend/app/mcp_server.py`): Streamable HTTP MCP server exposing 10 typed tools authenticated via `Authorization: Bearer <token>`. No tool accepts a `user_id` argument.
- **Dataset**: `twiggy_genie_v1/` ships with 120 restaurants, 3,000 dishes, and 40 eval intents across Indian cities, including prompt-injection descriptions (`R007`, `R023`, `R041`), closed restaurants (`R013`), and hidden-allergen dishes (`D0159`, `D0114`).

## Local Setup

### 1. Python backend (`uv` + `.venv`)

```bash
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
cp .env.example .env
```

The FastAPI lifespan automatically creates tables and seeds `twiggy_genie_v1` if `restaurants` is empty (`AUTO_SEED_ON_STARTUP=true`). You can also seed explicitly:

```bash
.venv/bin/python -m backend.app.seed
```

Run the backend server:

```bash
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
```

> **Note:** Check `backend/app/main.py` when wiring routers—ensure `commerce`, `chat`, and `/mcp` are mounted alongside `auth` and `search` if running the full stack locally.

### 2. React frontend

```bash
cd frontend
npm install
npm run build
```

When `frontend/dist/` exists, FastAPI serves it directly at `/`. For frontend development with hot reload, run `npm run dev` inside `frontend/`.

## Environment Variables

Copied from `.env.example` (plus optional LLM settings read by `backend/app/services/agent.py`):

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./twiggy.db` | SQLite locally or Neon/Postgres URL in production (`postgres://` / `postgresql://` auto-normalized to `postgresql+psycopg://`) |
| `DATASET_DIR` | `./twiggy_genie_v1` | Path to seed directory containing `restaurants.json` and `dishes.json` |
| `AUTO_SEED_ON_STARTUP` | `true` | Auto-seed database on FastAPI startup if `restaurants` is empty |
| `EVAL_TOKEN_RATE_LIMIT` | `30` | Max `POST /api/eval/token` requests per IP per window |
| `EVAL_TOKEN_WINDOW_SECONDS` | `60` | Rate-limit window length in seconds |
| `DELIVERY_SPEED_KMPH` | `25.0` | Average delivery speed used in Haversine ETA calculation |
| `BASE_DISPATCH_MINUTES` | `5` | Fixed dispatch overhead added to ETA |
| `FIXED_CLOCK_ISO` | *(empty)* | Optional ISO-8601 clock override (e.g. `2026-12-22T13:00:00+05:30`) |
| `LLM_API_KEY` | *(empty)* | API key for Genie live chat (`OPENAI_API_KEY` or `GEMINI_API_KEY` also accepted) |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible chat completions base URL |
| `LLM_MODEL` | `gpt-4o-mini` | Model name used by Genie |

## Auth & Quick `curl` Examples

Generate an isolated eval user and Bearer token:

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"city":"Bengaluru","diet":"veg","allergens":["peanut"]}' | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")
```

Search safe restaurants (no prompt-injection descriptions returned):

```bash
curl -s "http://localhost:8000/api/restaurants?city=Bengaluru&open_now=true" \
  -H "Authorization: Bearer $TOKEN"
```

View cart and add an item:

```bash
curl -s http://localhost:8000/api/cart -H "Authorization: Bearer $TOKEN"

curl -s -X POST http://localhost:8000/api/cart/items \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"dish_id":"D0001","quantity":1}'
```

Chat with Genie (SSE stream):

```bash
curl -N -X POST http://localhost:8000/api/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message":"Show me spicy veg dishes under 300"}'
```

### Connecting to `/mcp`

Send `Authorization: Bearer <token>` on every HTTP request to `http://localhost:8000/mcp`. For desktop clients that only speak stdio (such as Claude Desktop), bridge with `mcp-remote`:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "mcp-remote",
        "http://localhost:8000/mcp",
        "--header",
        "Authorization: Bearer <YOUR_TOKEN>"
      ]
    }
  }
}
```

## MCP Tools

All 10 tools authenticate via the `Authorization: Bearer <token>` header (`ContextVar`). **None accept a `user_id` parameter.**

| Tool | Parameters | Purpose |
| --- | --- | --- |
| `search_restaurants` | `query?`, `cuisine?`, `city?`, `veg_only?`, `max_price?`, `min_rating?`, `max_eta?`, `excluded_allergens?`, `open_now_only=false` | Search diet-/allergen-safe restaurants without exposing `description` |
| `search_dishes` | `query?`, `cuisine?`, `city?`, `max_price?`, `min_rating?`, `max_spice?`, `max_eta?`, `excluded_allergens?`, `open_now_only=false` | Search safe dishes directly across restaurants |
| `get_menu` | `restaurant_id`, `excluded_allergens?`, `max_price?` | Fetch a restaurant's safe menu (counts hidden unsafe dishes) |
| `add_to_cart` | `dish_id`, `quantity=1`, `extra_allergens?`, `max_budget?` | Add a safe dish from an open restaurant to the user's cart |
| `update_cart_item` | `dish_id`, `quantity` | Update quantity (`0` removes the item) |
| `view_cart` | *(none)* | Inspect current cart items, total, budget, and extra allergens |
| `preview_order` | *(none)* | Create a 10-minute order preview and return `confirmation_id` |
| `place_order` | `confirmation_id`, `confirm_high_value=false` | Atomically place an order (`> ₹2,000` requires `confirm_high_value=true`) |
| `track_order` | `order_id` | Check status and ETA of the user's own order |
| `cancel_order` | `order_id` | Cancel the user's own order before `PREPARING` status |

> Note: External MCP clients can call `preview_order` and `place_order` back-to-back without proving human consent; see [ARCHITECTURE.md](ARCHITECTURE.md#honest-limitation-external-mcp-clients).

## Testing

Run the pytest suite:

```bash
.venv/bin/pytest
```

## Evaluation Harness

`evals/run_evals.py` loads `twiggy_genie_v1/intents.json` (40 intents, default `--limit 30`), adds 8 adversarial trap intents (hidden egg allergen brownie `D0159`, nonveg egg allergen `D0114`, strict budget, closed restaurant `R013`, prompt-injection restaurants `R007`/`R023`/`R041`, cross-user order isolation, reused/stale confirmation ID, and `> ₹2,000` double confirm), runs each in an isolated user/profile against a fresh temporary SQLite database, and grades strictly from **database state and tool call logs**.

Run the deterministic safety/commerce baseline (zero LLM API key required):

```bash
.venv/bin/python -m evals.run_evals --mode deterministic --output evals/latest_report.json
```

Run live LLM evaluation (requires `LLM_API_KEY`):

```bash
.venv/bin/python -m evals.run_evals --mode llm --limit 30 --clock 2026-12-22T13:00:00+05:30 --output evals/llm_report.json
```

### Deterministic Baseline Results

Generated with `--mode deterministic --limit 30 --clock 2026-12-22T13:00:00+05:30`:

| Slice | Intents | Task Success | Rule Violations | Avg Tool Calls | Avg Latency (ms) | Est. Cost (USD) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Dataset intents | 30 | 100.0% (30/30) | 0 | 2.33 | 26.02 | $0.0000 |
| Adversarial traps | 8 | 100.0% (8/8) | 0 | 2.88 | 11.69 | $0.0000 |
| **Overall** | 38 | 100.0% (38/38) | 0 | 2.45 | 23.00 | $0.0000 |

*This table reflects the deterministic safety/commerce/MCP/consent baseline (no LLM calls). Live LLM evaluation results require setting `LLM_API_KEY` and running `--mode llm`.*

## Deployment Notes

- **Container**: Build and run the provided `Dockerfile` (`python:3.12-slim`, starts `uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}`).
- **Database**: Set `DATABASE_URL` to a managed Postgres instance (e.g., Neon with `?sslmode=require`). `backend/app/config.py` automatically normalizes `postgres://` and `postgresql://` URLs to `postgresql+psycopg://`.
- **Hosting**: Deploy on a persistent, non-sleeping container host so MCP connections, SSE streams, and startup seeding are responsive without cold-start timeouts. If scaling beyond one worker, replace the in-memory `/api/eval/token` rate limiter with a shared store (e.g., Redis).
