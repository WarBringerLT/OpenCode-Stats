"""Revision-bound delivery tracking for remote desired-state operations."""
from __future__ import annotations

from copy import deepcopy
import time

RESTART_ERROR = "Dashboard restarted before delivery confirmation."
UNKNOWN_ERROR = "Delivery outcome unknown."
STATES = ("pending", "applied", "failed", "unknown")


class SyncTracker:
    """Per-agent generations plus per-definition delivery states, all JSON-serializable.

    The caller serializes every method with the app's configuration lock, persists
    to_state() inside the encrypted config as config["agent_sync"], and reconstructs the
    tracker from it at startup. Queued/dispatched is never proof of applied state: a
    definition only becomes applied/failed/unknown through note_result, and a restart
    turns outstanding pending records into unknown without ever replaying them."""

    MAX_DEFINITIONS = 32
    MAX_ERROR = 500

    def __init__(self, state: dict | None = None):
        self._generations: dict[str, int] = {}
        self._operations: dict[str, dict] = {}
        self._states: dict[str, dict] = {}
        if state:
            self._adopt(state)

    def _adopt(self, state: dict) -> None:
        generations = state.get("generations")
        if isinstance(generations, dict):
            for agent_id, generation in generations.items():
                if isinstance(agent_id, str) and type(generation) is int:
                    self._generations[agent_id] = generation
        operations = state.get("operations")
        if isinstance(operations, dict):
            for operation_id, record in operations.items():
                if isinstance(operation_id, str) and isinstance(record, dict):
                    self._operations[operation_id] = deepcopy(record)
        states = state.get("states")
        if isinstance(states, dict):
            for definition_id, record in states.items():
                if not isinstance(definition_id, str) or not isinstance(record, dict):
                    continue
                record = deepcopy(record)
                if record.get("state") not in STATES:
                    record["state"] = "unknown"
                # A restart loses outstanding operations; never replay, never claim applied.
                if record["state"] == "pending":
                    record["state"] = "unknown"
                    record["error"] = RESTART_ERROR
                if not isinstance(record.get("error", ""), str):
                    record["error"] = ""
                if not isinstance(record.get("operation", ""), str):
                    record["operation"] = ""
                at = record.get("at")
                if type(at) not in (int, float):
                    record["at"] = 0.0
                self._states[definition_id] = record

    def generation(self, agent_id: str) -> int:
        """The agent's current desired-state generation; 0 if unseen."""
        return self._generations.get(agent_id, 0)

    def note_persisted(self, agent_id: str, definition_ids) -> None:
        """Call AFTER a remote mutation is persisted, BEFORE submitting the operation.
        Bumps the agent generation and marks every listed definition pending."""
        self._generations[agent_id] = self.generation(agent_id) + 1
        now = time.time()
        for definition_id in definition_ids:
            self._states[definition_id] = {
                "state": "pending", "operation": "", "error": "", "at": now}
        self._bound()

    def note_queued(self, agent_id: str, operation_id: str, generation: int,
                    definition_ids) -> None:
        """Record a queued delivery. Definitions stay pending until the agent result;
        only definitions already tracked get the operation link."""
        self._operations[operation_id] = {
            "agent": agent_id, "generation": generation,
            "definitions": list(definition_ids),
        }
        for definition_id in definition_ids:
            record = self._states.get(definition_id)
            if record is not None:
                record["operation"] = operation_id

    def note_result(self, agent_id: str, operation_id: str, outcome: str,
                    error: str = "") -> bool:
        """Apply an agent result. Returns False (state untouched) for unknown operations
        and for stale results queued at an older generation than the agent's current one,
        which must never overwrite newer desired state."""
        operation = self._operations.get(operation_id)
        if (not isinstance(operation, dict) or operation.get("agent") != agent_id
                or operation.get("generation") != self.generation(agent_id)):
            return False
        if outcome == "succeeded":
            state, message = "applied", ""
        elif outcome == "failed":
            state, message = "failed", self._bounded(error)
        else:
            state, message = "unknown", self._bounded(error) or UNKNOWN_ERROR
        definitions = operation.get("definitions")
        if isinstance(definitions, list):
            for definition_id in definitions:
                record = self._states.get(definition_id)
                if record is not None:
                    record["state"] = state
                    record["error"] = message
        return True

    def snapshot(self, definition_id: str) -> dict | None:
        """Copy of the tracked state record, or None when untracked."""
        record = self._states.get(definition_id)
        return deepcopy(record) if record is not None else None

    def to_state(self) -> dict:
        """Deep, JSON-safe copy for persistence inside the encrypted config."""
        return {"generations": dict(self._generations),
                "operations": deepcopy(self._operations),
                "states": deepcopy(self._states)}

    def _bounded(self, error) -> str:
        text = error if isinstance(error, str) else str(error or "")
        return text[: self.MAX_ERROR]

    def _bound(self) -> None:
        overflow = len(self._states) - self.MAX_DEFINITIONS
        if overflow <= 0:
            return
        oldest = sorted(self._states, key=lambda key: self._states[key].get("at", 0))
        for definition_id in oldest[:overflow]:
            del self._states[definition_id]
        # Prune operation records whose definitions are no longer tracked.
        self._operations = {
            operation_id: record for operation_id, record in self._operations.items()
            if isinstance(record, dict) and any(
                item in self._states for item in (record.get("definitions") or []))
        }
