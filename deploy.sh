#!/usr/bin/env bash
# Run inside OpenShift Web Terminal (already logged in), project enuehak-dev. Touches mc-backend/mc-frontend only.
set -euo pipefail
cd "$(dirname "$0")"
oc project enuehak-dev
for d in mc-backend mc-frontend; do echo "$d before: $(oc get deploy $d -o jsonpath='{.spec.template.spec.containers[0].image}')"; done
oc get istag -o name | grep -E 'mc-(backend|frontend)' || true
oc start-build mc-backend --from-dir=be --follow --wait
oc start-build mc-frontend --from-dir=fe --follow --wait
oc patch deploy mc-backend mc-frontend --type merge -p '{"spec":{"revisionHistoryLimit":0}}'
for d in mc-backend mc-frontend; do
  oc rollout status "deploy/$d" --timeout=600s
  oc rollout restart "deploy/$d"
  oc rollout status "deploy/$d" --timeout=600s
done
HOST=$(oc get route mc-frontend -o jsonpath='{.spec.host}')
curl -fsS "https://$HOST/api/health" && echo && echo "Live: https://$HOST"
