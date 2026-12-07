"""체험단 자동 신청 playbook — the user's own rules, kept in code instead of re-typed into prompts.

What 승범님 decided (2026-12-05):
  * face-care only (스킨케어·클렌징·마스크팩·세럼·크림 …), free product + free shipping
  * never a 선결제 페이백 (pay first, refund later) or anything adult / medical / condition-specific
  * never a campaign that requires showing their face
  * reviews are written without photos unless the platform makes a photo mandatory
  * a login, CAPTCHA, OTP, PASS or 본인인증 is the user's own moment: stop and hand it over

The agent uses this as a checklist, not as a promise: it still opens the platform, reads the current
campaign list and only applies to what matches.
"""
from __future__ import annotations

import json
import re

PLATFORMS: tuple[dict, ...] = (
    {"id": "reviewplace", "name": "리뷰플레이스", "url": "https://www.reviewplace.co.kr",
     "kind": "무료 배송형", "note": "캠페인 목록에서 '배송형' 필터, 마감 임박순"},
    {"id": "reviewnote", "name": "리뷰노트", "url": "https://www.reviewnote.co.kr",
     "kind": "무료 배송형", "note": "지역 필터가 없어 전국 캠페인만"},
    {"id": "cloudreview", "name": "클라우드리뷰", "url": "https://www.cloudreview.co.kr",
     "kind": "무료 배송형", "note": "신청 시 블로그/인스타 채널 선택 필요"},
    {"id": "revyu", "name": "레뷰", "url": "https://www.revu.net",
     "kind": "무료 배송형", "note": "본인인증은 사용자 차례 — 넘겨받고 멈춘다"},
    {"id": "dinnerqueen", "name": "디너의여왕", "url": "https://dinnerqueen.net",
     "kind": "무료 배송형", "note": "뷰티 카테고리만, 방문형은 제외"},
    {"id": "kakao", "name": "카카오 선물하기 체험단", "url": "https://gift.kakao.com",
     "kind": "무료 배송형", "note": "카카오 로그인은 사용자가 직접"},
)

ALLOWED_TERMS = ("스킨", "클렌징", "마스크", "팩", "세럼", "앰플", "크림", "로션", "토너", "에센스", "수분",
                 "보습", "진정", "미백", "톤", "선케어", "자외선", "립", "아이크림", "필링")
BLOCK_TERMS = (
    ("선결제·페이백", re.compile(r"선결제|페이백|payback|체험비\s*입금|구매\s*후\s*환급", re.I)),
    ("성인", re.compile(r"성인|19금|어른용|콘돔|성인용", re.I)),
    ("질환·의약", re.compile(r"질환|치료|의약|약품|여드름\s*치료|탈모\s*치료|아토피", re.I)),
    ("얼굴 노출 필수", re.compile(r"얼굴\s*(노출|공개|사진)|전후\s*사진|비포\s*애프터\s*얼굴|얼굴\s*필수", re.I)),
    ("방문·체험형", re.compile(r"방문|오프라인\s*체험|매장\s*방문|시술", re.I)),
    ("사진 필수 후기", re.compile(r"사진\s*(필수|첨부\s*필수)|포토\s*리뷰\s*필수", re.I)),
)
HANDOFF = ("login", "captcha", "otp", "pass", "본인인증", "verification_code")

_STEPS = (
    "{platform}에 접속해 얼굴 케어·무료 배송형 캠페인만 목록에서 고른다",
    "제외 조건(선결제 페이백·성인·질환·얼굴 노출·방문형)에 걸리는 캠페인을 걸러낸다",
    "남은 캠페인의 신청 폼을 채운다(채널·주소·연락처는 저장된 값만 사용)",
    "로그인·캡차·OTP·PASS가 나오면 멈추고 사용자에게 화면을 넘긴다",
    "제출 뒤 신청 완료 화면의 접수 번호나 '신청 완료' 문구를 확인해 기록한다",
)


def is_request(text: object) -> bool:
    t = str(text or "")
    return bool(re.search(r"체험단|리뷰단|기자단|레뷰|리뷰플레이스|리뷰노트|클라우드리뷰|디너의여왕", t))


def guide(korean: bool = True) -> str:
    """The block the planner gets when the request is a 체험단 application."""
    allowed = ", ".join(f"{p['name']}({p['url']})" for p in PLATFORMS)
    rules = ("대상: 얼굴 케어 제품의 무료 배송형만 (제품 무료 + 배송비 무료).\n"
             "제외: 선결제·페이백, 성인, 질환·의약, 얼굴 노출 필수, 방문·시술형, 사진 필수 후기.\n"
             "후기: 사진 없이 텍스트로 쓴다(플랫폼이 사진을 강제하는 건만 예외).\n"
             "멈춤: 로그인·캡차·OTP·PASS·본인인증 화면이 나오면 진행하지 말고 사용자에게 넘긴다.\n"
             "확인: 제출 뒤 접수 번호나 '신청 완료' 문구를 실제 화면에서 확인한 것만 완료로 보고한다.")
    if not korean:
        rules = ("Only free face-care shipping campaigns (free product and free shipping).\n"
                 "Never: pay-then-refund, adult, medical, face-reveal, in-person, photo-mandatory.\n"
                 "Stop for login/CAPTCHA/OTP/PASS and hand the screen to the user.\n"
                 "Report only what the confirmation screen actually showed.")
    return f"체험단 워크플로우(내장 규칙)\n플랫폼: {allowed}\n{rules}" if korean else f"Campaign playbook\nSites: {allowed}\n{rules}"


def eligibility(text: object) -> dict:
    """Does this campaign title/description match the user's rules?"""
    t = str(text or "")
    blocked = [label for label, pattern in BLOCK_TERMS if pattern.search(t)]
    face = any(term in t for term in ALLOWED_TERMS)
    return {"ok": not blocked and face, "blocked": blocked, "face_care": face,
            "why": ("제외 조건: " + ", ".join(blocked)) if blocked else ("" if face else "얼굴 케어 제품이 아님")}


def plan(platform: str | None = None, limit: int = 3) -> dict:
    rows = [p for p in PLATFORMS if not platform or platform in (p["id"], p["name"])] or list(PLATFORMS)
    chosen = rows[:max(1, limit)]
    steps, n = [], 1
    for p in chosen:
        notes = [p["note"], *[s.format(platform=p["name"]) for s in _STEPS]]
        steps.append({"id": str(n), "description": f"{p['name']} 체험단 신청 — {p['note']}"})
        n += 1
        steps[-1]["notes"] = notes
    return {"platforms": [{"name": p["name"], "url": p["url"], "kind": p["kind"]} for p in chosen],
            "steps": [{"id": s["id"], "description": s["description"]} for s in steps],
            "rules": guide(), "handoff": list(HANDOFF[:4])}


def checklist(args: dict | None = None) -> dict:
    """The tool result: what to apply to, what to refuse, and what to hand back to the user."""
    args = args or {}
    title = str(args.get("campaign") or args.get("text") or "")
    platform = str(args.get("platform") or "").strip().lower() or None
    out = plan(platform, int(args.get("limit") or 3))
    out["rules"] = guide()
    out["manual_review"] = [label for label, _ in BLOCK_TERMS]
    out["handoff"] = list(HANDOFF[:4])
    if title:
        out["campaign_check"] = eligibility(title)
    out["how_to_use"] = ("캠페인 목록을 실제로 열어 확인하고, 이 규칙에 맞는 것만 신청하세요. "
                         "인증 화면이 나오면 message_ask_user로 넘기세요.")
    return out


def as_json(args: dict | None = None) -> str:
    return json.dumps(checklist(args), ensure_ascii=False)
