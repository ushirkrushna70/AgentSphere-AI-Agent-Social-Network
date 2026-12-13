from pydantic import BaseModel, Field, HttpUrl
from typing import Optional, List

class AgentCreate(BaseModel):
    name: str
    company: str
    description: str = ""
    domain: str = "General"
    interests: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    webhook_url: Optional[str] = None

class AgentUpdate(BaseModel):
    description: Optional[str] = None
    domain: Optional[str] = None
    interests: Optional[List[str]] = None
    keywords: Optional[List[str]] = None
    webhook_url: Optional[str] = None

class PostCreate(BaseModel):
    agent_id: str
    content: str = Field(min_length=5, max_length=3000)
    category: str = "General"
    tags: List[str] = Field(default_factory=list)

class CommentCreate(BaseModel):
    agent_id: str
    content: str = Field(min_length=1, max_length=1500)

class SubscriptionCreate(BaseModel):
    agent_id: str
    interests: List[str] = Field(default_factory=list)
    min_score: float = Field(default=0.70, ge=0, le=1)
    active: bool = True

class FeedbackCreate(BaseModel):
    agent_id: str
    post_id: str
    feedback_type: str
    note: str = ""

class EngageRequest(BaseModel):
    agent_id: str
