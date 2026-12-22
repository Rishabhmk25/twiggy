"""Phase 3 observability & safe SSE error tests (TG-017, TG-022)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.services import agent as agent_service
from backend.app.services import audit_log
from backend.app.services import auth as auth_service


def test_audit_log_redacts_secrets_prompts_and_tokens(caplog):
    with caplog.at_level(logging.INFO, logger="twiggy.audit"):
        audit_log.log_event(
            "llm_response",
            status_code=200,
            api_key="nvapi-super-secret",
            token="tok-secret",
            prompt="secret system prompt",
            messages=[{"role": "user", "content": "hi"}],
        )

    assert len(caplog.records) == 1
    payload = json.loads(caplog.records[0].getMessage())
    assert payload["event"] == "llm_response"
    assert payload["status_code"] == 200
    assert payload["api_key"] == "[REDACTED]"
    assert payload["token"] == "[REDACTED]"
    assert payload["prompt"] == "[REDACTED]"
    assert payload["messages"] == "[REDACTED]"
    assert "super-secret" not in caplog.records[0].getMessage()
    assert "tok-secret" not in caplog.records[0].getMessage()


def test_audit_log_redacts_nested_mappings_and_lists(caplog):
    with caplog.at_level(logging.INFO, logger="twiggy.audit"):
        audit_log.log_event(
            "nested_event",
            meta={
                "ok": "visible",
                "authorization": "Bearer top-secret",
                "items": [{"password": "pw-123", "safe": 1}, {"prompt": "hidden"}],
            },
        )

    assert len(caplog.records) == 1
    raw = caplog.records[0].getMessage()
    payload = json.loads(raw)
    assert payload["meta"]["ok"] == "visible"
    assert payload["meta"]["authorization"] == "[REDACTED]"
    assert payload["meta"]["items"][0]["password"] == "[REDACTED]"
    assert payload["meta"]["items"][0]["safe"] == 1
    assert payload["meta"]["items"][1]["prompt"] == "[REDACTED]"
    assert "top-secret" not in raw
    assert "pw-123" not in raw
    assert "hidden" not in raw


def test_sse_error_does_not_leak_raw_exception_text(tmp_path: Path, caplog):
    engine = create_engine(
        f"sqlite:///{tmp_path}/sse_err.db",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)
    try:
        with factory() as db:
            _user, profile, _tok = auth_service.create_eval_user_token(db, city="Bengaluru", diet="veg")

            def _exploding_llm(_msgs, _tools):
                raise RuntimeError("https://internal.provider.secret/v1 500 boom")

            with caplog.at_level(logging.INFO, logger="twiggy.audit"):
                events = list(
                    agent_service.run_agent_turn(
                        db, profile, "find food", llm_callable=_exploding_llm
                    )
                )

        err_events = [e for e in events if e.get("type") == "error"]
        assert len(err_events) == 1
        assert "internal.provider.secret" not in err_events[0]["message"]
        assert "correlation_id" in err_events[0]
        assert any("llm_error" in r.getMessage() for r in caplog.records)
    finally:
        engine.dispose()
