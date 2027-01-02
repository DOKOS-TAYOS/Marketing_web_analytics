import unittest

from marketing_web_analytics.server.constraint_intent import population_contract
from marketing_web_analytics.server.population_intent import PopulationIntentError


class ConstraintIntentTests(unittest.TestCase):
    def test_commuting_url_alternatives_preserves_a_shared_threshold(self) -> None:
        expected = {
            (("/catalog/",), 0),
            (("/manuals/",), 0),
        }
        for first, second in (("/catalog/", "/manuals/"), ("/manuals/", "/catalog/")):
            question = f'Filtra a cero clics y selecciona las URLs que contienen "{first}" o "{second}".'
            contract = population_contract(question, query_scope=False)
            self.assertEqual(
                {(tuple(c["url_all"]), c["max_clicks"]) for c in contract.pages or []},
                expected,
            )
            self.assertEqual(len(contract.atoms), 3)

    def test_shared_exclusion_applies_to_every_alternative(self) -> None:
        contract = population_contract(
            'URLs containing "/catalog/" or "/manuals/", excluding URLs containing "/legal/".',
            query_scope=False,
        )
        self.assertEqual(
            contract.pages,
            [
                {"url_all": ["/catalog/"], "url_none": ["/legal/"]},
                {"url_all": ["/manuals/"], "url_none": ["/legal/"]},
            ],
        )

    def test_commas_in_coordinated_inclusions_are_alternatives(self) -> None:
        first = population_contract(
            'URLs containing "/catalog/", "/field/" or "/manuals/".', query_scope=False
        )
        second = population_contract(
            'URLs containing "/catalog/" or "/field/" or "/manuals/".',
            query_scope=False,
        )
        self.assertEqual(first.pages, second.pages)
        self.assertEqual(len(first.pages or []), 3)

    def test_toggling_polarity_changes_only_the_predicate(self) -> None:
        base = 'Count pages whose URL {operator} "/manuals/" with at least two clicks.'
        for operator, field in (
            ("contains", "url_all"),
            ("does not contain", "url_none"),
        ):
            contract = population_contract(
                base.format(operator=operator), query_scope=False
            )
            self.assertEqual(contract.pages, [{field: ["/manuals/"], "min_clicks": 2}])

    def test_threshold_ownership_distinguishes_pages_and_queries(self) -> None:
        contract = population_contract(
            "Take pages with at least two clicks per page and at least three impressions per query.",
            query_scope=False,
        )
        self.assertEqual(contract.pages, [{"min_clicks": 2}])
        self.assertEqual(contract.query_bounds, {"query_min_impressions": 3})

    def test_inconsistent_bounds_and_unscoped_mixed_logic_are_distinct(self) -> None:
        with self.assertRaisesRegex(
            PopulationIntentError, "^population_contradictory$"
        ):
            population_contract(
                "Pages with at least three clicks and at most two clicks.",
                query_scope=False,
            )
        with self.assertRaisesRegex(PopulationIntentError, "^population_ambiguous$"):
            population_contract(
                'URLs containing "/catalog/" or "/manuals/" and containing "/help/".',
                query_scope=False,
            )
