"""Offline configuration presets, existing data reuse and secret separation."""
import os
import shutil
import tempfile
import tomllib
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.ai.config import load_ai_config
from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay
from marketing_web_analytics.scope import Scope
from marketing_web_analytics.workspace import load_secrets, load_workspace
from scripts.setup_workspace import prepare

TEMPLATE = Path(__file__).resolve().parents[1] / "config.workspace.example.toml"


class SetupTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        shutil.copyfile(TEMPLATE, self.root / TEMPLATE.name)

    def test_complete_template_has_verified_budget_and_both_profiles(self) -> None:
        raw = tomllib.loads(TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(raw["ai"]["monthly_budget_nanos"], 5_000_000_000)
        self.assertEqual(raw["ai"]["openai"]["classification_batch_size"], 24)
        self.assertEqual(raw["ai"]["openai"]["cached_input_rate"], 10)
        self.assertEqual(raw["ai"]["llama_cpp"]["model"], "qwen3.5-4b")
        self.assertEqual(raw["ai"]["llama_cpp"]["max_output_tokens"], 4096)
        self.assertFalse(raw["acquisition"]["enabled"])
        self.assertNotIn("launch", raw["ai"]["llama_cpp"])

    def test_offline_needs_no_secrets_or_ai(self) -> None:
        path, created = prepare(self.root, mode="offline", site_id="alpha",
                                url="https://example.com/")
        raw = load_workspace(path).raw
        self.assertFalse(created)
        self.assertFalse((self.root / ".env").exists())
        self.assertNotIn("secrets", raw)
        self.assertNotIn("ai", raw)
        self.assertNotIn("search_console", raw)
        self.assertFalse(raw["acquisition"]["enabled"])

    def test_site_presets_and_existing_graph(self) -> None:
        folder = self.root / "data/alpha"
        folder.mkdir(parents=True)
        seed = "https://example.com/"
        scope = Scope(exclude_paths=("/private",))
        graph = build_graph(seed, "test-graph", (Page(seed, 200),), ())
        graph["crawl"] = {"scope": {key: list(value) for key, value in vars(scope).items()}}
        write_snapshot(folder / "graph.json", graph)
        property_id = "sc-domain:example.com"
        store_day(folder / "analytics.sqlite",
                  SearchDay(property_id, date(2026, 11, 1), (), 1, "visible_exhausted"))
        before = (folder / "graph.json").read_bytes()
        path, created = prepare(self.root, mode="sites", site_id="alpha",
                                managed_wsl=True)
        self.assertTrue(created)
        workspace = load_workspace(path)
        self.assertEqual(workspace.sites[0].crawl.scope, scope)
        self.assertEqual(workspace.sites[0].property, property_id)
        self.assertEqual(workspace.server_config()["datasets"][0]["graph"], "alpha/graph.json")
        self.assertEqual((folder / "graph.json").read_bytes(), before)
        self.assertTrue(workspace.raw["acquisition"]["enabled"])
        workspace.initialize()
        env_file = self.root / ".env"
        old = env_file.read_bytes()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "synthetic"}, clear=True):
            with load_secrets(env_file):
                self.assertNotIn("MWA_SITE_API_TOKEN", os.environ)
                ai = load_ai_config(workspace.raw["ai"], self.root)
                self.assertEqual(ai.monthly_limit, 5_000_000_000)
                self.assertEqual(ai.profiles[1].launch.context_size, 16384)
                password = os.environ["MWA_OPERATOR_PASSWORD"]
            with load_secrets(env_file, keys=frozenset({"MWA_OPERATOR_PASSWORD", "MWA_SITE_API_TOKEN"})):
                self.assertNotEqual(os.environ["MWA_SITE_API_TOKEN"], password)
            self.assertNotIn("MWA_SITE_API_TOKEN", os.environ)
        with self.assertRaises(ValueError):
            prepare(self.root, mode="local", site_id="alpha")
        self.assertEqual(env_file.read_bytes(), old)

    def test_local_only_preserves_existing_env(self) -> None:
        env = self.root / ".env"
        env.write_text("MWA_OPERATOR_PASSWORD=" + "a" * 32, encoding="utf-8")
        path, created = prepare(self.root, mode="local", site_id="alpha",
                                url="https://example.com/", providers="local")
        self.assertFalse(created)
        self.assertEqual(env.read_text(encoding="utf-8"), "MWA_OPERATOR_PASSWORD=" + "a" * 32)
        ai = load_workspace(path).raw["ai"]
        self.assertEqual(ai["monthly_budget_nanos"], 0)
        self.assertNotIn("openai", ai)
        self.assertIn("llama_cpp", ai)

    def test_gateway_reads_only_its_secrets(self) -> None:
        env = self.root / ".env"
        env.write_text("MWA_OPERATOR_PASSWORD=" + "a" * 32 + "\n"
                       "MWA_SITE_API_TOKEN=" + "b" * 43 + "\n"
                       "OPENAI_API_KEY=REPLACE_WITH_YOUR_API_KEY\n", encoding="utf-8")
        with patch.dict(os.environ, {}, clear=True):
            with load_secrets(env, keys=frozenset({"MWA_OPERATOR_PASSWORD", "MWA_SITE_API_TOKEN"})):
                self.assertNotIn("OPENAI_API_KEY", os.environ)
                self.assertEqual(os.environ["MWA_SITE_API_TOKEN"], "b" * 43)
            self.assertFalse(os.environ)


if __name__ == "__main__":
    unittest.main()
