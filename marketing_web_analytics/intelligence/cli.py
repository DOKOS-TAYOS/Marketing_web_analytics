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
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = load_settings(args.config)
    dataset = next((item for item in settings.datasets if item.id == args.site), None)
    if dataset is None:
        parser.error("Unknown dataset")
    data = report(dataset, args.start, args.end, load_taxonomy(args.taxonomy),
                  include_clusters=args.clusters)
    # Refuse to overwrite any existing file, including original datasets.
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
