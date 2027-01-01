"""Queued delivery is never proof of applied state; restarts and stale results never lie."""
import json
import unittest
from unittest.mock import patch

import agent_sync
from agent_sync import RESTART_ERROR, SyncTracker

AGENT = "a" * 64
OTHER_AGENT = "b" * 64


class FreshTrackerTests(unittest.TestCase):
    def test_fresh_tracker_has_no_generations_or_states(self):
        tracker = SyncTracker()
        self.assertEqual(tracker.generation(AGENT), 0)
        self.assertIsNone(tracker.snapshot("d1"))
        self.assertEqual(tracker.to_state(),
                         {"generations": {}, "operations": {}, "states": {}})


class PersistAndQueueTests(unittest.TestCase):
    def test_persist_bumps_generation_and_marks_pending(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1", "d2"])
        self.assertEqual(tracker.generation(AGENT), 1)
        for definition_id in ("d1", "d2"):
            snapshot = tracker.snapshot(definition_id)
            self.assertEqual(snapshot["state"], "pending")
            self.assertEqual(snapshot["operation"], "")
            self.assertEqual(snapshot["error"], "")
            self.assertIsInstance(snapshot["at"], float)
        tracker.note_persisted(AGENT, ["d3"])
        self.assertEqual(tracker.generation(AGENT), 2)

    def test_queued_links_the_operation_and_stays_pending(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        tracker.note_queued(AGENT, "op1", 1, ["d1"])
        snapshot = tracker.snapshot("d1")
        self.assertEqual(snapshot["state"], "pending")
        self.assertEqual(snapshot["operation"], "op1")
        # Queuing is never proof of applied state.
        self.assertNotEqual(snapshot["state"], "applied")

    def test_queued_does_not_create_records_for_untracked_definitions(self):
        tracker = SyncTracker()
        tracker.note_queued(AGENT, "op1", 0, ["ghost"])
        self.assertIsNone(tracker.snapshot("ghost"))


class ResultMappingTests(unittest.TestCase):
    def test_succeeded_marks_applied_with_no_error(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        tracker.note_queued(AGENT, "op1", 1, ["d1"])
        self.assertTrue(tracker.note_result(AGENT, "op1", "succeeded"))
        snapshot = tracker.snapshot("d1")
        self.assertEqual(snapshot["state"], "applied")
        self.assertEqual(snapshot["error"], "")
        self.assertEqual(snapshot["operation"], "op1")

    def test_failed_error_is_bounded_to_max_error_characters(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        tracker.note_queued(AGENT, "op1", 1, ["d1"])
        self.assertTrue(tracker.note_result(AGENT, "op1", "failed", "x" * 600))
        snapshot = tracker.snapshot("d1")
        self.assertEqual(snapshot["state"], "failed")
        self.assertEqual(len(snapshot["error"]), SyncTracker.MAX_ERROR)
        self.assertEqual(snapshot["error"], "x" * SyncTracker.MAX_ERROR)

    def test_unknown_and_expired_outcomes_default_to_one_message(self):
        for outcome in ("unknown", "expired", "surprise"):
            with self.subTest(outcome=outcome):
                tracker = SyncTracker()
                tracker.note_persisted(AGENT, ["d1"])
                tracker.note_queued(AGENT, "op1", 1, ["d1"])
                self.assertTrue(tracker.note_result(AGENT, "op1", outcome))
                snapshot = tracker.snapshot("d1")
                self.assertEqual(snapshot["state"], "unknown")
                self.assertEqual(snapshot["error"], "Delivery outcome unknown.")
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        tracker.note_queued(AGENT, "op1", 1, ["d1"])
        tracker.note_result(AGENT, "op1", "expired", "agent vanished " * 100)
        self.assertEqual(len(tracker.snapshot("d1")["error"]), SyncTracker.MAX_ERROR)

    def test_unknown_operation_id_is_rejected(self):
        tracker = SyncTracker()
        self.assertFalse(tracker.note_result(AGENT, "nope", "succeeded"))

    def test_wrong_agent_cannot_touch_another_agents_states(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        tracker.note_queued(AGENT, "op1", 1, ["d1"])
        self.assertFalse(tracker.note_result(OTHER_AGENT, "op1", "succeeded"))
        self.assertEqual(tracker.snapshot("d1")["state"], "pending")


class StaleResultTests(unittest.TestCase):
    def test_result_for_an_older_generation_never_applies(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        tracker.note_queued(AGENT, "op1", 1, ["d1"])
        # A newer persisted revision supersedes the queued generation.
        tracker.note_persisted(AGENT, ["d1"])
        self.assertEqual(tracker.generation(AGENT), 2)
        self.assertFalse(tracker.note_result(AGENT, "op1", "succeeded"))
        self.assertEqual(tracker.snapshot("d1")["state"], "pending")
        tracker.note_queued(AGENT, "op2", 2, ["d1"])
        self.assertTrue(tracker.note_result(AGENT, "op2", "succeeded"))
        self.assertEqual(tracker.snapshot("d1")["state"], "applied")


class RestartTests(unittest.TestCase):
    def test_reconstruction_converts_pending_to_unknown_and_keeps_terminal_states(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        tracker.note_queued(AGENT, "op1", 1, ["d1"])
        tracker.note_result(AGENT, "op1", "succeeded")
        tracker.note_persisted(AGENT, ["d2"])
        tracker.note_queued(AGENT, "op2", 2, ["d2"])
        rebuilt = SyncTracker(json.loads(json.dumps(tracker.to_state())))
        self.assertEqual(rebuilt.generation(AGENT), 2)
        self.assertEqual(rebuilt.snapshot("d1")["state"], "applied")
        pending = rebuilt.snapshot("d2")
        self.assertEqual(pending["state"], "unknown")
        self.assertEqual(pending["error"], RESTART_ERROR)

    def test_state_round_trips_through_json(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1", "d2"])
        tracker.note_queued(AGENT, "op1", 1, ["d1", "d2"])
        tracker.note_result(AGENT, "op1", "failed", "disk full")
        state = json.loads(json.dumps(tracker.to_state()))
        rebuilt = SyncTracker(state)
        self.assertEqual(rebuilt.to_state(), tracker.to_state())
        snapshot = rebuilt.snapshot("d1")
        self.assertEqual(snapshot["state"], "failed")
        self.assertEqual(snapshot["error"], "disk full")
        self.assertEqual(snapshot["operation"], "op1")

    def test_snapshot_is_a_copy(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["d1"])
        snapshot = tracker.snapshot("d1")
        snapshot["state"] = "applied"
        self.assertEqual(tracker.snapshot("d1")["state"], "pending")


class EvictionTests(unittest.TestCase):
    def test_states_are_bounded_and_orphaned_operations_pruned(self):
        stamps = iter(range(1000, 2000))
        with patch.object(agent_sync.time, "time", side_effect=lambda: next(stamps)):
            tracker = SyncTracker()
            tracker.note_persisted(AGENT, ["d0"])
            tracker.note_queued(AGENT, "op0", 1, ["d0"])
            for index in range(1, SyncTracker.MAX_DEFINITIONS + 1):
                tracker.note_persisted(AGENT, [f"d{index}"])
            self.assertEqual(len(tracker.to_state()["states"]), SyncTracker.MAX_DEFINITIONS)
            self.assertIsNone(tracker.snapshot("d0"))
            self.assertEqual(tracker.snapshot(f"d{SyncTracker.MAX_DEFINITIONS}")["state"],
                             "pending")
            self.assertEqual(tracker.to_state()["operations"], {})


class MultiAgentTests(unittest.TestCase):
    def test_generations_and_results_are_isolated_per_agent(self):
        tracker = SyncTracker()
        tracker.note_persisted(AGENT, ["da"])
        tracker.note_persisted(AGENT, ["da"])
        tracker.note_persisted(OTHER_AGENT, ["db"])
        self.assertEqual(tracker.generation(AGENT), 2)
        self.assertEqual(tracker.generation(OTHER_AGENT), 1)
        tracker.note_queued(AGENT, "opA", 2, ["da"])
        tracker.note_queued(OTHER_AGENT, "opB", 1, ["db"])
        self.assertTrue(tracker.note_result(AGENT, "opA", "succeeded"))
        self.assertEqual(tracker.snapshot("da")["state"], "applied")
        self.assertEqual(tracker.snapshot("db")["state"], "pending")
        # Agent A's operation id must not resolve for agent B, and vice versa.
        self.assertFalse(tracker.note_result(OTHER_AGENT, "opA", "failed"))
        self.assertFalse(tracker.note_result(AGENT, "opB", "failed"))
        self.assertEqual(tracker.snapshot("db")["state"], "pending")
        self.assertTrue(tracker.note_result(OTHER_AGENT, "opB", "failed", "nope"))
        self.assertEqual(tracker.snapshot("db")["state"], "failed")


if __name__ == "__main__":
    unittest.main()