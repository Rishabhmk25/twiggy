"""Streaming chat and deterministic order confirmation API routes for Genie."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app.api.auth import get_current_user
from backend.app.db import get_db
from backend.app.models import ChatMessage, Profile, User
from backend.app.services import agent as agent_service
from backend.app.services import commerce
from backend.app.services.auth import get_profile
from backend.app.services.commerce import CommerceError
from backend.app.services.rate_limit import chat_user_limiter

router = APIRouter(tags=["chat"])


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    created_at: datetime


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ChatConfirmRequest(BaseModel):
    confirmation_id: str = Field(min_length=1)
    confirm_high_value: bool = False


def _require_profile(db: Session, user: User) -> Profile:
    profile = get_profile(db, user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profile not found.",
        )
    return profile


@router.get(
    "/api/chat/history",
    response_model=list[ChatMessageOut],
    status_code=status.HTTP_200_OK,
)
def get_chat_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatMessageOut]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.user_id == current_user.id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    return [ChatMessageOut.model_validate(row) for row in rows]


@router.delete(
    "/api/chat/history",
    status_code=status.HTTP_200_OK,
)
def clear_chat_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    deleted = (
        db.query(ChatMessage)
        .filter(ChatMessage.user_id == current_user.id)
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"deleted": int(deleted)}


@router.post("/api/chat")
def post_chat(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    profile = _require_profile(db, current_user)
    chat_user_limiter.enforce(f"chat:{current_user.id}")

    def event_stream() -> Iterator[str]:
        for event in agent_service.run_agent_turn(db, profile, payload.message):
            yield agent_service.format_sse(event)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/api/chat/confirm",
    status_code=status.HTTP_200_OK,
)
def confirm_chat_order(
    payload: ChatConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = _require_profile(db, current_user)
    try:
        order = commerce.place_order(
            db,
            profile,
            payload.confirmation_id,
            confirm_high_value=payload.confirm_high_value,
        )
    except CommerceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            },
        ) from exc

    confirmation_text = agent_service._format_order_confirmation_text(order)
    tool_meta = [
        {
            "type": "order_placed",
            "order_id": order.get("order_id") or order.get("id"),
            "confirmation_id": payload.confirmation_id,
        }
    ]
    agent_service._save_chat_message(
        db,
        current_user.id,
        "assistant",
        confirmation_text,
        tool_calls=tool_meta,
    )
    return order
