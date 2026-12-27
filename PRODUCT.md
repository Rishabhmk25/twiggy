# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Diners using Genie chat:** users ordering food who rely on strict diet (`veg`, `egg`, `nonveg`, `jain`), allergen, budget, and opening-hours guardrails without accidental orders.
- **Hackathon evaluators and graders:** reviewers testing the live web app, public rate-limited eval tokens (`POST /api/eval/token`), safety rules, and the remote Streamable HTTP `/mcp` server.
- **Developers integrating external AI assistants:** builders connecting clients such as Claude Desktop or Cursor to `/mcp` using Bearer token authentication.

## Product Purpose

Twiggy Genie is a food-ordering service designed so AI assistants can browse menus, manage carts, and prepare orders safely. A user describes what they want, Genie fills a cart using verified backend rules, displays a preview with total, ETA, and address, waits for explicit human consent, and only then places the order.

Success means accurate task completion with **zero safety rule violations** across diet, allergen, budget, opening-hours, confirmation-ID, high-value, and cross-user isolation checks.

## Positioning

All business and safety rules live once in a shared commerce service called identically by REST endpoints, the `/mcp` server (official Python MCP SDK v2), and the Genie chat agent. Inside Genie, the language model is never given `place_order` — order placement happens deterministically in server code only after an explicit button click or exact standalone confirmation phrase (with a second confirmation required above ₹2,000).

## Operating Context

- **Web app (`/`):** React + TypeScript interface served by FastAPI for sign-in / Quick Demo eval tokens, profile editing, streaming Genie chat with collapsible inline tool traces, quick browse/add-to-cart, live cart & preview confirmation, and order tracking/cancellation.
- **Remote MCP server (`/mcp`):** Streamable HTTP endpoint authenticated via `Authorization: Bearer <token>` (no `user_id` parameter on any tool) for external assistants and graders.
- **Evaluation workflow:** automated eval harness (`evals/run_evals.py`) running isolated users with a fixed clock (`Asia/Kolkata`) and grading strictly from database state and tool logs.
- **LLM configuration:** OpenAI-compatible provider configured via `.env` (supports Groq, NVIDIA NIM, or other OpenAI-compatible endpoints).

## Capabilities and Constraints

- **Confirmed capabilities:**
  - Auth & profile management (`/api/auth/register`, `/api/auth/login`, `/api/profile`) plus rate-limited eval tokens (`/api/eval/token`) with city-centre coordinate fallback across 6 cities (`Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Mumbai`, `Pune`).
  - Fail-closed diet (`veg`, `egg`, `nonveg`, `jain`), allergen, and opening-hours filtering (`Asia/Kolkata`, including overnight `18:00-02:00` ranges and `is_open: false` rejections).
  - One restaurant per cart; profile `default_budget` is the cart's default hard limit at add, update, preview, and place (an explicit cart `max_budget` replaces it for the current cart and can then only be tightened until the cart is cleared); cart-level `extra_allergens` only add to profile allergens.
  - Confirmation ID bound to user, exact cart snapshot, total, and address; 10-minute expiry, single-use atomic consumption, invalidated on any cart or address change.
  - Double confirmation required for orders above ₹2,000 (`confirm_high_value`).
  - Time-derived order status (`PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, `CANCELLED`) with cancellation allowed only before `PREPARING`.
  - Prompt-injection defense: restaurant `description` fields are excluded from tool and API results; dish names are treated as untrusted, length-capped data.
  - Exact standalone consent phrases enforced in code (including English and Hinglish phrases like `yes`, `confirm`, `haan`, `ji haan`); modified phrases (e.g., `"yes but add a coke"`) return to the agent.
- **Explicit non-goals / boundaries:**
  - Mock/simulated checkout only — no real payment processing, real restaurants, or live GPS driver maps.
  - External MCP clients can call `preview_order` and `place_order` directly; the server cannot cryptographically prove an outside assistant asked its human user before placing.
  - Allergen checks rely on Twiggy's listed allergen metadata (`twiggy_genie_v1` has no ingredient lists or `"unknown"` marker; 875/3,000 dishes have `allergens: []`, treated as "no declared allergens" rather than certified allergen-free).
- **Completed since initial draft:**
  - Production hosting and Postgres deployment live at https://twiggy-4mgf.onrender.com (with OAuth 2.1 + PKCE + DCR for ChatGPT and Claude.ai).
  - Live LLM evaluation executed (`evals/llm_report.json`: 26/30, 86.7%, 0 diet/allergen/budget breaches).
  - Bare `/mcp` (without trailing slash) accepted directly without redirect.

## Brand Commitments

- **Name:** Twiggy Genie
- **Voice:** concise, calm, trustworthy assistant tone; transparent about refusals, assumptions, totals, ETAs, and safety warnings.

## Evidence on Hand

- Seed dataset (`twiggy_genie_v1/`): 120 restaurants (`R001`–`R120`), 3,000 dishes (`D0001`–`D3000`), and 40 sample intents (`intents.json`), including 8 prompt-injection descriptions for safety testing.
- Documentation: `README.md` and `ARCHITECTURE.md`.
- Automated test suite: `tests/` (**163 tests** passing, covering commerce, DB constraints, MCP, OAuth, agent, sessions, and deploy endpoints).
- Deterministic eval report (`evals/latest_report.json`): 38/38 passing (30 dataset intents + 8 adversarial traps), 0 rule violations.
- Live LLM eval report (`evals/llm_report.json`): 26/30 (86.7%), 5 failed expectations across 4 intents (3 dataset gaps), 0 diet/allergen/budget breaches.
- **Absences not to fabricate:** no real user testimonials and no real delivery fleet data.

## Product Principles

1. **Safety is enforced in code, never by prompt alone:** every diet, allergen, budget, open-hours, confirmation-ID, and ownership rule runs deterministically in the commerce layer.
2. **Never place an order silently:** show exact items, total, ETA, address, and warnings first, and require explicit consent (twice above ₹2,000).
3. **Show the work cleanly:** collapsible tool traces and clear refusal reasons let diners, developers, and graders verify what Genie actually queried and enforced.
4. **One shared rule engine:** REST, `/mcp`, and Genie chat delegate to the same commerce and search functions so behavior never drifts across surfaces.
5. **Fail closed on missing or untrusted data:** unknown diets, missing allergens, unparseable hours, stale confirmations, and injected text never bypass safety checks.
