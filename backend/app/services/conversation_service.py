"""Saved conversations. Every function is scoped to one owner (other users' conversations are 404)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.utils import utc_now
from app.models import Conversation, ConversationMessage
from app.services.text_terms import keyword_score, search_terms

TITLE_CHARS = 60
HISTORY_LOAD_LIMIT = 40       # newest messages handed to the chat as history
RECALL_SCAN_LIMIT = 500       # newest messages scanned when looking for older relevant ones
RECALL_ITEMS = 3
RECALL_ITEM_CHARS = 400


def title_from(message: str) -> str:
    flat = " ".join(message.split())
    return (flat[:TITLE_CHARS].rstrip() + "...") if len(flat) > TITLE_CHARS else (flat or "New conversation")


def create_conversation(db: Session, owner_id: int, title: str | None = None) -> Conversation:
    conv = Conversation(owner_id=owner_id, title=title or "New conversation")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def get_conversation(db: Session, owner_id: int, conversation_id: int) -> Conversation:
    conv = db.scalar(select(Conversation).where(Conversation.id == conversation_id, Conversation.owner_id == owner_id))
    if conv is None:
        raise AppError(404, "not_found", "Conversation not found")
    return conv


def list_conversations(db: Session, owner_id: int, limit: int, offset: int) -> tuple[list[tuple[Conversation, int]], int]:
    """Newest activity first, each with its message count."""
    total = db.scalar(select(func.count()).select_from(Conversation).where(Conversation.owner_id == owner_id)) or 0
    convs = db.scalars(
        select(Conversation).where(Conversation.owner_id == owner_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(limit).offset(offset)
    ).all()
    counts = dict(
        db.execute(
            select(ConversationMessage.conversation_id, func.count())
            .where(ConversationMessage.owner_id == owner_id,
                   ConversationMessage.conversation_id.in_([c.id for c in convs]))
            .group_by(ConversationMessage.conversation_id)
        ).all()
    ) if convs else {}
    return [(c, counts.get(c.id, 0)) for c in convs], total


def message_count(db: Session, owner_id: int, conversation_id: int) -> int:
    return db.scalar(
        select(func.count()).select_from(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation_id, ConversationMessage.owner_id == owner_id)
    ) or 0


def rename_conversation(db: Session, owner_id: int, conversation_id: int, title: str) -> Conversation:
    conv = get_conversation(db, owner_id, conversation_id)
    conv.title = title
    db.commit()
    db.refresh(conv)
    return conv


def delete_conversation(db: Session, owner_id: int, conversation_id: int) -> None:
    conv = get_conversation(db, owner_id, conversation_id)
    db.delete(conv)  # messages go with it (cascade)
    db.commit()


def add_message(db: Session, conv: Conversation, role: str, content: str, mode: str | None = None,
                sources: list[dict] | None = None) -> ConversationMessage:
    msg = ConversationMessage(conversation_id=conv.id, owner_id=conv.owner_id, role=role, content=content,
                              mode=mode, sources=sources or [])
    db.add(msg)
    conv.updated_at = utc_now()  # moves this conversation to the top of the list
    db.commit()
    db.refresh(msg)
    db.refresh(conv)
    return msg


def list_messages(db: Session, owner_id: int, conversation_id: int, limit: int | None = None) -> list[ConversationMessage]:
    """Oldest first. With `limit`, the newest `limit` messages (still oldest first)."""
    stmt = select(ConversationMessage).where(
        ConversationMessage.conversation_id == conversation_id, ConversationMessage.owner_id == owner_id)
    if limit is None:
        return list(db.scalars(stmt.order_by(ConversationMessage.id)).all())
    newest = db.scalars(stmt.order_by(ConversationMessage.id.desc()).limit(limit)).all()
    return list(reversed(newest))


def history_for_model(db: Session, owner_id: int, conversation_id: int) -> list[dict]:
    return [{"role": m.role, "content": m.content}
            for m in list_messages(db, owner_id, conversation_id, HISTORY_LOAD_LIMIT)]


def recall_earlier(db: Session, owner_id: int, conversation_id: int, message: str, recent_window: int) -> list[str]:
    """Older messages of this conversation (outside the recent window) that share words with the question.

    The chat only sends the last few turns to the model; this brings back an older turn when it matters.
    """
    terms = search_terms(message, limit=8)
    if not terms:
        return []
    messages = list_messages(db, owner_id, conversation_id, RECALL_SCAN_LIMIT)
    older = messages[:-recent_window] if recent_window and len(messages) > recent_window else []
    scored = []
    for m in older:
        score = keyword_score(terms, m.content)
        if score >= 0.34:
            scored.append((score, m.id, m))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    top = sorted(scored[:RECALL_ITEMS], key=lambda t: t[1])  # show in conversation order
    return [f"{m.role}: {m.content[:RECALL_ITEM_CHARS]}" for _, _, m in top]
