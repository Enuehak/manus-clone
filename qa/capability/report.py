"""Render measured rows only; absent trials are never counted as successes or failures."""
import argparse
import json
from pathlib import Path
from statistics import mean

from faults import CASES
from tasks import BROWSER, TASKS


def read(path, key):
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
    return {str(row[key]): row for row in rows}


def status(row):
    return "—" if row is None else "성공" if row["success"] else "실패"


def fraction(rows):
    rows = list(rows)
    n = len(rows)
    return f"{sum(r['success'] for r in rows)}/{n} ({sum(r['success'] for r in rows) / n:.1%})" if n else "—"


def compared(out, before, after):
    matched = sorted(before.keys() & after.keys())
    print(f"동일 문항 {len(matched)}개에서 비교: 전 {fraction(before[x] for x in matched)} → "
          f"후 {fraction(after[x] for x in matched)}.", file=out)
    return matched


def bench(out, heading, tasks, before, after, browser=False):
    print(f"\n## {heading}\n", file=out)
    matched = compared(out, before, after)
    if browser and matched:
        print(f"대응 과제 평균 계획 단계: {mean(before[x]['steps'] for x in matched):.2f} → "
              f"{mean(after[x]['steps'] for x in matched):.2f}.", file=out)
    print("\n| 과제 | 전: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 후: 판정 / 초 / 호출 / 재시도 / 오류 / 단계 | 실패 근거 (전 → 후) |", file=out)
    print("|---|---|---|---|", file=out)
    for task in tasks:
        a, b = before.get(task.id), after.get(task.id)

        def data(row):
            return " / ".join(str(x) for x in (status(row), *(row[k] for k in
                              ("seconds", "tools", "retries", "errors", "steps")))) if row else "—"

        print(f"| {task.id} | {data(a)} | {data(b)} | {(a or {}).get('reason') or '—'} → "
              f"{(b or {}).get('reason') or '—'} |", file=out)


def report(inputs, out):
    print("# 작업 능력 실측\n\n기준 리비전: `face747` (PR #13 브랜치를 합친 직후). "
          "아래는 전체 평가가 끝나기 전의 부분 실측입니다. 429·503 및 긴 실행 시간으로 일부 평가가 종료되지 않았습니다. "
          "전후 실측은 각 평가에서 동일한 모델/설정을 사용했습니다. —는 미측정이며 "
          "성공률의 분모는 앞뒤 모두 끝난 과제입니다. 재현 명령은 [README](README.md)를 참고하세요.", file=out)
    general_after = read(inputs / "after-general-initial.jsonl", "task") | read(inputs / "after-general.jsonl", "task")
    bench(out, "일반 작업 (Groq GPT OSS 120B)", TASKS, read(inputs / "before-general.jsonl", "task"),
          general_after)
    browser_before = read(inputs / "before-browser-parallel.jsonl", "task") | read(inputs / "before-browser.jsonl", "task")
    bench(out, "로컬 브라우저 제어 (Groq GPT OSS 120B)", BROWSER, browser_before,
          read(inputs / "after-browser.jsonl", "task"), browser=True)
    print("\n## 한국어 첫 행동 이해 (목표 ≥96%, 100문항)와 상황 판단 (33문항)\n", file=out)
    print("| 모델 | 한국어 전 / 후 관측 | 한국어 대응 정확도 (전 → 후) | 상황 판단 전 / 후 관측 | 상황 판단 대응 정확도 (전 → 후) |", file=out)
    print("|---|---|---|---|---|", file=out)

    def pair(before, after):
        matched = before.keys() & after.keys()
        return (f"{fraction(before.values())} / {fraction(after.values())}",
                f"{fraction(before[x] for x in matched)} → {fraction(after[x] for x in matched)}")

    for label, model, baseline in (("Ollama lfm3:1.7b", "local", "local-live"),
                                   ("Gemini Flash Lite Latest", "gemini", "gemini"),
                                   ("Groq GPT OSS 120B", "groq", "groq")):
        before = read(inputs / f"before-ko-{baseline}.jsonl", "id") or read(inputs / f"before-ko-{model}.jsonl", "id")
        after = read(inputs / f"after-ko-{model}.jsonl", "id")
        ko = pair(before, after)
        judgment = pair(read(inputs / f"before-judgment-{model}.jsonl", "id"),
                        read(inputs / f"after-judgment-{model}.jsonl", "id"))
        print("| " + " | ".join((label, *ko, *judgment)) + " |", file=out)
    print("\n## 장애 주입 (실모델, Ollama lfm3:1.7b)\n", file=out)
    before = read(inputs / "before-faults-local.jsonl", "task")
    after = read(inputs / "after-faults-local.jsonl", "task")
    compared(out, before, after)
    print("\n| 상황 | 전 복구 후 완료 | 후 복구 후 완료 | 주입 확인 (전 → 후) |", file=out)
    print("|---|---|---|---|", file=out)
    for task in CASES:
        a, b = before.get(task), after.get(task)
        print(f"| {task} | {fraction([a]) if a else '—'} | {fraction([b]) if b else '—'} | "
              f"{a['injected'] if a else '—'} → {b['injected'] if b else '—'} |", file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    args = parser.parse_args()
    import sys
    report(args.inputs, sys.stdout)


if __name__ == "__main__":
    main()
