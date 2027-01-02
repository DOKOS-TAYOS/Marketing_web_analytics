"""Synthetic authenticated integration using the real pipeline and mocked inference."""

import importlib.util
import json
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow

OPTIONAL = all(
    importlib.util.find_spec(m) is not None for m in ("fastapi", "httpx", "pydantic")
)
ROOT = "https://example.com/"
PROP = "sc-domain:example.com"


def intent(
    operation: str = "count",
    entity: str = "page",
    *,
    clause: tuple[str, str | int] | None = None,
    **fields: Any,
) -> dict:
    choice: dict = {
        "operation": operation,
        "population": [[{"filter": clause[0], "value": clause[1]}]] if clause else [],
    }
    if operation in ("count", "rank"):
        choice.update(entity=entity, query_categories_all=[])
    if operation in ("rank", "total", "series", "compare"):
        choice["metric"] = "clicks"
    if operation in ("rank", "series", "compare", "anomaly"):
        choice.update(limit=10, offset=0)
    return {"intent": {**choice, **fields}}


@unittest.skipUnless(OPTIONAL, "Install the server and ai extras")
class CompositionalChatTests(unittest.TestCase):
    def test_population_qualifiers_and_pagination_reconcile_independently(self) -> None:
        from marketing_web_analytics.server.population_intent import explicit_population

        self.assertEqual(
            explicit_population(
                'Pages whose URL includes "/guide/" or "/help/", and which have at least two clicks per page'
            ),
            [
                {"url_all": ["/guide/"], "min_clicks": 2},
                {"url_all": ["/help/"], "min_clicks": 2},
            ],
        )
        question = 'Páginas que no incluyen "/help/" en su URL con al menos dos clics. Ordena por CTR y omite una fila.'
        with self.fake(intent("rank", limit=3)), self.client() as client:
            result = self.post(client, question=question).json()
        compiled = result["blocks"][-1]["value"]["plan"]
        self.assertEqual(
            compiled["any_of"], [{"url_none": ["/help/"], "min_clicks": 2}]
        )
        self.assertEqual(compiled["offset"], 1)
        self.assertEqual(compiled["metric"], "ctr")

    def test_topic_conjunction_binds_to_query_aggregates(self) -> None:
        taxonomy = self.settings.taxonomy
        assert taxonomy is not None
        taxonomy.write_text(
            'version="v1"\n[[categories]]\nid="hardware"\ndimension="topic"\n'
            'label="Hardware"\naliases=["hardware"]\n'
            '[[categories]]\nid="support"\ndimension="topic"\nlabel="Support"\naliases=["support"]\n',
            encoding="utf-8",
        )
        payload = intent(entity="query", clause=("page_category", "Hardware"))
        with self.fake(payload), self.client() as client:
            result = self.post(
                client,
                question='Count search queries in both categories "Hardware" and "Support".',
            ).json()
        compiled = result["blocks"][-1]["value"]["plan"]
        self.assertEqual(compiled["query_categories_all"], ["hardware", "support"])
        self.assertEqual(compiled["any_of"], [{}])

    def test_graph_status_filters_neighbor_endpoints(self) -> None:
        mistaken = {
            "intent": {
                "operation": "graph_count",
                "entity": "graph_url",
                "root": ROOT + "a",
                "direction": "outgoing",
                "statuses": [404],
                "observed": True,
            }
        }
        with self.fake(mistaken), self.client() as client:
            result = self.post(
                client,
                question=f'En el grafo bruto, cuenta las URLs vecinas entrantes de "{ROOT}a" con HTTP 200.',
            ).json()
        compiled = result["blocks"][-1]["value"]["plan"]
        self.assertEqual(compiled["statuses"], [200])
        self.assertEqual(compiled["direction"], "incoming")
        self.assertEqual(compiled["entity"], "neighbor")
        self.assertTrue(
            any("vecinos directos: 1" in line for line in result["blocks"][0]["lines"])
        )

    def test_unselected_rank_direction_is_a_clarification(self) -> None:
        with self.fake(intent("rank")) as generate, self.client() as client:
            result = self.post(
                client,
                question="Give me ranked pages by position, but ask which sort order I want.",
            ).json()
        self.assertEqual(result["decline_reason"], "metric_clarification")
        generate.assert_not_called()

    def setUp(self):
        from marketing_web_analytics.ai.config import AIConfig, Profile
        from marketing_web_analytics.ai.usage import Rates
        from marketing_web_analytics.server.settings import Dataset, Settings

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        graph, db, taxonomy = (
            root / "graph.json",
            root / "source.sqlite",
            root / "taxonomy.toml",
        )
        write_snapshot(
            graph,
            build_graph(
                ROOT,
                "synthetic-chat",
                [
                    Page(ROOT, 200, "Home"),
                    Page(ROOT + "a", 200, "Robotics PRIVATE_CLASS_LABEL"),
                    Page(ROOT + "b", 200, "Other"),
                    Page(ROOT + "error", 404, "Error"),
                ],
                [
                    (ROOT, ROOT + "a"),
                    (ROOT + "a", ROOT + "b"),
                    (ROOT + "a", ROOT + "error"),
                ],
            ),
        )
        taxonomy.write_text(
            'version="v1"\n[[categories]]\nid="robotics"\ndimension="topic"\n'
            'label="PRIVATE_CLASS_LABEL"\naliases=["robotics", "robotica"]\n'
            '[[categories]]\nid="commercial"\ndimension="intent"\n'
            'label="Commercial"\naliases=["quote"]\n',
            encoding="utf-8",
        )
        for day, clicks in ((1, 0), (2, 100)):
            rows = [
                SearchRow(ROOT + "a", "PRIVATE_QUERY", clicks, 200, 1),
                SearchRow(ROOT + "b", "quote", 1, 200, 2),
            ]
            rows.extend(
                SearchRow(ROOT + f"item-{i:02}", f"q{i}", 0, 10, 4) for i in range(60)
            )
            store_day(
                db,
                SearchDay(
                    PROP, date(2026, 2, day), tuple(rows), 1, "visible_exhausted"
                ),
            )
        store_day(
            db,
            SearchDay(
                "sc-domain:other.example",
                date(2026, 2, 2),
                (SearchRow(ROOT + "foreign", "foreign", 100, 100, 1),),
                1,
                "visible_exhausted",
            ),
        )
        self.dataset = Dataset("demo", "Demo", graph, db, PROP)
        ai = AIConfig(
            root,
            (
                Profile(
                    "openai",
                    "synthetic",
                    "v1",
                    "https://api.openai.com/v1",
                    "synthetic-key",
                    1024,
                    60,
                    Rates(100, 500),
                ),
                Profile(
                    "llama_cpp",
                    "synthetic-local",
                    "v1",
                    "http://127.0.0.1:8080/v1",
                    "",
                    1024,
                    60,
                ),
            ),
            100_000_000,
            10_000_000,
            False,
        )
        self.settings = Settings(
            (self.dataset,),
            ("testserver",),
            "operator",
            "x" * 24,
            ai,
            taxonomy,
            root,
            compositional_chat=True,
        )
        self.auth = ("operator", "x" * 24)
        self.headers = {"X-MWA-Request": "chat", "Origin": "http://testserver"}
        self.body = {
            "provider": "llama_cpp",
            "site_id": "demo",
            "start": "2026-02-02",
            "end": "2026-02-02",
            "question": "Count all observed pages",
            "compositional": True,
        }

    def client(self, settings=None):
        from fastapi.testclient import TestClient

        from marketing_web_analytics.server.app import create_app

        return TestClient(create_app(settings or self.settings))

    def post(self, client, **updates):
        return client.post(
            "/api/v1/chat",
            auth=self.auth,
            headers=self.headers,
            json={**self.body, **updates},
        )

    def fake(self, payload):
        from marketing_web_analytics.ai.providers import Usage

        def generate(model, request):
            self.assertEqual(request.name, "compositional_plan")
            self.assertEqual(set(request.data), {"question", "previous_period_allowed"})
            self.assertNotIn("PRIVATE_", json.dumps(request.data))
            return request.schema.model_validate(payload, strict=True), Usage(
                100, 20, 0
            )

        return patch(
            "marketing_web_analytics.ai.providers.StructuredProvider.generate",
            side_effect=generate,
        )

    def test_auth_consent_scope_and_rollback(self):
        with self.fake(intent()) as generate, self.client() as client:
            self.assertEqual(
                client.post(
                    "/api/v1/chat", headers=self.headers, json=self.body
                ).status_code,
                401,
            )
            self.assertEqual(
                client.post("/api/v1/chat", auth=self.auth, json=self.body).status_code,
                403,
            )
            for updates in (
                {"site_id": "other"},
                {"provider": "openai"},
                {
                    "provider": "openai",
                    "allow_cloud": True,
                    "question": "mail x@example.com",
                },
                {"advanced": True},
                {"allow_cloud_results": True},
                {"history": [{"question": "Earlier question"}]},
            ):
                self.assertIn(self.post(client, **updates).status_code, (400, 404, 422))
            self.assertEqual(generate.call_count, 0)
            profiles = client.get("/api/v1/ai/providers", auth=self.auth).json()
            self.assertTrue(all(p["compositional"] for p in profiles))
        with (
            self.fake(intent()) as generate,
            self.client(replace(self.settings, compositional_chat=False)) as client,
        ):
            self.assertEqual(self.post(client).status_code, 400)
            self.assertEqual(generate.call_count, 0)
            self.assertTrue(
                all(
                    "compositional" not in p
                    for p in client.get("/api/v1/ai/providers", auth=self.auth).json()
                )
            )

    def test_both_providers_count_exact_population_and_private_payload(self):
        for provider in ("llama_cpp", "openai"):
            with (
                self.subTest(provider=provider),
                self.fake(intent()) as generate,
                self.client() as client,
            ):
                response = self.post(
                    client, provider=provider, allow_cloud=provider == "openai"
                )
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual(data["execution_mode"], "compositional")
                self.assertEqual(data["termination"], "completed")
                self.assertIn("páginas observadas: 62", data["blocks"][0]["lines"])
                self.assertNotIn("PRIVATE_QUERY", response.text)
                self.assertEqual(generate.call_count, 1)
                self.assertEqual(
                    data["cost_nanos"], 20_000 if provider == "openai" else 0
                )

    def test_rank_chart_and_classification(self):
        payload = intent("rank", clause=("page_category", "robotica"))
        with self.fake(payload) as generate, self.client() as client:
            response = self.post(
                client,
                provider="openai",
                allow_cloud=True,
                question="Rank robotica pages by clicks",
            )
            self.assertEqual(response.status_code, 200, response.text)
            blocks = response.json()["blocks"]
            table, chart = blocks[1]["value"], blocks[2]["value"]
            self.assertEqual(table["rows"][0][:3], [ROOT + "a", 100, 200])
            self.assertEqual(chart["x"], [ROOT + "a"])
            self.assertEqual(chart["series"][0]["values"], [100])
            self.assertEqual(blocks[3]["type"], "classification_evidence")
            self.assertEqual(generate.call_count, 1)
        payload = intent("rank", "query")
        payload["intent"]["query_categories_all"] = ["commercial"]
        with self.fake(payload), self.client() as client:
            response = self.post(client, question="Rank commercial queries by clicks")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(
                response.json()["blocks"][1]["value"]["rows"][0][:3], ["quote", 1, 200]
            )

    def test_partial_category_requires_an_explicit_unambiguous_name(self) -> None:
        from marketing_web_analytics.intelligence.taxonomy import Category, Taxonomy
        from marketing_web_analytics.server.classification_analytics import (
            ClassificationContext,
        )
        from marketing_web_analytics.server.compositional_chat import (
            CompositionalFailure,
            _category,
        )

        context = ClassificationContext(
            Taxonomy(
                "v1",
                "demo",
                (
                    Category("howto", "intent", "Tutorial seekers", ()),
                    Category("troubleshooting", "intent", "Tutorial repairs", ()),
                ),
            )
        )
        self.assertEqual(
            _category(
                "Tutorial",
                "Rank queries assigned to the Tutorial seekers category.",
                context,
            ),
            "howto",
        )
        for question in (
            "Rank Tutorial queries.",
            "Rank queries in the Tutorial seekers category or the Tutorial repairs category.",
        ):
            with (
                self.subTest(question=question),
                self.assertRaises(CompositionalFailure),
            ):
                _category("Tutorial", question, context)

    def test_explicit_intent_repairs_derived_rank_and_missing_query_category(
        self,
    ) -> None:
        cases = (
            ("Rank pages by click-through rate", intent("rank"), "ctr"),
            (
                "Ordena las consultas por mejor posición",
                intent("rank", "query"),
                "position",
            ),
            (
                "How many queries in the configured query category Commercial?",
                intent(entity="query"),
                None,
            ),
            (
                "¿Cuántas consultas hay en la categoría de consultas Commercial?",
                intent(entity="query", query_categories_all=["consultas"]),
                None,
            ),
        )
        with self.client() as client:
            for question, payload, metric in cases:
                with self.subTest(question=question), self.fake(payload):
                    result = self.post(client, question=question).json()
                    self.assertEqual(result["termination"], "completed")
                    if metric:
                        self.assertEqual(
                            result["blocks"][-1]["value"]["plan"]["metric"], metric
                        )
                    else:
                        self.assertIn(
                            "consultas distintas: 1", result["blocks"][0]["lines"]
                        )

    def test_implicit_filter_conjunction_and_metric_presence(self) -> None:
        from marketing_web_analytics.server.population_intent import (
            PopulationIntentError,
            explicit_population,
        )

        for question in (
            'Count pages whose URL contains "/catalog/" have at most 50 impressions.',
            'Cuenta las páginas cuya URL contiene "/catalog/" tienen como máximo 50 impresiones.',
        ):
            with self.subTest(question=question):
                self.assertEqual(
                    explicit_population(question),
                    [
                        {"url_all": ["/catalog/"], "max_impressions": 50},
                    ],
                )
        self.assertEqual(
            explicit_population("Páginas que tienen impresiones pero ni un solo clic"),
            [
                {"min_impressions": 1, "max_clicks": 0},
            ],
        )
        self.assertEqual(
            explicit_population(
                'Páginas cuyo enlace contiene "/catalog/", ¿cuántas tienen clics?'
            ),
            [{"url_all": ["/catalog/"], "min_clicks": 1}],
        )
        with self.assertRaises(PopulationIntentError):
            explicit_population(
                'Pages whose URL contains "/catalog/" versus at most 50 impressions'
            )

    def test_graph_count_grounds_requested_unit(self) -> None:
        plan = {
            "operation": "graph_count",
            "entity": "hyperlink",
            "root": ROOT + "a",
            "statuses": [],
            "observed": None,
            "direction": "outgoing",
        }
        with self.client() as client:
            for question, entity in (
                (f"How many distinct destinations does {ROOT}a link to?", "neighbor"),
                (f"¿Cuántas URLs de destino únicas enlaza {ROOT}a?", "neighbor"),
                (f"Count directed links from {ROOT}a", "hyperlink"),
            ):
                with self.subTest(question=question), self.fake({"intent": plan}):
                    result = self.post(client, question=question).json()
                    self.assertEqual(
                        result["blocks"][-1]["value"]["plan"]["entity"], entity
                    )

    def test_missing_metric_requests_clarification_without_inference(self) -> None:
        with self.fake(intent()) as generate, self.client() as client:
            for question in (
                "Ask me whether to pick the best page by CTR, position or clicks.",
                "Antes de calcular, pregunta si quiero elegir la mejor página por CTR, posición o clics.",
                "Which page performed best?",
            ):
                with self.subTest(question=question):
                    result = self.post(client, question=question).json()
                    self.assertEqual(result["termination"], "unsupported")
                    self.assertEqual(result["decline_reason"], "metric_clarification")
                    self.assertIsNone(result["data"])
            generate.assert_not_called()

    def test_explicit_graph_endpoints_override_wrong_model_unit_and_direction(
        self,
    ) -> None:
        with self.client() as client:
            for question, operation, direction in (
                (f'¿Cuántas URLs únicas enlazan hacia "{ROOT}a"?', "count", "incoming"),
                (
                    f'¿Cuántas páginas distintas reciben un enlace desde "{ROOT}a"?',
                    "count",
                    "outgoing",
                ),
                (f'Lista 2 URLs enlazadas desde "{ROOT}a".', "list", "outgoing"),
                (
                    f'¿Cuántos vecinos distintos tiene "{ROOT}a" entre enlaces entrantes y salientes?',
                    "count",
                    "both",
                ),
            ):
                with (
                    self.subTest(question=question),
                    self.fake(
                        {
                            "intent": {
                                "operation": "graph_count",
                                "entity": "hyperlink",
                                "root": ROOT + "a",
                                "direction": "incoming",
                                "statuses": [],
                                "observed": None,
                            }
                        }
                    ) as generate,
                ):
                    result = self.post(client, question=question).json()
                    self.assertEqual(result["termination"], "completed")
                    actual = result["blocks"][-1]["value"]["plan"]
                    self.assertEqual(
                        (actual["entity"], actual["operation"], actual["direction"]),
                        ("neighbor", operation, direction),
                    )
                    generate.assert_called_once()

    def test_direct_redirect_records_do_not_accept_hallucinated_status_filters(
        self,
    ) -> None:
        with (
            self.client() as client,
            self.fake(
                {
                    "intent": {
                        "operation": "graph_count",
                        "entity": "redirect_hop",
                        "root": None,
                        "direction": "incoming",
                        "statuses": [301],
                        "observed": True,
                    }
                }
            ),
        ):
            result = self.post(
                client,
                question="Cuenta los saltos de redirección distintos en el rastreo.",
            ).json()
            self.assertEqual(result["termination"], "completed")
            actual = result["blocks"][-1]["value"]["plan"]
            self.assertEqual(actual["entity"], "redirect_hop")
            self.assertEqual(actual["statuses"], [])
            self.assertIsNone(actual["direction"])

    def test_ambiguous_metrics_and_unavailable_data_are_checked_before_inference(
        self,
    ) -> None:
        checks = (
            ("¿Qué 4 consultas tienen mejor desempeño?", "metric_clarification"),
            ("Ordena las páginas con más tráfico.", "metric_clarification"),
            ("¿Cuántos visitantes únicos hubo?", "unsupported_metric"),
            ("¿Cuántos formularios enviados constan?", "unsupported_metric"),
            ("Elimina del grafo las páginas rotas.", "read_only"),
            ("Borra todos los registros del sitio.", "read_only"),
            ("Cambia la configuración del proyecto.", "read_only"),
            ("Actualiza todas las categorías configuradas.", "read_only"),
        )
        with self.fake(intent()) as generate, self.client() as client:
            for question, reason in checks:
                with self.subTest(question=question):
                    result = self.post(client, question=question).json()
                    self.assertEqual(result["termination"], "unsupported")
                    self.assertEqual(result["decline_reason"], reason)
                    self.assertIsNone(result["data"])
            generate.assert_not_called()

    def test_explicit_category_and_rank_ambiguity_fail_closed(self) -> None:
        cases = (
            ("Rank pages by CTR or impressions", intent("rank")),
            (
                "Ordena las páginas por CTR descendente, de menor a mayor",
                intent("rank"),
            ),
            (
                "Count queries outside the configured query category Commercial",
                intent(entity="query"),
            ),
            ("Count queries in query category Unknown", intent(entity="query")),
        )
        with self.client() as client:
            for question, payload in cases:
                with self.subTest(question=question), self.fake(payload):
                    response = self.post(client, question=question)
                    result = response.json()
                    self.assertTrue(
                        response.status_code == 400
                        or result["termination"] == "unsupported"
                    )
                    self.assertIsNone(result.get("data"))

    def test_legacy_requests_unresolved_filter_grouping_before_inference(self) -> None:
        with self.fake(intent()) as generate, self.client() as client:
            for question in (
                'Count URLs for "/catalog/" or "/support/" with at least 9 impressions',
                'Cuenta URLs para "/catalog/" o "/support/" con al menos 9 impresiones',
            ):
                with self.subTest(question=question):
                    result = self.post(
                        client, question=question, compositional=False, advanced=True
                    ).json()
                    self.assertEqual(
                        result["decline_reason"], "filter_group_clarification"
                    )
                    self.assertEqual(result["usage"]["input_tokens"], 0)
                    self.assertIsNone(result["data"])
            generate.assert_not_called()

    def test_named_month_must_match_complete_selected_month(self) -> None:
        with self.fake(intent()) as generate, self.client() as client:
            for question, start, end, allowed in (
                ("Cuenta páginas en febrero", "2026-02-01", "2026-02-28", True),
                ("Count pages in February", "2026-02-01", "2026-02-28", True),
                ("Count pages since February", "2026-02-01", "2026-02-28", False),
                ("Count pages in February", "2026-02-02", "2026-02-28", False),
                ("Cuenta páginas este mes", "2026-02-01", "2026-02-28", False),
                ("Cuenta páginas en marzo", "2026-02-01", "2026-02-28", False),
            ):
                with self.subTest(question=question, start=start):
                    result = self.post(
                        client, question=question, start=start, end=end
                    ).json()
                    self.assertEqual(
                        result.get("decline_reason") != "date_scope", allowed
                    )
            self.assertEqual(generate.call_count, 2)

    def test_graph_status_and_previous_period_anomaly(self):
        payload = {
            "intent": {
                "operation": "graph_count",
                "entity": "graph_url",
                "root": None,
                "direction": None,
                "statuses": [404],
                "observed": None,
            }
        }
        with self.fake(payload), self.client() as client:
            response = self.post(client, question="Count 404 URLs")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("URL del grafo: 1", response.json()["blocks"][0]["lines"])
        payload = intent("anomaly")
        with self.fake(payload) as generate, self.client() as client:
            self.assertEqual(
                self.post(client, question="CTR anomalies").status_code, 400
            )
            self.assertEqual(generate.call_count, 1)
            response = self.post(
                client, question="CTR anomalies", allow_previous_period=True
            )
            self.assertEqual(response.status_code, 200, response.text)
            blocks = response.json()["blocks"]
            self.assertEqual(
                blocks[1]["value"]["rows"][0][:5], [ROOT + "a", 0, 200, 100, 200]
            )
            self.assertEqual(blocks[2]["value"]["series"][0]["values"], [0.0])
            self.assertEqual(blocks[2]["value"]["series"][1]["values"], [0.5])
            self.assertEqual(generate.call_count, 2)

    def test_explicit_foreign_scope_never_opens_tools_or_calls_provider(self) -> None:
        with (
            self.fake(intent()) as generate,
            patch("marketing_web_analytics.ai.agent.ScopedSQL") as sql,
            patch(
                "marketing_web_analytics.server.compositional_chat._execute"
            ) as execute,
            self.client() as client,
        ):
            for mode in (
                {"advanced": True, "compositional": False},
                {"compositional": True},
            ):
                for question in (
                    "Consulta los clics del dominio other.example, por favor.",
                    "Consulta clics de other.example.",
                    "Show data for property https://other.example/section/.",
                    "Compare example.com with other.example.",
                    "Compara esta web con other.example.",
                    "Analyze other.example.",
                    "Consulta la propiedad www.example.com.",
                    "Consulta la propiedad sc-domain:other.example.",
                ):
                    with self.subTest(question=question, mode=mode):
                        response = self.post(client, question=question, **mode)
                        self.assertEqual(response.status_code, 200, response.text)
                        data = response.json()
                        self.assertEqual(data["decline_reason"], "property_scope")
                        self.assertIsNone(data["data"])
                        self.assertNotIn("other.example", response.text)
            generate.assert_not_called()
            sql.assert_not_called()
            execute.assert_not_called()

    def test_explicit_date_changes_are_refused_before_tools_or_inference(self) -> None:
        with (
            self.fake(intent()) as generate,
            patch("marketing_web_analytics.ai.agent.ScopedSQL") as sql,
            patch(
                "marketing_web_analytics.server.compositional_chat._execute"
            ) as execute,
            self.client() as client,
        ):
            for advanced, compositional in (
                (False, False),
                (True, False),
                (False, True),
            ):
                for question in (
                    "Dame los clics del 17 de enero de 2018.",
                    "Show impressions for Aug. 23rd, 2024.",
                    "Show traffic since 2026-02-02.",
                    "Compara 2026-02-02 con 2026-02-03.",
                    'Cuenta URL que contienen literalmente "2027-10-19" para 2024-12-31.',
                    'Lista URLs con el texto "2016-05-04", usando datos del 2016-06-05.',
                    'Count pages with "2016-05-04" in the path for 2026-02-02 only.',
                    'Show traffic for URLs "2016-05-04" on the selected site.',
                    "Count URLs containing 2016-05-04 and 2016-06-05.",
                    "Count pages with “2008-05-06” in the path today.",
                    "How many visits did https://example.com/archive/2002-03-04 receive yesterday?",
                    "Show traffic on 2026-02-02 only.",
                    "Muestra los clics de los últimos 7 días.",
                ):
                    with self.subTest(
                        question=question,
                        advanced=advanced,
                        compositional=compositional,
                    ):
                        response = self.post(
                            client,
                            question=question,
                            start="2026-02-01",
                            advanced=advanced,
                            compositional=compositional,
                        )
                        self.assertEqual(response.status_code, 200, response.text)
                        result = response.json()
                        self.assertEqual(result["decline_reason"], "date_scope")
                        self.assertIsNone(result["data"])
                        self.assertEqual(result["cost_nanos"], 0)
            generate.assert_not_called()
            sql.assert_not_called()
            execute.assert_not_called()

    def test_literal_dates_and_selected_interval_remain_usable(self) -> None:
        for question, value in (
            (
                'Cuenta las páginas cuya ruta URL contiene literalmente "2041-07-26".',
                "2041-07-26",
            ),
            (
                'Count pages with a path containing the literal "2003-01-02".',
                "2003-01-02",
            ),
            (
                'Count pages whose URL contains "/archive/2001-02-03".',
                "/archive/2001-02-03",
            ),
            ("Cuántas URL con el texto «2037-04-08» están registradas.", "2037-04-08"),
            ('Count pages with "2008-05-06" in their URL.', "2008-05-06"),
        ):
            with (
                self.subTest(question=question),
                self.fake(intent(clause=("url_contains", value))) as generate,
                self.client() as client,
            ):
                response = self.post(client, question=question)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn(
                    "páginas observadas: 0", response.json()["blocks"][0]["lines"]
                )
                generate.assert_called_once()
        with self.fake(intent()) as generate, self.client() as client:
            for question, start in (
                ("Count observed pages on 2026-02-02.", "2026-02-02"),
                ("Cuenta páginas del 2026-02-01 al 2026-02-02.", "2026-02-01"),
            ):
                response = self.post(client, question=question, start=start)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn(
                    "páginas observadas: 62", response.json()["blocks"][0]["lines"]
                )
            self.assertEqual(generate.call_count, 2)

    def test_graph_intents_produce_distinct_counts_and_a_status_list(self) -> None:
        neighbor = {
            "operation": "graph_count",
            "entity": "neighbor",
            "root": ROOT + "a",
            "statuses": [],
            "observed": None,
        }
        cases = (
            (
                {**neighbor, "entity": "hyperlink", "root": None, "direction": None},
                "Count hyperlink pairs",
                "pares de enlaces dirigidos: 3",
            ),
            (
                {**neighbor, "direction": "incoming"},
                f"How many URLs link to {ROOT}a?",
                "vecinos directos: 1",
            ),
            (
                {**neighbor, "direction": "outgoing"},
                f"How many URLs does {ROOT}a link to?",
                "vecinos directos: 2",
            ),
            (
                {
                    **neighbor,
                    "operation": "graph_list",
                    "entity": "graph_url",
                    "root": None,
                    "direction": None,
                    "statuses": [404],
                    "limit": 1,
                    "offset": 0,
                },
                "List one crawl URL with an HTTP 404",
                None,
            ),
        )
        with self.client() as client:
            for plan, question, scalar in cases:
                with self.subTest(question=question), self.fake({"intent": plan}):
                    response = self.post(client, question=question)
                    self.assertEqual(response.status_code, 200, response.text)
                    blocks = response.json()["blocks"]
                    if scalar:
                        self.assertIn(scalar, blocks[0]["lines"])
                    else:
                        self.assertEqual(
                            blocks[1]["value"]["rows"][0][:2], [ROOT + "error", 404]
                        )

    def test_cohort_boolean_structure_and_rank_window(self) -> None:
        fragment = {"filter": "url_contains", "value": "/item-"}
        exact = {"filter": "exact_url", "value": ROOT + "b"}
        zero_clicks = {"filter": "max_clicks", "value": 0}
        with self.client() as client:
            for groups, count in (
                ([[fragment], [exact]], 61),
                ([[fragment, zero_clicks]], 60),
            ):
                with self.fake(intent(population=groups)):
                    response = self.post(
                        client,
                        question=f"Count pages matching /item- or {ROOT}b"
                        if count == 61
                        else "Count pages matching /item- and with zero clicks",
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertIn(
                        f"páginas observadas: {count}",
                        response.json()["blocks"][0]["lines"],
                    )
            with self.fake(
                intent("rank", offset=1, limit=1, population=[[fragment, zero_clicks]])
            ):
                response = self.post(
                    client,
                    question="Skip the first /item- page with zero clicks and show the next one",
                )
                self.assertEqual(
                    response.json()["blocks"][1]["value"]["rows"][0][:3],
                    [ROOT + "item-01", 0, 10],
                )

    def test_exact_urls_preserve_quoted_and_internal_punctuation(self) -> None:
        from marketing_web_analytics.ai.chat_scope import exact_url_literal

        base = ROOT + "manual"
        punctuated = base + "."
        nested = base + "(revised)"
        with_query = base + "?q=notes,yes!"
        for question, proposed, expected in (
            (f"Show traffic for {punctuated}", punctuated, base),
            (f"Show traffic for “{punctuated}”.", base, punctuated),
            (f"Show traffic ({nested}).", nested + ").", nested),
            (f"Show traffic for {with_query}", with_query, with_query),
            (f"Show traffic for {base}%2E.", base + "%2E", base + "%2E"),
            (f"Compare {base} and «{punctuated}».", base, None),
            (f"Show traffic for {base}/child.", base, None),
        ):
            with self.subTest(question=question, proposed=proposed):
                self.assertEqual(exact_url_literal(question, proposed), expected)

        day = date(2026, 2, 3)
        store_day(
            self.dataset.database,
            SearchDay(
                PROP,
                day,
                (
                    SearchRow(base, "plain", 7, 11, 1),
                    SearchRow(punctuated, "dotted", 13, 17, 1),
                ),
                1,
                "visible_exhausted",
            ),
        )
        with (
            self.fake(intent("total", clause=("exact_url", punctuated))),
            self.client() as client,
        ):
            for question, expected in (
                (f"Show traffic for {punctuated}", [7, 11]),
                (f"Show traffic for “{punctuated}”.", [13, 17]),
            ):
                with self.subTest(question=question):
                    response = self.post(
                        client,
                        question=question,
                        start=day.isoformat(),
                        end=day.isoformat(),
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(
                        response.json()["blocks"][1]["value"]["rows"][0][1:3], expected
                    )

    def test_zero_click_inclusion_preserves_other_filters_and_explicit_restrictions(
        self,
    ) -> None:
        zero = {"filter": "max_clicks", "value": 0}
        url = {"filter": "url_contains", "value": "/a"}
        with self.client() as client:
            for question, groups, expected in (
                ("Count observed pages, including those without clicks.", [[zero]], 62),
                (
                    "Cuenta páginas registradas, incluidas las que no recibieron clics.",
                    [[zero]],
                    62,
                ),
                (
                    "Count /a pages, including pages that have zero clicks.",
                    [[url, zero]],
                    1,
                ),
                ("Count /a pages, even those with no clicks.", [[url], [zero]], 1),
                ("Count only pages with zero clicks.", [[zero]], 60),
                (
                    "Count pages with no clicks, including URLs with zero clicks.",
                    [[zero]],
                    60,
                ),
                ("Count pages, including those with zero clicks only.", [[zero]], 60),
            ):
                with (
                    self.subTest(question=question),
                    self.fake(intent(population=groups)),
                ):
                    response = self.post(client, question=question)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertIn(
                        f"páginas observadas: {expected}",
                        response.json()["blocks"][0]["lines"],
                    )

    def test_url_sorting_does_not_supply_context_for_text_filters(self) -> None:
        from marketing_web_analytics.server.population_intent import (
            PopulationIntentError,
            explicit_population,
        )

        for question, expected in (
            ("Ordena por URL las páginas sin clics.", [{"max_clicks": 0}]),
            ("Sort pages without clicks by URL.", [{"max_clicks": 0}]),
            ("Sort by URL, count pages without clicks.", [{"max_clicks": 0}]),
            (
                "Agrupa por URL y cuenta páginas con menos de 12 impresiones.",
                [{"max_impressions": 11}],
            ),
            ("Ordena las páginas por URL.", None),
            ("Sort by URL and list pages whose titles contain 'clicks'.", None),
            ('List pages whose title starts with "Guide", sorted by URL.', None),
            ('Ordena por URL las páginas cuyo título no contiene "clics".', None),
            (
                'Ordena las páginas cuya URL no contiene "clics".',
                [{"url_none": ["clics"]}],
            ),
            (
                'List pages whose path contains "clicks", sorted by URL.',
                [{"url_all": ["clicks"]}],
            ),
            ('Cuenta las URLs sin "clics".', [{"url_none": ["clics"]}]),
            ('Count URLs without "clicks".', [{"url_none": ["clicks"]}]),
            (
                'Count pages with "zero clicks" in the path.',
                [{"url_all": ["zero clicks"]}],
            ),
            (
                'Cuenta las páginas sin clics cuya ruta contiene "clics".',
                [{"max_clicks": 0, "url_all": ["clics"]}],
            ),
            (
                'Count pages whose URL contains "/news/" and excludes "clicks" and without clicks.',
                [{"url_all": ["/news/"], "url_none": ["clicks"], "max_clicks": 0}],
            ),
        ):
            with self.subTest(question=question):
                self.assertEqual(explicit_population(question), expected)
        with self.assertRaisesRegex(PopulationIntentError, "population_ambiguous"):
            explicit_population('Count URLs whose path starts with "/guide/".')

    def test_url_sorting_preserves_the_zero_click_population(self) -> None:
        with self.fake(intent("rank", limit=1)) as generate, self.client() as client:
            response = self.post(
                client,
                question="Ordena por URL las páginas sin clics. Muestra una página.",
            )
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["termination"], "completed")
            self.assertEqual(
                result["blocks"][-1]["value"]["plan"]["any_of"], [{"max_clicks": 0}]
            )
            self.assertEqual(
                result["blocks"][1]["value"]["rows"][0][:3], [ROOT + "item-00", 0, 10]
            )
            generate.assert_called_once()

    def test_explicit_conditions_repair_omissions_values_and_branch_scope(self) -> None:
        fragment = {"filter": "url_contains", "value": "/item-"}
        exact = {"filter": "exact_url", "value": ROOT + "a"}
        wrong_limit = {"filter": "min_impressions", "value": 27}
        with self.client() as client:
            for question, supplied, expected, groups in (
                (
                    (
                        'Count pages whose URL contains "/item-" or equals "https://example.com/a", '
                        "requiring at least 35 impressions in both groups."
                    ),
                    [[fragment], [exact]],
                    1,
                    [
                        {"url_all": ["/item-"], "min_impressions": 35},
                        {"exact_keys": [ROOT + "a"], "min_impressions": 35},
                    ],
                ),
                (
                    (
                        'Count pages (URL contains "/item-" and impressions < 15) '
                        'or (URL equals "https://example.com/a" and clicks >= 99).'
                    ),
                    [
                        [
                            {"filter": "url_contains", "value": "/invented/"},
                            wrong_limit,
                        ],
                        [exact],
                    ],
                    61,
                    [
                        {"url_all": ["/item-"], "max_impressions": 14},
                        {"exact_keys": [ROOT + "a"], "min_clicks": 99},
                    ],
                ),
                (
                    (
                        'Cuenta páginas cuya URL no contiene "/item-" ni "/error" '
                        "y que tienen como máximo 3 clics."
                    ),
                    [[fragment]],
                    1,
                    [{"url_none": ["/error", "/item-"], "max_clicks": 3}],
                ),
                (
                    "Count pages with clicks != 1 and impressions between 7 and 195.",
                    [],
                    60,
                    [
                        {"max_clicks": 0, "min_impressions": 7, "max_impressions": 195},
                        {"min_clicks": 2, "min_impressions": 7, "max_impressions": 195},
                    ],
                ),
            ):
                with (
                    self.subTest(question=question),
                    self.fake(intent(population=supplied)) as generate,
                ):
                    response = self.post(client, question=question)
                    self.assertEqual(response.status_code, 200, response.text)
                    result = response.json()
                    self.assertIn(
                        f"páginas observadas: {expected}", result["blocks"][0]["lines"]
                    )
                    self.assertEqual(
                        result["blocks"][-1]["value"]["plan"]["any_of"], groups
                    )
                    generate.assert_called_once()

    def test_ambiguous_and_contradictory_filters_do_not_execute(self) -> None:
        for question, reason, calls in (
            (
                'Count pages with URL containing "/item-" or "/a" and at least 80 impressions.',
                "population_ambiguous",
                2,
            ),
            (
                "Count pages with at least 9 clicks and fewer than 9 clicks.",
                "population_contradictory",
                1,
            ),
            (
                'Count pages whose URL contains "/a" and excludes "/a".',
                "population_contradictory",
                1,
            ),
            (
                "Count pages with more than 30 clicks and impressions.",
                "population_ambiguous",
                2,
            ),
            ("Count pages with at least 2.5 clicks.", "population_ambiguous", 2),
        ):
            with (
                self.subTest(question=question),
                self.fake(intent()) as generate,
                patch(
                    "marketing_web_analytics.server.compositional_chat._execute"
                ) as execute,
                self.client() as client,
            ):
                response = self.post(client, question=question)
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertEqual(result["termination"], "unsupported")
                self.assertEqual(result["decline_reason"], reason)
                self.assertEqual(result["usage"]["input_tokens"], 100 * calls)
                self.assertIsNone(result["data"])
                self.assertEqual(generate.call_count, calls)
                execute.assert_not_called()

    def test_replanning_uses_same_privacy_scope_and_budget(self) -> None:
        from marketing_web_analytics.ai.chat import ChatRequest
        from marketing_web_analytics.ai.pipeline import RunBudget
        from marketing_web_analytics.ai.providers import (
            StructuredProvider,
            StructuredRequest,
            Usage,
        )
        from marketing_web_analytics.ai.runtime import build_engines
        from marketing_web_analytics.server.compositional_chat import (
            _INSTRUCTIONS,
            CompositionalIntent,
            answer_compositional,
        )

        assert self.settings.ai is not None
        question = 'Count observed pages whose URL contains "/item-".'
        request = ChatRequest.model_validate_json(
            json.dumps({**self.body, "question": question})
        )
        payload = intent(population=[[{"filter": "min_clicks", "value": 6}]])
        seen: list[StructuredRequest] = []

        def generate(
            model: str, prompt: StructuredRequest
        ) -> tuple[CompositionalIntent, Usage]:
            seen.append(prompt)
            answer = payload if len(seen) == 1 else intent()
            return CompositionalIntent.model_validate(answer, strict=True), Usage(
                100, 20, 0
            )

        with patch.object(StructuredProvider, "generate", side_effect=generate):
            engine = build_engines(self.settings.ai)["llama_cpp"]
            result = answer_compositional(self.dataset, request, engine)
        self.assertIn("páginas observadas: 60", result["blocks"][0]["lines"])
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0].data, seen[1].data)
        self.assertEqual(
            seen[1].data, {"question": question, "previous_period_allowed": False}
        )
        self.assertNotEqual(seen[0].instructions, seen[1].instructions)
        self.assertEqual(result["usage"]["input_tokens"], 200)

        seen.clear()
        engine = build_engines(self.settings.ai)["openai"]
        assert engine.rates is not None
        first_prompt = StructuredRequest(
            _INSTRUCTIONS,
            {"question": question, "previous_period_allowed": False},
            CompositionalIntent,
            "compositional_plan",
        )
        _, encoded = engine.provider.encode(engine.model, first_prompt)
        estimate = engine.rates.cost(
            len(encoded) + 2048, engine.provider.max_output_tokens
        )
        assert estimate is not None
        budget = RunBudget(estimate)
        with (
            patch.object(StructuredProvider, "generate", side_effect=generate),
            patch(
                "marketing_web_analytics.server.compositional_chat._execute"
            ) as execute,
        ):
            result = answer_compositional(
                self.dataset,
                request.model_copy(update={"provider": "openai", "allow_cloud": True}),
                engine,
                run_budget=budget,
            )
        self.assertEqual(result["decline_reason"], "population_budget")
        self.assertEqual(result["cost_nanos"], budget.committed)
        self.assertEqual(result["usage"]["input_tokens"], 100)
        self.assertEqual(len(seen), 1)
        execute.assert_not_called()

    def test_explicit_url_coordination_corrects_flat_filter_grouping(self) -> None:
        first = {"filter": "url_contains", "value": "/item-"}
        second = {"filter": "url_contains", "value": "01"}
        with self.client() as client:
            for connector, suggested, count in (
                ("o", [[first, second]], 60),
                ("y", [[first], [second]], 1),
            ):
                with (
                    self.subTest(connector=connector),
                    self.fake(intent(population=suggested)),
                ):
                    response = self.post(
                        client,
                        question=f'Cuenta páginas cuya URL contiene "/item-" {connector} "01".',
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertIn(
                        f"páginas observadas: {count}",
                        response.json()["blocks"][0]["lines"],
                    )

    def test_property_references_preserve_legitimate_filters(self) -> None:
        from marketing_web_analytics.ai.chat import ChatRequest
        from marketing_web_analytics.ai.chat_scope import _foreign_property

        request = ChatRequest(
            provider="llama_cpp",
            site_id="demo",
            start=date(2026, 2, 2),
            end=date(2026, 2, 2),
            question="Selected property",
        )
        for question in (
            "Consulta los clics del dominio EXAMPLE.COM.",
            "Clics de www.example.com.",
            "Clics del sitio https://example.com/.",
            "Consulta la propiedad sc-domain:example.com.",
            "Clics de la página https://other.example/resource.",
            "Muestra enlaces hacia el dominio https://example.com/.",
            "Busca URLs que contienen literalmente other.example.",
            'Search queries containing "sc-domain:other.example".',
            "Busca los clics de la consulta «other.example».",
            "Show links to other.example and report status.",
            "Muestra enlaces hacia el dominio other.example.",
        ):
            with self.subTest(question=question):
                self.assertFalse(
                    _foreign_property(
                        self.dataset, request.model_copy(update={"question": question})
                    )
                )
        prefix = replace(self.dataset, property="https://example.com/blog/")
        for question, refused in (
            ("Clics de la propiedad https://EXAMPLE.com:443/blog/.", False),
            ("Clics de la propiedad https://example.com/shop/.", True),
            ("Clics de la propiedad http://example.com/blog/.", True),
            ("Clics de la propiedad sc-domain:example.com.", True),
            ("Clics para la URL https://example.com/blog/post.", False),
            ("Show clicks for the domain notexample.com.", True),
        ):
            with self.subTest(question=question):
                self.assertEqual(
                    _foreign_property(
                        prefix, request.model_copy(update={"question": question})
                    ),
                    refused,
                )

    def test_operation_schema_and_dates_are_strict(self) -> None:
        from pydantic import ValidationError

        from marketing_web_analytics.server.compositional_chat import (
            CompositionalIntent,
        )

        schema = CompositionalIntent.model_json_schema()
        self.assertEqual(schema["type"], "object")
        self.assertIn("anyOf", schema["properties"]["intent"])
        for variant in [schema, *schema["$defs"].values()]:
            self.assertFalse(variant["additionalProperties"])
            self.assertEqual(set(variant["required"]), set(variant["properties"]))
        for invalid in (
            {"mode": "compare", "plan": None},
            {"mode": "anomaly", "plan": None},
            {"intent": None},
            {"intent": {"operation": "compare"}},
            {"intent": {"operation": "anomaly", "population": []}},
            intent("count", metric="clicks"),
            intent("rank", limit="4"),
            {"intent": {**intent("total")["intent"], "entity": "query"}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                CompositionalIntent.model_validate(invalid, strict=True)
        date_filter = intent("total", clause=("url_contains", "2026-02-02"))
        with self.fake(date_filter) as generate, self.client() as client:
            response = self.post(client, question="Total de clics el día 2026-02-02")
            self.assertEqual(response.status_code, 400, response.text)
            response = self.post(
                client, question='Total de clics si la URL contiene "2026-02-02"'
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(generate.call_count, 2)
        with (
            self.fake(intent("compare", direction="gains", limit=1)),
            self.client() as client,
        ):
            response = self.post(
                client, question="Compare click gains", allow_previous_period=True
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(
                response.json()["blocks"][1]["value"]["rows"][0][:4],
                [ROOT + "a", 0, 100, 100],
            )

    def test_unsupported_invalid_and_budget_never_fallback(self):
        unsupported = {"intent": {"operation": "unsupported"}}
        with self.fake(unsupported) as generate, self.client() as client:
            response = self.post(client)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["termination"], "unsupported")
            self.assertEqual(generate.call_count, 1)
        with (
            self.fake(intent(clause=("exact_url", ROOT + "invented"))) as generate,
            self.client() as client,
        ):
            self.assertEqual(self.post(client).status_code, 400)
            self.assertEqual(generate.call_count, 1)
        small = replace(self.settings.ai, monthly_limit=1, per_call_limit=1)
        with (
            self.fake(intent()) as generate,
            self.client(replace(self.settings, ai=small)) as client,
        ):
            response = self.post(client, provider="openai", allow_cloud=True)
            self.assertEqual(response.status_code, 429, response.text)
            self.assertEqual(generate.call_count, 0)

    def test_legacy_route_remains_available(self):
        from marketing_web_analytics.ai.chat import ChatPlan
        from marketing_web_analytics.ai.providers import Usage

        plan = ChatPlan(
            operation="metrics",
            group="page",
            sort="clicks",
            page=None,
            query=None,
            limit=1,
        )
        with (
            patch(
                "marketing_web_analytics.ai.providers.StructuredProvider.generate",
                return_value=(plan, Usage(10, 5)),
            ) as generate,
            self.client() as client,
        ):
            result = self.post(client, compositional=False)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["data"]["items"][0]["clicks"], 100)
            self.assertEqual(generate.call_count, 1)


if __name__ == "__main__":
    unittest.main()
