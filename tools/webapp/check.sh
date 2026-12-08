#!/usr/bin/env bash
# Front-end checks of the web UI (P8.3j), dev only (nothing here runs in production):
#   1. tsc --checkJs --noEmit over tools/webapp/static (JSDoc types, tools/webapp/tsconfig.json;
#      needs Node: npx fetches TypeScript once), and html.js again under `strict` (tsconfig.strict.json),
#   2. the Playwright end-to-end journeys (tools/webapp/e2e, Python through uv).
#
#   tools/webapp/check.sh              # both
#   tools/webapp/check.sh types        # tsc only (seconds)
#   tools/webapp/check.sh e2e -k chat  # e2e only; pytest arguments pass through
#
# With the library and index (build/, book folders) the e2e suite runs all journeys (about a
# minute after the models load); without them (CI) the journeys that need them skip themselves.
set -euo pipefail
cd "$(dirname "$0")/../.."
what="${1:-all}"; [ $# -gt 0 ] && shift
TS="typescript@5.7.3"
if [ "$what" = all ] || [ "$what" = types ]; then
  echo "== tsc ($TS)"
  npx -y -p "$TS" tsc -p tools/webapp
  npx -y -p "$TS" tsc -p tools/webapp/tsconfig.strict.json     # P8.15: html.js under full strict
  echo "tsc: no errors"
fi
if [ "$what" = all ] || [ "$what" = e2e ]; then
  echo "== Playwright e2e"
  tools/webapp/e2e/run.sh "$@"
fi
