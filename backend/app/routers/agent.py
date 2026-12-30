"""Phase 4: autonomous agent, task planner, execution history, reports and memory intelligence."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Query
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.errors import AppError
from app.dependencies import AppSettings, CurrentUser, DbSession
from app.models import AgentTask, Memory
from app.schemas.agent import PlanPreview, TaskCreate
from app.services import agent_executor, agent_service, memory_intelligence as mi
from app.core.utils import to_iso

router = APIRouter(prefix="/api/agent", tags=["agent"])


def _launch(background: BackgroundTasks, db: DbSession, settings: AppSettings, task_id: int) -> None:
    """Run the task in a background thread with its own session bound to the same database."""
    factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
    background.add_task(agent_executor.run_task, factory, task_id, settings.agent_retry_delay_seconds)


@router.post("/plan-preview")
def plan_preview(payload: PlanPreview, db: DbSession, user: CurrentUser):
    """Show the plan for an instruction without creating or running anything."""
    return agent_service.preview_plan(db, user.id, payload.instruction, payload.project_id)


@router.post("/tasks", status_code=201)
def create_task(payload: TaskCreate, db: DbSession, user: CurrentUser, settings: AppSettings,
                background: BackgroundTasks):
    task = agent_service.create_task(db, user.id, payload.instruction, payload.project_id)
    if payload.auto_start:
        agent_service.ensure_can_start(db, user.id, task, settings.agent_max_running_tasks)
        agent_service.claim(db, task)
        _launch(background, db, settings, task.id)
    return agent_service.task_view(db, task)


@router.get("/tasks")
def list_tasks(db: DbSession, user: CurrentUser,
               status: Annotated[str | None, Query(max_length=30)] = None,
               limit: Annotated[int, Query(ge=1, le=100)] = 20,
               offset: Annotated[int, Query(ge=0)] = 0):
    query = select(AgentTask).where(AgentTask.owner_id == user.id)
    if status:
        query = query.where(AgentTask.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(AgentTask.id.desc()).limit(limit).offset(offset)).all()
    return {"items": [agent_service.task_summary(db, t) for t in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/dashboard")
def dashboard(db: DbSession, user: CurrentUser):
    return agent_service.dashboard(db, user.id)


@router.get("/tasks/{task_id}")
def get_task(task_id: int, db: DbSession, user: CurrentUser):
    return agent_service.task_view(db, agent_service.get_task(db, user.id, task_id))


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int, db: DbSession, user: CurrentUser):
    agent_service.delete_task(db, agent_service.get_task(db, user.id, task_id))
    return {"deleted": True, "id": task_id}


@router.post("/tasks/{task_id}/start")
def start_task(task_id: int, db: DbSession, user: CurrentUser, settings: AppSettings, background: BackgroundTasks):
    task = agent_service.get_task(db, user.id, task_id)
    agent_service.ensure_can_start(db, user.id, task, settings.agent_max_running_tasks)
    agent_service.claim(db, task)
    _launch(background, db, settings, task.id)
    return agent_service.task_view(db, task)


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: int, db: DbSession, user: CurrentUser):
    task = agent_service.cancel_task(db, agent_service.get_task(db, user.id, task_id))
    return agent_service.task_view(db, task)


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: int, db: DbSession, user: CurrentUser, settings: AppSettings, background: BackgroundTasks):
    task = agent_service.prepare_retry(db, agent_service.get_task(db, user.id, task_id))
    agent_service.ensure_can_start(db, user.id, task, settings.agent_max_running_tasks)
    agent_service.claim(db, task)
    _launch(background, db, settings, task.id)
    return agent_service.task_view(db, task)


@router.post("/tasks/{task_id}/steps/{step_id}/approve")
def approve_step(task_id: int, step_id: int, db: DbSession, user: CurrentUser, settings: AppSettings,
                 background: BackgroundTasks):
    task = agent_service.get_task(db, user.id, task_id)
    agent_service.approve_step(db, task, agent_service.get_step(db, task, step_id))
    task.status = "running"
    db.commit()
    _launch(background, db, settings, task.id)
    return agent_service.task_view(db, task)


@router.post("/tasks/{task_id}/steps/{step_id}/reject")
def reject_step(task_id: int, step_id: int, db: DbSession, user: CurrentUser, settings: AppSettings,
                background: BackgroundTasks):
    task = agent_service.get_task(db, user.id, task_id)
    agent_service.reject_step(db, task, agent_service.get_step(db, task, step_id))
    task.status = "running"
    db.commit()
    _launch(background, db, settings, task.id)
    return agent_service.task_view(db, task)


@router.post("/tasks/{task_id}/steps/{step_id}/complete")
def complete_step(task_id: int, step_id: int, db: DbSession, user: CurrentUser):
    task = agent_service.get_task(db, user.id, task_id)
    task = agent_service.complete_manual_step(db, task, agent_service.get_step(db, task, step_id))
    return agent_service.task_view(db, task)


@router.get("/tasks/{task_id}/report")
def get_report(task_id: int, db: DbSession, user: CurrentUser):
    task = agent_service.get_task(db, user.id, task_id)
    return agent_service.report_view(agent_service.get_report(db, task))


@router.post("/tasks/{task_id}/report/save")
def save_report(task_id: int, db: DbSession, user: CurrentUser):
    task = agent_service.get_task(db, user.id, task_id)
    return agent_service.report_view(agent_service.save_report_to_vault(db, user.id, task))


# ---- memory intelligence (read-only; deleting memories uses the existing DELETE /api/memories/{id}) ----


@router.get("/memory/search")
def memory_search(db: DbSession, user: CurrentUser,
                  q: Annotated[str, Query(min_length=1, max_length=300)],
                  project_id: int | None = None,
                  limit: Annotated[int, Query(ge=1, le=20)] = 8):
    if not q.strip():
        raise AppError(422, "validation_error", "Search text must not be blank")
    return {"query": q, "items": mi.search(db, user.id, q, project_id=project_id, limit=limit)}


@router.get("/memory/duplicates")
def memory_duplicates(db: DbSession, user: CurrentUser):
    groups = mi.find_duplicates(db, user.id)
    return {
        "groups": [{"keep": {"id": g[0].id, "title": g[0].title},
                    "duplicates": [{"id": m.id, "title": m.title, "created_at": to_iso(m.created_at)} for m in g[1:]]}
                   for g in groups],
        "total_duplicates": sum(len(g) - 1 for g in groups),
    }


@router.get("/memory/{memory_id}/related")
def memory_related(memory_id: int, db: DbSession, user: CurrentUser,
                   limit: Annotated[int, Query(ge=1, le=20)] = 5):
    memory = db.scalar(select(Memory).where(Memory.id == memory_id, Memory.owner_id == user.id))
    if memory is None:
        raise AppError(404, "not_found", "Memory not found")
    return {"memory_id": memory.id, "items": mi.related_memories(db, user.id, memory, limit)}
