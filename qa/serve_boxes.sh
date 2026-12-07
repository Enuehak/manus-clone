#!/bin/sh
# QA boxes for a fast iteration loop (same seams as qa/run_all.sh, but starts only the servers and
# leaves them running so single tests can be run in separate calls).
ROOT=/workspace/work/manus-clone-v0.2/manus-clone
export PATH=/workspace/.tools/node/bin:$PATH
export LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu:/workspace/.libs/root/lib/x86_64-linux-gnu
export NO_PROXY='*'
cd "$ROOT"
python3 "$ROOT/qa/fixtures/serve.py" > /dev/null 2>&1 &
export SEARCH_ENDPOINT=http://127.0.0.1:8899/ddg.html
(cd backend && DATA_DIR=/workspace/.qa-data DEFAULT_MODEL=mock SANDBOX_MODE=local MOCK_DELAY=${MOCK_DELAY:-2.5} python3 ../qa/run_backend_slow.py > "$ROOT/qa/backend.log" 2>&1) &
(cd frontend && npx vite --host 127.0.0.1 --port 5173 --strictPort > "$ROOT/qa/vite.log" 2>&1) &
for i in $(seq 1 40); do
  b=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/api/health || true)
  d=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:5173/ || true)
  [ "$b" = 200 ] && [ "$d" = 200 ] && break
  sleep 1
done
echo "ready backend=$b dev=$d"
