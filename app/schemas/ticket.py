"""Pydantic input validation schemas for ticket and comment operations."""

from pydantic import BaseModel, Field, field_validator

from app.models.enums import TicketPriority, TicketStatus


class TicketCreateInput(BaseModel):
    """Validated payload submitted when creating a new helpdesk ticket."""

    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=5000)
    manual_category_id: int | None = Field(default=None, ge=1)

    @field_validator("title", "description")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace only.")
        return cleaned


class TicketUpdateInput(BaseModel):
    """Validated payload for technician updates to ticket metadata."""

    status: TicketStatus
    priority: TicketPriority
    category_id: int | None = Field(default=None, ge=1)


class TicketResolveInput(BaseModel):
    """Validated payload when resolving a ticket and optionally indexing it in RAG."""

    final_resolution: str = Field(min_length=5, max_length=5000)
    index_in_rag: bool = True

    @field_validator("final_resolution")
    @classmethod
    def strip_resolution(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Final resolution cannot be empty.")
        return cleaned


class CommentCreateInput(BaseModel):
    """Validated payload for adding a comment to a ticket thread."""

    content: str = Field(min_length=1, max_length=3000)

    @field_validator("content")
    @classmethod
    def strip_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Comment cannot be empty.")
        return cleaned
