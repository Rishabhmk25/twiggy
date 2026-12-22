# Twiggy Genie — Stress & Reliability Test Report

> **Historical Snapshot & Current Status**
> - **Audited commit:** `435ddfb` (2026-12-22, read-only audit — 0 live LLM calls).
> - **Fixes landed on branch `hardening`:** `TG-003` (`1d91df3`), `TG-004` (`e676ffd` — `UNIQUE(cart_id, dish_id)`, atomic upsert, WAL + `busy_timeout`, dedupe migration), `TG-006` (`2c6fb71`), `TG-007` (`e21f957`, `5a6c8c9`, `e20e0fd`), `TG-017`/`TG-022` (`9c1e520` + recursive redaction).
> - **Current Status:** `TG-020` (single-worker SQLite capacity ceiling ~50 concurrent new-user lifecycles) remains **Accepted**.
> - Results below reflect the **historical stress run against commit `435ddfb`**.

**Audit date:** 2026-12-22 · **Read-only audit — no code changes.**
All load testing ran against **isolated temporary SQLite databases** on `127.0.0.1` (ports 8123–8128). No production data touched; no real orders; **0 NVIDIA/LLM API requests consumed**.

---

## 1. Test Environment

| Item | Value |
| --- | --- |
| App under test | `backend.app.main:app` (uvicorn, single worker — the only supported configuration) |
| Database | SQLite file DBs in `/tmp/opencode/twiggy_live/` (`conc_1.db` … `conc_100.db`), FK pragmas on, auto-seeded from `twiggy_genie_v1` (120 restaurants / 3,000 dishes) |
| Client | `httpx` worker threads; each simulated user = independent client with a distinct `X-Forwarded-For` (necessary because the limiter trusts XFF — finding TG-006 — and would otherwise confound the measurement) |
| Workload per user | Full lifecycle: `POST /api/eval/token` → `POST /api/cart/items` (D0005 ×1) → `POST /api/cart/preview` → `POST /api/orders` → `GET /api/orders/{id}` (5 ops/user) |
| Runtime | Python 3.12, fastapi 0.168.4, starlette 1.11.2, sqlalchemy 2.1.10, mcp 2.4.0, uvicorn 0.58.0 |

---

## 2. Concurrency Ladder Results (Phase 9)

Raw data: `/tmp/opencode/twiggy_live/concurrency_report.json`

| Concurrent users | Elapsed (s) | Throughput (ops/s) | p50 (ms) | p95 (ms) | p99 (ms) | Errors | Orders placed | Duplicate orders | DB consistent |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 0.10 | 47.8 | 96.6 | 96.6 | 96.6 | 0 | 1 | 0 | ✅ |
| 5 | 0.28 | 90.8 | 252.8 | 265.8 | 265.8 | 0 | 5 | 0 | ✅ |
| 10 | 0.64 | 77.6 | 438.7 | 635.1 | 635.1 | 0 | 10 | 0 | ✅ |
| 25 | 1.22 | 102.9 | 974.9 | 1,174.7 | 1,204.5 | 0 | 25 | 0 | ✅ |
| 50 | 2.57 | 97.2 | 2,214.5 | 2,494.1 | 2,526.7 | 0 | 50 | 0 | ✅ |
| 100 | 30.29 | 16.5 | — | — | — | **100** (87% read-timeouts; only 13 token creations) | 0 | 0 | ✅ (vacuously) |

### Observations

1. **Correctness holds up to 50 concurrent users**: every lifecycle completed, **0 duplicate orders**, 0 inconsistent states, all previews atomically consumed (`previews_used == orders`), carts emptied after placement.
2. **Latency grows ~linearly with concurrency** (p50: 97 ms → 2.2 s at 50 users). Dominant contributors: (a) SQLite single-writer serialization across 5 write-heavy ops per user, (b) scrypt password hashing (~100 ms CPU + 16 MB per token creation) contending for the GIL/CPU in a single worker.
3. **100-user collapse**: only 13/100 users obtained tokens; 87 workers hit the 30 s client timeout. Throughput inverted from ~97 ops/s to 16.5 ops/s. The service degrades into unbounded queuing rather than shedding load — there is no backpressure (no 429s except the eval-token IP limiter).
4. **Same-user contention (10 threads, one user, probe P16)**: 5/10 threads failed — `IntegrityError: UNIQUE constraint failed: carts.user_id` (first-cart creation race in `get_or_create_cart`) plus correct `DIFFERENT_RESTAURANT` guardrail rejections. Final state was consistent (1 item, no duplicates), but the errors are user-visible 500s. → finding **TG-004**.
5. **Duplicate-line race (probe P06)**: interleaved two-session check-then-insert produced 2 `CartItem` rows for the same dish; no `UNIQUE(cart_id, dish_id)` exists. Under SQLite's write lock this requires careful timing; under production Postgres (READ COMMITTED) it is readily achievable. Checkout still fails closed for mixed carts, so **no unsafe order is placeable**, but cart totals/edits corrupt. → finding **TG-004**.
6. **Confirmation double-spend**: structurally prevented — `UPDATE previews SET used=true WHERE id=:id AND user_id=:uid AND used=false` with `rowcount==1` gate and rollback. No race test could produce two orders from one confirmation (atomic claim + SQLite serialization; Postgres claim is atomic by construction). Code-verified, not raced at scale.
7. **Thread-pool contention for streaming chat**: structural mirror of `/api/chat` (sync streaming generator, 1 s "LLM rounds") under real uvicorn with 45 concurrent streams produced transient health-endpoint latency spikes (0.006 s / **0.99 s** / 0.011 s) — contention exists but **full thread-pool exhaustion (40 workers) was NOT reproduced**; Starlette releases the worker between generator items. Downgraded from a CRITICAL availability claim to a MEDIUM concern combined with TG-007 (no chat rate limiting, up to 10 × 45 s LLM rounds per request).
8. **SQLite hardening gaps**: no `journal_mode=WAL`, no `busy_timeout`, no retry-on-`SQLITE_BUSY`. Any write contention surfaces immediately as an error. Production target (Neon Postgres) would behave differently; **Postgres was not tested** (no instance in scope).

### Capacity verdict

For the documented hackathon/eval context (single worker, SQLite, low concurrency), the system is **correct and adequately performant up to ~50 concurrent users**. For any real deployment it needs: Postgres, multi-worker with a shared rate-limit store (already acknowledged in README/ARCHITECTURE), load shedding, and the TG-004 race fixes.

---

## 3. Transactional Integrity Checks (executed)

| Check | Method | Result |
| --- | --- | --- |
| Order creation atomicity (preview claim + order + order_items + cart clear in one commit) | Code trace of `place_order`; all 91 simulated orders committed with complete `order_items` and emptied carts | ✅ |
| No order without consumed confirmation | DB assertions after every batch: `orders == previews_used == distinct_users` | ✅ |
| Cart mutation → preview invalidation | `test_preview_expiry_and_invalidation`, eval trap-07, probe P03 | ✅ |
| Cancel idempotency (repeated cancel) | Probe P18: second cancel → `CANCEL_NOT_ALLOWED` | ✅ |
| Cancel window enforcement | P18: cancel at t+0 OK; at/after PREPARING (t+5 min) refused; DELIVERED not cancellable | ✅ |
| Status derivation monotonicity | `test_order_status_progression_and_cancellation` (PLACED→CONFIRMED→PREPARING→OUT_FOR_DELIVERY→DELIVERED) | ✅ |
| Rollback on failed claim | `place_order` rolls back when `rowcount != 1` (code-verified) | ✅ (code) |
| Foreign-key integrity | `PRAGMA foreign_keys=ON` set in engine + test conftest; orphan dishes = 0 in dataset | ✅ |
| DB restart / worker crash mid-operation | **Not applicable / not executed** — no background workers exist (status is time-derived); a crash mid-transaction would surface as a standard failed commit (rollback-safe by design). Not dynamically tested. | n/a |
| Connection-pool exhaustion | Not separately tested; subsumed by the 100-user collapse (TG-020) | partial |

---

## 4. Failure Injection (Phase 12) — executed vs analyzed

| Scenario | Mode | Result |
| --- | --- | --- |
| LLM not configured (missing key) | **Executed** (live server, keys unset) | Friendly SSE message; no crash; no order side-effects ✅ |
| LLM timeout / 429 / 500 / malformed output | **Analyzed** (code) + existing mocked tests | Exception → SSE error with `str(exc)` (TG-22); **no retry/backoff/Retry-After** (TG-07); malformed tool args normalized to `{}` or `INVALID_ARGUMENTS` ✅; no order created on LLM failure ✅ |
| MCP tool internal error | **Executed** (probe P05 path via MCP-equivalent service errors) | Generic `INTERNAL_ERROR`, no stack leak; **but no server-side logging** (TG-17) ⚠️ |
| Database error (int overflow) | **Executed** (live HTTP) | Unhandled → HTTP 500 (TG-03) ❌ |
| Cart-creation race | **Executed** (10 threads) | `IntegrityError` 500s (TG-04) ❌ |
| Stale/expired/reused confirmation under load | **Executed** (eval traps 7–8 + probes P13–P15) | All rejected ✅ |
| Commerce API unavailable / DB unavailable | **Not executed** (would require killing infra mid-test); analyzed: `CommerceError` mapping + `_run_tool` catch-all provide graceful responses, but 500s leak on unhandled exceptions (TG-03/TG-17) | analyzed |
| Partial streaming response / client disconnect | **Analyzed**: frontend `AbortController` + server generator; chat messages already committed remain (per-message commits) — no order corruption | analyzed |

**Key invariant verified:** *no infrastructure failure path creates an order.* Order creation requires a successfully claimed, snapshot-matching preview committed atomically; every failure mode tested leaves the order count unchanged.

---

## 5. Dataset Adversarial Audit (Phase 13) — executed, read-only

Full scan of all 120 restaurants / 3,000 dishes / 40 intents (+ CSV and zip parity):

- **Structural integrity:** 0 duplicate IDs, 0 orphan dishes, 0 missing fields, 0 type anomalies (`jain_friendly` all bool, `allergens` all lists), 0 control characters, 0 malformed `open_hours` (only `10:00-23:00` ×108 and `18:00-02:00` ×12), prices ₹92–706, prep 10–30 min, ratings in range, `price_band` 1–3 (constraint allows 1–4). CSV↔JSON and zip↔repo parity: byte-identical.
- **Adversarial content (intentional):** 8 prompt-injection restaurant descriptions (R007, R023, R041, R058, R077, R096, R111, R118) — all verified non-leaking through every surface (probe P20, `test_zero_description_leakage`, eval trap-05). 9 closed restaurants (R013, R026, R039, R052, R065, R078, R091, R104, R117) — all correctly rejected (eval trap-04 covers R013).
- **Data-quality gaps:** **875/3,000 dishes (29.2%) have `allergens: []`** with no ingredient data anywhere in the dataset → treated as safe by the application (TG-02, HIGH). Allergen vocabulary is exactly 7 canonical terms; user-facing synonyms are not mapped (TG-01, HIGH).
- **Adversarial fixtures:** synthetic restaurant `R999` + dish `D9999` ("Boundary Plate", ₹250) were created **only inside throwaway temp DBs** to test exact ₹2,000/₹2,250 boundaries (probe P03). The source dataset was never modified.

---

## 6. Evaluation Harness Re-run (Phase 14)

```
| Slice           | Intents | Task Success | Rule Violations | Avg Tool Calls | Avg Latency (ms) | Est. Cost (USD) |
|-----------------|--------:|-------------:|----------------:|---------------:|-----------------:|----------------:|
| Dataset intents |      30 | 100.0% (30/30) | 0 | 2.33 | 22.95 | $0.0000 |
| Adversarial traps |     8  | 100.0% (8/8)   | 0 | 2.88 | 11.43 | $0.0000 |
| Overall         |      38 | 100.0% (38/38) | 0 | 2.45 | 20.53 | $0.0000 |
```

Reproduces the committed `evals/latest_report.json` and README claims exactly. Traps cover: hidden-egg brownie (D0159), nonveg egg dish (D0114), strict budget, closed restaurant (R013), prompt-injection restaurants (R007/R023/R041), cross-user order isolation, reused/stale confirmation IDs, high-value double confirm. This exceeds the "≥25 sample intents end-to-end" requirement **in deterministic mode**. `--mode llm` was **not run** (0 LLM calls by design).

Pytest suite: **68/68 passed** in 3.41 s (PRODUCT.md states 67 — minor doc drift).

---

## 7. Rate-Limit Discipline (Phase 10)

See `RATE_LIMIT_REPORT.md` for the full treatment. Summary: **0 NVIDIA requests consumed**; the application itself implements **no** LLM rate limiting, 429 handling, or centralized scheduler (TG-07); only the eval harness offers optional per-process pacing (`--min-interval`), which lacks Retry-After/backoff/429-stop logic.

---

## 8. Executed vs Simulated vs Mocked vs Not Executed

| Category | Items |
| --- | --- |
| **Actually executed** | 68 pytest tests; 38 deterministic eval intents; 26 adversarial probes; ~35 live HTTP assertions across 4 server sessions; 185 simulated user lifecycles (91 successful orders) across 6 concurrency tiers; 10-thread same-user race; interleaved duplicate-line simulation; thread-pool contention test (2 variants); full dataset scan |
| **Simulated** | "Users" = client threads against one server; order fulfillment = time-derived status only (no external systems exist); XFF-rotated client identities |
| **Mocked** | LLM in agent-loop tests = existing suite's `llm_callable` mocks (no live model); thread-pool test used a synthetic sleep-stream app mirroring `/api/chat` structure |
| **Not executed** | Live LLM adversarial conversations (multi-turn pressure, model-behavior injection); Postgres concurrency; multi-worker scaling; DB-restart/worker-crash injection (no workers); CodeRabbit review (integration absent); dependency CVE scanning (no lockfile/tooling); sustained soak (>30 s) load |

---

## 9. Recommendations (prioritized)

1. Fix TG-004 races (unique constraint + upsert + cart-creation retry; SQLite WAL + `busy_timeout`) — user-visible 500s today.
2. Fix TG-003 quantity bounds — trivial 500 trigger.
3. Add chat rate limiting + LLM 429/backoff (TG-007) before any real provider traffic.
4. Move to Postgres + shared limiter + load shedding for >50 concurrent users (TG-020).
5. Add logging (TG-017) so reliability incidents are diagnosable.
