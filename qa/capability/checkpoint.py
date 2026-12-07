"""Append-only item checkpoints; quota interruptions can be retried on resume."""
import json


def completed(path, key):
    if not path.is_file():
        return set()
    return {
        row[key] for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())
        if not row.get("unmeasured")
    }


def record(out, row, quota):
    blocked = quota.blocked if not row["success"] else ""
    if blocked:
        row.update(unmeasured=blocked, success=None)
    line = json.dumps(row, ensure_ascii=False)
    print(line, file=out, flush=True)
    print(line, flush=True)
    if blocked:
        print(f"Stopped at checkpoint: {blocked}", flush=True)
        raise SystemExit(75 if blocked == "HTTP 429 (retryable quota)" else 2)
