"""Print a readable timeline of a saved real-model run: python qa/show_run.py [file.jsonl] (default: newest)."""
import glob, json, os, sys
f = sys.argv[1] if len(sys.argv) > 1 else sorted(glob.glob(os.path.join(os.path.dirname(__file__), "runs", "*.jsonl")))[-1]
print(f)
for l in open(f):
    fr = json.loads(l); d = fr.get("data") or {}; ev = fr.get("event")
    if ev == "step": print(fr["_t"], "STEP", d["id"], d["status"], d["description"][:80], "|", str(d.get("result"))[:150])
    elif ev == "message": print(fr["_t"], "MSG", d["role"], d["content"][:400])
    elif ev == "thinking": print(fr["_t"], "  th", d["text"][:90])
    elif ev in ("error", "done"): print(fr["_t"], ev.upper(), d.get("error", ""))
    elif ev == "tool" and d["status"] == "calling": print(fr["_t"], "  tool", d["function"], json.dumps(d["args"], ensure_ascii=False)[:100])
    elif ev == "tool": print(fr["_t"], "    ->", json.dumps(d.get("content"), ensure_ascii=False)[:120])
