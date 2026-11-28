#!/bin/bash
# P8.3c/P8.3e smoke test, no tunnel: start the server in public mode on a spare port, send
# requests with the headers cloudflared would add (Host, CF-Connecting-IP), stop it.
# Decision 0051: the public site is open (no key); Settings stay on this Mac; POST needs our
# Origin. Usage: tools/webapp/smoke_public.sh [port]
set -u
cd "$(dirname "$0")/../.."; P=${1:-8773}; U=http://127.0.0.1:$P
CFG=$(mktemp -t biblica-smoke); echo '{}' > "$CFG"; chmod 600 "$CFG"
BIBLICA_WEB_CONFIG=$CFG BIBLICA_REPORTS=/dev/null uv run tools/webapp/server.py --port $P --no-preload --public-host biblica.example.org > /tmp/biblica-smoke.log 2>&1 &
for i in $(seq 1 60); do curl -s -o /dev/null $U/api/status && break; sleep 0.5; done
H=(-H "Host: biblica.example.org" -H "CF-Connecting-IP: 203.0.113.7")
echo "page, no key:          $(curl -s -o /dev/null -w '%{http_code}' "${H[@]}" $U/)          (expect 200)"
echo "api, no key:           $(curl -s "${H[@]}" $U/api/status | python3 -c 'import sys,json;d=json.load(sys.stdin);print("200 books",d["books"],"public",d["public"],"signed_in",d["signed_in"])')"
echo "old /login bookmark:   $(curl -s -o /dev/null -w '%{http_code} -> %{redirect_url}' "${H[@]}" $U/login)   (expect 303 -> /)"
echo "unknown public host:   $(curl -s -o /dev/null -w '%{http_code}' -H 'Host: evil.example' -H 'CF-Connecting-IP: 1.2.3.4' $U/api/status)          (expect 403)"
echo "settings via public:   $(curl -s -o /dev/null -w '%{http_code}' "${H[@]}" $U/api/settings)          (expect 403)"
echo "settings on this Mac:  $(curl -s -o /dev/null -w '%{http_code}' $U/api/settings)          (expect 200)"
B='{"book":"nobook","pdf_page":1,"kind":"other"}'
echo "report, no Origin:     $(curl -s -o /dev/null -w '%{http_code}' "${H[@]}" -H 'Content-Type: application/json' -d "$B" $U/api/report)          (expect 403)"
echo "report, other Origin:  $(curl -s -o /dev/null -w '%{http_code}' "${H[@]}" -H 'Origin: https://evil.example' -H 'Content-Type: application/json' -d "$B" $U/api/report)          (expect 403)"
echo "report, our Origin:    $(curl -s -o /dev/null -w '%{http_code}' "${H[@]}" -H 'Origin: https://biblica.example.org' -H 'Content-Type: application/json' -d "$B" $U/api/report)          (expect 400: reached, unknown book)"
echo "--- headers of the page through the tunnel:"
curl -s -D - -o /dev/null "${H[@]}" $U/ | grep -iE '^(content-security-policy|x-frame-options|strict-transport-security|x-content-type-options)' | cut -c1-90
echo "--- log (visitor IPs):"; grep -aE "203.0.113.7|1.2.3.4" /tmp/biblica-smoke.log | head -3
pkill -f "server.py --port $P"; rm -f "$CFG"
