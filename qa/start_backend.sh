#!/bin/sh
# (re)start the slowed mock backend on :8000. usage: MOCK_DELAY=2.5 sh qa/start_backend.sh
cd "$(dirname "$0")"
for p in $(pgrep -f "[p]ython run_backend_slow"); do kill $p; done
sleep 1
MOCK_DELAY=${MOCK_DELAY:-2.5} nohup python run_backend_slow.py > backend.log 2>&1 &
