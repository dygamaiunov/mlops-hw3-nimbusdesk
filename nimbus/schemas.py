from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    dialog_id: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=12000)
    idempotency_key: str = Field(min_length=8, max_length=200)


class MemoryRequest(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=4000)


class ConfirmRequest(BaseModel):
    confirmation_key: str = Field(min_length=8, max_length=200)


class TicketRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=10000)
    service_id: str | None = Field(default=None, max_length=100)
    priority: str = Field(default="P3", pattern="^P[1-4]$")


class ToolResult(BaseModel):
    ok: bool
    data: dict | list | None = None
    error: str | None = None
    code: Literal["validation", "denied", "not_found", "conflict", "dependency"] | None = None
