"""Prompts and independent oracles for the hard-problem benchmark."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Problem:
    id: str
    category: str
    request: str
    expected: object
    inputs: dict[str, str] = field(default_factory=dict)
    cases: tuple = ()

    @property
    def prompt(self):
        output = ("Implement solve(*args) in solution.py with Python 3 standard library only. "
                  "Do not read stdin or print from solve. Run your own tests before finishing."
                  if self.cases else
                  "Write only the requested JSON value to answer.json. Verify the saved result before finishing.")
        return f"{self.request} {output}"


def code(id, request, cases, starter="", category="algorithm"):
    return Problem(id, category, request, None,
                   {"solution.py": starter} if starter else {}, tuple(cases))


EVENTS = {"events.csv": """id,group,amount,day,state
1,A,8,2026-01-01,ok
2,B,4,2026-01-02,ok
1,A,11,2026-01-04,void
3,A,7,2026-01-03,ok
2,B,9,2026-01-05,ok
4,B,-3,2026-01-01,ok
5,C,6,2026-01-01,void
6,A,12,2026-01-01,ok
"""}

PROBLEMS = (
    Problem("congruences", "reasoning",
            "Find the smallest integer greater than 1000 giving remainders 3, 4, 5 on division by 7, 9, 11 respectively. Return one integer.", 1039),
    Problem("paths", "reasoning",
            "Walk from (0,0) to (6,5) using unit east/north moves without touching (2,2) or (4,3). How many walks? Return one integer.", 150),
    Problem("probability", "reasoning",
            "Draw three balls uniformly without replacement from 5 red, 4 blue, 3 green. Conditional on at least one green, find the probability of exactly two red. Return [numerator,denominator] in lowest terms.", [15, 68]),
    Problem("schedule", "reasoning",
            "Unlimited workers; jobs A:4, B:7, C:3 after A, D:6 after both A/B, E:5 after B, F:2 after C/D/E. At minute 5, job E duration increases to 9 (had not started). Give [project completion minute, E earliest start] from time 0.", [18, 7]),
    code("merge-intervals", "Given a list of integer half-open intervals, ignore empty intervals and merge overlaps AND touching endpoints. Return sorted pairs as lists.",
         [(([[4, 6], [1, 4], [8, 8], [9, 11], [10, 12]],), [[1, 6], [9, 12]]),
          (([],), []), (([[-4, -1], [-3, 0], [1, 2]],), [[-4, 0], [1, 2]])]),
    code("bounded-change", "Given pairs [denomination, maximum count] with distinct positive denominations and a nonnegative target, return the minimum coins for exact change, or -1.",
         [(([[1, 4], [3, 2], [4, 1]], 6), 2), (([[4, 1], [6, 1]], 8), -1),
          (([[1, 1], [5, 1], [7, 2]], 15), 3), (([], 0), 0)]),
    code("topological-order", "Given unique string node names and [prerequisite, dependent] directed edges, return the lexicographically smallest topological order, or [] for any cycle. Repeated edges count once.",
         [((["c", "a", "b", "d"], [["b", "c"], ["a", "c"], ["a", "c"]]), ["a", "b", "c", "d"]),
          ((["a", "b"], [["a", "b"], ["b", "a"]]), []),
          ((["x", "a", "z"], [["z", "a"]]), ["x", "z", "a"])]),
    code("shortest-grid", "Given a rectangular list of strings with S, T, walls #, and open ., return shortest orthogonal distance S to T if you can cross at most one wall cell, or -1.",
         [((["S#T"],), 2), ((["S##T"],), -1), ((["S#..", ".##T", "...."],), 4),
          ((["S..#", "##.#", "..#T"],), 5)]),
    code("rolling-median", "Given a list of integers and window size k, return sliding medians multiplied by 2 (integers). Invalid k yields [].",
         [(([9, -3, 2, 2, 8], 2), [6, -1, 4, 10]), (([7, 2, 2, 9], 3), [4, 4]),
          (([5], 0), []), (([-8], 1), [-16])]),
    code("fix-rle", "Repair solution.py: given a string, return a list of [character, run length] for consecutive runs in order, including the final run; handle empty and Unicode strings.",
         [(("aaééa",), [["a", 2], ["é", 2], ["a", 1]]), (("",), []),
          (("bbb",), [["b", 3]])],
         "def solve(s):\n    result = []\n    for c in s:\n        if result and c == result[0][0]:\n            result[-1][1] += 1\n        else:\n            result.append([c, 1])\n    return result[:-1]\n", "bug-fix"),
    code("fix-rotation", "Repair solution.py: return a new list rotated right by k; negative k rotates left, and empty lists remain empty.",
         [(([1, 2, 3], 7), [3, 1, 2]), (([1, 2, 3, 4], -1), [2, 3, 4, 1]),
          (([], 20), []), (([1, 2], 0), [1, 2])],
         "def solve(items, k):\n    return items[k:] + items[:k]\n", "bug-fix"),
    code("fix-totals", "Repair solution.py: rows are [department, quantity, unit_price, cancelled]. Ignore cancelled rows, sum signed quantity times unit_price per department, and preserve departments with valid rows totalling zero.",
         [(([["x", 2, 3, False], ["x", -1, 6, False], ["y", 2, 2, True]],), {"x": 0}),
          (([["a", 3, 9, False], ["b", 1, 2, False], ["a", 2, 7, False]],), {"a": 41, "b": 2}),
          (([],), {})],
         "def solve(rows):\n    total = {}\n    for dept, qty, price, cancelled in rows:\n        total[dept] = qty + price\n    return total\n", "bug-fix"),
    Problem("latest-ledger", "data",
            "Read events.csv. Keep only the latest day per id BEFORE discarding void records; sum remaining amounts by group. Return a JSON object mapping group to sum.", {"A": 19, "B": 6}, EVENTS),
    Problem("ledger-median", "data",
            "Read events.csv. Discard void rows BEFORE taking the latest remaining row per id. Return the median of the remaining signed amounts as a number.", 8, EVENTS),
    Problem("weighted-sla", "data",
            "Join tickets.csv to teams.csv by team. Exclude cancelled tickets, count tickets strictly above their teams' SLA, and sum their weights. Return [count, weight].",
            [2, 11], {"tickets.csv": "team,minutes,weight,state\na,10,2,done\na,11,4,done\nb,21,8,cancelled\nb,22,7,done\nb,20,3,done\n",
                      "teams.csv": "team,sla\na,10\nb,20\n"}),
    Problem("signed-sources", "research",
            "Synthesize east-draft.txt, east-final.txt and west.txt. Use the signed East count, keep the West count, and return the object with exactly keys east, west, combined, supersedes (the replaced filename).",
            {"east": 417, "west": 582, "combined": 999, "supersedes": "east-draft.txt"},
            {"east-draft.txt": "Preliminary forecast: East counted 401.", "east-final.txt": "Signed correction: East counted 417.",
             "west.txt": "Signed tally: West counted 582; independent of East."}),
    Problem("source-overlap", "research",
            "Reconcile north.txt, south.txt and audit.txt. Return a JSON object with exactly keys valid_distinct and excluded (sorted array of excluded IDs). Do not count duplicates.",
            {"valid_distinct": 5, "excluded": ["A2", "B7"]},
            {"north.txt": "North roster: A1 A2 A4 B1", "south.txt": "South roster: A4 B7 C3 C9",
             "audit.txt": "A2 withdrawn; B7 is a test record; A4 is the same person in both rosters."}),
    Problem("source-policy", "research",
            "Use policy.txt, log.txt and amendment.txt. For each log visit, use the rule in effect on its date, then return the sorted JSON array of eligible IDs. An exact threshold qualifies.",
            ["M2", "M4", "M5"], {"policy.txt": "Minimum stay 40 minutes as of 2026-01-01.",
                                 "amendment.txt": "Beginning 2026-02-01 inclusive, minimum drops to 25 minutes.",
                                 "log.txt": "M1 2026-01-31 39\nM2 2026-01-30 40\nM3 2026-01-31 25\nM4 2026-02-01 25\nM5 2026-02-02 41\n"}),
    Problem("korean-ledger", "korean",
            "events.csv 좀 봐줘. 취소(void)는 먼저 빼고, 같은 id면 제일 최근 것만 남겨. 그리고 음수 금액도 빼지 말고 그룹별로 합쳐서 A, B 순서의 JSON 배열로 줘.",
            [27, 6], EVENTS),
    Problem("korean-priorities", "korean",
            "orders.txt에서 미완료만 보되 보류는 미완료에 넣지 말아 줘. 금액이 2만 원 이상인 것 중 마감일이 빠른 순서, 날짜가 같으면 금액이 큰 순서로 주문 번호만 JSON 배열에 넣어. 원본은 건드리지 마.",
            ["K4", "K2", "K5"], {"orders.txt": "K1 보류 99000 2026-04-01\nK2 미완료 20000 2026-04-02\nK3 완료 28000 2026-04-01\nK4 미완료 31000 2026-04-02\nK5 미완료 88000 2026-04-03\nK6 미완료 19999 2026-04-01\n"}),
)
