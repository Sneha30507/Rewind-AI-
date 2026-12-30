"""Builds the structured report for a finished (or cancelled) agent task."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.utils import as_aware, to_iso, utc_now
from app.models import AgentReport, AgentStep, AgentTask

FINAL_LABELS = {"completed": "Completed", "failed": "Failed", "cancelled": "Cancelled"}


def _steps(db: Session, task: AgentTask) -> list[AgentStep]:
    return list(db.scalars(select(AgentStep).where(AgentStep.task_id == task.id).order_by(AgentStep.position)))


def build_content(db: Session, task: AgentTask) -> dict:
    steps = _steps(db, task)
    count = lambda status: sum(1 for s in steps if s.status == status)  # noqa: E731
    done, failed, skipped = count("completed"), count("failed"), count("skipped") + count("rejected")
    cancelled = count("cancelled")
    final = FINAL_LABELS.get(task.status, task.status.replace("_", " ").title())

    parts = [f"{done} of {len(steps)} step(s) completed"]
    if failed:
        parts.append(f"{failed} failed")
    if skipped:
        parts.append(f"{skipped} skipped or rejected")
    if cancelled:
        parts.append(f"{cancelled} cancelled before running")
    summary = f"Task “{task.title}”: " + ", ".join(parts) + "."
    if failed:
        summary += " The task did not fully complete; results below are partial."

    improvements: list[dict] = []
    highlights: list[dict] = []
    for s in steps:
        if s.status != "completed" or not s.result:
            continue
        improvements.extend(s.result.get("suggestions", []))
        highlights.append({"position": s.position, "title": s.title, "summary": s.result.get("summary", "")})

    end = as_aware(task.finished_at) if task.finished_at else utc_now()
    started = as_aware(task.started_at) if task.started_at else None
    return {
        "task": {"id": task.id, "title": task.title, "instruction": task.instruction, "intent": task.intent,
                 "created_at": to_iso(task.created_at), "finished_at": to_iso(task.finished_at),
                 "duration_seconds": round((end - started).total_seconds(), 1) if started else None},
        "summary": summary,
        "execution_plan": [{"position": s.position, "title": s.title, "tool": s.tool, "depends_on": s.depends_on,
                            "priority": s.priority, "estimated_minutes": s.estimated_minutes} for s in steps],
        "actions_performed": [{"position": s.position, "title": s.title, "status": s.status, "attempts": s.attempts,
                               "summary": (s.result or {}).get("summary") or (s.error or {}).get("message", "")}
                              for s in steps],
        "results": highlights,
        "errors": [{"position": s.position, "title": s.title, "attempts": s.attempts, **(s.error or {})}
                   for s in steps if s.status == "failed"],
        "improvements": improvements,
        "final_status": final,
        "generated_at": to_iso(utc_now()),
    }


def to_markdown(content: dict) -> str:
    t = content["task"]
    lines = [f"# Agent report: {t['title']}", "", f"**Final status:** {content['final_status']}", "",
             "## Task summary", content["summary"], "", f"Request: {t['instruction']}", "", "## Execution plan"]
    for s in content["execution_plan"]:
        deps = f" (after {', '.join(map(str, s['depends_on']))})" if s["depends_on"] else ""
        lines.append(f"{s['position']}. {s['title']} [{s['priority']}, ~{s['estimated_minutes']} min]{deps}")
    lines += ["", "## Actions performed"]
    for a in content["actions_performed"]:
        note = f" — {a['summary']}" if a["summary"] else ""
        lines.append(f"- Step {a['position']} {a['title']}: **{a['status']}**" + (f" ({a['attempts']} attempt(s))" if a["attempts"] else "") + note)
    lines += ["", "## Results"]
    lines += [f"- {r['title']}: {r['summary']}" for r in content["results"]] or ["- No results were produced."]
    lines += ["", "## Errors encountered"]
    if content["errors"]:
        for e in content["errors"]:
            lines.append(f"- Step {e['position']} {e['title']}: {e.get('message', 'Failed')}")
            if e.get("cause"):
                lines.append(f"  - Likely cause: {e['cause']}")
            if e.get("suggestion"):
                lines.append(f"  - Suggested fix: {e['suggestion']}")
    else:
        lines.append("- None.")
    lines += ["", "## Improvements suggested"]
    lines += [f"- [{i['priority']}] {i['title']} → {i['action']}" for i in content["improvements"]] or ["- None."]
    return "\n".join(lines) + "\n"


def build_and_store(db: Session, task: AgentTask) -> AgentReport:
    """Create or refresh the report for a task. Caller commits."""
    content = build_content(db, task)
    markdown = to_markdown(content)
    report = db.scalar(select(AgentReport).where(AgentReport.task_id == task.id))
    if report is None:
        report = AgentReport(task_id=task.id, content=content, markdown=markdown)
        db.add(report)
    else:
        report.content, report.markdown = content, markdown
    return report
