#!/bin/sh
set -eu
base=${1%/}
case "$base" in
  https://*) ;;
  *) echo 'LIVE_URL must be a public HTTPS URL' >&2; exit 1 ;;
esac
curl --fail --silent --show-error --max-time 8 --retry 5 --retry-all-errors "$base/" >/dev/null
status=$(curl --fail --silent --show-error --max-time 8 --retry 5 --retry-all-errors "$base/api/readyz")
printf '%s\n' "$status" | python3 -c 'import json, sys; sys.exit(0 if json.load(sys.stdin).get("ok") is True else 1)'
echo 'Frontend and backend are ready'
