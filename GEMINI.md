# GEMINI.md — rules for the Gemini handoff agent

- Start from `HANDOFF.md` on branch `devin/22-integration-all`; it holds current state, known failures and deploy steps.
- Work on a new branch, open a PR against `devin/22-integration-all`. Never push to `main`, never merge.
- Verify before claiming: `python -m pytest tests -q`, `cd frontend && npx vite build`, `sh qa/run_all.sh` (e2e). Report measured numbers.
- Korean in, Korean out: UI text, status lines and answers follow the user's language; keep search queries in the user's own spelling.
- Workers (`worker-fanout.yml`) run only when the owner asks — no schedules/cron.
- Never print, log or commit secrets/API keys. Do not copy Manus/Claude/Poe proprietary code, logos or icons.
- OpenShift: touch only `mc-*` resources in project `enuehak-dev`; deploy with `bash deploy/openshift/redeploy.sh`.
