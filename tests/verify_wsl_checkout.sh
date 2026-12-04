#!/usr/bin/env bash
# Real Git regression test. Use a local fixture, not WSL, APT or the network.
set -euo pipefail
repo_root="$(cd "$(dirname "$0")/.." && pwd)"
source "$repo_root/scripts/install_llama_wsl.sh"
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT
upstream="$temp/upstream"
checkout="$temp/managed/llama.cpp"
git init -q "$upstream"
git -C "$upstream" config user.name "Synthetic test"
git -C "$upstream" config user.email "fixture@example.invalid"
printf 'fixture\n' > "$upstream/model.txt"
git -C "$upstream" add model.txt
git -C "$upstream" commit -qm fixture
pinned="$(git -C "$upstream" rev-parse HEAD)"

# Redirect the exact official origin to a local fixture; disable network Git protocols.
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0="url.$upstream.insteadOf"
export GIT_CONFIG_VALUE_0=https://github.com/ggml-org/llama.cpp.git
export GIT_ALLOW_PROTOCOL=file
prepare_source "$checkout" "$pinned"
[[ "$(git -C "$checkout" rev-parse HEAD)" == "$pinned" ]]
[[ -f "$checkout/model.txt" ]]
[[ -z "$(git -C "$checkout" status --porcelain --untracked-files=no)" ]]
prepare_source "$checkout" "$pinned"
printf 'operator edit\n' > "$checkout/model.txt"
if (prepare_source "$checkout" "$pinned"); then
    echo "Expected existing tracked modifications to prevent checkout" >&2
    exit 1
fi
[[ "$(cat "$checkout/model.txt")" == "operator edit" ]]
printf 'Fresh checkout, repeat installation, and tracked-change protection passed.\n'
