#!/usr/bin/env bash
# Run only on an isolated CI PostgreSQL instance; never target a user's database.
set -euo pipefail
sudo systemctl start postgresql
sudo -u postgres createdb mwa_crawlseo_fixture
sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 -d mwa_crawlseo_fixture -f - < tests/fixtures/crawlseo.sql
work="$(mktemp -d)"
trap 'rm -rf "$work"; sudo -u postgres dropdb --if-exists mwa_crawlseo_fixture; sudo -u postgres dropuser --if-exists mwa_fixture_reader' EXIT
export_bundle() {
    sudo -u postgres psql -X -qAt -v ON_ERROR_STOP=1 -d mwa_crawlseo_fixture \
        -v "site_id=$1" -v "crawl_id=$2" -c 'SET ROLE mwa_fixture_reader' -f - \
        < integrations/crawlseo/export-v0.3.6.sql
}
export_bundle site-a crawl-a > "$work/export.json"
python -m marketing_web_analytics import-crawlseo "$work/export.json" --output "$work/graph.json"
python -m marketing_web_analytics validate-graph "$work/graph.json"
python - "$work/graph.json" <<'PY'
import json
import sys
from pathlib import Path
graph = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert graph["coverage"] == {"observed": 2, "discovered": 2}
assert graph["edges"][0]["count"] == 2
assert graph["crawl"]["omitted_external_links"] == 1
assert graph["crawl"]["upstream_finished_at"] == "2026-11-02T12:00:00.000Z"
assert all(node["url"].startswith("https://example.com/") for node in graph["nodes"])
PY
test -z "$(export_bundle site-a crawl-b)"
test -z "$(export_bundle site-a running)"
test -z "$(export_bundle "site-a' OR '1'='1" crawl-a)"
export_bundle site-a bad-count > "$work/bad.json"
if python -m marketing_web_analytics import-crawlseo "$work/bad.json" --output "$work/bad-graph.json"; then
    echo "Unexpected acceptance of inconsistent upstream page count" >&2
    exit 1
fi
test ! -e "$work/bad-graph.json"
