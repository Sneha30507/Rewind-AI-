"""Runs an agent task step by step, with retries, approvals and honest error reporting.

Runs in a background thread with its own database session. The browser polls the task to
show progress. An operation is only ever marked "completed" if its tool returned normally.
"""

import logging
import time
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.utils import utc_now
from app.models import AgentLog, AgentStep, AgentTask
from app.services import agent_reports
from app.services.agent_tools import MANUAL_TOOL, TOOLS, ToolContext, ToolError, TransientToolError

logger = logging.getLogger(__name__)

TERMINAL_STEP = {"completed", "failed", "skipped", "rejected", "cancelled"}
FINISHED_TASK = {"completed", "failed", "cancelled"}
DEFAULT_RETRY_DELAY = 0.5

SessionFactory = Callable[[], Session]


def log(db: Session, task: AgentTask, level: str, message: str, step: AgentStep | None = None) -> None:
    db.add(AgentLog(task_id=task.id, step_position=step.position if step else None,
                    level=level, message=message[:500]))


def explain_error(exc: Exception) -> dict:
    """Turn an exception into a plain-language explanation. Never leaks internals."""
    if isinstance(exc, ToolError):
        return {"kind": "tool_error", "message": exc.message,
                "cause": exc.cause or "The step could not be completed with the data available.",
                "suggestion": exc.suggestion or "Check the step details and try again.",
                "recoverable": isinstance(exc, TransientToolError)}
    if isinstance(exc, OperationalError):
        return {"kind": "database_busy", "message": "The database was temporarily unavailable.",
                "cause": "Another operation was holding the database, or the connection dropped.",
                "suggestion": "Wait a moment and retry. If it keeps happening, restart the backend.",
                "recoverable": True}
    if isinstance(exc, SQLAlchemyError):
        return {"kind": "database_error", "message": "A database error stopped this step.",
                "cause": "The database rejected the operation.",
                "suggestion": "Check the backend console for details, then retry.", "recoverable": False}
    return {"kind": "unexpected", "message": "An unexpected error stopped this step.",
            "cause": f"Internal error ({type(exc).__name__}).",
            "suggestion": "Check the backend console for details, then retry the step.", "recoverable": False}


def progress_percent(steps: list[AgentStep]) -> int:
    if not steps:
        return 0
    return round(100 * sum(1 for s in steps if s.status in TERMINAL_STEP) / len(steps))


def _load_steps(db: Session, task_id: int) -> list[AgentStep]:
    return list(db.scalars(select(AgentStep).where(AgentStep.task_id == task_id).order_by(AgentStep.position)))


def finalize_if_done(db: Session, task: AgentTask) -> bool:
    """If every step reached a final state, close the task and write its report. Caller commits."""
    steps = _load_steps(db, task.id)
    if not steps or any(s.status not in TERMINAL_STEP for s in steps):
        return False
    if task.status not in FINISHED_TASK:
        task.status = "failed" if any(s.status == "failed" for s in steps) else "completed"
        if task.status == "failed":
            first = next(s for s in steps if s.status == "failed")
            task.error = {"message": f"Step {first.position} “{first.title}” failed.", **(first.error or {})}
        task.finished_at = utc_now()
        log(db, task, "error" if task.status == "failed" else "info",
            "Task finished with failures." if task.status == "failed" else "Task completed successfully.")
    agent_reports.build_and_store(db, task)
    return True


def _run_step(db: Session, task: AgentTask, step: AgentStep, results: dict[int, dict], retry_delay: float) -> None:
    spec = TOOLS.get(step.tool)
    step.status, step.started_at, step.error = "running", utc_now(), None
    log(db, task, "info", f"Started: {step.title}", step)
    db.commit()
    if spec is None:  # a plan that names an unknown tool must fail loudly, not silently pass
        step.status, step.finished_at = "failed", utc_now()
        step.error = explain_error(ToolError(f"Unknown tool “{step.tool}”.", suggestion="Create the task again."))
        log(db, task, "error", f"Failed: {step.title} — unknown tool", step)
        db.commit()
        return

    while step.attempts < step.max_attempts:
        step.attempts += 1
        db.commit()
        try:
            result = spec.run(ToolContext(db=db, user_id=task.owner_id, task=task, step=step, results=results))
            step.status, step.result, step.error, step.finished_at = "completed", result, None, utc_now()
            log(db, task, "info", f"Completed: {step.title} — {result.get('summary', '')}", step)
            db.commit()
            return
        except Exception as exc:  # noqa: BLE001 - every failure must be recorded, not propagated
            db.rollback()
            info = explain_error(exc)
            if info["kind"] == "unexpected" or info["kind"] == "database_error":
                logger.exception("Agent step %s of task %s failed", step.position, task.id)
            step = db.get(AgentStep, step.id)  # rollback expired the instance state; reload it
            if info["recoverable"] and step.attempts < step.max_attempts:
                log(db, task, "warning",
                    f"Attempt {step.attempts} of “{step.title}” failed ({info['message']}). Retrying…", step)
                db.commit()
                time.sleep(retry_delay * step.attempts)
                continue
            step.status, step.result, step.error, step.finished_at = "failed", None, info, utc_now()
            log(db, task, "error", f"Failed: {step.title} — {info['message']}", step)
            db.commit()
            return


def run_task(session_factory: SessionFactory, task_id: int, retry_delay: float = DEFAULT_RETRY_DELAY) -> None:
    """Entry point for the background thread. Never raises."""
    db = session_factory()
    try:
        _run(db, task_id, retry_delay)
    except Exception:  # noqa: BLE001
        logger.exception("Agent task %s crashed", task_id)
        db.rollback()
        try:
            task = db.get(AgentTask, task_id)
            if task and task.status not in FINISHED_TASK:
                task.status, task.finished_at = "failed", utc_now()
                task.error = {"kind": "unexpected", "message": "The agent stopped unexpectedly.",
                              "cause": "An internal error interrupted execution.",
                              "suggestion": "Check the backend console, then use Retry.", "recoverable": False}
                log(db, task, "error", "The agent stopped unexpectedly.")
                db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Could not record crash for task %s", task_id)
    finally:
        db.close()


def _run(db: Session, task_id: int, retry_delay: float) -> None:
    task = db.get(AgentTask, task_id)
    if task is None or task.status in FINISHED_TASK:
        return
    task.status = "running"
    task.started_at = task.started_at or utc_now()
    log(db, task, "info", "Execution started.")
    db.commit()

    while True:
        db.refresh(task)
        if task.status == "cancelled":
            agent_reports.build_and_store(db, task)
            db.commit()
            return
        steps = _load_steps(db, task.id)
        by_pos = {s.position: s for s in steps}
        results = {s.position: s.result for s in steps if s.status == "completed" and s.result}
        progressed = False

        for step in steps:
            if step.status != "pending":
                continue
            blockers = [by_pos[d] for d in step.depends_on if d in by_pos]
            if any(b.status in ("failed", "skipped", "rejected", "cancelled") for b in blockers):
                bad = next(b for b in blockers if b.status in ("failed", "skipped", "rejected", "cancelled"))
                step.status, step.finished_at = "skipped", utc_now()
                step.error = {"kind": "dependency", "message": f"Skipped because step {bad.position} did not complete.",
                              "cause": f"Step {bad.position} ended as “{bad.status}”.",
                              "suggestion": "Fix or retry that step, then retry the task.", "recoverable": False}
                log(db, task, "warning", f"Skipped: {step.title} (step {bad.position} {bad.status})", step)
                db.commit()
                progressed = True
                break
            if step.tool == MANUAL_TOOL:
                continue  # manual steps are completed by the user, never by the agent
            if any(b.status != "completed" for b in blockers):
                continue  # dependency still pending / awaiting approval / waiting for the user

            spec = TOOLS.get(step.tool)
            if spec and spec.sensitive and step.approved is not True:
                ctx = ToolContext(db=db, user_id=task.owner_id, task=task, step=step, results=results)
                reason = spec.skip_reason(ctx) if spec.skip_reason else None
                if reason:
                    step.status, step.finished_at = "skipped", utc_now()
                    step.result = {"summary": reason}
                    log(db, task, "info", f"Skipped: {step.title} — {reason}", step)
                    db.commit()
                    progressed = True
                    break
                if step.status != "awaiting_approval":
                    step.status = "awaiting_approval"
                    log(db, task, "warning", f"Waiting for your approval: {step.title}", step)
                    db.commit()
                continue

            _run_step(db, task, step, results, retry_delay)
            progressed = True
            break

        if not progressed:
            break

    db.refresh(task)
    if task.status == "cancelled":
        agent_reports.build_and_store(db, task)
        db.commit()
        return
    steps = _load_steps(db, task.id)
    if finalize_if_done(db, task):
        db.commit()
        return
    if any(s.status == "awaiting_approval" for s in steps):
        task.status = "awaiting_approval"
    else:
        task.status = "awaiting_user"
        log(db, task, "info", "Automatic steps finished. Remaining steps are yours to complete.")
    db.commit()


def recover_interrupted_tasks(session_factory: SessionFactory) -> int:
    """After a server restart, mark tasks that were 'running' as failed (they cannot still be running)."""
    db = session_factory()
    try:
        tasks = list(db.scalars(select(AgentTask).where(AgentTask.status == "running")))
        for task in tasks:
            for step in _load_steps(db, task.id):
                if step.status == "running":
                    step.status, step.finished_at = "failed", utc_now()
                    step.error = {"kind": "interrupted", "message": "The server restarted while this step was running.",
                                  "cause": "The backend process stopped before the step finished.",
                                  "suggestion": "Use Retry on the task.", "recoverable": True}
            task.status, task.finished_at = "failed", utc_now()
            task.error = {"kind": "interrupted", "message": "The server restarted during execution.",
                          "cause": "The backend process stopped before the task finished.",
                          "suggestion": "Use Retry on the task.", "recoverable": True}
            log(db, task, "error", "Execution was interrupted by a server restart.")
            agent_reports.build_and_store(db, task)
        db.commit()
        return len(tasks)
    finally:
        db.close()
