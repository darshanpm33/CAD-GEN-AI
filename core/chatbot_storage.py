"""User-isolated conversation state persistence (Supabase RLS + SQLite fallback)."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import core.storage as core_storage
from core.auth import AuthUser
from core.chatbot_schemas import ChatbotConversationState
from core.supabase_client import (
    create_authenticated_client,
    is_production_mode,
    is_supabase_configured,
)

logger = logging.getLogger("cadgen.chatbot_storage")

CHAT_TABLE = "chat_conversations"
CHAT_HISTORY_MARKER = "cadgen_chatbot_state"


class SQLiteConversationStorage:
    """User-scoped SQLite storage for conversational CAD history."""

    def __init__(self, user_id: str = "local_dev", db_path: Optional[Path] = None) -> None:
        self.user_id = (user_id or "local_dev").strip() or "local_dev"
        self.db_path = Path(db_path or core_storage.DEFAULT_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_conversations (
                    conversation_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (user_id, conversation_id)
                )
                """
            )
            conn.commit()

    def save_conversation(self, state: ChatbotConversationState) -> ChatbotConversationState:
        if state.user_id != self.user_id:
            state = state.model_copy(update={"user_id": self.user_id})
        now = datetime.now().isoformat(timespec="seconds")
        state.updated_at = now
        payload = state.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_conversations (conversation_id, user_id, title, updated_at, payload_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, conversation_id) DO UPDATE SET
                    title = excluded.title,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (state.conversation_id, self.user_id, state.title, now, payload),
            )
            conn.commit()
        return state

    def load_conversation(self, conversation_id: str) -> Optional[ChatbotConversationState]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM chat_conversations WHERE user_id = ? AND conversation_id = ?",
                (self.user_id, conversation_id),
            ).fetchone()
            if not row:
                return None
            return ChatbotConversationState.model_validate_json(row["payload_json"])

    def list_conversations(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT conversation_id, title, updated_at
                FROM chat_conversations
                WHERE user_id = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (self.user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_conversation(self, conversation_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM chat_conversations WHERE user_id = ? AND conversation_id = ?",
                (self.user_id, conversation_id),
            )
            conn.commit()


class SupabaseConversationStorage:
    """User-scoped Supabase RLS repository for CADGEN AI Chatbot conversations.

    Persists to `public.chat_conversations` when provisioned, with seamless RLS-enforced
    fallback to existing `public.generation_history` rows scoped strictly to `auth.uid()`.
    """

    def __init__(self, user: AuthUser, client_factory=create_authenticated_client) -> None:
        if not user or not user.user_id or not user.access_token:
            raise PermissionError("Authenticated user session is required for cloud conversation storage.")
        self.user = user
        self._client_factory = client_factory

    def _client(self):
        return self._client_factory(self.user.access_token, self.user.refresh_token)

    def save_conversation(self, state: ChatbotConversationState) -> ChatbotConversationState:
        if state.user_id != self.user.user_id:
            state = state.model_copy(update={"user_id": self.user.user_id})
        now = datetime.now().isoformat(timespec="seconds")
        state.updated_at = now
        state_json = state.model_dump(mode="json")
        client = self._client()
        try:
            client.table(CHAT_TABLE).upsert(
                {
                    "id": state.conversation_id,
                    "user_id": self.user.user_id,
                    "title": state.title,
                    "project_id": state.current_design_id,
                    "state_json": state_json,
                },
                on_conflict="id",
            ).execute()
            return state
        except Exception:
            # Graceful fallback using existing RLS-enforced generation_history table
            try:
                client.table("generation_history").insert(
                    {
                        "user_id": self.user.user_id,
                        "project_id": None,
                        "input_prompt": f"chat:{state.conversation_id}:{state.title[:80]}",
                        "extracted_parameters": {"conversation_id": state.conversation_id, "state": state_json},
                        "parser_used": CHAT_HISTORY_MARKER,
                        "generation_status": state.generation_status,
                        "validation_status": "OK" if state.last_valid_model else "PENDING",
                    }
                ).execute()
            except Exception as exc:
                logger.warning("Cloud conversation persistence warning: %s", exc)
            return state

    def load_conversation(self, conversation_id: str) -> Optional[ChatbotConversationState]:
        client = self._client()
        try:
            res = (
                client.table(CHAT_TABLE)
                .select("state_json")
                .eq("id", conversation_id)
                .eq("user_id", self.user.user_id)
                .limit(1)
                .execute()
            )
            if res.data:
                return ChatbotConversationState.model_validate(res.data[0]["state_json"])
        except Exception:
            pass
        try:
            res = (
                client.table("generation_history")
                .select("extracted_parameters")
                .eq("user_id", self.user.user_id)
                .eq("parser_used", CHAT_HISTORY_MARKER)
                .order("created_at", desc=True)
                .limit(50)
                .execute()
            )
            for row in (res.data or []):
                ep = row.get("extracted_parameters") or {}
                if ep.get("conversation_id") == conversation_id and ep.get("state"):
                    return ChatbotConversationState.model_validate(ep["state"])
        except Exception:
            pass
        return None

    def list_conversations(self, limit: int = 25) -> List[Dict[str, Any]]:
        client = self._client()
        try:
            res = (
                client.table(CHAT_TABLE)
                .select("id, title, updated_at")
                .eq("user_id", self.user.user_id)
                .order("updated_at", desc=True)
                .limit(limit)
                .execute()
            )
            return [
                {
                    "conversation_id": str(r["id"]),
                    "title": str(r.get("title") or "Untitled Chat"),
                    "updated_at": str(r.get("updated_at") or ""),
                }
                for r in (res.data or [])
            ]
        except Exception:
            pass
        try:
            res = (
                client.table("generation_history")
                .select("extracted_parameters, created_at")
                .eq("user_id", self.user.user_id)
                .eq("parser_used", CHAT_HISTORY_MARKER)
                .order("created_at", desc=True)
                .limit(80)
                .execute()
            )
            seen: Dict[str, Dict[str, Any]] = {}
            for row in (res.data or []):
                ep = row.get("extracted_parameters") or {}
                cid = str(ep.get("conversation_id") or "")
                st_dict = ep.get("state") or {}
                if cid and cid not in seen:
                    seen[cid] = {
                        "conversation_id": cid,
                        "title": str(st_dict.get("title") or "CAD Conversation"),
                        "updated_at": str(st_dict.get("updated_at") or row.get("created_at") or ""),
                    }
            return list(seen.values())[:limit]
        except Exception:
            return []

    def delete_conversation(self, conversation_id: str) -> None:
        client = self._client()
        try:
            client.table(CHAT_TABLE).delete().eq("id", conversation_id).eq("user_id", self.user.user_id).execute()
        except Exception:
            pass


def resolve_conversation_storage(auth_user: Optional[AuthUser]):
    """Strict repository selector mirroring core.cloud_storage.resolve_storage_backend."""
    if is_supabase_configured():
        if auth_user is None:
            raise PermissionError("Authentication required to access conversations.")
        return SupabaseConversationStorage(auth_user)
    if is_production_mode():
        raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY must be set in CADGEN_ENV=production.")
    return SQLiteConversationStorage(user_id="local_dev")
