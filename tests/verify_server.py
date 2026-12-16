"""Run real Chromium against a loopback synthetic service, with mocked inference."""

import socket
import subprocess
import tempfile
import threading
import time
from base64 import b64encode
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn
from browser_paths import find_chromium
from history_fixture import create_history

from marketing_web_analytics.ai.agent import LocalPlanStep
from marketing_web_analytics.ai.chat import ChatPlan
from marketing_web_analytics.ai.config import AIConfig, Profile
from marketing_web_analytics.ai.providers import Usage
from marketing_web_analytics.ai.usage import Rates
from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.server.app import create_app
from marketing_web_analytics.server.settings import Dataset, Settings


def main() -> None:
    browser = find_chromium()
    if not browser:
        raise RuntimeError("Chromium required")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        demo = root / "demo"
        create_demo(demo)
        dataset = Dataset("demo", "Demo", demo / "graph.json",
                          demo / "analytics.sqlite", "sc-domain:example.com")
        history_db = root / "history.sqlite"
        create_history(history_db, rows_per_day=101)
        history = Dataset("history", "History", demo / "graph.json",
                          history_db, "sc-domain:example.com")
        base_url = "https://example.com/"
        suffixes = ("", "blog/a", "blog/b", "services", "services/x", "technologies")
        hierarchy_graph = root / "hierarchy.json"
        write_snapshot(hierarchy_graph, build_graph(
            base_url, "synthetic-hierarchy",
            [Page(base_url + suffix, 200, suffix or "Home") for suffix in suffixes],
            [(base_url + a, base_url + b) for a, b in (
                ("", "blog/a"), ("blog/a", "blog/b"), ("blog/b", "services"),
                ("blog/a", "services/x"), ("services/x", "blog/a"), ("technologies", "services"),
            )],
        ))
        hierarchy = Dataset("hierarchy", "Hierarchy", hierarchy_graph, None, None)
        redirect_graph = root / "redirects.json"
        redirect_snapshot = build_graph(
            base_url, "synthetic-redirects",
            [Page(base_url + suffix, status, suffix or "Home") for suffix, status in (
                ("", 200), ("live-alias", 301), ("live-mid", 302), ("live", 200),
                ("dead-alias", 301), ("dead-mid", 308), ("dead", 404),
                ("unknown-target", 301), ("standalone", 200), ("unresolved", 302),
            )],
            [(base_url, base_url + "live-alias"), (base_url + "live", base_url),
             (base_url + "standalone", base_url + "standalone")],
        )
        redirect_snapshot["crawl"] = {"acquisitions": [{"redirects": [
            {"source": base_url + a, "target": base_url + b if b else None, "status": status}
            for a, b, status in (
                ("live-alias", "live-mid", 301), ("live-mid", "live", 302),
                ("dead-alias", "dead-mid", 301), ("dead-mid", "dead", 308),
                ("unknown-target", "not-in-snapshot", 301), ("unresolved", None, 302),
            )
        ]}]}
        write_snapshot(redirect_graph, redirect_snapshot)
        redirects = Dataset("redirects", "Redirects", redirect_graph, None, None)
        ai = AIConfig(root, (
            Profile("llama_cpp", "synthetic-model", "test", "http://127.0.0.1:8080/v1", ""),
            Profile("openai", "synthetic-cloud", "test", "https://api.openai.com/v1",
                    "synthetic-key", rates=Rates(100, 500)),
        ), 0, 0, False)
        taxonomy = root / "taxonomy.toml"
        taxonomy.write_text('version="browser"\n[[categories]]\nid="product"\ndimension="topic"\n'
                            'label="Product"\naliases=["product"]\n', encoding="utf-8")
        settings = Settings((dataset, history, hierarchy, redirects), ("127.0.0.1",), "operator", "x" * 24, ai,
                            taxonomy, root, compositional_chat=True)
        app = create_app(settings)
        plan = ChatPlan(operation="metrics", group="query", sort="clicks",
                        page=None, query=None, limit=10)
        agent_steps = iter([
            {"tool":"metrics","group":"query","sort":"clicks","page":None,"query":None,"limit":10},
            {"tool":"chart","source":"r2","kind":"bar","x":"key","y":["clicks"],"title":"Clicks"},
            {"tool":"finish","blocks":[{"type":"markdown","content":r"CTR: $\frac{C}{I}$"},
                                       {"type":"result","ref":"r3"},{"type":"result","ref":"r2"}]},
        ])
        basic_context = []
        history_context = []

        def generate_step(model, request):
            if request.data.get("question") == "Top queries by clicks":
                # Give the real browser time to observe the optional progress read.
                time.sleep(2.5)
            if request.name == "compositional_plan":
                if request.data.get("question") != "Rank pages by clicks" or set(request.data) != {
                        "question", "start", "end", "previous_period_allowed"}:
                    raise RuntimeError("Unexpected compositional inference context")
                return request.schema.model_validate({
                    "mode": "selected", "plan": {
                        "operation": "rank", "entity": "page", "metric": "clicks",
                        "limit": 1, "offset": 0, "query_categories_all": [],
                        "any_of": [{"url_all": [], "url_none": [], "exact_keys": None,
                                    "exclude_keys": [], "min_clicks": None, "max_clicks": None,
                                    "min_impressions": None, "categories_all": []}],
                    }, "change_direction": None, "anomaly_limit": None, "anomaly_offset": 0,
                }), Usage(10, 5)
            if request.name == "chat_agent":
                if request.schema is LocalPlanStep:
                    if request.data["question"].startswith("Total "):
                        history_context.append(request.data)
                        return LocalPlanStep.model_validate({"step":{"tool":"site_totals","page":None,"query":None},
                            "presentation":"table","language":"en"}), Usage(10,5)
                    return LocalPlanStep.model_validate({"step":{"tool":"advanced"},
                        "presentation":"auto","language":"en"}), Usage(10,5)
                return request.schema.model_validate({"step":next(agent_steps)}), Usage(10,5)
            basic_context.append(request.data)
            return plan, Usage(10,5)

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
            with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                       side_effect=generate_step) as generate:
                thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
                thread.start()
                try:
                    for _ in range(100):
                        if server.started:
                            break
                        time.sleep(.05)
                    if not server.started:
                        raise RuntimeError("Synthetic server did not start")
                    url = f"http://127.0.0.1:{port}/"
                    req = Request(url, headers={"Authorization": "Basic " +
                                  b64encode(b"operator:" + b"x" * 24).decode()})
                    try:
                        with urlopen(req, timeout=5) as response:
                            if b'id="analysis-chat"' not in response.read():
                                raise RuntimeError("Served viewer missing chat panel")
                    except HTTPError as exc:
                        raise RuntimeError(f"Viewer HTTP {exc.code}: {exc.read().decode()}") from exc
                    subprocess.run(["node", str(Path(__file__).with_name("verify_server.mjs")),
                                    browser, f"http://127.0.0.1:{port}/", str(root)],
                                   timeout=60, check=True)
                    if generate.call_count != 11:
                        raise RuntimeError("Expected ten legacy and one compositional inference")
                    if (len(history_context) != 3 or history_context[1]["start"] != "2024-01-01"
                            or history_context[1]["history"][0]["start"] != history_context[0]["start"]
                            or history_context[2]["history"] or history_context[2]["start"] != "2024-01-01"):
                        raise RuntimeError("Local planner must receive new full-history dates and separate histories")
                    history_turn = basic_context[1].get("history", [])
                    if (len(history_turn) != 1 or history_turn[0].get("start") != "2026-11-02"
                            or basic_context[1]["start"] != "2026-11-01"):
                        raise RuntimeError("Follow-up must distinguish historical and current dates")
                    if basic_context[2].get("history") or basic_context[2]["end"] != "2026-11-01":
                        raise RuntimeError("Third chat must have independent history and selected dates")
                finally:
                    server.should_exit = True
                    thread.join(timeout=10)


if __name__ == "__main__":
    main()
