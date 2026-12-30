#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$script_dir/../m4b-tool.lock"

context_dir="${1:?usage: download-m4b-tool-context.sh CONTEXT_DIRECTORY}"
mkdir -p "$context_dir"

m4b_tool_url="${M4B_TOOL_URL_OVERRIDE:-$M4B_TOOL_URL}"
m4b_tool_sha256="${M4B_TOOL_SHA256_OVERRIDE:-$M4B_TOOL_SHA256}"
m4b_tool_file="$context_dir/m4b-tool.phar"

curl --fail --location --silent --show-error \
    --connect-timeout 30 --max-time 300 \
    --retry 3 --retry-all-errors --retry-delay 5 --retry-max-time 1200 \
    "$m4b_tool_url" -o "$m4b_tool_file"
printf '%s  %s\n' "$m4b_tool_sha256" "$m4b_tool_file" | sha256sum --check --status || {
    echo "SHA-256 verification failed for the pinned M4B tool" >&2
    exit 1
}
