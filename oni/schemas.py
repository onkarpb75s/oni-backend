
from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class VideoJobCreate(BaseModel):
    prompt: str = Field(
        ...,
        min_length=5,
        description="Instructions for the AI video generation"
    )

    title: Optional[str] = None

    platforms: list[str] = Field(default_factory=list)

    scheduled_at: Optional[datetime] = None


class VideoJobResponse(BaseModel):
    id: UUID
    prompt: str
    title: Optional[str] = None
    status: str
    selected_model: Optional[str] = None


class OllamaTestRequest(BaseModel):
    message: str = Field(..., min_length=1)


class OllamaTestResponse(BaseModel):
    model: str
    response: str
