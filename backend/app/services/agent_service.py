"""Database logic for agent tasks. Every function is scoped to one owner."""

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.utils import to_iso, utc_now
from app.models import AgentLog, AgentReport, AgentStep, AgentTask, Memory, Project
from app.services import agent_executor, agent_planner, agent_reports, llm_planner, memory_intelligence as mi
from app.services.llm import get_llm_client
from app.services.agent_tools import MANUAL_TOOL

OPEN_STATUSES = ("planned", "running", "awaiting_approval", "awaiting_user")


def _owned_project(db: Session, user_id: int, project_id: int | None) -> Project | None:
    if project_id is None:
        return None
    project = db.scalar(select(Project).where(Project.id == project_id, Project.owner_id == user_id))
    if project is None:
        raise AppError(404, "not_found", "Project not found")
    return project


def get_task(db: Session, user_id: int, task_id: int) -> AgentTask:
    task = db.scalar(select(AgentTask).where(AgentTask.id == task_id, AgentTask.owner_id == user_id))
    if task is None:
        raise AppError(404, "not_found", "Task not found")
    return task


def get_step(db: Session, task: AgentTask, step_id: int) -> AgentStep:
    step = db.scalar(select(AgentStep).where(AgentStep.id == step_id, AgentStep.task_id == task.id))
    if step is None:
        raise AppError(404, "not_found", "Step not found")
    return step


def _make_plan(db: Session, user_id: int, instruction: str, project_id: int | None):
    """AI planning whenever a provider is configured (errors are surfaced, never hidden by a fallback).
    Without a provider the earlier keyword planner is used, and the task log says so."""
    llm = get_llm_client(get_settings())
    if llm is None:
        return agent_planner.build_plan(instruction, project_id=project_id), "keyword rules (no AI provider configured)"
    return llm_planner.build_plan(db, user_id, instruction, llm), f"AI ({llm.provider} {llm.model})"


def claim(db: Session, task: AgentTask) -> None:
    """Atomically move planned -> running, so two requests can never both launch a task."""
    changed = db.execute(update(AgentTask).where(AgentTask.id == task.id, AgentTask.status == "planned")
                         .values(status="running")).rowcount
    if changed != 1:
        db.rollback()
        raise AppError(409, "invalid_state", "This task has already been started.")
    agent_executor.log(db, task, "info", "You approved the plan.")
    db.commit()
    db.refresh(task)


def preview_plan(db: Session, user_id: int, instruction: str, project_id: int | None) -> dict:
    _owned_project(db, user_id, project_id)
    plan, _ = _make_plan(db, user_id, instruction, project_id)
    return {
        "title": plan.title, "intent": plan.intent, "priority": plan.priority,
        "estimated_minutes": plan.estimated_minutes,
        "steps": [{"position": i + 1, "title": s.title, "description": s.description, "tool": s.tool,
                   "depends_on": s.depends_on, "priority": s.priority,
                   "estimated_minutes": s.estimated_minutes, "requires_approval": s.requires_approval}
                  for i, s in enumerate(plan.steps)],
        "estimate_note": "Time estimates are rough heuristics, not measurements.",
    }


def create_task(db: Session, user_id: int, instruction: str, project_id: int | None) -> AgentTask:
    project = _owned_project(db, user_id, project_id)
    plan, planner = _make_plan(db, user_id, instruction, project_id)
    task = AgentTask(
        owner_id=user_id, project_id=project_id, title=plan.title, instruction=instruction,
        intent=plan.intent, priority=plan.priority, estimated_minutes=plan.estimated_minutes, status="planned",
        # Context-aware planning: attach the most relevant saved context right away.
        context={"items": mi.search(db, user_id, mi.context_query(instruction, project), project_id=project_id, limit=6)},
    )
    db.add(task)
    db.flush()
    for i, s in enumerate(plan.steps, start=1):
        db.add(AgentStep(
            task_id=task.id, position=i, title=s.title, description=s.description, tool=s.tool,
            params=s.params, depends_on=s.depends_on, priority=s.priority,
            estimated_minutes=s.estimated_minutes, requires_approval=s.requires_approval,
        ))
    agent_executor.log(db, task, "info", f"Task planned: {len(plan.steps)} step(s), intent “{plan.intent}”, planned by {planner}.")
    db.commit()
    db.refresh(task)
    return task


def ensure_can_start(db: Session, user_id: int, task: AgentTask, max_running: int) -> None:
    if task.status != "planned":
        raise AppError(409, "invalid_state", f"A task that is “{task.status}” cannot be started.")
    running = db.scalar(select(func.count()).select_from(AgentTask).where(
        AgentTask.owner_id == user_id, AgentTask.status == "running")) or 0
    if running >= max_running:
        raise AppError(409, "too_many_running", "Too many tasks are running. Wait for one to finish.")


def cancel_task(db: Session, task: AgentTask) -> AgentTask:
    if task.status in agent_executor.FINISHED_TASK:
        raise AppError(409, "invalid_state", "This task has already finished.")
    for step in agent_executor._load_steps(db, task.id):
        if step.status in ("pending", "awaiting_approval"):
            step.status, step.finished_at = "cancelled", utc_now()
    task.status, task.finished_at = "cancelled", utc_now()
    agent_executor.log(db, task, "warning", "Task cancelled by user.")
    agent_reports.build_and_store(db, task)
    db.commit()
    db.refresh(task)
    return task


def prepare_retry(db: Session, task: AgentTask) -> AgentTask:
    if task.status != "failed":
        raise AppError(409, "invalid_state", "Only failed tasks can be retried.")
    for step in agent_executor._load_steps(db, task.id):
        if step.status in ("failed", "skipped"):
            step.status, step.attempts = "pending", 0
            step.result = step.error = step.started_at = step.finished_at = None
    task.status, task.error, task.finished_at = "planned", None, None
    agent_executor.log(db, task, "info", "Retry requested: failed and skipped steps were reset.")
    db.commit()
    db.refresh(task)
    return task


def approve_step(db: Session, task: AgentTask, step: AgentStep) -> None:
    if task.status != "awaiting_approval" or step.status != "awaiting_approval":
        raise AppError(409, "invalid_state", "This step is not waiting for approval.")
    step.approved, step.status = True, "pending"
    agent_executor.log(db, task, "info", f"You approved: {step.title}", step)
    db.commit()


def reject_step(db: Session, task: AgentTask, step: AgentStep) -> None:
    if task.status != "awaiting_approval" or step.status != "awaiting_approval":
        raise AppError(409, "invalid_state", "This step is not waiting for approval.")
    step.approved, step.status, step.finished_at = False, "rejected", utc_now()
    step.result = {"summary": "You rejected this step. Nothing was changed."}
    agent_executor.log(db, task, "warning", f"You rejected: {step.title}", step)
    db.commit()


def complete_manual_step(db: Session, task: AgentTask, step: AgentStep) -> AgentTask:
    if task.status not in ("awaiting_user", "awaiting_approval"):
        raise AppError(409, "invalid_state", "Steps can be completed once the agent has finished its part.")
    if step.tool != MANUAL_TOOL:
        raise AppError(409, "invalid_state", "Only manual steps can be completed by hand.")
    if step.status != "pending":
        raise AppError(409, "invalid_state", f"This step is already {step.status}.")
    by_pos = {s.position: s for s in agent_executor._load_steps(db, task.id)}
    if any(by_pos[d].status != "completed" for d in step.depends_on if d in by_pos):
        raise AppError(409, "blocked", "Finish the steps this one depends on first.")
    step.status, step.finished_at = "completed", utc_now()
    step.result = {"summary": "Marked complete by you."}
    agent_executor.log(db, task, "info", f"You completed: {step.title}", step)
    agent_executor.finalize_if_done(db, task)
    db.commit()
    db.refresh(task)
    return task


def delete_task(db: Session, task: AgentTask) -> None:
    if task.status == "running":
        raise AppError(409, "invalid_state", "Cancel the task before deleting it.")
    db.delete(task)
    db.commit()


# ---------------------------------------------------------------- views


def _step_view(s: AgentStep) -> dict:
    return {"id": s.id, "position": s.position, "title": s.title, "description": s.description, "tool": s.tool,
            "depends_on": s.depends_on, "priority": s.priority, "estimated_minutes": s.estimated_minutes,
            "status": s.status, "requires_approval": s.requires_approval, "approved": s.approved,
            "attempts": s.attempts, "max_attempts": s.max_attempts, "result": s.result, "error": s.error,
            "started_at": to_iso(s.started_at), "finished_at": to_iso(s.finished_at)}


def task_summary(db: Session, task: AgentTask, steps: list[AgentStep] | None = None) -> dict:
    steps = steps if steps is not None else agent_executor._load_steps(db, task.id)
    return {"id": task.id, "title": task.title, "instruction": task.instruction, "intent": task.intent,
            "status": task.status, "priority": task.priority, "estimated_minutes": task.estimated_minutes,
            "project_id": task.project_id, "progress": agent_executor.progress_percent(steps),
            "steps_total": len(steps), "steps_done": sum(1 for s in steps if s.status == "completed"),
            "steps_failed": sum(1 for s in steps if s.status == "failed"), "error": task.error,
            "created_at": to_iso(task.created_at), "started_at": to_iso(task.started_at),
            "finished_at": to_iso(task.finished_at), "updated_at": to_iso(task.updated_at)}


def task_view(db: Session, task: AgentTask) -> dict:
    steps = agent_executor._load_steps(db, task.id)
    logs = list(db.scalars(select(AgentLog).where(AgentLog.task_id == task.id).order_by(AgentLog.id.desc()).limit(200)))
    has_report = db.scalar(select(func.count()).select_from(AgentReport).where(AgentReport.task_id == task.id)) or 0
    return {**task_summary(db, task, steps), "context": task.context or {"items": []},
            "steps": [_step_view(s) for s in steps], "has_report": bool(has_report),
            "logs": [{"id": l.id, "level": l.level, "step_position": l.step_position, "message": l.message,
                      "created_at": to_iso(l.created_at)} for l in reversed(logs)]}


def report_view(report: AgentReport) -> dict:
    return {"id": report.id, "task_id": report.task_id, "content": report.content, "markdown": report.markdown,
            "saved_memory_id": report.saved_memory_id, "created_at": to_iso(report.created_at),
            "updated_at": to_iso(report.updated_at)}


def get_report(db: Session, task: AgentTask) -> AgentReport:
    report = db.scalar(select(AgentReport).where(AgentReport.task_id == task.id))
    if report is None:
        raise AppError(404, "not_found", "No report yet. A report is created when the task finishes.")
    return report


def save_report_to_vault(db: Session, user_id: int, task: AgentTask) -> AgentReport:
    report = get_report(db, task)
    if report.saved_memory_id and db.get(Memory, report.saved_memory_id):
        return report  # already saved: never create a duplicate
    memory = Memory(owner_id=user_id, title=f"Agent report: {task.title}"[:200], content=report.markdown[:50_000],
                    category="reports", tags=["agent", "report", f"agent-task-{task.id}"])
    db.add(memory)
    db.flush()
    report.saved_memory_id = memory.id
    agent_executor.log(db, task, "info", f"Report saved to your Knowledge Vault (memory #{memory.id}).")
    db.commit()
    db.refresh(report)
    return report


def dashboard(db: Session, user_id: int) -> dict:
    counts = dict(db.execute(select(AgentTask.status, func.count()).where(AgentTask.owner_id == user_id)
                             .group_by(AgentTask.status)).all())
    active = db.scalar(select(AgentTask).where(AgentTask.owner_id == user_id, AgentTask.status.in_(OPEN_STATUSES))
                       .order_by(AgentTask.updated_at.desc()).limit(1))
    recent = list(db.scalars(select(AgentTask).where(AgentTask.owner_id == user_id)
                             .order_by(AgentTask.id.desc()).limit(10)))
    failures = db.execute(
        select(AgentStep, AgentTask).join(AgentTask, AgentStep.task_id == AgentTask.id)
        .where(AgentTask.owner_id == user_id, AgentStep.status == "failed")
        .order_by(AgentStep.id.desc()).limit(5)).all()
    return {
        "counts": {"total": sum(counts.values()), **{k: counts.get(k, 0) for k in
                   ("planned", "running", "awaiting_approval", "awaiting_user", "completed", "failed", "cancelled")}},
        "active_task": task_summary(db, active) if active else None,
        "recent_tasks": [task_summary(db, t) for t in recent],
        "recent_failures": [{"task_id": t.id, "task_title": t.title, "step": s.title,
                             "message": (s.error or {}).get("message", "Failed"),
                             "suggestion": (s.error or {}).get("suggestion")} for s, t in failures],
        "memory": {"total": db.scalar(select(func.count()).select_from(Memory).where(Memory.owner_id == user_id)) or 0,
                   "duplicate_groups": len(mi.find_duplicates(db, user_id))},
    }
