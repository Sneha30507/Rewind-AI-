from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.dependencies import AppSettings, CurrentUser, DbSession
from app.routers.knowledge import Embedder
from app.schemas import ErrorResponse
from app.schemas.knowledge import AiStatus, ChatRequest, ChatResponse
from app.services import conversation_service, knowledge_service, rag_service, recommendations_service
from app.services.llm import DEFAULT_MODELS, get_llm_client, llm_is_configured

router = APIRouter(
    prefix="/api/assistant",
    tags=["assistant"],
    responses={401: {"model": ErrorResponse}},
)


def get_llm_dep(settings: AppSettings) -> Any:
    """None when no LLM provider is configured. Tests override this with a fake."""
    return get_llm_client(settings)


Llm = Annotated[Any, Depends(get_llm_dep)]


@router.get("/status", response_model=AiStatus)
def ai_status(db: DbSession, user: CurrentUser, settings: AppSettings, embedder: Embedder) -> AiStatus:
    """What is configured. Never returns keys, only booleans."""
    return AiStatus(
        llm_provider=settings.llm_provider,
        llm_model=(settings.llm_model or DEFAULT_MODELS.get(settings.llm_provider, "")) if settings.llm_provider != "none" else "",
        llm_configured=llm_is_configured(settings),
        embedding_provider=embedder.info.provider,
        embedding_model=embedder.info.model,
        embedding_is_semantic=embedder.info.is_semantic,
        max_upload_mb=settings.knowledge_max_upload_mb,
        ready_documents=knowledge_service.count_ready_documents(db, user.id),
        stale_documents=knowledge_service.count_stale_documents(db, user.id, embedder.info.signature),
    )


def _related_for_answer(db, user, settings, embedder, result: dict, message: str) -> list[dict]:
    """Suggestions shown under an answer. They are a bonus: a failure here must never break the chat."""
    try:
        items: list[dict] = []
        source_ids = {s["document_id"] for s in result["sources"]}
        if result["sources"]:
            top = result["sources"][0]["document_id"]
            for item in recommendations_service.related_documents(db, user.id, top, settings, embedder, 4):
                if item["id"] not in source_ids:
                    items.append(item)
        items = items[:3] + recommendations_service.personal_items(db, user.id, message, 2)
        return items
    except Exception:  # noqa: BLE001
        return []


@router.post("/chat", response_model=ChatResponse,
             responses={404: {"model": ErrorResponse}, 502: {"model": ErrorResponse}})
def chat(payload: ChatRequest, db: DbSession, user: CurrentUser, settings: AppSettings,
         embedder: Embedder, llm: Llm) -> ChatResponse:
    conv = None
    history = [h.model_dump() for h in payload.history]
    recalled: list[str] = []
    if payload.conversation_id is not None:
        # 404 for a conversation that does not exist or belongs to someone else.
        conv = conversation_service.get_conversation(db, user.id, payload.conversation_id)
        history = conversation_service.history_for_model(db, user.id, conv.id)
        recalled = conversation_service.recall_earlier(db, user.id, conv.id, payload.message, rag_service.MAX_HISTORY)

    result = rag_service.chat(
        db, user, settings,
        message=payload.message,
        history=history,
        use_documents=payload.use_documents,
        document_ids=payload.document_ids,
        llm=llm,
        embedder=embedder,
        recalled=recalled,
    )

    # Save the turn only after the model answered (a failed request leaves no half-finished conversation).
    if conv is None:
        conv = conversation_service.create_conversation(db, user.id, conversation_service.title_from(payload.message))
    conversation_service.add_message(db, conv, "user", payload.message)
    saved = conversation_service.add_message(db, conv, "assistant", result["answer"], result["mode"], result["sources"])

    related = _related_for_answer(db, user, settings, embedder, result, payload.message)
    return ChatResponse(**result, conversation_id=conv.id, message_id=saved.id, related=related)
