"""Synthetic desktop contracts; no display, models, real websites or credentials."""

import base64
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from marketing_web_analytics.desktop import (
    _desktop_crawl_config,
    _desktop_distribution_gate,
    _desktop_distribution_state,
    _read_confined_text,
    _validated_https_policy_url,
    collect_search_console,
    crawl_site,
    create_desktop_demo,
    dataset_from_folder,
    launch,
)
from marketing_web_analytics.transport import http_worker_command


class DesktopCoreTests(unittest.TestCase):
    def test_policy_url_validation_rejects_ambiguous_https_values(self) -> None:
        invalid_urls = (
            "http://privacy.example/policy",
            "https:privacy.example",
            "https://@privacy.example/policy",
            "https://user@privacy.example/policy",
            "https://privacy.example\\@evil.example/policy",
            "https://privacy.example/policy with space",
            "https://privacy.example/line\nfeed",
            "https://privacy.example/\x7fpath",
            "https://bad_.example/policy",
            "https://privacy.example:invalid/policy",
            "https://privacy.example:65536/policy",
        )
        for value in invalid_urls:
            with self.subTest(value=value):
                self.assertIsNone(_validated_https_policy_url(value))
        self.assertEqual(
            _validated_https_policy_url("https://privacy.example/legal/privacy"),
            "https://privacy.example/legal/privacy",
        )
        self.assertIsNone(_validated_https_policy_url(None))

    def test_source_preview_never_passes_distribution_gate(self) -> None:
        with patch.dict(
            os.environ,
            {"MWA_PRIVACY_POLICY_URL": "https://privacy.example/policy"},
            clear=True,
        ), patch.object(sys, "frozen", False, create=True):
            state = _desktop_distribution_state()
            ready, missing = _desktop_distribution_gate()
        self.assertFalse(state.frozen)
        self.assertEqual(state.policy_url, "https://privacy.example/policy")
        self.assertIsNotNone(state.notices_text)
        self.assertFalse(ready)
        self.assertEqual(missing, ("source_preview_is_not_store_readiness",))

    def test_frozen_metadata_uses_only_exe_root_and_fixed_notice_index(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            exe_root = root / "app"
            meipass = root / "pyinstaller-temp"
            cwd_root = root / "cwd"
            data_root = root / "data"
            for directory in (exe_root, meipass, cwd_root, data_root):
                directory.mkdir()
            executable = exe_root / "MarketingWebAnalytics.exe"
            executable.write_bytes(b"synthetic executable path marker")
            source_notice = "A short source preview notice."
            (meipass / "THIRD_PARTY_NOTICES.md").write_text(source_notice, encoding="utf-8")
            (cwd_root / "THIRD_PARTY_NOTICES_AND_SOURCE_ACCESS.txt").write_text(
                "cwd notice must not be used", encoding="utf-8"
            )
            (data_root / "THIRD_PARTY_NOTICES_AND_SOURCE_ACCESS.txt").write_text(
                "data notice must not be used", encoding="utf-8"
            )

            with (
                patch.dict(
                    os.environ,
                    {
                        "MWA_PRIVACY_POLICY_URL": "https://environment.example/policy",
                        "MWA_THIRD_PARTY_NOTICES_PATH": "THIRD_PARTY_NOTICES.md",
                    },
                    clear=True,
                ),
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "_MEIPASS", str(meipass), create=True),
                patch.object(sys, "executable", str(executable)),
                patch("pathlib.Path.cwd", return_value=cwd_root),
            ):
                state = _desktop_distribution_state()
                self.assertIsNone(state.policy_url)
                self.assertIsNone(state.notices_text)
                self.assertCountEqual(
                    state.issues,
                    ("missing_or_invalid_metadata", "missing_or_invalid_notices"),
                )
                ready, _ = _desktop_distribution_gate()
                self.assertFalse(ready)

                metadata_path = exe_root / "mwa-distribution-metadata.json"
                metadata_path.write_text(
                    json.dumps(
                        {
                            "schema": "mwa-distribution-metadata/v1",
                            "privacy_policy_url": "https://approved.example/privacy",
                        }
                    ),
                    encoding="utf-8",
                )
                fixed_notice = exe_root / "THIRD_PARTY_NOTICES_AND_SOURCE_ACCESS.txt"
                fixed_notice.write_text("Full indexed notices, synthetic.", encoding="utf-8")
                state = _desktop_distribution_state()
                self.assertEqual(_desktop_distribution_gate(), (True, ()))

            self.assertTrue(state.frozen)
            self.assertEqual(state.policy_url, "https://approved.example/privacy")
            self.assertEqual(state.notices_text, "Full indexed notices, synthetic.")
            self.assertEqual(state.issues, ())

    def test_frozen_metadata_schema_and_invalid_urls_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            exe_root = Path(temporary)
            executable = exe_root / "MarketingWebAnalytics.exe"
            executable.write_bytes(b"synthetic executable path marker")
            metadata_path = exe_root / "mwa-distribution-metadata.json"
            notice_path = exe_root / "THIRD_PARTY_NOTICES_AND_SOURCE_ACCESS.txt"
            notice_path.write_text("Full indexed notices, synthetic.", encoding="utf-8")
            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "_MEIPASS", str(exe_root / "ignored-meipass"), create=True),
                patch.object(sys, "executable", str(executable)),
            ):
                for url in (
                    "https://@privacy.example/policy",
                    "https://privacy.example\\@evil.example/policy",
                    "https://privacy.example/policy\x7f",
                    "https://privacy.example/policy with space",
                ):
                    with self.subTest(url=url):
                        metadata_path.write_text(
                            json.dumps(
                                {
                                    "schema": "mwa-distribution-metadata/v1",
                                    "privacy_policy_url": url,
                                }
                            ),
                            encoding="utf-8",
                        )
                        state = _desktop_distribution_state()
                        self.assertIsNone(state.policy_url)
                        self.assertIn("missing_or_invalid_metadata", state.issues)

                invalid_documents = (
                    "not-json",
                    json.dumps(
                        {
                            "schema": "mwa-distribution-metadata/v1",
                            "privacy_policy_url": "https://privacy.example/policy",
                            "notices_path": "../outside.txt",
                        }
                    ),
                    (
                        '{"schema":"mwa-distribution-metadata/v1","schema":"other",'
                        + '"privacy_policy_url":"https://privacy.example/policy"}'
                    ),
                )
                for document in invalid_documents:
                    metadata_path.write_text(document, encoding="utf-8")
                    self.assertIsNone(_desktop_distribution_state().policy_url)
                metadata_path.write_bytes(b" " * (16 * 1024 + 1))
                self.assertIsNone(_desktop_distribution_state().policy_url)

    def test_confined_notice_reader_rejects_escape_oversize_and_invalid_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "app"
            outside = Path(temporary) / "outside.txt"
            root.mkdir()
            outside.write_text("outside", encoding="utf-8")
            original_resolve = Path.resolve
            escaped_candidate = root / "fixed.txt"

            def resolve_outside(path: Path, strict: bool = False) -> Path:
                if path == escaped_candidate:
                    return original_resolve(outside, strict=True)
                return original_resolve(path, strict=strict)

            with patch.object(Path, "resolve", new=resolve_outside):
                self.assertIsNone(_read_confined_text(root, "fixed.txt", 100))
            self.assertIsNone(_read_confined_text(root, "../outside.txt", 100))

            oversized = root / "oversized.txt"
            oversized.write_bytes(b"x" * 101)
            self.assertIsNone(_read_confined_text(root, "oversized.txt", 100))
            invalid_utf8 = root / "invalid.txt"
            invalid_utf8.write_bytes(b"\xff")
            self.assertIsNone(_read_confined_text(root, "invalid.txt", 100))

    def test_launch_privacy_and_notices_are_visible_before_actions_and_click_only(self) -> None:
        buttons: list[Mock] = []
        labels: list[dict[str, object]] = []

        def button_factory(*_args: object, **options: object) -> Mock:
            button = Mock()
            button.options = options

            def record_grid(**grid_options: object) -> None:
                button.grid_options = grid_options

            button.grid.side_effect = record_grid
            button.invoke = Mock(side_effect=options["command"])
            buttons.append(button)
            return button

        def label_factory(*_args: object, **options: object) -> Mock:
            labels.append(options)
            return Mock()

        root = Mock()
        tkinter = types.ModuleType("tkinter")
        tkinter.Tk = Mock(return_value=root)
        tkinter.StringVar = Mock(return_value=Mock())
        tkinter.Toplevel = Mock()
        tkinter.Text = Mock()
        tkinter.filedialog = types.SimpleNamespace()
        tkinter.messagebox = types.SimpleNamespace(showinfo=Mock(), showwarning=Mock())
        tkinter.simpledialog = types.SimpleNamespace()
        tkinter.ttk = types.SimpleNamespace(
            Frame=Mock(return_value=Mock()),
            Label=Mock(side_effect=label_factory),
            Button=Mock(side_effect=button_factory),
            Scrollbar=Mock(return_value=Mock()),
        )

        with (
            patch.dict(os.environ, {"MWA_PRIVACY_POLICY_URL": "https://privacy.example/policy"}, clear=True),
            patch.dict(sys.modules, {"tkinter": tkinter}),
            patch("webbrowser.open", return_value=True) as open_browser,
            patch("marketing_web_analytics.desktop._read_confined_text", wraps=_read_confined_text) as read_text,
        ):
            launch()
            open_browser.assert_not_called()
            self.assertEqual(read_text.call_count, 1)
            self.assertIn("Source preview. Store distribution readiness is not evaluated in source mode.",
                          [label.get("text") for label in labels])
            by_label = {str(button.options["text"]): button for button in buttons}
            privacy = by_label["Privacy policy"]
            notices = by_label["Third-party notices"]
            self.assertEqual(privacy.grid_options["row"], 3)
            self.assertEqual(notices.grid_options["row"], 3)
            action_rows = {
                label: by_label[label].grid_options["row"]
                for label in (
                    "Create offline demo",
                    "Open local dataset",
                    "Crawl authorized website",
                    "Collect Search Console",
                )
            }
            self.assertEqual(action_rows, {
                "Create offline demo": 4,
                "Open local dataset": 5,
                "Crawl authorized website": 6,
                "Collect Search Console": 7,
            })
            privacy.invoke()
            open_browser.assert_called_once_with("https://privacy.example/policy", new=2)
            notices.invoke()
            tkinter.Text.return_value.insert.assert_called_once()
            self.assertEqual(read_text.call_count, 1)

            buttons.clear()
            with tempfile.TemporaryDirectory() as temporary:
                frozen_root = Path(temporary)
                executable = frozen_root / "MarketingWebAnalytics.exe"
                executable.write_bytes(b"synthetic executable path marker")
                (frozen_root / "mwa-distribution-metadata.json").write_text(
                    json.dumps(
                        {
                            "schema": "mwa-distribution-metadata/v1",
                            "privacy_policy_url": "https://approved.example/privacy",
                        }
                    ),
                    encoding="utf-8",
                )
                with (
                    patch.dict(os.environ, {}, clear=True),
                    patch.object(sys, "frozen", True, create=True),
                    patch.object(sys, "executable", str(executable)),
                ):
                    launch()
                self.assertTrue(
                    any(
                        str(label.get("text", "")).startswith(
                            "Distribution metadata is present, but the fixed third-party notices resource is missing or invalid."
                        )
                        for label in labels
                    )
                )

            buttons.clear()
            with patch.dict(
                os.environ,
                {
                    "MWA_THIRD_PARTY_NOTICES_PATH": "../missing-notices.md",
                },
                clear=True,
            ):
                launch()
            by_label = {str(button.options["text"]): button for button in buttons}
            by_label["Privacy policy (not configured)"].invoke()
            by_label["Third-party notices (unavailable)"].invoke()
            tkinter.messagebox.showinfo.assert_called_once()
            tkinter.messagebox.showwarning.assert_called_once()
            open_browser.assert_called_once()

    def test_crawl_requires_explicit_authorization_and_https(self) -> None:
        invalid = (
            "", "http://example.com/", "ftp://example.com/", "https:example.com",
            "//example.com", "/example.com", "user:pass@example.com", "example.com:444",
            "https://user:pass@example.com/", "127.0.0.1", "localhost",
            "example.com/login", "example.com/?utm_source=test", "example.com/a b",
            "example.com\\\\other.example", "example.com@other.example", "https:///example.com",
        )
        with tempfile.TemporaryDirectory() as temporary, patch(
            "marketing_web_analytics.cli.run_crawl"
        ) as run, patch("socket.getaddrinfo") as resolve:
            root = Path(temporary) / "absent"
            for url, authorized in [("https://example.com/", False), ("example.com", False),
                                    *((value, True) for value in invalid)]:
                with self.subTest(url=url, authorized=authorized):
                    with self.assertRaises(ValueError):
                        crawl_site(url, root, authorized=authorized, cancel=Event())
                    self.assertFalse(root.exists())
            for url in invalid:
                with self.subTest(preflight=url), self.assertRaises(ValueError):
                    _desktop_crawl_config(url, root)
            run.assert_not_called()
            resolve.assert_not_called()
            self.assertFalse(root.exists())

    def test_crawl_preflight_normalizes_bare_domain_without_network_or_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch("socket.getaddrinfo") as resolve:
            root = Path(temporary) / "absent"
            for value, expected in (
                ("example.com", "https://example.com/"),
                ("  WWW.Example.com  ", "https://www.example.com/"),
                ("example.com:443/docs?page=2", "https://example.com/docs?page=2"),
                ("example.com?next=https://other.example/", "https://example.com/?next=https://other.example/"),
                ("HTTPS://Example.com/docs?page=2", "https://example.com/docs?page=2"),
            ):
                with self.subTest(value=value):
                    config = _desktop_crawl_config(value, root)
                    self.assertEqual(config.start_url, expected)
                    self.assertEqual(config.scope.additional_hosts, ())
                    self.assertEqual(config.scope.policy(config.start_url).allowed_hosts,
                                     frozenset((config.allowed_host,)))
                    self.assertFalse(root.exists())
            resolve.assert_not_called()

    def test_crawl_uses_existing_crawler_without_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch(
            "marketing_web_analytics.cli.run_crawl", return_value=1
        ) as run:
            root = Path(temporary)
            before = root / "existing.txt"
            before.write_text("keep", encoding="utf-8")
            cancel = Event()
            outputs = []
            for value in ("example.com/docs?page=2", "https://example.com/docs?page=2"):
                with self.subTest(value=value):
                    output, code = crawl_site(value, root, authorized=True, cancel=cancel)
                    config = run.call_args.args[0]
                    self.assertEqual(config.start_url, "https://example.com/docs?page=2")
                    self.assertEqual(config.output_directory, output)
                    self.assertEqual(config.limits.download_delay, 1.0)
                    self.assertTrue(config.limits.respect_robots_txt)
                    self.assertIn("/login", config.scope.exclude_paths)
                    self.assertIn("utm_source", config.scope.exclude_query_parameters)
                    self.assertEqual(run.call_args.args[1], cancel)
                    self.assertTrue(run.call_args.kwargs["publish_current"])
                    self.assertEqual(code, 1)
                    self.assertEqual(before.read_text(encoding="utf-8"), "keep")
                    self.assertTrue(output.is_dir())
                    self.assertEqual(output.parent, root)
                    outputs.append(output)
            self.assertNotEqual(*outputs)
            self.assertEqual(run.call_count, 2)
            cancel.set()
            output, code = crawl_site("example.com", root, authorized=True, cancel=cancel)
            self.assertEqual(code, 130)
            self.assertFalse(output.exists())
            self.assertEqual(run.call_count, 2)

    def test_demo_isolated_and_fresh(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = create_desktop_demo(root)
            original = (first / "graph.json").read_bytes()
            second = create_desktop_demo(root)
            self.assertNotEqual(first, second)
            self.assertEqual((first / "graph.json").read_bytes(), original)
            self.assertTrue((second / "analytics.sqlite").is_file())

    def test_http_worker_route_and_source_worker(self) -> None:
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(http_worker_command(), [sys.executable, "-m", "marketing_web_analytics._http_worker"])
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(http_worker_command(), [sys.executable, "--mwa-http-worker"])
        # Reject a prohibited literal-IP seed before any DNS or HTTP call.
        payload = json.dumps({"seed": "https://127.0.0.1/", "url": "https://127.0.0.1/"})
        completed = subprocess.run([sys.executable, "-m", "marketing_web_analytics.desktop",
                                    "--mwa-http-worker"], input=payload, text=True, capture_output=True,
                                   timeout=15, check=True)
        self.assertEqual(json.loads(completed.stdout), {"error": "policy"})

    def test_collection_only_user_owned_desktop_and_matching_property(self) -> None:
        start, end = date(2026, 11, 1), date(2026, 11, 2)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            demo = create_desktop_demo(root)
            creds = root / "fixture.json"
            creds.write_text(json.dumps({"installed": {"client_id": "synthetic-client",
                "client_secret": "synthetic-secret", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token"}}), encoding="utf-8")
            cancel = Event()
            before = (demo / "analytics.sqlite").read_bytes()
            with patch("marketing_web_analytics.gsc_process.run_worker", return_value=0) as run:
                for prop, auth in (("sc-domain:example.com", False), ("sc-domain:other.example", True),
                                   ("https://example.com.evil.example/", True), ("https://example.com/", True)):
                    with self.assertRaises(ValueError):
                        collect_search_console(demo, creds, prop, start, end, authorized=auth, cancel=cancel)
                self.assertFalse(run.called)
                self.assertEqual(collect_search_console(demo, creds, "sc-domain:example.com", start, end,
                                                       authorized=True, cancel=cancel), 0)
                args = run.call_args.args[0]
                self.assertIn("--confirm-authorized", args)
                self.assertIn("--resume", args)
                self.assertEqual(Path(args[args.index("--client-secrets") + 1]), creds.resolve())
                self.assertNotIn("synthetic-secret", args)
                self.assertIs(run.call_args.kwargs["cancel"], cancel)
                self.assertEqual((demo / "analytics.sqlite").read_bytes(), before)
                cancel.set()
                self.assertEqual(collect_search_console(demo, creds, "sc-domain:example.com", start, end,
                                                       authorized=True, cancel=cancel), 130)
                self.assertEqual(run.call_count, 1)

    def test_gsc_frozen_worker_route_and_completed_resume(self) -> None:
        from marketing_web_analytics.gsc_process import (
            gsc_worker_command,
            wait_for_worker,
        )
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(gsc_worker_command(["collect-gsc"]),
                             [sys.executable, "-m", "marketing_web_analytics._gsc_worker", "collect-gsc"])
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(gsc_worker_command(["collect-gsc"]), [sys.executable, "--mwa-gsc-worker", "collect-gsc"])
        with tempfile.TemporaryDirectory() as temporary:
            demo = create_desktop_demo(Path(temporary))
            db = demo / "analytics.sqlite"
            previous = db.read_bytes()
            # Completed dates must never require credentials or Google connectivity.
            subprocess.run([sys.executable, "-m", "marketing_web_analytics.desktop", "--mwa-gsc-worker",
                            "collect-gsc", "--client-secrets", str(demo / "never-created.json"),
                            "--database", str(db), "--property", "sc-domain:example.com", "--start", "2026-11-01",
                            "--end", "2026-11-02", "--confirm-authorized", "--resume"], check=True, timeout=15)
            self.assertEqual(db.read_bytes(), previous)
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"]) as child:
            cancel = Event()
            cancel.set()
            self.assertEqual(wait_for_worker(child, cancel=cancel), 130)
            self.assertIsNotNone(child.poll())


@unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("uvicorn"),
                     "optional server dependencies not installed")
class DesktopPanelTests(unittest.TestCase):
    def test_authenticated_loopback_panel_no_models_and_restart(self) -> None:
        from marketing_web_analytics.desktop import LocalServer

        with tempfile.TemporaryDirectory() as temporary:
            folder = create_desktop_demo(Path(temporary))
            graph = folder / "graph.json"
            db = folder / "analytics.sqlite"
            before = graph.read_bytes(), db.read_bytes()
            dataset = dataset_from_folder(folder)
            self.assertEqual(dataset.property, "sc-domain:example.com")
            opener = build_opener(ProxyHandler({}))
            with patch.dict(os.environ, {"OPENAI_API_KEY": "unused-synthetic", "MWA_OPERATOR_PASSWORD": "ignored"}):
                server = LocalServer(dataset)
                password = server.password
                address = server.address
                try:
                    self.assertTrue(address.startswith("http://127.0.0.1:"))
                    self.assertTrue(server.running)
                    self.assertNotEqual(password, "ignored")
                    with self.assertRaises(HTTPError) as unused:
                        opener.open(address, timeout=5)
                    self.assertEqual(unused.exception.code, 401)
                    unused.exception.close()
                    auth = "Basic " + base64.b64encode(f"operator:{password}".encode()).decode()
                    for endpoint in ("", "assets/viewer.js", "api/v1/sites", "api/v1/sites/local/graph"):
                        with opener.open(Request(address + endpoint, headers={"Authorization": auth}), timeout=5) as response:
                            self.assertEqual(response.status, 200)
                            self.assertTrue(response.read())
                    with opener.open(Request(address + "api/v1/analysis/config", headers={"Authorization": auth}), timeout=5) as response:
                        self.assertEqual(json.load(response), {"enabled": False})
                    with self.assertRaises(HTTPError) as denied:
                        opener.open(Request(address, headers={"Authorization": auth, "Host": "not-local.example"}), timeout=5)
                    self.assertEqual(denied.exception.code, 400)
                    denied.exception.close()
                finally:
                    server.stop()
                self.assertFalse(server.running)
                second = LocalServer(dataset)
                try:
                    self.assertNotEqual(second.password, password)
                finally:
                    second.stop()
            self.assertEqual((graph.read_bytes(), db.read_bytes()), before)

    def test_graph_only_folder(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            demo = create_desktop_demo(Path(temporary))
            (demo / "analytics.sqlite").unlink()
            dataset = dataset_from_folder(demo)
            self.assertIsNone(dataset.database)
            self.assertIsNone(dataset.property)


if __name__ == "__main__":
    unittest.main()
