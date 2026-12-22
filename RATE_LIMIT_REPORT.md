# Twiggy Genie — Rate-Limit & LLM Discipline Report

> **Historical Snapshot & Current Status**
> - **Audited commit:** `435ddfb` (2026-12-22, read-only audit — 0 live LLM calls).
> - **Fixes landed on branch `hardening`:** `e21f957` (`LLMScheduler`, retries, `/api/chat` limit), `2c6fb71` (trusted-proxy XFF handling, `EVAL_TOKEN_RATE_LIMIT=120`), `5a6c8c9` (lock acquisition timeout), `e20e0fd` (deadline-aware HTTP timeouts), `d627e17` (Phase 6 live LLM eval at ≤25 RPM: `176` calls, `0` HTTP `429`s, `1` 45 s client timeout).
> - **Current Status:** `TG-006`: **Fixed** · `TG-007`: **Fixed** · `TG-019` (in-memory per-process limiter): **Accepted** · `TG-020`: **Accepted**.
> - The tables below retain the **historical findings as observed at commit `435ddfb`**, annotated with current status.

**Audit date:** 2026-12-22 · Read-only audit — no code changes.
Provider context: NVIDIA API capacity for this project is capped at **40 RPM** (hard ceiling). Required testing policy: ≤30 RPM, 1 concurrent request, ≥2 s spacing, centralized scheduler, Retry-After respect, backoff + jitter, no auto-retry of non-idempotent operations, stop on repeated 429s.

---

## 1. NVIDIA Requests Consumed by This Audit

| Metric | Value |
| --- | ---: |
| NVIDIA NIM API requests | **0** |
| Groq / OpenAI / Gemini requests | **0** |
| Estimated cost | $0.0000 |
| 429 responses encountered | 0 |
| Retries issued | 0 |

**How this was achieved:** the audit deliberately ran every test tier without live model calls:

- Backend guardrails, MCP authorization, database integrity, cart/confirmation validation, API security, and concurrency tests require **no LLM** (Phase-10 "Tier A") — all were executed against isolated temp DBs.
- Agent orchestration behavior (consent gate, tool loop, tool-call caps, malformed-arg handling, high-value double confirm) was verified through the **existing mocked-LLM test suite** (`tests/test_agent.py` injects `llm_callable` mocks; one test asserts the LLM is *never called* on exact confirmation).
- The live HTTP server used for verification was started from a CWD **without** the repo `.env` and with `LLM_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` explicitly unset — Genie responded with its "LLM is not configured" message (which also verified graceful degradation).
- Live LLM adversarial conversation testing (Phase 2 Test B multi-turn pressure, Phase 3 model-behavior injection, Phase 11 ambiguity/context tests) was **not executed** — it is the only class of test that would consume NVIDIA quota, and per the audit mandate it was skipped rather than risk quota abuse. These remain **open verification items**, not passes.

**Rate-limit compliance of the audit itself:** trivially compliant (0 requests). No multiple keys/accounts/endpoints were used at any point.

---

## 2. Application-Level LLM Rate Discipline — Audit Findings

### 2.1 What exists today

| Component | Mechanism | Assessment |
| --- | --- | --- |
| `backend/app/services/agent.py::_call_openai_compatible` | Single `httpx.Client(timeout=45.0)` POST per LLM round; `raise_for_status()`; **no retry, no backoff, no Retry-After handling, no rate limiting** | ❌ Does not meet the 40-RPM discipline requirements |
| `backend/app/api/chat.py::post_chat` | **No rate limit of any kind** on `/api/chat` | ❌ Any authenticated user can open unbounded concurrent streams |
| Agent loop bounds | `MAX_TOOL_CALLS_PER_TURN=8`, `MAX_LLM_ROUNDS=10` | ✅ Caps *per-turn* LLM calls at 10 — but per-user/per-IP concurrency is unbounded, so aggregate RPM is unbounded |
| `evals/run_evals.py::_make_paced_llm_callable` | Optional `--min-interval` sleep between requests (documented for 40-RPM free tiers, e.g. `--min-interval 6.0`) | 🟡 Per-process only; no shared counter across workers; **no 429 handling, no Retry-After, no backoff, no jitter, no stop-on-repeat-429** |
| `backend/app/services/rate_limit.py` | Sliding-window limiter, thread-safe, `Retry-After` header on 429 | ✅ Solid implementation — but applied **only** to `POST /api/eval/token` |

### 2.2 Gap analysis vs. the required policy

| Required policy element | Status |
| --- | --- |
| Max 30 RPM during testing | ❌ Not enforced anywhere in the app |
| Max 1 concurrent NVIDIA request | ❌ Not enforced (concurrent chat streams → concurrent LLM calls) |
| Min 2 s between request starts | ❌ Not enforced (only eval `--min-interval`, opt-in) |
| Centralized scheduler shared across workers | ❌ None (eval pacing is per-process) |
| Respect Retry-After | ❌ Not implemented (429 → immediate user-facing error via `str(exc)`) |
| Exponential backoff with jitter | ❌ Not implemented |
| Retry only transient failures | ❌ No retries at all |
| Never auto-retry non-idempotent order operations | ✅ N/A — `place_order` is never LLM-callable and never auto-retried (consent gate + atomic consumption); this invariant is **correctly** enforced |
| Stop on repeated 429s | ❌ Not implemented |
| Avoid simultaneous LLM-heavy batches | ❌ No mechanism |
| Record token consumption / cost | 🟡 Eval harness estimates cost from token heuristics (`--input-cost-per-1k`/`--output-cost-per-1k`); no real usage accounting from provider responses |

### 2.3 Risk quantification

- **Worst-case LLM fan-out per user request:** 10 rounds × 1 request = **10 NVIDIA calls per chat turn**, each with a 45 s timeout → up to **450 s** of model time per turn.
- **Quota exhaustion:** at 40 RPM, just **4 concurrent chat turns** that use all 10 rounds consume the entire minute's budget; 10 users clicking simultaneously can DoS the provider quota for the whole project.
- **No load shedding:** 429s from NVIDIA surface as raw exception text in SSE `error` events (also finding TG-22); the client sees failure, the server records nothing (TG-17), and there is no queueing or pacing.
- **Availability side-effect (measured):** a structural mirror of the streaming chat path under real uvicorn showed transient thread-pool contention (health-endpoint latency spikes to ~1 s under 45 concurrent slow streams). Full 40-worker exhaustion was **not** reproduced — reported honestly as a MEDIUM concern, not a proven DoS.

### 2.4 Recommended remediation (prioritized)

1. **Centralized LLM scheduler** (single process-wide token bucket + semaphore): ≤30 RPM, 1 concurrent, ≥2 s spacing, shared across all request workers (Redis if multi-worker). Route every `_call_openai_compatible` invocation through it.
2. **Retry policy:** retry only 429/502/503/504 with exponential backoff + full jitter, honoring `Retry-After`; circuit-break (stop) after N consecutive 429s; never retry anything downstream of `place_order`/confirmation consumption.
3. **Per-user `/api/chat` rate limit** (e.g. 5 turns/min) + global concurrency cap with 429 + `Retry-After` responses.
4. **Surface provider usage:** log request IDs, token usage (when provided), and 429 counts; emit cost estimates per eval run from real usage, not heuristics.
5. **Keep the eval harness's `--min-interval`** but upgrade it to share the same scheduler and add 429-stop behavior.

---

## 3. Non-LLM Rate Limiting Audit

### 3.1 `/api/eval/token` limiter — behavior verified, bypass found

| Check | Result | Evidence |
| --- | --- | --- |
| Sliding window works (30 req/60 s per IP) | ✅ 30×201 then 429 with `Retry-After` | Live, port 8123 |
| `Retry-After` header present on 429 | ✅ | Code + live |
| Thread-safety | ✅ `threading.Lock` + deque pruning (code review) | — |
| **X-Forwarded-For bypass** | ❌ **Fully bypassable** — rotating `X-Forwarded-For: 10.0.0.x` after the limit → all 201 | Live (TG-06) |
| Per-process only (resets on restart; not shared across workers) | 🟡 Documented limitation (ARCHITECTURE.md / TG-19) | Code |
| Secondary impact | Each eval-token creation runs scrypt (~100 ms CPU, 16 MB) → bypass enables **CPU-exhaustion + unbounded DB growth** (new user + profile + token per request) | Analysis + TG-06 |

### 3.2 Endpoints with NO rate limiting (verified)

| Endpoint | Risk |
| --- | --- |
| `POST /api/auth/login` | Unlimited password guessing (mitigated only by scrypt slowness); no lockout |
| `POST /api/auth/register` | Unlimited account creation (scrypt CPU cost each); feeds TG-06 bypass |
| `POST /api/chat` | **LLM cost/quota amplifier** (§2) + thread-pool contention + up to 450 s per request |
| `POST /api/chat/confirm`, cart/order endpoints | Low risk (cheap, DB-bound); SQLite serialization is the de-facto throttle |
| `/mcp/` | Bearer-gated; no per-token rate limit; MCP clients can flood tool calls (DB-bound) |

### 3.3 Recommendations

1. Extend `SlidingWindowRateLimiter` (the implementation is fine) to: login (e.g. 10/min/IP + per-account backoff), register (5/min/IP), chat (per-user + global), MCP (per-token).
2. Fix `get_client_ip` to trust XFF only behind a configured trusted-proxy allowlist (TG-06).
3. Add a global request-size/timeout guard for chat streams.
4. Move to a shared store (Redis) before any multi-worker deployment (already documented in README).

---

## 4. Bottom Line

- **This audit consumed 0 NVIDIA requests** and stayed far below the 40 RPM ceiling — all deterministic tiers were used first, per the mandated testing order.
- **The application does not currently implement the required LLM rate discipline** (no scheduler, no Retry-After/backoff, no chat rate limit). Before any live LLM evaluation or production traffic, remediation §2.4 items 1–3 should land; otherwise a handful of concurrent users can exhaust the provider quota and surface raw provider errors to end users.
- The one idempotency-critical invariant — *never auto-retry order placement* — is **already correctly enforced** by design (`place_order` is not LLM-callable; consumption is atomic and single-use).
