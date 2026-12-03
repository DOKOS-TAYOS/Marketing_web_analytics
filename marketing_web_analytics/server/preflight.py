"""Offline configuration validation; no network, inference or database writes."""

from .data import graph_data, viewer_dates
from .settings import Settings
from .web_ui import ASSETS, WEB_ROOT, build_page


def check(settings: Settings) -> dict:
    build_page()
    from .web_ui import viewer_script
    viewer_script()
    for asset in ASSETS:
        if asset != "viewer.js" and not (WEB_ROOT / asset).is_file():
            raise ValueError("Missing web asset")
    sites = []
    for dataset in settings.datasets:
        graph = graph_data(dataset)
        dates = viewer_dates(dataset) if dataset.database else None
        sites.append({"id": dataset.id, "crawl_id": graph["crawl_id"],
                      "has_analytics": dataset.database is not None,
                      "dates": dates})
    providers = []
    if settings.ai is not None:
        from ..ai.providers import StructuredProvider
        for profile in settings.ai.profiles:
            StructuredProvider(profile.kind, profile.base_url, profile.api_key,
                               profile.max_output_tokens, profile.timeout_seconds,
                               profile.ca_file)
            providers.append({"provider": profile.kind, "model": profile.model})
    taxonomy = None
    if settings.taxonomy is not None:
        from ..intelligence.taxonomy import load_taxonomy
        value = load_taxonomy(settings.taxonomy)
        taxonomy = {"version": value.version, "revision": value.revision}
    return {"status": "configuration_valid", "sites": sites,
            "providers": providers, "taxonomy": taxonomy,
            "network_checked": False}
