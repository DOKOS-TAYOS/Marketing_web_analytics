"""Operator-only content acquisition; requires explicit authorized crawl config."""

import argparse
import json
from pathlib import Path

from ..ai.config import private_database
from ..config import load_config
from ..server.settings import load_settings
from .content import fetch_document
from .documents import DocumentStore


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    parser.add_argument("--crawl-config", type=Path)
    parser.add_argument("--site", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--confirm-authorized", action="store_true", required=True)
    args = parser.parse_args()
    settings = load_settings(args.config)
    dataset = next((item for item in settings.datasets if item.id == args.site), None)
    if dataset is None or settings.ai is None:
        parser.error("Registered dataset and private AI state directory required")
    root = settings.ai.state_directory
    path = private_database(root, "documents.sqlite")
    store = DocumentStore(path)
    if args.crawl_config is not None:
        crawl_config = load_config(args.crawl_config)
    else:
        from ..workspace import load_workspace
        crawl_config = load_workspace(args.config).select(args.site)[0].crawl
    document = fetch_document(dataset.id, dataset.graph, args.url, crawl_config)
    store.put(document)
    print(json.dumps({"site_id": dataset.id, "fetched_at": document.fetched_at,
                      "content_hash": document.content_hash, "characters": len(document.text),
                      "truncated": document.truncated}))


if __name__ == "__main__":
    main()
