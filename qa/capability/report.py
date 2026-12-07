"""Render measured rows only; absent trials are never counted as successes or failures."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean

from faults import CASES, HERE
from tasks import BROWSER, TASKS


def read(path, key):
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
    return {str(row[key]): row for row in rows}


def status(row, rows=None):
    if row is None:
        blocked = next((r["unmeasured"] for r in (rows or {}).values()
                        if r.get("unmeasured") == "HTTP 429 (daily quota)"), None)
        if blocked:
            return f"미측정 (이전 문항: {blocked})"
        return "미측정"
    return f"미측정 ({row['unmeasured']})" if row.get("unmeasured") else "성공" if row["success"] else "실패"


def measured(rows):
    return {key: row for key, row in rows.items() if isinstance(row["success"], bool)}


def fraction(rows):
    rows = [r for r in rows if isinstance(r["success"], bool)]
    n = len(rows)
    return f"{sum(r['success'] for r in rows)}/{n} ({sum(r['success'] for r in rows) / n:.1%})" if n else "—"


def compared(out, before, after):
    matched = sorted(measured(before).keys() & measured(after).keys())
    print(f"동일 문항 {len(matched)}개에서 비교: 전 {fraction(before[x] for x in matched)} → "
          f"후 {fraction(after[x] for x in matched)}.", file=out)
    return matched


def bench(out, heading, tasks, before, after, browser=False):
    print(f"\n## {heading}\n", file=out)
    print(f"관측: 전 {fraction(before.values())}, 후 {fraction(after.values())} (전체 {len(tasks)}개).", file=out)
    matched = compared(out, before, after)
    if browser and matched:
        print(f"대응 과제 평균 계획 단계: {mean(before[x]['steps'] for x in matched):.2f} → "
              f"{mean(after[x]['steps'] for x in matched):.2f}.", file=out)
    print("\n| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |", file=out)
    print("|---|---|---|---|", file=out)
    for task in tasks:
        a, b = before.get(task.id), after.get(task.id)

        def data(row, rows):
            if not row or row.get("unmeasured"):
                return status(row, rows)
            return " / ".join(str(x) for x in (status(row), *(row[k] for k in
                              ("seconds", "tools", "retries", "errors", "steps"))))

        print(f"| {task.id} | {data(a, before)} | {data(b, after)} | {(a or {}).get('reason') or '—'} → "
              f"{(b or {}).get('reason') or '—'} |", file=out)


def report(inputs, out, prefix=""):
    print("# 작업 능력 실측\n\n기준 리비전: `face747` (PR #13 브랜치를 합친 직후). "
          "성공률의 분모는 채점을 마친 과제입니다. 미측정은 실패나 성공에 포함하지 않습니다. "
          "사유가 없는 미측정 항목은 보고서 생성 시점에 해당 실행의 채점 기록이 없습니다. "
          "재현 명령은 [README](README.md)를 참고하세요.", file=out)

    def load(name, key):
        return read(inputs / f"{prefix}{name}.jsonl", key)

    general_after = load("after-general-initial", "task") | load("after-general", "task")
    bench(out, "일반 작업 (Groq GPT OSS 120B)", TASKS, load("before-general", "task"), general_after)
    browser_before = load("before-browser-parallel", "task") | load("before-browser", "task")
    bench(out, "로컬 브라우저 제어 (Groq GPT OSS 120B)", BROWSER, browser_before,
          load("after-browser", "task"), browser=True)
    print("\n## 한국어 첫 행동 이해 (목표 ≥96%, 100문항)와 상황 판단 (33문항)\n", file=out)
    print("| 모델 | 한국어 전 / 후 관측 | 한국어 대응 정확도 (전 → 후) | 상황 판단 전 / 후 관측 | 상황 판단 대응 정확도 (전 → 후) |", file=out)
    print("|---|---|---|---|---|", file=out)

    def pair(before, after):
        matched = measured(before).keys() & measured(after).keys()
        return (f"{fraction(before.values())} / {fraction(after.values())}",
                f"{fraction(before[x] for x in matched)} → {fraction(after[x] for x in matched)}")

    scored = {"한국어": [], "상황 판단": []}
    for label, model in (("Ollama lfm3:1.7b", "local"),
                         ("Gemini Flash Lite Latest", "gemini"),
                         ("Groq GPT OSS 120B", "groq")):
        before = load(f"before-ko-{model}", "id")
        if model == "local":
            before = load("before-ko-local-live", "id") or before
        after = load(f"after-ko-{model}", "id")
        ko = pair(before, after)
        scored["한국어"].extend((before, after))
        jbefore = load(f"before-judgment-{model}", "id")
        jafter = load(f"after-judgment-{model}", "id")
        judgment = pair(jbefore, jafter)
        scored["상황 판단"].extend((jbefore, jafter))
        print("| " + " | ".join((label, *ko, *judgment)) + " |", file=out)
    for heading, filename in (("한국어", "ko/cases.tsv"), ("상황 판단", "judgment.tsv")):
        print(f"\n### {heading} 문항별 판정\n", file=out)
        print("| 번호 | 유형 | 로컬 전 | 로컬 후 | Gemini 전 | Gemini 후 | Groq 전 | Groq 후 |", file=out)
        print("|---|---|---|---|---|---|---|---|", file=out)
        with (HERE / filename).open(encoding="utf-8") as table:
            for id, case in enumerate(csv.DictReader(table, delimiter="\t"), 1):
                print("| " + " | ".join((str(id), case["category"],
                      *(status(rows.get(str(id)), rows) for rows in scored[heading]))) + " |", file=out)
    print("\n## 장애 주입 (실모델, Ollama lfm3:1.7b)\n", file=out)
    before = load("before-faults-local", "task")
    after = load("after-faults-local", "task")
    compared(out, before, after)
    scripted_before = read(inputs / "before-faults-scripted.jsonl", "task")
    scripted_after = read(inputs / "after-faults-scripted.jsonl", "task")
    print(f"결정적 모의 시험: 전 {fraction(scripted_before.values())} → 후 {fraction(scripted_after.values())}.", file=out)
    print("\n| 상황 | 실모델 전 | 실모델 후 | 실모델 주입 확인 (전 → 후) | 모의 전 | 모의 후 |", file=out)
    print("|---|---|---|---|---|---|", file=out)
    for task in CASES:
        a, b = before.get(task), after.get(task)
        print(f"| {task} | {status(a, before)} | {status(b, after)} | "
              f"{a['injected'] if a else '—'} → {b['injected'] if b else '—'} | "
              f"{status(scripted_before.get(task))} | {status(scripted_after.get(task))} |", file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("--prefix", default="")
    args = parser.parse_args()
    import sys
    report(args.inputs, sys.stdout, args.prefix)


if __name__ == "__main__":
    main()
