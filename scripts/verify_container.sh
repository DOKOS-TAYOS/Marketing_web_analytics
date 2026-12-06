#!/usr/bin/env bash
# Synthetic smoke test. Never reads the operator's .env or corporate datasets.
set -euo pipefail
root="$(mktemp -d)"
name="mwa-ci-${RANDOM}-$$"
image="$name"
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker image rm "$image" >/dev/null 2>&1 || true
  rm -rf "$root"
}
trap cleanup EXIT
mkdir -p "$root/data" "$root/config" "$root/state/analysis"
python -m marketing_web_analytics demo --output "$root/data/demo"
cp deployment/server.container.example.toml "$root/config/server.toml"
cp config.taxonomy.example.toml "$root/config/taxonomy.toml"
docker build -t "$image" .
if [[ "${MWA_SCAN_IMAGE:-0}" == 1 ]]; then
  trivy image --image-src docker --scanners vuln --no-progress --severity HIGH,CRITICAL "$image"
fi
docker run -d --name "$name" \
  --user "$(id -u):$(id -g)" --read-only --cap-drop ALL \
  --security-opt no-new-privileges --tmpfs /tmp:rw,noexec,nosuid,nodev,size=128m \
  --memory 2g --cpus 2 --pids-limit 128 \
  --mount "type=bind,src=$root/config,dst=/config,readonly" \
  --mount "type=bind,src=$root/data,dst=/data,readonly" \
  --mount "type=bind,src=$root/state,dst=/state" \
  -e MWA_OPERATOR_PASSWORD=synthetic-password-for-ci-only \
  -p 127.0.0.1::8000 "$image"
port="$(docker port "$name" 8000/tcp | cut -d: -f2)"
url="http://127.0.0.1:$port"
for ((i=1; i<=60; i++)); do
  if curl --silent --fail --max-time 2 "$url/health" >/dev/null; then break; fi
  sleep 1
done
curl --fail --silent --show-error --max-time 5 "$url/health"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' "$url/api/v1/sites")" = 401
curl --fail --silent --show-error --user operator:synthetic-password-for-ci-only "$url/" > "$root/page.html"
grep -q 'analysis-intelligence' "$root/page.html"
curl --fail --silent --show-error --user operator:synthetic-password-for-ci-only "$url/api/v1/sites" | python -c 'import json,sys; assert json.load(sys.stdin)[0]["id"]=="demo"'
echo "Container smoke passed"
