"""Centralized metadata and safe updates for conversational student state."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Optional


@dataclass
class FieldStatus:
    value: Any = None
    status: str = "not_provided"
    source: Optional[str] = None
    confidence: float = 1.0

    def as_dict(self) -> Dict:
        return {
            "value": deepcopy(self.value),
            "status": self.status,
            "source": self.source,
            "confidence": self.confidence,
        }


class ConversationStateManager:
    """Tracks field status, bounded undo, and safe legacy-state synchronization."""

    KNOWN_FIELDS = (
        "board", "cutoff_type", "official_normalized_cutoff",
        "preliminary_unnormalized_score", "maths", "physics", "chemistry",
        "community", "district", "districts", "branches", "branch",
        "ownership", "autonomous", "admission_year", "priorities",
    )

    def __init__(self, legacy_state: Dict) -> None:
        self.state = legacy_state
        metadata = legacy_state.setdefault("_conversation_metadata", {})
        metadata.setdefault("fields", {})
        metadata.setdefault("undo", [])
        metadata.setdefault("recent_intents", [])
        metadata.setdefault("pending_question", None)
        metadata.setdefault("last_query", None)
        metadata.setdefault("last_recommendations", [])
        metadata.setdefault("context_window", [])

    def snapshot(self) -> Dict:
        return deepcopy({
            "board": self.state.get("board"),
            "cutoff": self.state.get("cutoff"),
            "official_normalized_cutoff": self.state.get("official_normalized_cutoff"),
            "preliminary_unnormalized_score": self.state.get("preliminary_unnormalized_score"),
            "maths": self.state.get("maths"),
            "physics": self.state.get("physics"),
            "chemistry": self.state.get("chemistry"),
            "community": self.state.get("category") or self.state.get("community"),
            "district": self.state.get("district"),
            "districts": list(self.state.get("districts") or []),
            "branch": self.state.get("branch"),
            "branches": list(self.state.get("branches") or []),
            "ownership": self.state.get("ownership"),
            "autonomous": self.state.get("autonomous"),
            "admission_year": self.state.get("admission_year"),
            "priorities": list(self.state.get("priorities") or []),
        })

    def set_field(
        self,
        field_name: str,
        value: Any,
        status: str = "known",
        source: str = "user_message",
        confidence: float = 1.0,
        allow_undo: bool = True,
    ) -> bool:
        old_value = self.snapshot().get(field_name)
        if old_value == value:
            self._set_metadata(field_name, value, status, source, confidence)
            return False
        if allow_undo:
            undo = self.state["_conversation_metadata"]["undo"]
            undo.append(self.snapshot())
            del undo[:-10]

        legacy_name = {
            "community": "category",
            "district": "district",
            "branches": "branches",
            "branch": "branch",
        }.get(field_name, field_name)
        self.state[legacy_name] = deepcopy(value)
        if field_name == "community":
            self.state["community"] = deepcopy(value)
        if field_name == "district":
            self.state["districts"] = [deepcopy(value)] if value not in (None, "Any") else []
        if field_name == "branches":
            self.state["branches"] = list(value or [])
            self.state["branch"] = ", ".join(value) if len(value or []) > 1 else (value[0] if value else None)
        if field_name == "branch":
            self.state["branches"] = [value] if value not in (None, "Any") else []
        if field_name in ("cutoff", "official_normalized_cutoff"):
            self.state["cutoff"] = deepcopy(value)
            if field_name == "official_normalized_cutoff":
                self.state["cutoff_status"] = "official_cutoff_provided"
        if field_name in ("districts",):
            self.state["district"] = None if not value else (value[0] if len(value) == 1 else ", ".join(value))

        self._set_metadata(field_name, value, status, source, confidence)
        self.invalidate_recommendations()
        return True

    def set_skipped(self, field_name: str, source: str = "user_message") -> None:
        legacy_name = "category" if field_name == "community" else field_name
        self.state[legacy_name] = None
        self._set_metadata(field_name, None, "skipped", source, 1.0)

    def set_pending(self, field_name: str, question: str) -> None:
        self.state["_conversation_metadata"]["pending_question"] = question
        self._set_metadata(field_name, None, "pending", "system", 1.0)

    def clear_pending(self) -> None:
        self.state["_conversation_metadata"]["pending_question"] = None

    def undo_last(self) -> bool:
        undo = self.state["_conversation_metadata"]["undo"]
        if not undo:
            return False
        previous = undo.pop()
        for field_name, value in previous.items():
            if field_name == "community":
                self.state["category"] = value
                self.state["community"] = value
            elif field_name == "district":
                self.state["district"] = value
                self.state["districts"] = [value] if value not in (None, "Any") else []
            elif field_name == "branches":
                self.state["branches"] = list(value or [])
                self.state["branch"] = ", ".join(value) if len(value or []) > 1 else (value[0] if value else None)
            else:
                self.state[field_name] = deepcopy(value)
        self.invalidate_recommendations()
        return True

    def invalidate_recommendations(self) -> None:
        self.state["recommendation_offset"] = 0
        self.state["last_recommendations"] = []
        self.state["_shown_codes"] = set()
        if "recommendations" in self.state:
            self.state["recommendations"] = []

    def record_intent(self, intent: str) -> None:
        metadata = self.state["_conversation_metadata"]
        recent = metadata["recent_intents"]
        recent.append(intent)
        del recent[:-20]

    def record_message(self, role: str, text: str) -> None:
        context = self.state["_conversation_metadata"]["context_window"]
        context.append({"role": role, "content": str(text)[:2000]})
        del context[:-10]

    def profile_summary(self) -> Dict:
        return self.snapshot()

    def _set_metadata(
        self,
        field_name: str,
        value: Any,
        status: str,
        source: str,
        confidence: float,
    ) -> None:
        fields = self.state["_conversation_metadata"]["fields"]
        fields[field_name] = FieldStatus(
            value=deepcopy(value),
            status=status,
            source=source,
            confidence=confidence,
        ).as_dict()
