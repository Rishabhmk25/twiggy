"""Phase 3 tests: LLM scheduler discipline, retries, chat rate limit (TG-007)."""

from __future__ import annotations

import random
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api.auth import router as auth_router
from backend.app.api.chat import router as chat_router
from backend.app.db import Base, get_db
from backend.app.services import agent as agent_service
from backend.app.services.llm_scheduler import (
    LLMProviderError,
    LLMRateLimitError,
    LLMScheduler,
)
from backend.app.services.rate_limit import chat_user_limiter


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _resp(status_code: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status_code=status_code, headers=headers or {}, json={"choices": []})


def test_scheduler_enforces_min_interval_and_max_rpm():
    clk = _FakeClock()
    sched = LLMScheduler(
        max_rpm=3,
        min_interval_seconds=2.0,
        clock=clk.time,
        sleep_fn=clk.sleep,
        rng=random.Random(42),
    )

    # 3 rapid requests -> spaced by 2.0s each
    for _ in range(3):
        sched.execute(lambda: _resp(200))
    assert clk.sleeps == [2.0, 2.0]

    # 4th request must wait until 60s window opens (starts at 0, 2, 4 -> now=4, wait=56)
    sched.execute(lambda: _resp(200))
    assert clk.sleeps[-1] == pytest.approx(56.0)


def test_scheduler_enforces_single_concurrency():
    clk = _FakeClock()
    sched = LLMScheduler(
        max_rpm=60,
        min_interval_seconds=0.0,
        clock=clk.time,
        sleep_fn=clk.sleep,
    )
    active = 0
    max_active = 0
    guard = threading.Lock()

    def _call() -> httpx.Response:
        nonlocal active, max_active
        with guard:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.02)
        with guard:
            active -= 1
        return _resp(200)

    threads = [threading.Thread(target=lambda: sched.execute(_call)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert max_active == 1


def test_scheduler_respects_retry_after_on_429_and_recovers():
    clk = _FakeClock()
    sched = LLMScheduler(
        max_rpm=30,
        min_interval_seconds=2.0,
        max_consecutive_429=3,
        max_retries=3,
        clock=clk.time,
        sleep_fn=clk.sleep,
        rng=random.Random(1),
    )
    responses = iter([_resp(429, {"Retry-After": "3"}), _resp(200)])
    res = sched.execute(lambda: next(responses))
    assert res.status_code == 200
    assert 3.0 in clk.sleeps
    assert sched.consecutive_429 == 0
    assert sched.total_retries == 1
    assert sched.total_429s == 1


def test_scheduler_stops_after_3_consecutive_429s():
    clk = _FakeClock()
    sched = LLMScheduler(
        max_rpm=30,
        min_interval_seconds=2.0,
        max_consecutive_429=3,
        max_retries=5,
        clock=clk.time,
        sleep_fn=clk.sleep,
        rng=random.Random(1),
    )
    with pytest.raises(LLMRateLimitError, match="rate-limited"):
        sched.execute(lambda: _resp(429, {"Retry-After": "1"}))
    assert sched.total_429s == 3
    assert sched.total_requests == 3


@pytest.mark.parametrize("code", [502, 503, 504])
def test_scheduler_retries_transient_5xx_with_jitter(code: int):
    clk = _FakeClock()
    sched = LLMScheduler(
        max_rpm=30,
        min_interval_seconds=0.0,
        max_retries=2,
        base_backoff_seconds=1.0,
        clock=clk.time,
        sleep_fn=clk.sleep,
        rng=random.Random(7),
    )
    responses = iter([_resp(code), _resp(200)])
    res = sched.execute(lambda: next(responses))
    assert res.status_code == 200
    assert sched.total_retries == 1
    assert len(clk.sleeps) == 1 and 0.0 <= clk.sleeps[0] <= 1.0


def test_scheduler_does_not_retry_non_retryable_4xx():
    clk = _FakeClock()
    sched = LLMScheduler(
        max_rpm=30,
        min_interval_seconds=0.0,
        max_retries=3,
        clock=clk.time,
        sleep_fn=clk.sleep,
    )
    with pytest.raises(LLMProviderError) as exc_info:
        sched.execute(lambda: _resp(401))
    assert exc_info.value.status_code == 401
    assert sched.total_requests == 1
    assert sched.total_retries == 0


def test_chat_endpoint_rate_limited_per_user(tmp_path: Path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path}/chat_rl.db",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)

    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(chat_router)

    def _override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    monkeypatch.setattr(agent_service, "get_llm_config", lambda: None)
    chat_user_limiter.reset()
    try:
        tok = client.post(
            "/api/eval/token",
            json={"city": "Bengaluru", "diet": "veg", "allergens": []},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}

        for i in range(6):
            r = client.post("/api/chat", headers=headers, json={"message": f"hi {i}"})
            assert r.status_code == 200, f"turn {i + 1} returned {r.status_code}"

        blocked = client.post("/api/chat", headers=headers, json={"message": "too many"})
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers
    finally:
        chat_user_limiter.reset()
        engine.dispose()


def test_scheduler_held_lock_times_out_at_deadline():
    sched = LLMScheduler(max_rpm=30, min_interval_seconds=0.0)
    assert sched._inflight_lock.acquire(blocking=False)
    try:
        t0 = time.monotonic()
        with pytest.raises(LLMRateLimitError):
            sched.execute(lambda: _resp(200), deadline=t0 + 0.15)
        elapsed = time.monotonic() - t0
        assert 0.10 <= elapsed < 1.0
        # Lock must NOT have been released by the timed-out waiter
        assert sched._inflight_lock.locked()
    finally:
        sched._inflight_lock.release()


def test_scheduler_slow_transport_bounded_by_deadline():
    sched = LLMScheduler(max_rpm=30, min_interval_seconds=0.0, max_retries=2)
    observed_timeouts: list[float | None] = []

    def _slow_call(remaining_timeout: float | None) -> httpx.Response:
        observed_timeouts.append(remaining_timeout)
        assert remaining_timeout is not None and remaining_timeout <= 0.25
        time.sleep(remaining_timeout)
        raise httpx.ReadTimeout("timed out")

    t0 = time.monotonic()
    with pytest.raises(LLMRateLimitError) as exc_info:
        sched.execute(request_with_timeout=_slow_call, deadline=t0 + 0.20)
    elapsed = time.monotonic() - t0
    assert exc_info.value.status_code == 504
    assert elapsed < 1.0
    assert len(observed_timeouts) == 1


