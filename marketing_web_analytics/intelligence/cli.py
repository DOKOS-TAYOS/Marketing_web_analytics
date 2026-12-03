"""Run a bounded, zero-API-cost commercial analysis from the operator CLI."""

import argparse
import json
from datetime import date
from pathlib import Path

from ..server.settings import load_settings
from .analysis import report
from .taxonomy import load_taxonomy


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--taxonomy", type=Path, required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--clusters", action="store_true")
    parser.add_argument("--provider", choices=("openai", "llama_cpp"), help="Read stored labels; no inference")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = load_settings(args.config)
    dataset = next((item for item in settings.datasets if item.id == args.site), None)
    if dataset is None:
        parser.error("Unknown dataset")
    taxonomy = load_taxonomy(args.taxonomy)
    manual_loader = semantic_loader = None
    if settings.analysis_state is not None:
        from ..ai.config import private_database
        from .review import ReviewStore
        reviews = ReviewStore(private_database(settings.analysis_state, "manual-labels.sqlite"))
        manual_loader = lambda terms: reviews.get(dataset.id, taxonomy, terms)
    if args.provider:
        if settings.ai is None:
            parser.error("AI configuration required to select stored labels")
        from ..ai.config import private_database
        from ..ai.runtime import build_engines
        from .semantic import LabelStore, label_scope
        engine = build_engines(settings.ai).get(args.provider)
        if engine is None:
            parser.error("Selected provider not configured")
        labels = LabelStore(private_database(settings.ai.state_directory, "query-labels.sqlite"))
        scope = label_scope(dataset.id, taxonomy, engine)
        semantic_loader = lambda terms: labels.get(scope, terms)
    data = report(dataset, args.start, args.end, taxonomy, include_clusters=args.clusters,
                  manual_loader=manual_loader, semantic_loader=semantic_loader)
    # Refuse to overwrite any existing file, including original datasets.
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
