#!/bin/sh
# One-shot: slowed mock backend + vite dev + vite preview, then the e2e suite. Everything dies together.
set -e
ROOT=${ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
# Workspace-only tool paths; harmless elsewhere.
[ -d /workspace/.tools/node/bin ] && export PATH=/workspace/.tools/node/bin:$PATH
[ -d /workspace/.libs/root ] && export LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu:/workspace/.libs/root/lib/x86_64-linux-gnu
export NO_PROXY='*'
cd "$ROOT"
mkdir -p qa/screens
# Offline search endpoint for web_search: real parser, no DuckDuckGo bot check (qa/fixtures/serve.py posts ddg.html).
python3 "$ROOT/qa/fixtures/serve.py" > /dev/null 2>&1 &
FPID=$!
export SEARCH_ENDPOINT=http://127.0.0.1:8899/ddg.html
(cd backend && DATA_DIR=$(mktemp -d) DEFAULT_MODEL=mock SANDBOX_MODE=local MOCK_DELAY=${MOCK_DELAY:-2.5} python3 ../qa/run_backend_slow.py > "$ROOT/qa/backend.log" 2>&1) &
BPID=$!
(cd frontend && npx vite --host 127.0.0.1 --port 5173 --strictPort > "$ROOT/qa/vite.log" 2>&1) &
VPID=$!
(cd frontend && npx vite preview --host 127.0.0.1 --port 4180 --strictPort > "$ROOT/qa/preview.log" 2>&1) &
PVPID=$!
trap 'kill $BPID $VPID $PVPID $FPID 2>/dev/null' EXIT
for i in $(seq 1 40); do
  b=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/api/health || true)
  d=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:5173/ || true)
  p=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:4180/ || true)
  [ "$b" = 200 ] && [ "$d" = 200 ] && [ "$p" = 200 ] && break
  sleep 1
done
echo "ready: backend=$b dev=$d preview=$p"
python3 qa/e2e_test.py --base http://127.0.0.1:5173 --preview http://127.0.0.1:4180 --shots "$ROOT/qa/screens" "$@" 2>&1 | tail -30
