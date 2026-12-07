#!/usr/bin/env bash
# Usage: oc login ... && OWNER=<github-user> ./deploy/openshift/setup.sh
set -euo pipefail
cd "$(dirname "$0")"
: "${OWNER:?set OWNER to your GitHub user/org (lowercase) that owns ghcr images}"
MODEL="${MODEL:-lfm3:1.7b}"
oc get secret manus-secrets >/dev/null 2>&1 || oc create secret generic manus-secrets \
  --from-literal=SECRET_KEY="$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')" \
  --from-literal=APP_TOKEN="$(openssl rand -hex 24)"
TMP=$(mktemp -d); cp ./*.yaml "$TMP"/
sed -i "s#ghcr.io/OWNER/#ghcr.io/${OWNER}/#g" "$TMP"/*.yaml
oc apply -k "$TMP"
oc rollout status deploy/ollama --timeout=600s
oc exec deploy/ollama -- ollama pull "$MODEL"
oc set env deploy/backend DEFAULT_MODEL="ollama_chat/$MODEL"
oc rollout status deploy/backend --timeout=600s
if [[ -n "${LIVE_URL:-}" ]]; then
  sh ../smoke.sh "$LIVE_URL"
fi
echo "Backend: https://$(oc get route backend -o jsonpath='{.spec.host}')/api/health"
echo "Alexa webhook: https://$(oc get route backend -o jsonpath='{.spec.host}')/api/v1/alexa/webhook"
echo "APP_TOKEN: oc get secret manus-secrets -o jsonpath='{.data.APP_TOKEN}' | base64 -d"
