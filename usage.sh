#!/bin/sh
set -eu

if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != "--json" ]; }; then
    printf 'Usage: %s [--json]\n' "$0" >&2
    exit 2
fi

if command -v agy >/dev/null 2>&1; then
    exec agy usage "$@"
fi

agy="$HOME/Library/Application Support/Antigravity Picker/bridge/cli-check/antigravity"
if [ -x "$agy" ]; then
    exec "$agy" usage "$@"
fi

printf 'Antigravity CLI not found. Install agy v1.5.22 or later and put it on PATH.\n' >&2
exit 127
