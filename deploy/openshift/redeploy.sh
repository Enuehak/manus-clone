#!/usr/bin/env bash
# Rebuild and roll out the live mc-* deployment from this checkout. Usage: oc login ... && deploy/openshift/redeploy.sh
#   SKIP_FRONTEND_BUILD=1  use the dist/ already in the tree (a jump host without node)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
if [[ "${SKIP_FRONTEND_BUILD:-0}" == "1" ]]; then
  [[ -f "$ROOT/frontend/dist/index.html" ]] || { echo "frontend/dist is missing; build it or drop SKIP_FRONTEND_BUILD" >&2; exit 1; }
  echo "frontend: using the existing dist/"
else
  (cd "$ROOT/frontend" && npx vite build)
fi
mkdir -p "$TMP/fe" "$TMP/be/backend"
cp -r "$ROOT/deploy/openshift/frontend-image/." "$ROOT/frontend/dist" "$TMP/fe/"
cp "$ROOT/backend/Dockerfile" "$TMP/be/Dockerfile"
cp -r "$ROOT/backend/app" "$ROOT/backend/requirements.txt" "$ROOT/backend/THIRD_PARTY_LICENSE_ai-manus.txt" "$TMP/be/backend/"
find "$TMP/be" -name __pycache__ -prune -exec rm -rf {} +
oc start-build mc-backend --from-dir="$TMP/be" --follow --wait
oc start-build mc-frontend --from-dir="$TMP/fe" --follow --wait
# The sandbox caps ReplicaSets per user: keep no old revisions and roll one deployment at a time.
# Only mc-* resources are touched; other deployments in the project are not ours.
oc patch deploy mc-backend mc-frontend --type merge -p '{"spec":{"revisionHistoryLimit":0}}'
for d in mc-backend mc-frontend; do
  oc rollout status "deploy/$d" --timeout=600s
  oc rollout restart "deploy/$d"
  oc rollout status "deploy/$d" --timeout=600s
done
HOST=$(oc get route mc-frontend -o jsonpath='{.spec.host}')
curl -fsS "https://$HOST/api/health" && echo && echo "Live: https://$HOST"
