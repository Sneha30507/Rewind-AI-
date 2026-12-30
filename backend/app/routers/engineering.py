"""Persisted engineering workflows. Planning is explicitly rule-based until an LLM is configured."""
import re
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Annotated
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from app.core.errors import AppError
from app.dependencies import CurrentUser, DbSession
from app.models import Project, Workflow, WorkflowEvent, ProposedChange, ProjectMemory

router = APIRouter(prefix="/api/engineering", tags=["engineering"])

class WorkflowCreate(BaseModel):
    project_id: int
    title: str = Field(min_length=1, max_length=200)
    request: str = Field(min_length=1, max_length=10000)
    goals: list[str] = Field(default_factory=list, max_length=30)
    constraints: list[str] = Field(default_factory=list, max_length=30)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=30)

class PlanUpdate(BaseModel):
    plan: dict

class ChangeCreate(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    summary: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=100000)

class MemoryCreate(BaseModel):
    project_id: int
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=50000)
    category: str = Field(default="note", max_length=50)
    tags: list[str] = Field(default_factory=list, max_length=20)

def iso(value):
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).isoformat()

def owned(db, user, workflow_id):
    item = db.scalar(select(Workflow).where(Workflow.id == workflow_id, Workflow.owner_id == user.id))
    if not item: raise AppError(404, "not_found", "Workflow not found")
    return item

def event(db, workflow, kind, message):
    db.add(WorkflowEvent(workflow_id=workflow.id, kind=kind, message=message))

def view(db, workflow):
    changes = db.scalars(select(ProposedChange).where(ProposedChange.workflow_id == workflow.id).order_by(ProposedChange.id)).all()
    events = db.scalars(select(WorkflowEvent).where(WorkflowEvent.workflow_id == workflow.id).order_by(WorkflowEvent.id)).all()
    return {"id":workflow.id,"project_id":workflow.project_id,"title":workflow.title,"request":workflow.request,"goals":workflow.goals,"constraints":workflow.constraints,"acceptance_criteria":workflow.acceptance_criteria,"status":workflow.status,"plan":workflow.plan,"plan_approved":workflow.plan_approved,"created_at":iso(workflow.created_at),"updated_at":iso(workflow.updated_at),"changes":[{"id":c.id,"path":c.path,"summary":c.summary,"content":c.content,"status":c.status,"created_at":iso(c.created_at)} for c in changes],"events":[{"id":e.id,"kind":e.kind,"message":e.message,"created_at":iso(e.created_at)} for e in events]}

@router.post("/workflows", status_code=201)
def create_workflow(payload: WorkflowCreate, db: DbSession, user: CurrentUser):
    project = db.scalar(select(Project).where(Project.id == payload.project_id, Project.owner_id == user.id))
    if project is None: raise AppError(404, "not_found", "Project not found")
    w = Workflow(owner_id=user.id, project_id=project.id, title=payload.title.strip(), request=payload.request.strip(), goals=payload.goals, constraints=payload.constraints, acceptance_criteria=payload.acceptance_criteria)
    db.add(w); db.flush(); event(db,w,"created","Engineering workflow created"); db.commit(); db.refresh(w)
    return view(db,w)

@router.get("/workflows")
def list_workflows(db: DbSession, user: CurrentUser, limit: Annotated[int,Query(ge=1,le=100)]=20, offset: Annotated[int,Query(ge=0)]=0, status: str|None=None):
    q=select(Workflow).where(Workflow.owner_id==user.id)
    if status: q=q.where(Workflow.status==status)
    total=db.scalar(select(func.count()).select_from(q.subquery())) or 0; rows=db.scalars(q.order_by(Workflow.updated_at.desc()).limit(limit).offset(offset)).all()
    return {"items":[view(db,w) for w in rows],"total":total,"limit":limit,"offset":offset}

@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id:int, db:DbSession, user:CurrentUser): return view(db,owned(db,user,workflow_id))

@router.post("/workflows/{workflow_id}/plan")
def generate_plan(workflow_id:int, db:DbSession, user:CurrentUser):
    w=owned(db,user,workflow_id)
    terms=[part.strip() for part in re.split(r"[,;.\n]+",w.request) if part.strip()]
    plan={"provider":"rule_based_fallback","problem_statement":w.request,"goals":w.goals,"constraints":w.constraints,"functional_requirements":terms or [w.request],"non_functional_requirements":["Preserve existing behavior","Validate inputs and enforce authorization"],"architecture_considerations":["Follow the existing project architecture"],"files_modules_potentially_affected":[],"api_database_changes":[],"security_privacy_considerations":["Validate user input","Keep secrets out of logs and responses"],"testing_strategy":["Add focused unit and API tests","Run relevant existing regression tests"],"acceptance_criteria":w.acceptance_criteria,"risks_assumptions":["Rule-based planning does not inspect the target repository"],"tasks":[{"order":i+1,"title":term,"description":f"Implement and validate: {term}"} for i,term in enumerate(terms or ["Review requirements and implement the requested change"])]}
    w.plan=plan; w.plan_approved=False; w.status="Planned"; event(db,w,"plan_generated","Rule-based plan generated; no LLM provider configured"); db.commit(); db.refresh(w); return view(db,w)

@router.put("/workflows/{workflow_id}/plan")
def update_plan(workflow_id:int,payload:PlanUpdate,db:DbSession,user:CurrentUser):
    w=owned(db,user,workflow_id)
    if not w.plan: raise AppError(409,"invalid_state","Generate a plan before editing it")
    w.plan=payload.plan; w.status="Planned"; w.plan_approved=False; event(db,w,"plan_edited","Plan edited by user"); db.commit(); db.refresh(w); return view(db,w)

@router.post("/workflows/{workflow_id}/approve")
def approve_plan(workflow_id:int,db:DbSession,user:CurrentUser):
    w=owned(db,user,workflow_id)
    if not w.plan: raise AppError(409,"invalid_state","Generate a plan before approving it")
    w.plan_approved=True; w.status="Awaiting Approval"; event(db,w,"plan_approved","Implementation plan approved"); db.commit(); db.refresh(w); return view(db,w)

@router.post("/workflows/{workflow_id}/cancel")
def cancel_workflow(workflow_id:int,db:DbSession,user:CurrentUser):
    w=owned(db,user,workflow_id)
    if w.status in ("Completed","Failed","Cancelled"):
        raise AppError(409,"invalid_state","This workflow can no longer be cancelled")
    w.status="Cancelled"; event(db,w,"cancelled","Workflow cancelled by user"); db.commit(); db.refresh(w); return view(db,w)

@router.post("/workflows/{workflow_id}/changes",status_code=201)
def propose_change(workflow_id:int,payload:ChangeCreate,db:DbSession,user:CurrentUser):
    w=owned(db,user,workflow_id)
    if not w.plan_approved: raise AppError(409,"invalid_state","Approve the plan before proposing changes")
    raw=payload.path.replace("\\","/"); path=PurePosixPath(raw)
    if raw.startswith("/") or re.match(r"^[A-Za-z]:",raw) or any(p in ("..","") for p in raw.split("/")) or path.is_absolute(): raise AppError(422,"unsafe_path","File path must be a safe project-relative path")
    c=ProposedChange(workflow_id=w.id,path=raw,summary=payload.summary,content=payload.content)
    db.add(c); w.status="Awaiting Approval"; event(db,w,"change_proposed",f"Proposed change: {raw}"); db.commit(); db.refresh(w); return view(db,w)

@router.post("/workflows/{workflow_id}/changes/{change_id}/{decision}")
def review_change(workflow_id:int,change_id:int,decision:str,db:DbSession,user:CurrentUser):
    w=owned(db,user,workflow_id)
    if decision not in ("approve","reject"): raise AppError(422,"invalid_decision","Decision must be approve or reject")
    c=db.scalar(select(ProposedChange).where(ProposedChange.id==change_id,ProposedChange.workflow_id==w.id))
    if not c: raise AppError(404,"not_found","Proposed change not found")
    c.status="approved" if decision=="approve" else "rejected"; event(db,w,f"change_{c.status}",f"{c.status.title()} change: {c.path}"); db.commit(); db.refresh(w); return view(db,w)

@router.post("/workflows/{workflow_id}/checks")
def run_quality_check(workflow_id:int,db:DbSession,user:CurrentUser):
    w=owned(db,user,workflow_id)
    # No isolated target-repository runner exists in this project. Return explicit
    # unavailable status instead of executing commands on the API host.
    result={"status":"unavailable","executed":False,"message":"Sandboxed project test execution is not configured. No command was run."}
    event(db,w,"quality_check_unavailable",result["message"]); db.commit(); return result

@router.get("/memories")
def list_project_memories(db:DbSession,user:CurrentUser,project_id:int,q:str|None=None):
    project=db.scalar(select(Project).where(Project.id==project_id,Project.owner_id==user.id))
    if not project: raise AppError(404,"not_found","Project not found")
    stmt=select(ProjectMemory).where(ProjectMemory.owner_id==user.id,ProjectMemory.project_id==project_id)
    rows=db.scalars(stmt.order_by(ProjectMemory.updated_at.desc())).all()
    if q: rows=[m for m in rows if q.lower() in (m.title+" "+m.content+" "+" ".join(m.tags)).lower()]
    return {"items":[{"id":m.id,"project_id":m.project_id,"title":m.title,"content":m.content,"category":m.category,"tags":m.tags,"created_at":iso(m.created_at),"updated_at":iso(m.updated_at)} for m in rows]}

@router.post("/memories",status_code=201)
def create_project_memory(payload:MemoryCreate,db:DbSession,user:CurrentUser):
    project=db.scalar(select(Project).where(Project.id==payload.project_id,Project.owner_id==user.id))
    if not project: raise AppError(404,"not_found","Project not found")
    m=ProjectMemory(owner_id=user.id,project_id=project.id,title=payload.title,content=payload.content,category=payload.category,tags=payload.tags); db.add(m); db.commit(); db.refresh(m)
    return {"id":m.id,"project_id":m.project_id,"title":m.title,"content":m.content,"category":m.category,"tags":m.tags,"created_at":iso(m.created_at),"updated_at":iso(m.updated_at)}

@router.put("/memories/{memory_id}")
def update_project_memory(memory_id:int,payload:MemoryCreate,db:DbSession,user:CurrentUser):
    project=db.scalar(select(Project).where(Project.id==payload.project_id,Project.owner_id==user.id))
    m=db.scalar(select(ProjectMemory).where(ProjectMemory.id==memory_id,ProjectMemory.owner_id==user.id))
    if not project or not m: raise AppError(404,"not_found","Project memory not found")
    m.project_id=project.id; m.title=payload.title; m.content=payload.content; m.category=payload.category; m.tags=payload.tags; m.updated_at=datetime.now(timezone.utc); db.commit(); db.refresh(m)
    return {"id":m.id,"project_id":m.project_id,"title":m.title,"content":m.content,"category":m.category,"tags":m.tags,"created_at":iso(m.created_at),"updated_at":iso(m.updated_at)}

@router.delete("/memories/{memory_id}")
def delete_project_memory(memory_id:int,db:DbSession,user:CurrentUser):
    m=db.scalar(select(ProjectMemory).where(ProjectMemory.id==memory_id,ProjectMemory.owner_id==user.id))
    if not m: raise AppError(404,"not_found","Project memory not found")
    db.delete(m); db.commit(); return {"deleted":True,"id":memory_id}
