#!/usr/bin/env bash
# Deploy manus-clone to enuehak-dev from a host that can reach the cluster API (:6443).
#
# The API port is blocked from the Pickle workspace, so this is meant for a jump host
# (the GCP free-bot-vm when it is reachable, or any machine with `oc` and network).
#
#   export OC_TOKEN="$(cat ~/.oc_token)"        # service account salt-ci, valid until 2027-11-28
#   ./deploy/openshift/from-jump-host.sh        # or: ./deploy/openshift/from-jump-host.sh https://github.com/Enuehak/manus-clone feat/thinking-live-1208
#
# It clones the branch, builds the frontend itself (node) or uses a prebuilt dist you point at
# (DIST_DIR), uploads binary builds for mc-backend and mc-frontend, and rolls them out one at a time.
set -euo pipefail
REPO="${1:-https://github.com/Enuehak/manus-clone}"
REF="${2:-feat/thinking-live-1208}"
SERVER="${OPENSHIFT_SERVER:-https://api.rm2.thpm.p1.openshiftapps.com:6443}"
: "${OC_TOKEN:?set OC_TOKEN (service account token for enuehak-dev)}"
command -v oc >/dev/null || {
  echo "oc is not installed. Download it first, e.g.:" >&2
  echo "  curl -fsSL https://mirror.openshift.com/pub/openshift-v4/clients/ocp/stable/openshift-client-linux.tar.gz | tar xz -C /usr/local/bin oc" >&2
  exit 1
}
oc login --token="$OC_TOKEN" --server="$SERVER" >/dev/null
oc project enuehak-dev >/dev/null
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
git clone --depth 1 --branch "$REF" "$REPO" "$WORK/mc"
cd "$WORK/mc"
if [[ -n "${DIST_DIR:-}" ]]; then
  rm -rf frontend/dist && cp -r "$DIST_DIR" frontend/dist   # a dist/ built elsewhere (scp'd from the workspace)
elif command -v node >/dev/null; then
  (cd frontend && npx vite build)
else
  echo "node is not installed and DIST_DIR was not given: frontend/dist cannot be produced here." >&2
  echo "Either install node, or scp the workspace's frontend/dist to this host and pass DIST_DIR=<path>." >&2
  exit 1
fi
SKIP_FRONTEND_BUILD=1 ./deploy/openshift/redeploy.sh
