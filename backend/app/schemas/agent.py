from typing import Annotated

from pydantic import BaseModel, StringConstraints

Instruction = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]


class TaskCreate(BaseModel):
    instruction: Instruction
    project_id: int | None = None
    auto_start: bool = False


class PlanPreview(BaseModel):
    instruction: Instruction
    project_id: int | None = None
