"""Turns a natural-language instruction into an ordered, dependency-aware plan.

Planning is rule-based (keyword intent detection + clause splitting). It does not call an
LLM, so it is fast, free and predictable, but it only understands the intents below.
"""

import re
from dataclasses import dataclass, field

PRIORITY_ORDER = {"low": 0, "medium": 1, "high": 2}


@dataclass
class PlannedStep:
    title: str
    description: str
    tool: str
    params: dict = field(default_factory=dict)
    depends_on: list[int] = field(default_factory=list)
    priority: str = "medium"
    estimated_minutes: int = 1
    requires_approval: bool = False


@dataclass
class PlannedTask:
    title: str
    intent: str
    priority: str
    estimated_minutes: int
    steps: list[PlannedStep]


_ANALYSIS = r"\b(analy[sz]e|analysis|improve\w*|review|audit|inspect|health|issues?|suggest\w*|assess|evaluate)\b"
_MEMORY = r"\b(memor(y|ies)|notes?|vault|knowledge)\b"
_CLEANUP = r"\b(duplicat\w*|dedup\w*|clean\w*|tidy|declutter|organi[sz]e)\b"
_SAVE = r"\b(save|remember|store|record)\b"
_HIGH = r"\b(urgent|asap|critical|must|important|first|immediately|blocker)\b"
_LOW = r"\b(later|optional|eventually|nice to have|if time|someday|low priority)\b"


def classify(instruction: str) -> str:
    text = instruction.lower()
    if re.search(_MEMORY, text) and re.search(_CLEANUP, text):
        return "memory_cleanup"
    if re.search(_ANALYSIS, text):
        return "project_analysis"
    return "planning"


def detect_priority(text: str) -> str:
    lowered = text.lower()
    if re.search(_HIGH, lowered):
        return "high"
    if re.search(_LOW, lowered):
        return "low"
    return "medium"


def estimate_minutes(text: str) -> int:
    """Rough heuristic, shown to the user as an estimate (not a measurement)."""
    lowered = text.lower()
    if re.search(r"\b(read|email|call|note|reply|check|send|book)\b", lowered):
        base = 10
    elif re.search(r"\b(design|build|implement|develop|create|deploy|migrate|refactor|write)\b", lowered):
        base = 45
    elif re.search(r"\b(test|debug|fix|document|prepare|research)\b", lowered):
        base = 30
    else:
        base = 20
    words = len(lowered.split())
    if words > 25:
        base += 15
    return base


def split_clauses(instruction: str, limit: int = 12) -> list[tuple[str, bool]]:
    """Split a request into (to-do item, runs_after_previous) pairs.

    Items are split on lines, bullets, sentences and ';'. An item is "sequential" when it
    follows 'then' / 'after that', or when it is part of a numbered list (an ordered list
    implies an order).
    """
    pieces = re.split(r"(\n+|;|(?<=[^\d\s][.!?])\s+|\s+(?:and then|then|after that|afterwards)\s+)", instruction)
    items: list[tuple[str, bool]] = []
    sequential_next = False
    for piece in pieces:
        if re.fullmatch(r"\s+(?:and then|then|after that|afterwards)\s+", piece or ""):
            sequential_next = True
            continue
        if re.fullmatch(r"(\n+|;|\s+)", piece or ""):
            continue
        numbered = bool(re.match(r"^\s*\d+[.)]\s*", piece))
        cleaned = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", piece).strip(" .,\t")
        if len(cleaned) >= 3:
            items.append((cleaned[:300], bool(items) and (sequential_next or numbered)))
            sequential_next = False
    return items[:limit]


def _short_title(text: str, size: int = 90) -> str:
    text = " ".join(text.split())
    text = text[0].upper() + text[1:] if text else text
    return text if len(text) <= size else text[: size - 1] + "…"


def _highest(priorities: list[str]) -> str:
    return max(priorities, key=lambda p: PRIORITY_ORDER[p]) if priorities else "medium"


def build_plan(instruction: str, *, project_id: int | None) -> PlannedTask:
    instruction = instruction.strip()
    intent = classify(instruction)
    recall = PlannedStep(
        title="Recall relevant memories and earlier work",
        description="Search your saved memories, projects and earlier agent tasks for context.",
        tool="recall_context", priority="high", estimated_minutes=1,
    )

    if intent == "project_analysis":
        scope = "this project" if project_id else "all your projects"
        steps = [
            recall,
            PlannedStep(f"Analyze {scope}", "Check status, progress, description, tags and activity.",
                        "analyze_project", depends_on=[1], priority="high", estimated_minutes=1),
            PlannedStep("Review engineering workflows", "Look for stalled plans and unreviewed changes.",
                        "analyze_workflows", depends_on=[1], estimated_minutes=1),
            PlannedStep("Check knowledge-vault health", "Look for duplicate, empty or untagged memories.",
                        "analyze_memory_health", depends_on=[1], estimated_minutes=1),
            PlannedStep("Compile prioritized improvements", "Merge all findings into an actionable list.",
                        "suggest_improvements", depends_on=[2, 3, 4], priority="high", estimated_minutes=1),
        ]
        if re.search(_SAVE, instruction.lower()):
            steps.append(PlannedStep(
                "Save insights to your Knowledge Vault",
                "Creates one new memory containing the improvement list. Needs your approval.",
                "save_insight_memory", depends_on=[5], estimated_minutes=1, requires_approval=True))
        title = "Project analysis" if project_id else "Portfolio analysis"
    elif intent == "memory_cleanup":
        steps = [
            PlannedStep("Check knowledge-vault health", "Find duplicate, empty and untagged memories.",
                        "analyze_memory_health", priority="high", estimated_minutes=1),
            PlannedStep("Delete duplicate memories",
                        "Permanently deletes duplicates found in step 1, keeping the oldest of each group. "
                        "Needs your approval.",
                        "remove_duplicate_memories", depends_on=[1], priority="medium",
                        estimated_minutes=1, requires_approval=True),
            PlannedStep("Compile prioritized improvements", "Summarize what is left to tidy up.",
                        "suggest_improvements", depends_on=[1, 2], estimated_minutes=1),
        ]
        title = "Knowledge-vault cleanup"
    else:
        items = split_clauses(instruction) or [(instruction, False)]
        steps = [recall]
        for clause, sequential in items:
            depends = [len(steps)] if (sequential and len(steps) > 1) else [1]
            steps.append(PlannedStep(
                title=_short_title(clause), description=clause, tool="manual", depends_on=depends,
                priority=detect_priority(clause), estimated_minutes=estimate_minutes(clause)))
        first = items[0][0]
        title = _short_title(first, 60) if len(items) == 1 else f"Plan: {_short_title(first, 50)}"

    return PlannedTask(
        title=title[:200], intent=intent,
        priority=_highest([s.priority for s in steps if s.tool == "manual"] or [s.priority for s in steps]),
        estimated_minutes=sum(s.estimated_minutes for s in steps), steps=steps,
    )
