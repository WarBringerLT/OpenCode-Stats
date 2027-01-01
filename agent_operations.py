"""Bounded in-memory work queue; no arbitrary shell or durable console storage."""
from copy import deepcopy
import json
import secrets
import time

OPERATIONS = frozenset({
    "describe", "list_folders", "list_models", "inspect_executable",
    "reconcile", "snapshot", "start", "stop", "restart", "disable", "remove",
})
TERMINAL = frozenset({"succeeded", "failed", "unknown", "expired"})
MAX_OPERATIONS = 128
MAX_RESULT_BYTES = 160_000


class OperationBroker:
    """All calls are serialized by the main app's configuration lock.

    Dashboard restart loses outstanding operations rather than replaying side
    effects. Dispatched operations with an uncertain outcome become unknown.
    """

    def __init__(self):
        self.operations = {}

    def expire(self):
        now = time.time()
        for operation in self.operations.values():
            if operation["status"] not in TERMINAL and operation["expires_at"] <= now:
                operation["status"] = "expired" if operation["status"] == "queued" else "unknown"
        self.operations = {
            key: item for key, item in self.operations.items()
            if item["status"] not in TERMINAL or item["expires_at"] + 600 > now}

    def submit(self, agent_id, name, payload, meta=None):
        """Queue one operation. Optional dashboard-side metadata (e.g. sync
        generation and definition ids) is stored and returned in snapshots but
        never forwarded to the agent: exchange() sends only id/name/payload."""
        self.expire()
        if not isinstance(name, str) or name not in OPERATIONS or not isinstance(payload, dict):
            raise ValueError("Unsupported agent operation.")
        encoded = json.dumps(payload, allow_nan=False).encode("utf-8")
        if len(encoded) > 64_000:
            raise ValueError("Agent operation payload is too large.")
        if len(self.operations) >= MAX_OPERATIONS:
            terminal = next((key for key, item in self.operations.items() if item["status"] in TERMINAL), None)
            if terminal is None:
                raise ValueError("Agent operation queue is full.")
            self.operations.pop(terminal)
        if sum(item["agent_id"] == agent_id and item["status"] not in TERMINAL
               for item in self.operations.values()) >= 8:
            raise ValueError("This agent already has eight outstanding operations.")
        operation_id = secrets.token_hex(16)
        operation = {
            "id": operation_id, "agent_id": agent_id, "name": name,
            "payload": deepcopy(payload), "created_at": time.time(),
            "expires_at": time.time() + 60, "status": "queued",
        }
        if meta is not None:
            operation["meta"] = deepcopy(meta)
        self.operations[operation_id] = operation
        return self.snapshot(agent_id, operation_id)

    def snapshot(self, agent_id, operation_id):
        self.expire()
        operation = self.operations.get(operation_id)
        if operation is None or operation["agent_id"] != agent_id:
            raise KeyError("Agent operation not found (or dashboard restarted).")
        return deepcopy({key: value for key, value in operation.items() if key != "payload"})

    def exchange(self, agent_id, capabilities, results):
        self.expire()
        acknowledged = []
        for result in results:
            operation_id = result["id"]
            operation = self.operations.get(operation_id)
            # Ignore unknown/prior-process results; never let an agent mutate a
            # different agent's operation or re-open a terminal result.
            if operation is None:
                acknowledged.append(operation_id)
                continue
            if operation["agent_id"] != agent_id:
                continue
            if operation["status"] == "dispatched":
                encoded = json.dumps(result, allow_nan=False).encode("utf-8")
                if len(encoded) > MAX_RESULT_BYTES:
                    raise ValueError("Agent result is too large.")
                operation["status"] = result["status"]
                operation["result"] = deepcopy(result.get("result"))
                operation["error"] = result.get("error", "")
            acknowledged.append(operation_id)
        commands = []
        if "operations_v1" in capabilities:
            # Serialize delivery. A lost response resends the SAME operation ID;
            # the agent's journal prevents repeated side effects.
            operation = next((item for item in self.operations.values()
                              if item["agent_id"] == agent_id
                              and item["status"] in ("queued", "dispatched")), None)
            if operation:
                operation["status"] = "dispatched"
                commands.append(deepcopy({key: operation[key]
                                         for key in ("id", "name", "payload", "expires_at")}))
        return commands, acknowledged
