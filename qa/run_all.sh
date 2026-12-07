#!/bin/sh
# One-shot: slowed mock backend + vite dev + vite preview, then the e2e suite. Everything dies together.
set -eu
ROOT=${ROOT:-$(CDPATH='' cd "$(dirname "$0")/.." && pwd)}
# Workspace-only tool paths; harmless elsewhere.
[ -d /workspace/.tools/node/bin ] && export PATH=/workspace/.tools/node/bin:$PATH
[ -d /workspace/.libs/root ] && export LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu:/workspace/.libs/root/lib/x86_64-linux-gnu
export NO_PROXY='*'
cd "$ROOT"
RUN_DIR=${QA_RUN_DIR:-$(mktemp -d)}
mkdir -p "$RUN_DIR/screens"
PIDS=
cleanup() {
  for pid in $PIDS; do kill "$pid" 2>/dev/null || true; done
  wait || true
}
trap cleanup EXIT
# Offline search endpoint for web_search: real parser, no DuckDuckGo bot check (qa/fixtures/serve.py posts ddg.html).
python3 "$ROOT/qa/fixtures/serve.py" > "$RUN_DIR/fixtures.log" 2>&1 &
PIDS="$PIDS $!"
export SEARCH_ENDPOINT=http://127.0.0.1:8899/ddg.html
if [ "${1:-}" = --eval ] || [ "${1:-}" = --quality ]; then
  export MOCK_DELAY=0
fi
(cd backend && DATA_DIR="$RUN_DIR/data" DEFAULT_MODEL=mock SANDBOX_MODE=local MOCK_DELAY=${MOCK_DELAY-2.5} exec python3 ../qa/run_backend_slow.py) > "$RUN_DIR/backend.log" 2>&1 &
PIDS="$PIDS $!"
(cd frontend && exec node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort) > "$RUN_DIR/vite.log" 2>&1 &
PIDS="$PIDS $!"
(cd frontend && exec node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 4180 --strictPort) > "$RUN_DIR/preview.log" 2>&1 &
PIDS="$PIDS $!"
for i in $(seq 1 40); do
  b=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/api/health || true)
  d=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:5173/ || true)
  p=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:4180/ || true)
  f=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8899/ddg.html || true)
  [ "$b" = 200 ] && [ "$d" = 200 ] && [ "$p" = 200 ] && [ "$f" = 200 ] && break
  sleep 1
done
echo "ready: backend=$b dev=$d preview=$p fixture=$f; logs: $RUN_DIR"
if [ "$b" != 200 ] || [ "$d" != 200 ] || [ "$p" != 200 ] || [ "$f" != 200 ]; then
  tail -30 "$RUN_DIR"/*.log
  exit 1
fi
case "${1:-}" in
  --quality) shift; python3 -m qa.tools.quality --base http://127.0.0.1:4180 "$@" ;;
  --eval) shift; python3 -m qa.eval_model --mock --ws ws://127.0.0.1:8000/api/v1/ws/chat "$@" ;;
  *) python3 qa/e2e_test.py --base http://127.0.0.1:5173 --preview http://127.0.0.1:4180 --shots "$RUN_DIR/screens" "$@" ;;
esac
