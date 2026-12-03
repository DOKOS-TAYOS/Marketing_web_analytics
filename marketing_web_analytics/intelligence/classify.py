"""Operator-only incremental semantic classification with explicit provider choice."""

import argparse
import json
from datetime import date
from pathlib import Path

from ..ai.config import private_database
from ..ai.runtime import build_engines
from ..server.settings import load_settings
from .semantic import LabelStore, classify_terms
from .taxonomy import load_taxonomy
from .trends import analyze_terms


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--taxonomy", type=Path, required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--provider", choices=("openai", "llama_cpp"), required=True)
    parser.add_argument("--max-new", type=int, default=120)
    parser.add_argument("--allow-cloud", action="store_true")
    parser.add_argument("--max-cost-nanos", type=int, help="Optional estimated job budget in nano-USD")
    args = parser.parse_args()
    settings = load_settings(args.config)
    dataset = next((item for item in settings.datasets if item.id == args.site), None)
    if dataset is None or settings.ai is None:
        parser.error("Registered dataset and AI profile required")
    if args.provider == "openai" and not args.allow_cloud:
        parser.error("OpenAI requires --allow-cloud and an authorized transfer")
    engine = build_engines(settings.ai).get(args.provider)
    if engine is None:
        parser.error("Selected provider not configured")
    report = analyze_terms(dataset, args.start, args.end)
    terms = [term["query"] for term in report["terms"] if term["current"] is not None]
    store = LabelStore(private_database(settings.ai.state_directory, "query-labels.sqlite"))
    result = classify_terms(dataset.id, terms, load_taxonomy(args.taxonomy),
                            engine, store, max_new=args.max_new, allow_cloud=args.allow_cloud,
                            max_cost_nanos=args.max_cost_nanos)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
