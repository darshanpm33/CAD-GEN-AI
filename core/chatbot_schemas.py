"""Structured conversation state and requirement schemas for CADGEN AI Chatbot (Section 5 & 6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from core.custom_cad_schemas import CustomCADSpec
from core.schemas import CADModelResult, TemplateType

WELCOME_MESSAGE = (
    "Hello! I'm CADGEN AI, your intelligent mechanical design assistant. "
    "Describe any mechanical component you want to create, modify or analyse. "
    "I'll help turn your requirements into an actual 3D CAD model."
)

MAX_CONVERSATION_MESSAGES = 40


class ChatMessage(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    intent: Optional[str] = None
    action_taken: Optional[str] = None
    revision_number: Optional[int] = None
    parser_mode: Optional[str] = None


class ChatbotSpecSnapshot(BaseModel):
    part_name: str = "Untitled CAD Design"
    template: Optional[TemplateType] = None
    template_parameters: Dict[str, Any] = Field(default_factory=dict)
    custom_spec: Optional[CustomCADSpec] = None
    explicit_requirements: Dict[str, str] = Field(default_factory=dict)
    ai_interpretations: List[str] = Field(default_factory=list)
    suggested_defaults: Dict[str, str] = Field(default_factory=dict)
    missing_information: List[str] = Field(default_factory=list)
    last_change_summary: str = ""


class ChatDesignSnapshot(BaseModel):
    revision_number: int
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    summary: str
    spec: ChatbotSpecSnapshot
    model: Optional[CADModelResult] = None


class ChatbotConversationState(BaseModel):
    conversation_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    user_id: str = "local_dev"
    title: str = "New CAD Design"
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    messages: List[ChatMessage] = Field(default_factory=list)
    current_design_id: Optional[str] = None
    current_spec: ChatbotSpecSnapshot = Field(default_factory=ChatbotSpecSnapshot)
    current_features: List[str] = Field(default_factory=list)
    feature_history: List[str] = Field(default_factory=list)
    feature_dependencies: List[str] = Field(default_factory=list)
    current_dimensions: Dict[str, Any] = Field(default_factory=dict)
    revision_stack: List[ChatDesignSnapshot] = Field(default_factory=list)
    redo_stack: List[ChatDesignSnapshot] = Field(default_factory=list)
    pending_clarifications: List[str] = Field(default_factory=list)
    last_valid_model: Optional[CADModelResult] = None
    generation_status: Literal["idle", "awaiting_clarification", "ready", "generated", "error"] = "idle"

    def append_message(self, msg: ChatMessage) -> None:
        self.messages.append(msg)
        if len(self.messages) > MAX_CONVERSATION_MESSAGES:
            # Keep initial greeting + most recent messages bounded cleanly
            self.messages = self.messages[:1] + self.messages[-(MAX_CONVERSATION_MESSAGES - 1) :]
        self.updated_at = datetime.now().isoformat(timespec="seconds")


class ChatTurnOutcome(BaseModel):
    state: ChatbotConversationState
    assistant_reply: str
    intent: str
    should_regenerate: bool = False
    regenerated: bool = False
    clarification_needed: bool = False
    proposed_change_summary: List[str] = Field(default_factory=list)
    parser_mode: str = "deterministic_chat"
    error_message: Optional[str] = None
