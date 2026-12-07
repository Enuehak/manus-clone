#!/bin/sh
# Runs the e2e suite N times (default 2), logs to qa/e2e_runs.log. Needs backend :8000, vite dev :5173, vite preview :4180.
cd "$(dirname "$0")/.."
N=${1:-2}; : > qa/e2e_runs.log
i=1; while [ $i -le $N ]; do echo "=== run $i $(date -u +%H:%M:%S)Z" >> qa/e2e_runs.log; NO_PROXY='*' python qa/e2e_test.py >> qa/e2e_runs.log 2>&1; i=$((i+1)); done
echo "=== finished" >> qa/e2e_runs.log
