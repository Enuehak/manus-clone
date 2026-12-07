#!/usr/bin/env bash
# Rebuild and roll out the live mc-* deployment from this checkout. Usage: oc login ... && deploy/openshift/redeploy.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
(cd "$ROOT/frontend" && npx vite build)
mkdir -p "$TMP/fe" "$TMP/be/backend"
cp -r "$ROOT/deploy/openshift/frontend-image/." "$ROOT/frontend/dist" "$TMP/fe/"
cp "$ROOT/backend/Dockerfile" "$TMP/be/Dockerfile"
cp -r "$ROOT/backend/app" "$ROOT/backend/requirements.txt" "$ROOT/backend/THIRD_PARTY_LICENSE_ai-manus.txt" "$TMP/be/backend/"
find "$TMP/be" -name __pycache__ -prune -exec rm -rf {} +
oc start-build mc-backend --from-dir="$TMP/be" --follow --wait
oc start-build mc-frontend --from-dir="$TMP/fe" --follow --wait
oc patch deploy mc-backend mc-frontend --type merge -p '{"spec":{"revisionHistoryLimit":1}}'  # the sandbox caps ReplicaSets per user
oc rollout restart deploy/mc-backend deploy/mc-frontend
oc rollout status deploy/mc-backend --timeout=600s
oc rollout status deploy/mc-frontend --timeout=300s
HOST=$(oc get route mc-frontend -o jsonpath='{.spec.host}')
curl -fsS "https://$HOST/api/health" && echo && echo "Live: https://$HOST"
