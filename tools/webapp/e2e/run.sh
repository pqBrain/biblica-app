#!/usr/bin/env bash
# Web UI end-to-end tests (P8.3j). Python Playwright through uv; Chromium and WebKit (the
# iPhone and iPad emulation of test_responsive.py, P8.3m) are installed once.
#   tools/webapp/e2e/run.sh                 # test server from this checkout on a free port
#   tools/webapp/e2e/run.sh -k chat         # pytest arguments pass through
#   E2E_BASE=http://127.0.0.1:8771 tools/webapp/e2e/run.sh
#   E2E_LABEL=before tools/webapp/e2e/run.sh   # screenshots in build/e2e/before/
#   tools/webapp/e2e/run.sh -n 3            # 3 workers, each with its own test server (P8.5m)
set -euo pipefail
cd "$(dirname "$0")/../../.."
PW="uv run --quiet --with pytest>=8 --with pytest-xdist>=3.6 --with playwright==1.57.0"
$PW python -m playwright install chromium webkit >/dev/null
exec $PW python -m pytest tools/webapp/e2e -p no:cacheprovider -q --tb=short "$@"
