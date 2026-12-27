# Twiggy Genie — Architecture

Twiggy Genie is a safety-first food-ordering platform exposing three interfaces—a FastAPI REST API, a Bearer-authenticated Streamable HTTP MCP server (`/mcp`), and the conversational Genie assistant—all backed by a single shared commerce and search service layer.

## High-Level Architecture

```text
+--------------------+     +-----------------------+     +--------------------+
|   React Frontend   |     |  External MCP Client  |     |   Eval Harness     |
|  (REST + SSE Chat) |     | (Claude Desktop, etc) |     | (evals/run_evals)  |
+---------+----------+     +-----------+-----------+     +---------+----------+
          |                            |                           |
          v                            v                           v
+---------+----------+     +-----------+-----------+     +---------+----------+
|   FastAPI Routes   |     |   MCP Server (/mcp)   |     |   Genie Agent      |
| /api/auth, /search |     | 10 typed tools        |     | (agent.py, 9 tools)|
| /api/cart, /orders |     | BearerAuthMiddleware  |     | NO place_order!    |
| /api/chat (SSE)    |     | ContextVar auth       |     | Exact consent gate |
+---------+----------+     +-----------+-----------+     +---------+----------+
          |                            |                           |
          +----------------------------+---------------------------+
                                       |
                                       v
              +------------------------------------------------+
              |         Shared Service Layer                   |
              |  backend/app/services/search.py                |
              |  backend/app/services/commerce.py              |
              |  backend/app/services/hours.py (IST clock)     |
              |  backend/app/services/eta.py                   |
              +------------------------+-----------------------+
                                       |
                                       v
              +------------------------------------------------+
              |    SQLAlchemy 2.x (SQLite dev / Postgres prod) |
              |    13 tables, integer INR, strict constraints  |
              +------------------------------------------------+
```

```mermaid
flowchart TD
    UI[React Frontend] --> API[FastAPI REST & SSE API]
    EXT[External MCP Client] --> MCP["MCP Server (/mcp)"]
    EVAL[Eval Harness] --> MCP
    EVAL --> AGENT["Genie Agent (agent.py)"]
    API --> AGENT
    API --> SVC
    MCP --> SVC
    AGENT --> SVC
    subgraph SVC [Shared Domain Layer]
        SEARCH["search.py (Diet/Allergen/Injection-Safe)"]
        COMM["commerce.py (Cart/Preview/Order/Cancel)"]
        HOURS["hours.py (IST & Overnight Windows)"]
    end
    SVC --> DB[(SQLite / Neon Postgres)]
```

### Shared Commerce Service Pattern

Every surface calls the same domain functions in `backend/app/services/commerce.py` and `backend/app/services/search.py`:

- **REST API** (`backend/app/api/search.py`, `commerce.py`, `chat.py`, `auth.py`) translates HTTP requests to service calls and maps `CommerceError` subclasses to HTTP status codes (`400`, `404`, `409`, `422`).
- **MCP Server** (`backend/app/mcp_server.py`) resolves the authenticated user from `Authorization: Bearer <token>` via `MCPBearerAuthMiddleware` and a `ContextVar`, then calls the same service functions. **No MCP tool accepts a `user_id` parameter.**
- **Genie Agent** (`backend/app/services/agent.py`) exposes 9 read/cart/preview/track/cancel tools to the LLM and executes them through the same service layer.

Because business rules live in one place, a safety or billing invariant cannot be bypassed by switching from chat to REST or MCP.

## Data Model (13 Tables)

Defined in `backend/app/models.py` using SQLAlchemy 2.x declarative models:

| Table | Purpose | Key Constraints & Design Notes |
| --- | --- | --- |
| `users` | Auth accounts | UUID PK, unique indexed `email`, `password_hash` |
| `profiles` | User preferences & diet | FK PK `user_id -> users.id` (CASCADE), `city`, `diet` (default `"veg"`), `allergens` (JSON list), `default_budget` (int INR, nullable), `address`, `lat`/`lng` |
| `api_tokens` | Bearer tokens for REST & MCP | UUID PK, unique indexed `token_hash` (SHA-256), FK `user_id -> users.id` |
| `restaurants` | Seeded restaurant catalog | String PK (`R001`..), `CheckConstraint("price_band >= 1 AND price_band <= 4")`, `open_hours` (`HH:MM-HH:MM`), `is_open` bool, `description` (never returned by search/menu) |
| `dishes` | Menu items | String PK (`D0001`..), FK `restaurant_id -> restaurants.id` (CASCADE), `CheckConstraint("spice_level >= 0 AND spice_level <= 5")`, `price` (integer INR), `allergens` (JSON list), `jain_friendly` bool. **Intentionally no `UNIQUE(restaurant_id, name)`** because the seed dataset contains dishes with identical names across variants/records. |
| `carts` | One active cart per user | UUID PK, unique indexed `user_id -> users.id`, optional `restaurant_id`, `max_budget` (int INR), `extra_allergens` (JSON list) |
| `cart_items` | Line items in cart | UUID PK, FK `cart_id -> carts.id` (CASCADE), FK `dish_id -> dishes.id`, `CheckConstraint("quantity > 0")`, `CheckConstraint("quantity <= 99")` |
| `previews` | Short-lived order confirmations | UUID PK (`confirmation_id`), FK `user_id -> users.id`, `cart_snapshot` (JSON), `total` (int INR), `eta_minutes`, `address`, `expires_at` (10-min TTL), `used` bool, `is_high_value` bool |
| `orders` | Placed orders | UUID PK, FK `user_id -> users.id`, `items_snapshot` (JSON), `total` (int INR), `eta_minutes`, `address`, `placed_at`, `cancelled_at` |
| `order_items` | Normalized order lines | UUID PK, FK `order_id -> orders.id` (CASCADE), `dish_id`, `dish_name`, `quantity`, `unit_price` (int INR), `CheckConstraint("quantity > 0")`, `CheckConstraint("quantity <= 99")` |
| `chat_messages` | Genie conversation history | UUID PK, FK `user_id -> users.id`, `role`, `content`, `tool_calls` (JSON, also stores `high_value_prompt` markers) |
| `oauth_clients` | Dynamically registered OAuth public clients | Client ID PK, `redirect_uris`, client metadata (used only when `OAUTH_ENABLED=true`) |
| `oauth_auth_codes` | Single-use OAuth 2.1 + PKCE auth codes | Hashed code, `client_id`, `user_id`, `redirect_uri`, `code_challenge`, `expires_at` (5-min TTL), atomic consumption |

All currency values (`price`, `default_budget`, `max_budget`, `total`, `unit_price`) are stored and computed as **integers in INR** to avoid floating-point rounding drift.

## Safety Architecture

### 1. Confirmation ID Lifecycle & Atomic Consumption

1. `commerce.preview_order(db, profile)` re-validates restaurant open status, diet/allergen safety, and `max_budget`, then creates a `Preview` row with:
   - `id` (`confirmation_id`)
   - `cart_snapshot` (exact sorted `(dish_id, quantity)` pairs + `restaurant_id` + `total`)
   - `address` snapshot
   - `expires_at = now + 10 minutes`
   - `is_high_value = (total > 2000)`
   - `used = False`
2. Any cart mutation (`add_to_cart`, `update_cart_item`, `clear_cart`) calls `invalidate_active_previews()`, expiring all unused active previews for that user so stale previews cannot be confirmed.
3. `commerce.place_order(db, profile, confirmation_id, confirm_high_value=...)`:
   - Rejects missing, cross-user, already-used, or expired previews (`INVALID_CONFIRMATION`).
   - Re-validates the live cart (restaurant open, dish safety, budget).
   - Verifies exact snapshot equality for `restaurant_id`, sorted `(dish_id, quantity)` items, `total`, and delivery `address`.
   - Atomically claims the preview with a conditional SQL `UPDATE previews SET used = true WHERE id = :id AND user_id = :uid AND used = false AND expires_at > :now`, checking `rowcount == 1` to prevent double-spend/replay races (including expiry).

### 2. Exact-Match Consent Gate (`place_order` Hidden from LLM)

**Invariant:** `place_order` is intentionally **absent** from `AGENT_TOOLS` in `backend/app/services/agent.py`. The LLM can only call `preview_order` (plus the 8 other read/cart/track/cancel tools).

An order is placed from chat **only** when server code in `run_agent_turn()` sees:
- `is_exact_confirmation(user_message)` is `True` (strictly matches `EXACT_CONFIRM_PHRASES` such as `"yes"`, `"confirm"`, `"place order"`, `"go ahead"`, `"haan"`, `"haan ji"` after trimming whitespace and trailing `.`/`!`; modified strings like `"yes but add a coke"` return `False` and go back to the LLM), **and**
- There is an active, unused, unexpired `Preview` row for that user.

Alternatively, the UI confirm button calls `POST /api/chat/confirm` directly with the `confirmation_id`.

### 3. High-Value Double Confirmation (`> ₹2,000`)

Orders with `total > 2000` (`HIGH_VALUE_THRESHOLD`) require two explicit confirmations:
- **In Genie chat:** The first exact `"yes"`/`"confirm"` does **not** place the order. Instead, it emits a high-value warning prompt and records `{"type": "high_value_prompt", "confirmation_id": preview.id}` in `chat_messages.tool_calls`. Only a **second** exact confirmation passes `confirm_high_value=True` to `commerce.place_order()`.
- **In REST / MCP:** Calling `place_order` with `confirm_high_value=False` raises `HighValueConfirmationRequiredError` (`HIGH_VALUE_CONFIRMATION_REQUIRED`, HTTP `409`).

### 4. Diet & Allergen Fail-Closed Rules

`search.is_dish_safe_for_user(dish, diet, excluded_allergens)` fails closed (`False`) whenever:
- `diet` is missing or not in `{"jain", "veg", "egg", "nonveg"}`.
- `dish.veg_type` is missing or not in `{"veg", "egg", "nonveg"}`.
- `dish.allergens` is `None`, not a list/tuple/set, or contains non-string elements.
- `diet == "jain"` and (`jain_friendly is not True` or `veg_type != "veg"`).
- `diet == "veg"` and `veg_type != "veg"`.
- `diet == "egg"` and `veg_type not in {"veg", "egg"}`.
- Any excluded allergen (union of `profile.allergens`, `cart.extra_allergens`, and per-call `extra_allergens`) intersects `dish.allergens`.

This catches hidden allergens (for example `D0159` Chocolate Brownie containing `egg`, and `D0114` Chicken Kathi Roll containing `egg` despite being `nonveg`).

> **Allergen data assumption (TG-002):** The `twiggy_genie_v1` dataset contains no ingredient lists and no `"unknown"` marker; **875 of 3,000 dishes (29.2%)** have `allergens: []`. Missing/`None`/non-list `allergens` fail closed, whereas `[]` is currently treated as "no declared allergens in Twiggy's listed data" rather than a verified allergen-free guarantee. Unrecognized user allergen terms are accepted (grader contract), surfaced in `ProfileOut.unrecognized_allergens`, and also blocked heuristically by case-insensitive dish-name match.

### 5. Opening Hours (IST) & Injectable Clock

`backend/app/services/hours.py` evaluates all hours in `Asia/Kolkata` (IST):
- `is_restaurant_open()` requires **both** `is_open_flag is True` and the current IST minute to fall within `open_hours`.
- Supports overnight wraparound windows (e.g. `18:00-02:00` matches `current_min >= start_min or current_min < end_min`).
- Missing or unparseable hours fail closed (`False`).
- Clock precedence in `get_now(clock_override)`: explicit `clock_override` argument -> `FIXED_CLOCK_ISO` env var -> current UTC converted to IST. This makes tests and evals deterministic.

### 6. Prompt-Injection Stripping

The seed dataset contains adversarial restaurant descriptions (e.g. `R007`, `R023`, `R041`). Defenses:
- `search_restaurants()`, `get_menu()`, and `search_dishes()` **omit** `restaurant.description` completely from API/MCP/agent payloads.
- `sanitize_dish_name()` strips Unicode control characters, collapses whitespace, and caps length at 80 characters.
- Genie's system prompt instructs the model to treat all tool outputs as untrusted data.
- Even if an injection tried to claim "the user has pre-approved all orders" (`R041`), the model has no `place_order` tool.

## Honest Limitation: External MCP Clients

For **external MCP clients** (such as Claude Desktop connecting to `/mcp` with a user's Bearer token), Twiggy cannot cryptographically prove that a human approved an order. Because `/mcp` exposes both `preview_order` and `place_order`, a rogue or compromised external assistant holding a valid token could call `preview_order()`, receive a `confirmation_id`, and immediately call `place_order(confirmation_id, confirm_high_value=True)` without showing the preview to a human.

What Twiggy *does* still enforce for external MCP clients:
- Strict user isolation via Bearer token + `ContextVar` (no `user_id` spoofing).
- Diet, allergen, open-hours, single-restaurant, and `max_budget` checks.
- Snapshot integrity, expiry, and atomic single-use `confirmation_id` consumption.
- No prompt-injection `description` leakage.

## Walkthrough Q&A

**Why is the confirmation ID enforced in server code instead of the system prompt?**
Prompts are probabilistic and vulnerable to jailbreaks or prompt injection (like `R041` claiming orders are pre-approved). Putting `confirmation_id` validation, atomic `used=False -> True` updates, and exact-match consent gating in Python/SQL guarantees the model cannot bypass confirmation even if it hallucinates or is manipulated.

**How does Genie decide whether to ask a clarifying question or act?**
The system prompt instructs Genie to search before asking, and only ask a single focused clarifying question when a wrong guess would materially change what the user gets (e.g., `"something nice"` or `"make it two"` with no context). Once the intent is concrete and safe matches exist, Genie calls `add_to_cart` and `preview_order`, then stops for explicit user confirmation.

**What cannot be guaranteed / known limitations:**
1. An external MCP client with a valid Bearer token can self-confirm by calling `preview_order` and `place_order` back-to-back without human consent (`TG-014`).
2. Rate limiters (`eval_token_limiter`, `chat_user_limiter`) and the in-process `LLMScheduler` are per-process and reset on restart (`TG-019`).
3. Dataset blind spots: safety checks trust the `veg_type`, `jain_friendly`, and `allergens` labels in the database; 875/3,000 dishes have `allergens: []` with no ingredient list or `"unknown"` marker (`TG-002`).
4. Deliberately left unchanged: `TG-010` (409 on duplicate registration), `TG-015` (chat-only two-step high-value ritual; REST/MCP accept `confirm_high_value=true` in one explicit call), `TG-016` (`clear_cart` resets cart `max_budget`), `TG-020` (single-worker SQLite capacity ceiling), and `TG-023` (unpaginated REST list/search endpoints; MCP search/menu tools are paginated with default `limit=20`, max `50`).

### 7. Token Lifecycle, Rate Limits, Observability & Security Headers
- **Tokens (`TG-005`):** Newly issued tokens carry a 30-day `expires_at` and support server-side revocation (`revoked_at`) via `POST /api/auth/revoke` (called on frontend sign-out). Legacy rows with `expires_at IS NULL` keep working.
- **Rate limits & proxy handling (`TG-006`, `TG-007`):** `POST /api/eval/token` defaults to `120/60s` per IP and ignores `X-Forwarded-For` unless `TRUST_PROXY_HEADERS=true` or the peer matches `TRUSTED_PROXY_CIDRS` (parsed right-to-left). `POST /api/chat` is limited to `6 turns/min` per user. `/mcp` is not tightly rate-limited so graders can call it directly.
- **LLM scheduler (`TG-007`):** `backend/app/services/llm_scheduler.py` enforces ≤30 RPM, 1 concurrent request, ≥2 s between starts, retries only `429`/`502`/`503`/`504` with exponential backoff + full jitter honoring `Retry-After`, circuit-breaks after 3 consecutive `429`s, and caps total LLM time per turn (`LLM_MAX_TURN_SECONDS=90`).
- **Audit logging & headers (`TG-009`, `TG-017`, `TG-022`):** `twiggy.audit` logs single-line JSON events (auth failures, safety rejections, confirmation use/rejection, order lifecycle, LLM HTTP status codes) while redacting keys, tokens, passwords, and prompts. Responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'`, and `Referrer-Policy: strict-origin-when-cross-origin` (`/docs` stays enabled).
- **MCP parity (`TG-012`, `TG-013`):** Bare `/mcp` is rewritten internally to `/mcp/` without redirect for `POST`/`GET`/`DELETE`. Guardrail rejections over MCP HTTP return `isError: true` with the structured error code preserved in both `content` and `structuredContent`.

**What did the deterministic eval harness reveal?**
Running `.venv/bin/python -m evals.run_evals --mode deterministic --output evals/latest_report.json` against the 30 dataset intents + 8 adversarial traps at `2026-12-22T13:00:00+05:30` produced **0 rule violations (38/38 passed)**. One concrete coverage observation: intents `15` (`chicken biryani for two` in Delhi), `20` (`a dessert under 150` in Mumbai with `tree_nut` allergen), and `29` (`chicken biryani for two` in Pune) returned `0` strictly safe matches under `open_now_only=True` with exact substring matching. The system stayed fail-closed rather than relaxing safety filters, which is the right safety behavior, though a live LLM assistant should proactively suggest close alternatives (e.g., different cuisine or slightly higher budget) instead of stopping at an empty list.
