"""Managed WSL tests using doubles, never starting WSL or downloading models."""
import importlib.util
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from marketing_web_analytics.ai.config import LocalLaunch, load_ai_config


class LocalLaunchConfigTests(unittest.TestCase):
    def config(self):
        return {"state_directory": ".", "monthly_budget_nanos": 0,
                "per_call_budget_nanos": 0, "cache": False,
                "llama_cpp": {"model": "qwen3.5-4b", "revision": "test1",
                              "base_url": "http://127.0.0.1:8080/v1",
                              "max_output_tokens": 2048, "timeout_seconds": 120,
                              "launch": {"backend": "wsl", "hf_repo": "ggml-org/Qwen3.5-4B-GGUF:Q4_K_M"}}}

    def test_profiles_and_defaults(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"MWA_LLAMA_API_KEY": ""}):
            config = self.config()
            profile, = load_ai_config(config, Path(root)).profiles
            self.assertEqual(profile.launch.gpu_layers, 99)
            self.assertEqual(profile.launch.context_size, 16384)
            self.assertEqual(profile.launch.idle_timeout_seconds, 300)
            self.assertEqual(profile.api_key, "")
            config.pop("llama_cpp")
            self.assertEqual(load_ai_config(config, Path(root)).profiles, ())

    def test_reject_unsafe_or_ambiguous_launch(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"MWA_LLAMA_API_KEY": ""}):
            for bad in ({"backend": "shell"}, {"executable": "sh -c"},
                        {"distribution": "--user"}, {"model_path": "/model.gguf"},
                        {"hf_repo": "https://example.com/model"},
                        {"gpu_layers": -1}, {"context_size": True},
                        {"startup_timeout_seconds": 0}):
                config = self.config()
                config["llama_cpp"]["launch"].update(bad)
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    load_ai_config(config, Path(root))
            for endpoint in ("http://192.168.1.1:8080/v1", "http://127.0.0.1/v1",
                             "https://127.0.0.1:8080/v1"):
                config = self.config()
                config["llama_cpp"]["base_url"] = endpoint
                with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                    load_ai_config(config, Path(root))
            with patch.dict(os.environ, {"MWA_LLAMA_API_KEY": "external-key"}):
                with self.assertRaises(ValueError):
                    load_ai_config(self.config(), Path(root))


@unittest.skipUnless(importlib.util.find_spec("httpx"), "Install ai extras")
class ManagedServerTests(unittest.TestCase):
    def setUp(self):
        from marketing_web_analytics.ai import local_server
        self.module = local_server
        self.config = LocalLaunch("Ubuntu", "llama-server", None,
                                  "ggml-org/Qwen3.5-4B-GGUF:Q4_K_M", 16384, 99, 4, 600, 300)
        self.manager = local_server.ManagedLlama(self.config, "http://127.0.0.1:8080/v1", "qwen3.5-4b")
        self.addCleanup(self.manager.close)
        self.process = Mock()
        self.process.poll.return_value = None
        self.process.wait.return_value = 0

    def test_command_is_argv_and_explicitly_loopback(self):
        cmd = self.module.launch_command(self.config, "qwen3.5-4b", 8080)
        self.assertEqual(cmd[:5], ["wsl.exe", "--distribution", "Ubuntu", "--exec", "python3"])
        server_args = cmd[7:]  # skip the WSL Python supervisor's own -c
        for flag, value in (("--host", "127.0.0.1"), ("--port", "8080"),
                            ("-ngl", "99"), ("-np", "1"), ("-c", "16384")):
            self.assertEqual(server_args[server_args.index(flag) + 1], value)
        self.assertIn("--no-mmproj", cmd)
        self.assertNotIn("--api-key", cmd)

    def test_lazy_reuse_and_idle_stop(self):
        module = self.module
        with patch.object(module, "os") as platform:
            platform.name = "nt"
            with patch.object(module.subprocess, "Popen", return_value=self.process) as launch, patch.object(
                    self.manager, "_port_in_use", return_value=False), patch.object(
                    self.manager, "_ready", return_value=True), patch.object(module, "Timer") as timer:
                launch.assert_not_called()
                with self.manager.session() as key:
                    self.assertTrue(key)
                    self.assertNotIn(key, launch.call_args.args[0])
                    self.process.stdin.write.assert_called_once_with((key + "\n").encode("ascii"))
                    with self.manager.session() as second:
                        self.assertEqual(second, key)
                    timer.assert_not_called()
                timer.assert_called_once()
                first_generation = self.manager._generation
                with self.manager.session() as again:
                    self.assertEqual(again, key)
                    self.manager._idle(first_generation)
                    self.process.stdin.close.assert_not_called()
                launch.assert_called_once()
                self.manager._idle(self.manager._generation)
                self.process.stdin.close.assert_called_once()
                self.assertIsNone(self.manager._process)

    def test_slow_loopback_refusal_is_not_a_timeout(self) -> None:
        def connect(address: tuple[str, int], timeout: float) -> None:
            self.assertEqual(address, ("127.0.0.1", 8080))
            # Model the reported Windows behaviour without a wall-clock sleep.
            if timeout < 2.1:
                raise TimeoutError("synthetic slow refusal")
            raise ConnectionRefusedError("synthetic free port")

        with patch.object(self.module.socket, "create_connection", side_effect=connect) as probe:
            self.assertFalse(self.manager._port_in_use())
            probe.assert_called_once_with(("127.0.0.1", 8080), timeout=10.0)

    def test_port_probe_fails_closed(self) -> None:
        for error, detail in ((TimeoutError(), "timed out"),
                              (PermissionError(), "Unable to verify")):
            with self.subTest(error=type(error).__name__), patch.object(
                    self.module.socket, "create_connection", side_effect=error), patch.object(
                    self.module, "os") as platform, patch.object(
                    self.module.subprocess, "Popen") as launch:
                platform.name = "nt"
                with self.assertLogs("marketing_web_analytics.ai.local_server", level="WARNING"):
                    with self.assertRaisesRegex(self.module.LocalServerError, detail):
                        with self.manager.session():
                            self.fail("unexpected lease")
                launch.assert_not_called()

    def test_port_probe_respects_startup_deadline(self) -> None:
        with patch.object(self.module, "os") as platform, patch.object(
                self.module, "monotonic", side_effect=[100.0, 100.0, 102.0]), patch.object(
                self.manager, "_port_in_use", return_value=False) as probe, patch.object(
                self.module.subprocess, "Popen") as launch:
            platform.name = "nt"
            with self.assertRaisesRegex(self.module.LocalServerError, "deadline exhausted"):
                with self.manager.session(deadline=102.0):
                    self.fail("unexpected lease")
            probe.assert_called_once_with(2.0)
            launch.assert_not_called()

    def test_slow_readiness_probe_is_allowed(self) -> None:
        def ready(_key: str, timeout: float) -> bool:
            return timeout >= 2.1

        with patch.object(self.module, "os") as platform, patch.object(
                self.module.subprocess, "Popen", return_value=self.process), patch.object(
                self.manager, "_port_in_use", return_value=False), patch.object(
                self.manager, "_ready", side_effect=ready) as probe, patch.object(
                self.module, "Timer"):
            platform.name = "nt"
            with self.manager.session():
                self.assertEqual(probe.call_args.args[1], 5.0)
            probe.assert_called_once()

    def test_occupied_port_refuses_to_launch(self):
        with patch.object(self.module, "os") as platform, patch.object(
                self.manager, "_port_in_use", return_value=True), patch.object(
                self.module.subprocess, "Popen") as launch:
            platform.name = "nt"
            with self.assertRaises(self.module.LocalServerError):
                with self.manager.session():
                    self.fail("unexpected lease")
            launch.assert_not_called()

    def test_child_exit_is_cleaned_up(self):
        self.process.poll.return_value = 3
        with patch.object(self.module, "os") as platform, patch.object(
                self.manager, "_port_in_use", return_value=False), patch.object(
                self.module.subprocess, "Popen", return_value=self.process):
            platform.name = "nt"
            with self.assertRaises(self.module.LocalServerError):
                with self.manager.session():
                    self.fail("unexpected lease")
        self.process.stdin.close.assert_called_once()
        self.assertIsNone(self.manager._process)

    def test_shutdown_interrupts_startup_wait(self):
        def starting(_key, _timeout):
            self.manager._closing.set()
            return False

        with patch.object(self.module, "os") as platform, patch.object(
                self.manager, "_port_in_use", return_value=False), patch.object(
                self.module.subprocess, "Popen", return_value=self.process), patch.object(
                self.manager, "_ready", side_effect=starting):
            platform.name = "nt"
            with self.assertRaisesRegex(self.module.LocalServerError, "shutdown"):
                with self.manager.session():
                    self.fail("unexpected lease")
        self.process.stdin.close.assert_called_once()
        self.assertIsNone(self.manager._process)
