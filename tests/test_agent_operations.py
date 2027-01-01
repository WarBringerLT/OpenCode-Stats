"""Master operation queue isolation and timeout semantics."""
import time
import unittest
from unittest.mock import patch

from agent_operations import MAX_OPERATIONS, OperationBroker


class OperationBrokerTests(unittest.TestCase):
    def setUp(self):
        self.broker = OperationBroker()

    def test_work_is_capability_gated_and_owned_by_one_agent(self):
        operation = self.broker.submit("agent-one", "describe", {})
        self.assertEqual(self.broker.exchange("agent-one", [], [])[0], [])
        self.assertEqual(self.broker.exchange("agent-two", ["operations_v1"], [])[0], [])
        commands, _ = self.broker.exchange("agent-one", ["operations_v1"], [])
        self.assertEqual(commands[0]["id"], operation["id"])
        self.assertEqual(self.broker.exchange("agent-one", ["operations_v1"], [])[0], commands)

    def test_result_cannot_overwrite_another_agent_or_terminal_state(self):
        operation = self.broker.submit("agent-one", "describe", {})
        self.broker.exchange("agent-one", ["operations_v1"], [])
        result = {"id": operation["id"], "status": "succeeded", "result": {"models": 1}}
        self.broker.exchange("agent-two", ["operations_v1"], [result])
        self.assertEqual(self.broker.snapshot("agent-one", operation["id"])["status"], "dispatched")
        self.broker.exchange("agent-one", ["operations_v1"], [result])
        self.broker.exchange("agent-one", ["operations_v1"], [{**result, "status": "failed"}])
        self.assertEqual(self.broker.snapshot("agent-one", operation["id"])["status"], "succeeded")
        with self.assertRaises(KeyError):
            self.broker.snapshot("agent-two", operation["id"])

    def test_queued_expiry_is_distinct_from_uncertain_dispatched_outcome(self):
        queued = self.broker.submit("one", "describe", {})
        dispatched = self.broker.submit("two", "describe", {})
        self.broker.exchange("two", ["operations_v1"], [])
        with patch("agent_operations.time.time", return_value=time.time() + 61):
            self.assertEqual(self.broker.snapshot("one", queued["id"])["status"], "expired")
            self.assertEqual(self.broker.snapshot("two", dispatched["id"])["status"], "unknown")
            self.assertEqual(self.broker.exchange("one", ["operations_v1"], [])[0], [])

    def test_per_agent_and_global_queues_are_bounded(self):
        for _ in range(8):
            self.broker.submit("one", "describe", {})
        with self.assertRaises(ValueError):
            self.broker.submit("one", "describe", {})
        self.broker = OperationBroker()
        for index in range(MAX_OPERATIONS):
            self.broker.submit(str(index), "describe", {})
        with self.assertRaises(ValueError):
            self.broker.submit("extra", "describe", {})

    def test_arbitrary_operations_and_oversized_payloads_are_refused(self):
        for name, payload in (("shell", {}), ([], {}), ("describe", []),
                              ("describe", {"value": "x" * 64_001})):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.broker.submit("one", name, payload)

    def test_meta_is_stored_and_returned_but_never_forwarded(self):
        operation = self.broker.submit(
            "agent-one", "reconcile", {"servers": []},
            meta={"definition_ids": ["def-one"], "generation": 3})
        self.assertEqual(operation["meta"], {"definition_ids": ["def-one"], "generation": 3})
        commands, _ = self.broker.exchange("agent-one", ["operations_v1"], [])
        # Dashboard-side sync metadata never rides the wire to the agent.
        self.assertEqual(sorted(commands[0]), ["expires_at", "id", "name", "payload"])
        snapshot = self.broker.snapshot("agent-one", operation["id"])
        self.assertNotIn("payload", snapshot)
        self.assertEqual(snapshot["meta"], {"definition_ids": ["def-one"], "generation": 3})

    def test_outstanding_allowance_counts_dispatched_not_only_queued_work(self):
        for _ in range(7):
            self.broker.submit("one", "describe", {})
        self.broker.exchange("one", ["operations_v1"], [])  # one dispatched, six queued
        self.broker.submit("one", "describe", {})  # the eighth outstanding slot
        # The dispatched operation still occupies its allowance; a ninth is refused.
        with self.assertRaises(ValueError) as raised:
            self.broker.submit("one", "describe", {})
        self.assertIn("eight outstanding", str(raised.exception))
