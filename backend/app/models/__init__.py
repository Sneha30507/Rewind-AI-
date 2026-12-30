# Import every model here so Base.metadata knows about all tables.
from app.models.memory import Memory
from app.models.project import Project
from app.models.user import User
from app.models.engineering import Workflow, WorkflowEvent, ProposedChange, ProjectMemory
from app.models.knowledge import KnowledgeDocument, KnowledgeChunk
from app.models.agent import AgentTask, AgentStep, AgentLog, AgentReport
from app.models.conversation import Conversation, ConversationMessage, DocumentSummary

__all__ = ["Memory", "Project", "User", "Workflow", "WorkflowEvent", "ProposedChange", "ProjectMemory",
           "KnowledgeDocument", "KnowledgeChunk", "AgentTask", "AgentStep", "AgentLog", "AgentReport",
           "Conversation", "ConversationMessage", "DocumentSummary"]
