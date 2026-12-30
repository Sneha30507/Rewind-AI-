"""Saved assistant conversations: list, open, rename, delete."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import CurrentUser, DbSession
from app.schemas import DeleteResult, ErrorResponse
from app.schemas.phase6 import (
    ConversationCreate, ConversationDetail, ConversationList, ConversationRead, ConversationRename, MessageRead,
)
from app.services import conversation_service

router = APIRouter(
    prefix="/api/conversations",
    tags=["conversations"],
    responses={401: {"model": ErrorResponse}},
)

Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


def _read(conv, count: int) -> ConversationRead:
    return ConversationRead(id=conv.id, title=conv.title, created_at=conv.created_at,
                            updated_at=conv.updated_at, message_count=count)


@router.get("", response_model=ConversationList)
def list_conversations(db: DbSession, user: CurrentUser, limit: Limit = 50, offset: Offset = 0) -> ConversationList:
    rows, total = conversation_service.list_conversations(db, user.id, limit, offset)
    return ConversationList(items=[_read(c, n) for c, n in rows], total=total, limit=limit, offset=offset)


@router.post("", response_model=ConversationRead, status_code=201)
def create_conversation(payload: ConversationCreate, db: DbSession, user: CurrentUser) -> ConversationRead:
    return _read(conversation_service.create_conversation(db, user.id, payload.title), 0)


@router.get("/{conversation_id}", response_model=ConversationDetail, responses={404: {"model": ErrorResponse}})
def get_conversation(conversation_id: int, db: DbSession, user: CurrentUser) -> ConversationDetail:
    conv = conversation_service.get_conversation(db, user.id, conversation_id)
    messages = conversation_service.list_messages(db, user.id, conv.id)
    base = _read(conv, len(messages))
    return ConversationDetail(**base.model_dump(), messages=[MessageRead.model_validate(m) for m in messages])


@router.patch("/{conversation_id}", response_model=ConversationRead, responses={404: {"model": ErrorResponse}})
def rename_conversation(conversation_id: int, payload: ConversationRename, db: DbSession,
                        user: CurrentUser) -> ConversationRead:
    conv = conversation_service.rename_conversation(db, user.id, conversation_id, payload.title)
    return _read(conv, conversation_service.message_count(db, user.id, conv.id))


@router.delete("/{conversation_id}", response_model=DeleteResult, responses={404: {"model": ErrorResponse}})
def delete_conversation(conversation_id: int, db: DbSession, user: CurrentUser) -> DeleteResult:
    conversation_service.delete_conversation(db, user.id, conversation_id)
    return DeleteResult(id=conversation_id)
