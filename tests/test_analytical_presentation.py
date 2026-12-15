"""Independent presentation contracts; no provider, network or private data."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.server.analytical_plan import compile_plan, parse_plan
from marketing_web_analytics.server.analytical_presentation import render_result
from marketing_web_analytics.server.analytical_state import AnalyticalSession
from marketing_web_analytics.server.settings import Dataset
from marketing_web_analytics.server.temporal_analytics import DateInterval, compare_intervals

ROOT = "https://example.com/"
PROP = "sc-domain:example.com"
FIRST = date(2026, 1, 1)
THIRD = date(2026, 1, 3)


class PresentationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.dataset = Dataset("demo", "Demo", root / "graph.json", root / "analytics.sqlite", PROP)
        rows = [SearchRow(ROOT + f"item-{i:02}", f"q{i:02}", 0, 10, 4) for i in range(60)]
        rows.extend((
            SearchRow(ROOT + "item-00", "shared", 3, 10, 6),
            SearchRow(ROOT, "home", 100, 1000, 1),
        ))
        store_day(self.dataset.database, SearchDay(PROP, FIRST, tuple(rows), 1, "visible_exhausted"))
        store_day(self.dataset.database, SearchDay(PROP, THIRD, (
            SearchRow(ROOT + "item-00", "shared", 7, 20, 2),
            SearchRow(ROOT + "item-01", "q01", 0, 5, 3),
            SearchRow(ROOT, "home", 500, 1000, 1),
        ), 1, "visible_exhausted"))
        graph = build_graph(ROOT, "presentation-fixture", [
            Page(ROOT, 200), Page(ROOT + "old", 301), Page(ROOT + "gone", 404),
        ], [(ROOT, ROOT + "old"), (ROOT, ROOT + "gone")])
        write_snapshot(self.dataset.graph, graph)

    def execute(self, payload: dict, *, mode: str = "raw") -> dict:
        return compile_plan(parse_plan(payload)).execute(
            self.dataset, FIRST, THIRD, identity_mode=mode,
        )

    def test_count_is_not_table_length_and_rejects_factual_hint(self) -> None:
        result = self.execute({
            "operation": "count", "entity": "page",
            "any_of": [{"url_all": ["item-"], "max_clicks": 0}],
        })
        view = render_result(result, hint={"text": "No hay páginas. El total es 999."})
        self.assertEqual(view["hint_status"], "rejected")
        self.assertIn("páginas observadas: 59", view["text"])
        self.assertEqual(view["summary"]["value"], 59)
        self.assertIn("Periodo: 2026-01-01 / 2026-01-03 (2/3 días recogidos).", view["text"])
        self.assertTrue(any("Cobertura visible incompleta" in line for line in view["text"]))
        self.assertIsNone(view["table"])
        self.assertIsNone(view["chart"])
        self.assertNotIn("999", str(view))

    def test_rank_window_table_chart_and_highlight_are_same_evidence(self) -> None:
        result = self.execute({
            "operation": "rank", "entity": "page", "metric": "clicks", "limit": 1,
            "any_of": [{"url_all": ["item-"]}],
        })
        view = render_result(result, language="en", hint={"chart": "bar", "highlight": "first_row"})
        self.assertEqual(view["hint_status"], "accepted")
        self.assertEqual(view["window"], {"total_count": 60, "offset": 0, "shown": 1, "has_next": True})
        self.assertEqual(view["table"]["rows"][0][:3], [ROOT + "item-00", 10, 40])
        self.assertEqual(view["chart"]["points"], [{"key": ROOT + "item-00", "clicks": 10}])
        self.assertIn("First displayed row: " + ROOT + "item-00; clicks: 10.", view["text"])
        self.assertTrue(any("result cardinality: 60" in line for line in view["text"]))
        self.assertTrue(any("More rows exist" in line for line in view["text"]))
        rejected = render_result(result, hint={"chart": "line"})
        self.assertEqual(rejected["hint_status"], "rejected")
        self.assertEqual(rejected["chart"]["kind"], "bar")

    def test_daily_chart_is_scoped_and_leaves_gap(self) -> None:
        result = self.execute({
            "operation": "series", "entity": "day", "metric": "clicks", "limit": 50,
            "any_of": [{"url_all": ["item-"]}],
        })
        view = render_result(result)
        self.assertEqual([row[:3] for row in view["table"]["rows"]],
                         [["2026-01-01", 3, 610], ["2026-01-03", 7, 25]])
        self.assertEqual(view["chart"]["points"], [
            {"key": "2026-01-01", "clicks": 3},
            {"key": "2026-01-02", "clicks": None},
            {"key": "2026-01-03", "clicks": 7},
        ])
        self.assertFalse(view["chart"]["connect_nulls"])
        self.assertEqual(view["chart"]["x_type"], "date")
        self.assertEqual(view["scope"]["start"], "2026-01-01")
        self.assertEqual(view["scope"]["end"], "2026-01-03")
        self.assertTrue(any("no se representan como cero" in line for line in view["text"]))
        without_chart = render_result(result, hint={"chart": "none"})
        self.assertIsNone(without_chart["chart"])
        self.assertEqual(without_chart["table"], view["table"])
        with self.assertRaises(ValueError):
            render_result({**result, "items": list(reversed(result["items"]))}, hint={"chart": "none"})

    def test_empty_total_distinguished_from_observed_zero(self) -> None:
        base = {"operation": "total", "entity": "page", "metric": "clicks"}
        empty = render_result(self.execute({**base, "any_of": [{"exact_keys": []}]}))
        zero = render_result(self.execute({
            **base, "any_of": [{"exact_keys": [ROOT + "item-01"]}],
        }))
        self.assertIn("Total de clics: no disponible", empty["text"])
        self.assertIsNone(empty["table"])
        self.assertIn("Total de clics: 0", zero["text"])
        self.assertEqual(zero["table"]["rows"][0][1], 0)

    def test_comparison_periods_metrics_and_no_paired_imputation(self) -> None:
        compiled = compile_plan(parse_plan({
            "operation": "rank", "entity": "page", "metric": "clicks",
            "any_of": [{"url_all": ["item-"]}], "limit": 2,
        }))
        result = compare_intervals(
            compiled, self.dataset, DateInterval(FIRST, FIRST), DateInterval(THIRD, THIRD),
            identity_mode="raw",
        )
        view = render_result(result)
        self.assertEqual(view["scope"]["previous"]["end"], "2026-01-01")
        self.assertEqual(view["scope"]["current"]["start"], "2026-01-03")
        self.assertEqual(view["table"]["rows"][0][:4], [ROOT + "item-00", 3, 7, 4])
        self.assertEqual(view["chart"]["points"][0], {"key": ROOT + "item-00", "previous": 3, "current": 7})
        self.assertTrue(any("Páginas emparejadas: 2; solo anterior: 58; solo actual: 0" in line
                            for line in view["text"]))
        self.assertTrue(any("no solo páginas emparejadas" in line for line in view["text"]))
        broken = {**result, "items": [{**result["items"][0], "delta": 99}, result["items"][1]]}
        with self.assertRaises(ValueError):
            render_result(broken)
        unavailable = compare_intervals(
            compiled, self.dataset, DateInterval(FIRST, date(2026, 1, 2)), DateInterval(THIRD, THIRD),
            identity_mode="raw",
        )
        view = render_result(unavailable)
        self.assertIsNone(view["chart"])
        self.assertIn("Comparación por página no disponible.", view["text"])

    def test_graph_scope_and_unavailable_redirect_count(self) -> None:
        result = self.execute({"operation": "count", "entity": "redirect_hop"})
        view = render_result(result, hint={"chart": "bar"})
        self.assertEqual(view["hint_status"], "rejected")
        self.assertIn("saltos directos de redirección: no disponible", view["text"])
        self.assertNotIn("start", view["scope"])
        self.assertEqual(view["scope"]["crawl_id"], "presentation-fixture")
        graph_list = render_result(self.execute({
            "operation": "list", "entity": "hyperlink", "statuses": [404], "limit": 10,
        }))
        self.assertEqual(graph_list["table"]["rows"], [[ROOT, ROOT + "gone", 1, 404]])
        self.assertIsNone(graph_list["chart"])

    def test_session_handle_not_present_and_inconsistent_pagination_rejected(self) -> None:
        compiled = compile_plan(parse_plan({
            "operation": "rank", "entity": "page", "metric": "impressions",
            "any_of": [{}], "limit": 1,
        }))
        session = AnalyticalSession(self.dataset, identity_mode="raw")
        result = session.run(compiled, DateInterval(FIRST, THIRD), remember="window")
        self.assertNotIn(result["cohort_handle"], str(render_result(result)))
        with self.assertRaises(ValueError):
            render_result({**result, "has_next": False})
        with self.assertRaises(ValueError):
            render_result({**result, "visible_coverage_complete": True})

    def test_query_count_and_unsupported_factual_claims(self) -> None:
        result = self.execute({
            "operation": "count", "entity": "query", "any_of": [{"url_all": ["item-"]}],
        })
        view = render_result(result, hint={"highlight": "first_row", "value": 1000})
        self.assertEqual(view["hint_status"], "rejected")
        self.assertEqual(view["summary"]["value"], 61)
        self.assertIn("consultas distintas: 61", view["text"])
        self.assertNotIn("1000", str(view))
        with self.assertRaises(ValueError):
            render_result({**result, "value": 60})

    def test_large_valid_percentage_change_remains_representable(self) -> None:
        compiled = compile_plan(parse_plan({
            "operation": "rank", "entity": "page", "metric": "clicks",
            "any_of": [{"url_all": ["item-"]}], "limit": 1,
        }))
        # Counts stay within the safe integer range; the percentage need not.
        key = ROOT + "item-00"
        store_day(self.dataset.database, SearchDay(PROP, FIRST, (
            SearchRow(key, "old", 1, 1, 2),
        ), 1, "visible_exhausted"))
        store_day(self.dataset.database, SearchDay(PROP, THIRD, tuple(
            SearchRow(key, f"large-{index}", 10**12, 10**12, 2)
            for index in range(100)
        ), 1, "visible_exhausted"))
        result = compare_intervals(
            compiled, self.dataset, DateInterval(FIRST, FIRST), DateInterval(THIRD, THIRD),
            identity_mode="raw",
        )
        view = render_result(result)
        self.assertEqual(view["table"]["rows"][0], [
            key, 1, 10**14, 10**14 - 1, 100.0 * (10**14 - 1),
        ])


if __name__ == "__main__":
    unittest.main()
