"""Memory intelligence: relevance search, related memories and duplicate detection.

This is deliberately simple and transparent: keyword overlap scoring (no embeddings,
no external service). Every function is scoped to one owner.
"""

import re
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.utils import as_aware, utc_now
from app.models import AgentTask, Memory, Project, ProjectMemory

_STOPWORDS = frozenset(
    "a an and are as at be but by for from has have how i in is it its my of on or our "
    "that the their this to was we what when which with you your me do does did can "
    "please all any about into out up".split()
)
MAX_SCAN = 500  # never score more than this many rows per source


def tokenize(text: str) -> set[str]:
    tokens = set()
    for raw in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if len(raw) < 2 or raw in _STOPWORDS:
            continue
        # tiny stemmer so "projects" matches "project"
        if len(raw) > 3 and raw.endswith("s") and not raw.endswith("ss"):
            raw = raw[:-1]
        tokens.add(raw)
    return tokens


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _normalize_title(title: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", title.lower()))


def _score(query: set[str], title: str, content: str, tags: Iterable[str], updated_at) -> tuple[float, list[str]]:
    title_t, content_t = tokenize(title), tokenize(content)
    tag_t = set().union(*(tokenize(t) for t in tags)) if tags else set()
    title_hits, tag_hits, content_hits = query & title_t, query & tag_t, query & content_t
    raw = 3 * len(title_hits) + 2 * len(tag_hits) + min(len(content_hits), 5)
    if raw == 0:
        return 0.0, []
    score = raw / (len(query) * 6)
    # small recency bonus (max +10%) so newer notes win ties
    age_days = max(0, (utc_now() - as_aware(updated_at)).days) if updated_at else 365
    score += 0.1 * max(0.0, 1 - age_days / 365)
    return round(min(score, 1.5), 3), sorted(title_hits | tag_hits | content_hits)


def _snippet(text: str, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def search(
    db: Session,
    owner_id: int,
    query: str,
    *,
    project_id: int | None = None,
    exclude_task_id: int | None = None,
    limit: int = 8,
) -> list[dict]:
    """Rank the user's memories, project notes, projects and earlier agent tasks by relevance."""
    q = tokenize(query)
    if not q:
        return []
    found: list[dict] = []

    for m in db.scalars(
        select(Memory).where(Memory.owner_id == owner_id).order_by(Memory.updated_at.desc()).limit(MAX_SCAN)
    ):
        score, terms = _score(q, m.title, m.content, m.tags, m.updated_at)
        if score:
            found.append({"source": "memory", "id": m.id, "title": m.title, "snippet": _snippet(m.content),
                          "category": m.category, "score": score, "matched_terms": terms})

    pm_query = select(ProjectMemory).where(ProjectMemory.owner_id == owner_id)
    for m in db.scalars(pm_query.order_by(ProjectMemory.updated_at.desc()).limit(MAX_SCAN)):
        score, terms = _score(q, m.title, m.content, m.tags, m.updated_at)
        if score:
            if project_id is not None and m.project_id == project_id:
                score = round(score * 1.2, 3)
            found.append({"source": "project_memory", "id": m.id, "title": m.title,
                          "snippet": _snippet(m.content), "category": m.category,
                          "score": score, "matched_terms": terms})

    for p in db.scalars(
        select(Project).where(Project.owner_id == owner_id).order_by(Project.updated_at.desc()).limit(MAX_SCAN)
    ):
        score, terms = _score(q, p.title, p.description, p.tags, p.updated_at)
        if score:
            found.append({"source": "project", "id": p.id, "title": p.title,
                          "snippet": _snippet(p.description), "category": p.status,
                          "score": score, "matched_terms": terms})

    for t in db.scalars(
        select(AgentTask).where(AgentTask.owner_id == owner_id).order_by(AgentTask.id.desc()).limit(MAX_SCAN)
    ):
        if t.id == exclude_task_id:
            continue
        score, terms = _score(q, t.title, t.instruction, [], t.updated_at)
        if score:
            found.append({"source": "task", "id": t.id, "title": t.title,
                          "snippet": _snippet(t.instruction), "category": t.status,
                          "score": score, "matched_terms": terms})

    found.sort(key=lambda item: item["score"], reverse=True)
    return found[:limit]


def context_query(instruction: str, project: Project | None) -> str:
    """The text used to look up context: the request plus the selected project's title and tags."""
    if project is None:
        return instruction
    return f"{instruction} {project.title} {' '.join(project.tags or [])}"


def related_memories(db: Session, owner_id: int, memory: Memory, limit: int = 5) -> list[dict]:
    """Other memories that share tags or vocabulary with this one."""
    base = tokenize(f"{memory.title} {memory.content}")
    base_tags = {t.lower() for t in memory.tags}
    out: list[dict] = []
    others = db.scalars(
        select(Memory).where(Memory.owner_id == owner_id, Memory.id != memory.id).limit(MAX_SCAN)
    )
    for other in others:
        shared_tags = sorted(base_tags & {t.lower() for t in other.tags})
        sim = jaccard(base, tokenize(f"{other.title} {other.content}"))
        strength = round(sim + 0.15 * len(shared_tags), 3)
        if sim >= 0.1 or shared_tags:
            out.append({"id": other.id, "title": other.title, "category": other.category,
                        "similarity": round(sim, 3), "shared_tags": shared_tags, "strength": strength})
    out.sort(key=lambda item: item["strength"], reverse=True)
    return out[:limit]


def _is_duplicate_pair(a: Memory, b: Memory) -> bool:
    if _normalize_title(a.title) == _normalize_title(b.title) and (
        (a.content or "").strip().lower() == (b.content or "").strip().lower()
        or not (a.content or "").strip()
        or not (b.content or "").strip()
    ):
        return True
    ta, tb = tokenize(f"{a.title} {a.content}"), tokenize(f"{b.title} {b.content}")
    return len(ta) >= 4 and len(tb) >= 4 and jaccard(ta, tb) >= 0.85


def find_duplicates(db: Session, owner_id: int) -> list[list[Memory]]:
    """Groups of near-identical memories. Each group is sorted oldest-first (the one to keep)."""
    rows = list(
        db.scalars(select(Memory).where(Memory.owner_id == owner_id).order_by(Memory.id).limit(MAX_SCAN))
    )
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if _is_duplicate_pair(rows[i], rows[j]):
                parent[find(j)] = find(i)

    groups: dict[int, list[Memory]] = {}
    for i, row in enumerate(rows):
        groups.setdefault(find(i), []).append(row)
    return [g for g in groups.values() if len(g) > 1]


def find_existing_duplicate(db: Session, owner_id: int, title: str, content: str) -> Memory | None:
    """Return an existing memory that a new (title, content) would duplicate, if any."""
    probe = Memory(owner_id=owner_id, title=title, content=content, category="", tags=[])
    for existing in db.scalars(select(Memory).where(Memory.owner_id == owner_id).limit(MAX_SCAN)):
        if _is_duplicate_pair(probe, existing):
            return existing
    return None
