"""Remote definitions are validated by string shape only; the dashboard filesystem stays untouched."""
from copy import deepcopy
import re
import unittest
from unittest.mock import patch

from agent_definitions import (host_candidates, is_remote_target, remote_path_problem,
                               validate_remote_definition, wire_definition)

AGENT = "a" * 64
OTHER_AGENT = "b" * 64
DEFINITION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def body(**overrides):
    """Canonical remote request body: the port lives in args, never at the top level."""
    value = {
        "name": "Remote model",
        "executable": "/opt/llama/llama-server",
        "model_path": "/srv/models/model.gguf",
        "host": "127.0.0.1",
        "args": {"port": 9001},
    }
    value.update(overrides)
    return value


class RemoteTargetTests(unittest.TestCase):
    def test_identity_must_be_64_lowercase_hex(self):
        self.assertTrue(is_remote_target("a" * 64))
        self.assertTrue(is_remote_target("0123456789abcdef" * 4))
        for value in ("a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 63 + "G",
                      " " + "a" * 63, "", None, 123, True, [], {}):
            with self.subTest(value=value):
                self.assertFalse(is_remote_target(value))


class RemotePathTests(unittest.TestCase):
    def test_posix_absolute_paths_are_accepted(self):
        for value in ("/", "/home/user/models.gguf", "/opt/llama-server", "/srv/models"):
            with self.subTest(value=value):
                self.assertIsNone(remote_path_problem(value))

    def test_windows_drive_absolute_paths_are_accepted_with_both_separators(self):
        for value in ("C:\\models\\m.gguf", "D:/models/m.gguf", "c:\\x\\y"):
            with self.subTest(value=value):
                self.assertIsNone(remote_path_problem(value))

    def test_unc_and_network_paths_are_rejected(self):
        for value in ("\\\\srv\\share\\m.gguf", "//host/share/m.gguf", "//srv/share"):
            with self.subTest(value=value):
                self.assertIsInstance(remote_path_problem(value), str)

    def test_tilde_paths_are_rejected(self):
        for value in ("~/models/m.gguf", "~", "~user/x.gguf"):
            with self.subTest(value=value):
                self.assertIsInstance(remote_path_problem(value), str)

    def test_relative_paths_are_rejected(self):
        for value in ("models/m.gguf", "./m.gguf", "../m.gguf", "sub\\dir\\m.gguf",
                      "C:models\\m.gguf"):
            with self.subTest(value=value):
                self.assertIsInstance(remote_path_problem(value), str)

    def test_empty_and_non_string_values_are_rejected(self):
        for value in ("", "   ", None, 123, True, [], {}):
            with self.subTest(value=value):
                self.assertIsInstance(remote_path_problem(value), str)

    def test_nul_and_control_characters_are_rejected(self):
        for value in ("/models/\x00m.gguf", "/mod\x01els", "/models/\x7fm.gguf",
                      "/models/\nm.gguf", "\x00"):
            with self.subTest(value=value):
                self.assertIsInstance(remote_path_problem(value), str)

    def test_length_is_bounded_at_2048_characters(self):
        self.assertIsNone(remote_path_problem("/" + "y" * 2047))
        self.assertIsInstance(remote_path_problem("/" + "y" * 2048), str)

    def test_surrounding_whitespace_is_tolerated_but_blank_is_not(self):
        # Documented behavior: bounds apply to the raw string, shape rules to the stripped
        # value, and validate_remote_definition stores the stripped form.
        self.assertIsNone(remote_path_problem("  /srv/models/m.gguf  "))
        self.assertIsInstance(remote_path_problem("   "), str)

    def test_gguf_requirement_is_case_insensitive(self):
        self.assertIsNone(remote_path_problem("/m/model.gguf", require_gguf=True))
        self.assertIsNone(remote_path_problem("/m/model.GGUF", require_gguf=True))
        # A hidden file named ".gguf" still satisfies the suffix rule, just as locally.
        self.assertIsNone(remote_path_problem("/m/.gguf", require_gguf=True))
        for value in ("/m/model.bin", "/m/model", "/m/model.GGUFx"):
            with self.subTest(value=value):
                self.assertIsInstance(remote_path_problem(value, require_gguf=True), str)
        self.assertIsNone(remote_path_problem("/m/model.bin"))


class FilesystemIsolationTests(unittest.TestCase):
    def test_validate_remote_definition_never_touches_the_filesystem(self):
        with patch("pathlib.Path.resolve") as resolve, patch("pathlib.Path.stat") as stat, \
                patch("pathlib.Path.is_file") as is_file, \
                patch("pathlib.Path.expanduser") as expanduser, \
                patch("model_library.model_directory") as model_directory:
            result = validate_remote_definition(body(), AGENT)
            self.assertEqual(result["model_path"], "/srv/models/model.gguf")
            for overrides in ({"model_path": "~/m.gguf"}, {"model_path": "/m/model.bin"},
                              {"model_directory": "models"}, {"executable": "~/x"},
                              {"env": {"A": "B"}}, {"args": {"port": 80}}):
                with self.subTest(overrides=overrides):
                    with self.assertRaises(ValueError):
                        validate_remote_definition(body(**overrides), AGENT)
            for mock in (resolve, stat, is_file, expanduser, model_directory):
                mock.assert_not_called()


class ValidateRemoteDefinitionTests(unittest.TestCase):
    def test_happy_path_returns_normalized_definition(self):
        value = body(id="keep-me_1", args={"port": 9001, "ctx-size": "4096"},
                     host=" 0.0.0.0 ", model_directory=" /srv/models ")
        result = validate_remote_definition(value, AGENT)
        self.assertEqual(result["id"], "keep-me_1")
        self.assertEqual(result["execution_target"], AGENT)
        self.assertEqual(result["name"], "Remote model")
        self.assertEqual(result["executable"], "/opt/llama/llama-server")
        self.assertEqual(result["model_path"], "/srv/models/model.gguf")
        self.assertEqual(result["model_source"], "local")
        self.assertIs(result["download_model"], False)
        self.assertEqual(result["env"], {})
        self.assertEqual(result["mmproj_path"], "")
        self.assertEqual(result["model_directory"], "/srv/models")
        self.assertEqual(result["host"], "0.0.0.0")
        self.assertIs(result["enabled"], True)
        self.assertIs(result["desired_running"], True)
        self.assertEqual(result["args"]["port"], 9001)
        self.assertEqual(result["args"]["ctx-size"], 4096)
        # The stored shape has no top-level port; the port lives in args only.
        self.assertNotIn("port", result)
        # The input dict is never mutated.
        self.assertNotIn("execution_target", value)
        self.assertEqual(value["id"], "keep-me_1")
        self.assertEqual(value["args"], {"port": 9001, "ctx-size": "4096"})

    def test_missing_args_merge_the_full_default_set(self):
        result = validate_remote_definition(body(args={}), AGENT)
        self.assertEqual(result["args"], {"ctx-size": 65536, "port": 8080, "parallel": 1,
                                          "temp": 0.8, "top-k": 40, "top-p": 0.95,
                                          "reasoning-effort": "low", "reasoning-budget": 16384})
        result = validate_remote_definition({key: value for key, value in body().items()
                                             if key != "args"}, AGENT)
        self.assertEqual(result["args"]["port"], 8080)

    def test_args_port_enforces_the_remote_1024_floor(self):
        for port in (80, 1023, 65536, True, "8080x"):
            with self.subTest(port=port):
                with self.assertRaises(ValueError) as caught:
                    validate_remote_definition(body(args={"port": port}), AGENT)
                self.assertIn("1024", str(caught.exception))
        for port in (1024, 65535, "9000", 9001):
            with self.subTest(port=port):
                result = validate_remote_definition(body(args={"port": port}), AGENT)
                self.assertEqual(result["args"]["port"], int(port))
                self.assertIsInstance(result["args"]["port"], int)

    def test_top_level_port_is_ignored_like_local_validate_server(self):
        result = validate_remote_definition(body(port=9999), AGENT)
        self.assertNotIn("port", result)
        self.assertEqual(result["args"]["port"], 9001)
        result = validate_remote_definition(body(args={}, port=9999), AGENT)
        self.assertNotIn("port", result)
        self.assertEqual(result["args"]["port"], 8080)

    def test_id_is_preserved_when_valid_and_generated_otherwise(self):
        for definition_id in ("keep-me_1", "x" * 64, "a-b_c9"):
            with self.subTest(definition_id=definition_id):
                result = validate_remote_definition(body(id=definition_id), AGENT)
                self.assertEqual(result["id"], definition_id)
        for definition_id in (None, "", "bad id!", 123, "x" * 65):
            with self.subTest(definition_id=definition_id):
                result = validate_remote_definition(body(id=definition_id), AGENT)
                self.assertIsNotNone(result["id"])
                self.assertRegex(result["id"], DEFINITION_ID)

    def test_agent_identity_must_be_a_valid_remote_target(self):
        for agent_id in ("remote-agent", "", None, "A" * 64, "a" * 63, 123):
            with self.subTest(agent_id=agent_id):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(), agent_id)

    def test_non_dict_bodies_are_rejected_with_value_error(self):
        for value in (None, "x", [], 5):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_remote_definition(value, AGENT)

    def test_env_must_be_empty(self):
        for env in ({"A": "B"}, "x", [1], None):
            with self.subTest(env=env):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(env=env), AGENT)
        self.assertEqual(validate_remote_definition(body(env={}), AGENT)["env"], {})

    def test_download_model_must_be_falsy(self):
        for download in (True, 1, "yes", "false"):
            with self.subTest(download=download):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(download_model=download), AGENT)
        for download in (False, 0, None):
            with self.subTest(download=download):
                result = validate_remote_definition(body(download_model=download), AGENT)
                self.assertIs(result["download_model"], False)

    def test_model_source_must_be_local(self):
        for source in ("remote", "huggingface", "REMOTE", 5):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(model_source=source), AGENT)
        self.assertEqual(validate_remote_definition(body(model_source="local"), AGENT)["model_source"], "local")
        self.assertEqual(validate_remote_definition(body(model_source=None), AGENT)["model_source"], "local")

    def test_model_and_executable_paths_must_be_remote_absolute(self):
        for overrides in ({"model_path": "/m/model.bin"}, {"model_path": "~/m.gguf"},
                          {"model_path": "models/m.gguf"}, {"model_path": "\\\\srv\\m.gguf"},
                          {"executable": "~/llama-server"}, {"executable": "llama-server"},
                          {"executable": "\\\\srv\\exe"}, {"model_path": "/m/\x00m.gguf"}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(**overrides), AGENT)
        result = validate_remote_definition(
            body(executable="C:\\tools\\llama-server.exe", model_path="D:/m/model.GGUF"), AGENT)
        self.assertEqual(result["executable"], "C:\\tools\\llama-server.exe")
        self.assertEqual(result["model_path"], "D:/m/model.GGUF")

    def test_args_shape_rules_mirror_the_local_controller(self):
        for args in ("x", [1], {"Ctx Size": 1}, {"": 1}, {"host": "0.0.0.0"},
                     {"model": "/m/x.gguf"}, {"hf": "org/repo"}, {"hf-repo": "org/repo"},
                     {"ctx-size": None}, {"ctx-size": {}}, {"ctx-size": float("nan")},
                     {"ctx-size": True}, {"some-flag": "x" * 2049}, {"some-flag": "a\x00b"},
                     {"metrics": "yes"}, dict((f"flag-{index}", 1) for index in range(101))):
            with self.subTest(args=args if not isinstance(args, dict) or len(args) < 10 else "..."):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(args=args), AGENT)
        # Scalars, checkboxes and the local list shape pass here; the agent policy remains
        # authoritative for its SAFE_ARGS allowlist and scalar-only values.
        result = validate_remote_definition(
            body(args={"metrics": True, "lazy-mode": ["on"], "temp": "1.5",
                       "reasoning-effort": "MEDIUM"}), AGENT)
        self.assertIs(result["args"]["metrics"], True)
        self.assertEqual(result["args"]["lazy-mode"], ["on"])
        self.assertEqual(result["args"]["temp"], 1.5)
        self.assertEqual(result["args"]["reasoning-effort"], "medium")

    def test_enabled_and_desired_running_must_be_boolean(self):
        for key in ("enabled", "desired_running"):
            for bad in ("yes", 1, 0, None):
                with self.subTest(key=key, bad=bad):
                    with self.assertRaises(ValueError):
                        validate_remote_definition(body(**{key: bad}), AGENT)
        result = validate_remote_definition(body(enabled=False, desired_running=False), AGENT)
        self.assertIs(result["enabled"], False)
        self.assertIs(result["desired_running"], False)

    def test_name_rules_mirror_the_local_controller(self):
        for name in (None, "", "   ", "x" * 65, "name\x01", "na\nme"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(name=name), AGENT)
        result = validate_remote_definition(body(name="  Remote  "), AGENT)
        self.assertEqual(result["name"], "Remote")
        self.assertEqual(validate_remote_definition(body(name="x" * 64), AGENT)["name"], "x" * 64)

    def test_host_rules_mirror_the_local_controller(self):
        self.assertEqual(validate_remote_definition({key: value for key, value in body().items()
                                                     if key != "host"}, AGENT)["host"], "127.0.0.1")
        for host in ("", "   ", 5, None, "x" * 254, "h\x01st"):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(host=host), AGENT)
        self.assertEqual(validate_remote_definition(body(host=" 0.0.0.0 "), AGENT)["host"], "0.0.0.0")

    def test_mmproj_rules(self):
        self.assertEqual(validate_remote_definition(body(mmproj_path=""), AGENT)["mmproj_path"], "")
        self.assertEqual(validate_remote_definition(body(mmproj_path="  /m/mmproj.gguf  "), AGENT)["mmproj_path"],
                         "/m/mmproj.gguf")
        for overrides in ({"mmproj_path": "/m/mmproj.bin"}, {"mmproj_path": "rel/mmproj.gguf"},
                          {"mmproj_path": "~/mmproj.gguf"}, {"mmproj_path": 5},
                          {"mmproj_path": "/m/mmproj.gguf", "args": {"port": 9001,
                                                                     "mmproj": "/m/other.gguf"}}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(**overrides), AGENT)

    def test_model_directory_rules(self):
        self.assertEqual(validate_remote_definition(body(), AGENT)["model_directory"], "")
        self.assertEqual(validate_remote_definition(body(model_directory=""), AGENT)["model_directory"], "")
        for directory in ("models", "~/models", "\\\\srv\\models", 5, "/m/\x00models"):
            with self.subTest(directory=directory):
                with self.assertRaises(ValueError):
                    validate_remote_definition(body(model_directory=directory), AGENT)


class WireDefinitionTests(unittest.TestCase):
    def test_forces_agent_policy_fields(self):
        wire = wire_definition(validate_remote_definition(body(), AGENT))
        self.assertEqual(wire["execution_target"], "local")
        self.assertEqual(wire["env"], {})
        self.assertIs(wire["download_model"], False)
        self.assertEqual(wire["model_source"], "local")

    def test_carries_core_fields_and_the_port_inside_args(self):
        stored = validate_remote_definition(body(id="w1", host=" 127.0.0.1 "), AGENT)
        wire = wire_definition(stored)
        self.assertEqual(wire["id"], "w1")
        self.assertEqual(wire["name"], "Remote model")
        self.assertEqual(wire["executable"], "/opt/llama/llama-server")
        self.assertEqual(wire["model_path"], "/srv/models/model.gguf")
        self.assertEqual(wire["host"], "127.0.0.1")
        self.assertEqual(wire["args"]["port"], 9001)
        self.assertIs(wire["enabled"], True)
        self.assertIs(wire["desired_running"], True)
        # The agent never reads a top-level port; it must not ride along.
        self.assertNotIn("port", wire)

    def test_optional_path_fields_only_appear_when_non_empty(self):
        full = wire_definition(validate_remote_definition(
            body(mmproj_path="/m/mmproj.gguf", model_directory="/srv/models"), AGENT))
        self.assertEqual(full["mmproj_path"], "/m/mmproj.gguf")
        self.assertEqual(full["model_directory"], "/srv/models")
        empty = wire_definition(validate_remote_definition(body(), AGENT))
        self.assertNotIn("mmproj_path", empty)
        self.assertNotIn("model_directory", empty)

    def test_does_not_mutate_the_input(self):
        stored = validate_remote_definition(body(), AGENT)
        before = deepcopy(stored)
        wire = wire_definition(stored)
        wire["args"]["port"] = 1
        wire["args"]["extra"] = True
        self.assertEqual(stored["args"]["port"], 9001)
        self.assertNotIn("extra", stored["args"])
        self.assertEqual(stored, before)


class HostCandidateTests(unittest.TestCase):
    def test_filters_by_target_and_preserves_input_order(self):
        legacy = {"id": "legacy", "args": {"port": 8080}}
        remote_one = {"id": "one", "execution_target": AGENT}
        other = {"id": "other", "execution_target": OTHER_AGENT}
        remote_two = {"id": "two", "execution_target": AGENT}
        servers = [legacy, other, remote_one, remote_two]
        self.assertEqual(host_candidates(servers, AGENT), [remote_one, remote_two])
        self.assertEqual(host_candidates(servers, OTHER_AGENT), [other])
        self.assertEqual(host_candidates([], AGENT), [])
        self.assertEqual(host_candidates(servers, "remote-agent"), [])

    def test_the_same_port_on_two_hosts_is_not_this_modules_concern(self):
        # A local legacy definition and a remote one may both use port 8080; per-host port
        # collision checks and host filtering belong to the app integration.
        remote = validate_remote_definition(body(args={}), AGENT)
        self.assertEqual(remote["args"]["port"], 8080)
        legacy = {"id": "legacy", "args": {"port": 8080}}
        self.assertEqual(host_candidates([legacy, remote], AGENT), [remote])


if __name__ == "__main__":
    unittest.main()
