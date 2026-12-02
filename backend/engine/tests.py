import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from . import docker_runner, grader, harnesses


class DockerRunnerWorkspaceTests(unittest.TestCase):
    def setUp(self):
        docker_runner._get_host_sandbox_dir.cache_clear()

    def tearDown(self):
        docker_runner._get_host_sandbox_dir.cache_clear()

    def test_host_workspace_uses_local_tempdir_when_not_in_container(self):
        real_isdir = os.path.isdir
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SANDBOX_HOST_DIR", None)
            with patch(
                "engine.docker_runner.os.path.isdir",
                side_effect=lambda p: False if p == docker_runner.SANDBOX_CONTAINER_DIR else real_isdir(p),
            ):
                with docker_runner._sandbox_workspace("abc123") as (local_dir, host_dir):
                    self.assertEqual(local_dir, host_dir)
                    self.assertTrue(real_isdir(local_dir))
                self.assertFalse(os.path.exists(local_dir))

    def test_container_workspace_resolves_host_mount_source(self):
        with tempfile.TemporaryDirectory() as fake_container_dir:
            mounts = [{"Destination": fake_container_dir, "Source": "/host/repo/backend/.sandbox_tmp"}]
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SANDBOX_HOST_DIR", None)
                with (
                    patch.object(docker_runner, "SANDBOX_CONTAINER_DIR", fake_container_dir),
                    patch("engine.docker_runner.subprocess.check_output", return_value=json.dumps(mounts)),
                ):
                    with docker_runner._sandbox_workspace("run123") as (local_dir, host_dir):
                        self.assertTrue(local_dir.startswith(fake_container_dir))
                        self.assertEqual(
                            host_dir,
                            f"/host/repo/backend/.sandbox_tmp/{os.path.basename(local_dir)}",
                        )
                        self.assertTrue(os.path.isdir(local_dir))
                    self.assertFalse(os.path.exists(local_dir))

    def test_run_submission_handles_missing_docker_binary(self):
        with patch("engine.docker_runner.subprocess.run", side_effect=FileNotFoundError("docker")):
            result = docker_runner.run_submission("python", "print(1)")
        self.assertFalse(result.passed)
        self.assertEqual(result.exit_code, -1)
        self.assertIn("Failed to invoke Docker", result.stderr)

    def test_run_submission_mounts_resolved_host_dir(self):
        proc = MagicMock(returncode=0, stdout="42\n", stderr="")
        with tempfile.TemporaryDirectory() as fake_container_dir:
            with patch.dict(os.environ, {"SANDBOX_HOST_DIR": "C:\\repo/backend/.sandbox_tmp"}):
                with (
                    patch.object(docker_runner, "SANDBOX_CONTAINER_DIR", fake_container_dir),
                    patch("engine.docker_runner.subprocess.run", return_value=proc) as mock_run,
                ):
                    result = docker_runner.run_submission("python", "print(42)")
        self.assertTrue(result.passed)
        self.assertEqual(result.stdout, "42\n")
        cmd = mock_run.call_args[0][0]
        mount_arg = cmd[cmd.index("-v") + 1]
        self.assertTrue(mount_arg.startswith("C:\\repo/backend/.sandbox_tmp/submission_"))
        self.assertTrue(mount_arg.endswith(":/sandbox:rw"))


class HarnessesTests(unittest.TestCase):
    def test_python_harness_loops_stdin_and_prints_marker(self):
        src = harnesses.build_python_source("def add(a, b): return a + b", "add", ["a", "b"])
        self.assertIn("for _line in sys.stdin:", src)
        self.assertIn(harnesses.RESULT_MARKER, src)
        self.assertIn("add(**_input)", src)

    def test_java_harness_supports_arrays_and_strings(self):
        src = harnesses.build_java_source(
            "class Solution { public static String[] echo(String[] words, long[] nums) { return words; } }",
            "echo",
            ["words", "nums"],
            ["string[]", "long[]"],
            "string[]",
        )
        self.assertIn("String[] arg_words", src)
        self.assertIn("long[] arg_nums", src)
        self.assertIn("formatStringArray(result)", src)
        self.assertIn(harnesses.RESULT_MARKER, src)

    def test_java_harness_rejects_unknown_type(self):
        with self.assertRaises(ValueError):
            harnesses.build_java_source("class Solution {}", "f", ["x"], ["matrix"], "int")


class GraderTests(unittest.TestCase):
    def _problem(self):
        return SimpleNamespace(
            function_name="two_sum",
            parameter_names=["nums", "target"],
            parameter_types=["int[]", "int"],
            return_type="int[]",
        )

    def _cases(self):
        return [
            SimpleNamespace(id=1, input_data={"nums": [2, 7], "target": 9}, expected_output=[0, 1]),
            SimpleNamespace(id=2, input_data={"nums": [3, 3], "target": 6}, expected_output=[0, 1]),
        ]

    def test_batches_all_test_cases_in_one_docker_call_and_separates_stdout(self):
        fake_res = docker_runner.ExecutionResult(
            passed=True,
            stdout=f"debug line 1\ndebug line 2\n{harnesses.RESULT_MARKER}[[0, 1], [0, 1]]\n",
            stderr="",
            exit_code=0,
            timed_out=False,
            runtime_ms=150,
        )
        with patch("engine.grader.docker_run", return_value=fake_res) as mock_run:
            res = grader.run_submission("python", "def two_sum(nums, target): pass", self._problem(), self._cases())

        mock_run.assert_called_once()
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertEqual(res["passed"], 2)
        self.assertEqual(res["total"], 2)
        self.assertEqual(res["stdout"], "debug line 1\ndebug line 2")

    def test_bool_does_not_match_int(self):
        problem = SimpleNamespace(
            function_name="check",
            parameter_names=["x"],
            parameter_types=["int"],
            return_type="boolean",
        )
        cases = [SimpleNamespace(id=10, input_data={"x": 1}, expected_output=True)]
        fake_res = docker_runner.ExecutionResult(
            passed=True,
            stdout=f"\n{harnesses.RESULT_MARKER}[1]\n",
            stderr="",
            exit_code=0,
            timed_out=False,
            runtime_ms=80,
        )
        with patch("engine.grader.docker_run", return_value=fake_res):
            res = grader.run_submission("python", "def check(x): return 1", problem, cases)

        self.assertEqual(res["status"], "WRONG_ANSWER")
        self.assertEqual(res["passed"], 0)

    def test_missing_marker_reports_runtime_error(self):
        fake_res = docker_runner.ExecutionResult(
            passed=True,
            stdout="exited early",
            stderr="",
            exit_code=0,
            timed_out=False,
            runtime_ms=50,
        )
        with patch("engine.grader.docker_run", return_value=fake_res):
            res = grader.run_submission("python", "import sys; sys.exit(0)", self._problem(), self._cases())

        self.assertEqual(res["status"], "RUNTIME_ERROR")
        self.assertEqual(res["stdout"], "exited early")
