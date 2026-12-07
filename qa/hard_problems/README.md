# Hard-problem benchmark

Twenty independently graded tasks: 4 math/reasoning, 5 algorithms, 3 bug fixes,
3 data analyses, 3 multi-source reconciliations, and 2 Korean compound requests.
The research problems use fixed local sources to keep inputs identical across runs.
The agent gets only the request and input files. JSON answers are compared to the
gold value; Python solutions run against hidden input cases with an eight-second
test limit, and the grader compares their output outside the test process. Inputs
other than the designated solution file must stay unchanged.

The hidden Python grader requires Docker and a local `python:3.12-slim`
image (`docker pull python:3.12-slim`). It runs without network access, host
mounts, or inherited host environment variables. This isolates grading, not
the separate LocalSandbox used by the agent during the benchmark.
If the grader is unavailable, the item is recorded as unmeasured and retried
when the same checkpoint is resumed.

Run from the repository root, with the project's Python environment active:

```sh
export OLLAMA_BASE_URL=http://127.0.0.1:11434
python -m qa.hard_problems.run --target /path/to/baseline --model local --output /path/to/before-local.jsonl
python -m qa.hard_problems.run --model local --output /path/to/after-local.jsonl
```

Use `--model gemini` or `--model groq` with the corresponding free API key in
the environment. Each comparison uses the same explicit model for planning and
execution, deterministic sampling, and the same 300-second task deadline.
No model fallback is used in the benchmark so scores aren't attributed to a
different provider. Reusing a JSONL path resumes at the first ungraded item.
A temporary quota error is retried with backoff; a daily limit stops the run.

For real-model latency samples, repeat with `--mode fast` and `--mode balanced`
on each revision with `--only congruences fix-rotation weighted-sla` and
separate output paths. Wall time includes sandbox lifecycle and grading.
Model request counts count actual provider attempts made by the benchmark adapter.

The improved deep workflow limits each run to 32 model decisions, 32 underlying
provider requests (including retries and fallback), and 240 seconds of active
execution before budget cancellation and sandbox cleanup. An explicit browser
handoff pauses the execution timer and has its own 600-second limit. Deep child agents run in the
same process to share the budget. Fast and balanced do not use these limits or
the deep-only reasoning prompts.
