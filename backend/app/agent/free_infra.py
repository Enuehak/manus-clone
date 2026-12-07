"""Free VPS / hosting / GPU / AI-API discovery, and a precise sign-up runner for those free tiers.

Two tools live here (registered in `tools.py`):

`discover_free_infra` — a curated catalog (`CATALOG`) plus *live* sources (`free-for.dev`, GitHub search),
merged and filtered by category, difficulty and the requirements the user refuses (no card / no phone).
Every item says what a sign-up needs: email, card, phone, OAuth, identity check, and what the free quota
actually is. The catalog is a seed with `verified` dates; quotas change often, so the live sources are
reported alongside it and nothing is presented as fresh unless it was fetched.

`auto_signup_service` — fills a provider's sign-up form in the real browser (the sandbox's Playwright
driver, or a local Playwright when no sandbox is given). It is deliberately *not* a form-guessing bot:

  * fields are read from the live DOM (label, name, id, type, autocomplete, required, visibility),
  * email/password/confirm are filled only when a field is unambiguous, and a strong random password is
    generated and stored Fernet-encrypted (never echoed: only `ab...z9`-style masks leave this module),
  * a required terms checkbox is ticked, marketing ones are left alone,
  * **CAPTCHA, OTP, phone verification, OAuth-only pages and card requirements are never guessed**: the
    runner stops at that point and emits `needs_user_action` with the exact kind, URL and screenshot, so
    the user (or the app) can do the one step only a human can,
  * an API key found on the page afterwards is stored with the same encrypted key store the app uses and
    only its masked form is returned.

`auto_signup_service` also accepts `{"resume": {"account_id": ..., "code": "..."}}` to finish a run after
the user supplied an OTP. The code is used once, never stored and never logged.
"""
from __future__ import annotations

import json
import re
import secrets
import string
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

import httpx

from ..config import settings
from ..crypto import dec, enc
from ..db import get_db
from ..models import keychat
from ..models.providers import detect
from ..workers.security import redact

# ---------------------------------------------------------------------------------------------- catalog
# difficulty: 1 email/Google only · 2 email verification · 3 OAuth/captcha/phone · 4 card verification
# · 5 card+phone+identity, frequent rejections.  requirements are what the *form* asks for.
# `verified` is the date the numbers were last checked against the source named in `source`; entries marked
# "seed" come from long-standing public offers and should be confirmed on the live page before a sign-up.
CATALOG: list[dict[str, Any]] = [
    # ---- VPS / always-free compute -------------------------------------------------------------
    {"id": "oracle-cloud", "name": "Oracle Cloud Always Free", "vendor": "Oracle", "category": "vps",
     "url": "https://www.oracle.com/cloud/free/", "signup_url": "https://signup.cloud.oracle.com/",
     "free": "always free", "quota": "2 AMD micro VMs (1/8 OCPU, 1 GB each) + Ampere A1 2 OCPU / 12 GB, "
     "200 GB block, 10 TB egress/month", "requirements": {"email": True, "card": True, "phone": True,
     "oauth": [], "kyc": False}, "difficulty": 5,
     "notes": "The best free VM on paper. Card verification (small hold) and a phone are required, and "
              "sign-ups are refused often (region + card issuer). Idle instances are reclaimed.",
     "docs": "https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm",
     "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "gcp-always-free", "name": "Google Cloud Always Free", "vendor": "Google", "category": "vps",
     "url": "https://cloud.google.com/free", "signup_url": "https://console.cloud.google.com/freetrial",
     "free": "always free", "quota": "1 e2-micro VM (30 GB HDD, 1 GB egress to NA) + Cloud Run 2M "
     "requests/month, Cloud Functions 2M invocations/month", "requirements": {"email": True, "card": True,
     "phone": False, "oauth": ["google"], "kyc": False}, "difficulty": 4,
     "notes": "A card is required for billing even on the always-free tier. e2-micro is limited to a few "
              "US regions.", "docs": "https://cloud.google.com/free/docs/free-cloud-features",
     "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "aws-free-tier", "name": "AWS Free Tier", "vendor": "Amazon", "category": "vps",
     "url": "https://aws.amazon.com/free/", "signup_url": "https://portal.aws.amazon.com/billing/signup",
     "free": "12 months + always free", "quota": "t3.micro 750 h/month for 12 months; Lambda 1M "
     "requests and DynamoDB 25 GB always free", "requirements": {"email": True, "card": True, "phone": False,
     "oauth": [], "kyc": False}, "difficulty": 4,
     "notes": "Card required; generous for a year, then the VM bills. Easy to leave a paid resource on.",
     "docs": "https://aws.amazon.com/free/free-tier-faqs/", "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "azure-free", "name": "Microsoft Azure Free", "vendor": "Microsoft", "category": "vps",
     "url": "https://azure.microsoft.com/free/", "signup_url": "https://azure.microsoft.com/free/",
     "free": "12 months + $200 first 30 days", "quota": "1 B1s VM 750 h/month for 12 months, Functions "
     "1M requests/month", "requirements": {"email": True, "card": True, "phone": True, "oauth": ["microsoft"],
     "kyc": False}, "difficulty": 4, "notes": "Card + phone; the $200 credit is a trial, not a free tier.",
     "docs": "https://azure.microsoft.com/en-us/pricing/free-services/", "verified": "2026-12-07",
     "source": "free-for.dev"},
    {"id": "instabox", "name": "InstaBox", "vendor": "InstaBox", "category": "vps",
     "url": "https://instabox.sh/", "signup_url": "https://instabox.sh/",
     "free": "free plan", "quota": "1 machine: 4 vCPU / 8 GiB, 20 GiB disk, 100 GiB egress/month, "
     "5 snapshots", "requirements": {"email": True, "card": False, "phone": False, "oauth": ["github", "google"],
     "kyc": False}, "difficulty": 2,
     "notes": "No card. Not a persistent VPS: a free machine pauses after 30 min idle and runs at most "
              "8 h per session — good for builds and agent runs, not for a 24/7 server.",
     "docs": "https://instabox.sh/", "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "thevibehosting", "name": "The Vibe Hosting", "vendor": "The Vibe Hosting", "category": "vps",
     "url": "https://thevibehosting.com/", "signup_url": "https://thevibehosting.com/",
     "free": "free tier", "quota": "2-core / 512 MB Linux box 24/7 on an HTTPS subdomain",
     "requirements": {"email": True, "card": False, "phone": True, "oauth": [], "kyc": False},
     "difficulty": 3, "notes": "Phone verification is what unlocks the free server; no card.",
     "docs": "https://thevibehosting.com/", "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "ibm-cloud-lite", "name": "IBM Cloud Lite", "vendor": "IBM", "category": "vps",
     "url": "https://www.ibm.com/cloud/free/", "signup_url": "https://cloud.ibm.com/registration",
     "free": "lite plan (no card)", "quota": "Cloud Foundry app 256 MB, Db2 100 MB, API Connect 50k "
     "calls/month", "requirements": {"email": True, "card": False, "phone": False, "oauth": [], "kyc": False},
     "difficulty": 2, "notes": "No card; small always-on app hosting rather than a VM.",
     "docs": "https://cloud.ibm.com/docs/overview?topic=overview-lite", "verified": "seed", "source": "free-for.dev"},

    # ---- hosting / PaaS ------------------------------------------------------------------------
    {"id": "cloudflare-workers", "name": "Cloudflare Workers + Pages", "vendor": "Cloudflare",
     "category": "hosting", "url": "https://workers.cloudflare.com/",
     "signup_url": "https://dash.cloudflare.com/sign-up", "free": "always free",
     "quota": "Workers 100k requests/day, Pages 500 builds/month, R2 10 GB, D1 5M rows read/day",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["google", "github"],
     "kyc": False}, "difficulty": 1,
     "notes": "The easiest real free hosting: no card, global edge, and an OpenAI-compatible AI binding "
              "through Workers AI.", "docs": "https://developers.cloudflare.com/workers/platform/pricing/",
     "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "github-codespaces", "name": "GitHub Codespaces", "vendor": "GitHub", "category": "hosting",
     "url": "https://github.com/features/codespaces", "signup_url": "https://github.com/signup",
     "free": "always free quota", "quota": "120 core-hours/month + 15 GB-month storage on a personal "
     "account (2-core machine = 60 h)", "requirements": {"email": True, "card": False, "phone": False,
     "oauth": ["github"], "kyc": False}, "difficulty": 1,
     "notes": "A full Linux dev box in the browser on the free quota; stops when idle. The same account "
              "also unlocks GitHub Models (free AI API).",
     "docs": "https://docs.github.com/en/billing/managing-billing-for-your-products/about-billing-for-github-codespaces",
     "verified": "seed", "source": "GitHub docs"},
    {"id": "render", "name": "Render", "vendor": "Render", "category": "hosting",
     "url": "https://render.com/", "signup_url": "https://dashboard.render.com/register",
     "free": "free instance hours", "quota": "750 instance hours/month of free web services (spin down "
     "after 15 min idle), free Postgres for 30 days", "requirements": {"email": True, "card": False,
     "phone": False, "oauth": ["github", "google"], "kyc": False}, "difficulty": 2,
     "notes": "No card for the free web service. Cold starts after idle; free database expires.",
     "docs": "https://render.com/docs/free", "verified": "seed", "source": "Render docs"},
    {"id": "vercel-hobby", "name": "Vercel Hobby", "vendor": "Vercel", "category": "hosting",
     "url": "https://vercel.com/", "signup_url": "https://vercel.com/signup", "free": "hobby plan",
     "quota": "100 GB bandwidth/month, serverless + edge functions with daily limits, 1 concurrent build",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["github", "google"],
     "kyc": False}, "difficulty": 1, "notes": "Hobby is non-commercial by their terms.",
     "docs": "https://vercel.com/docs/limits", "verified": "seed", "source": "Vercel docs"},
    {"id": "netlify", "name": "Netlify Free", "vendor": "Netlify", "category": "hosting",
     "url": "https://www.netlify.com/", "signup_url": "https://app.netlify.com/signup", "free": "free plan",
     "quota": "100 GB bandwidth/month, 300 build minutes/month, serverless functions 125k calls/month",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["github", "gitlab", "google"],
     "kyc": False}, "difficulty": 1, "notes": "Static + functions; no card.",
     "docs": "https://www.netlify.com/pricing/", "verified": "seed", "source": "Netlify docs"},
    {"id": "alwaysdata", "name": "Alwaysdata Free", "vendor": "Alwaysdata", "category": "hosting",
     "url": "https://www.alwaysdata.com/", "signup_url": "https://www.alwaysdata.com/en/register/",
     "free": "100 MB plan", "quota": "100 MB disk, 1 site, SSH, PHP/Python/Node/Ruby, MySQL/PostgreSQL",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": [], "kyc": False},
     "difficulty": 2, "notes": "European (France) shared host with SSH — enough for a small bot or cron.",
     "docs": "https://www.alwaysdata.com/en/pricing/", "verified": "seed", "source": "Alwaysdata docs"},
    {"id": "faable", "name": "Faable", "vendor": "Faable", "category": "hosting",
     "url": "https://faable.com/", "signup_url": "https://faable.com/", "free": "free tier",
     "quota": "1 instance 0.5 CPU / 1 GB RAM per project, 10 GB bandwidth, 10 deploys/day (sleeps after "
     "2 h idle)", "requirements": {"email": True, "card": False, "phone": False, "oauth": ["github"],
     "kyc": False}, "difficulty": 2, "notes": "European servers, framework auto-detect.",
     "docs": "https://faable.com/", "verified": "2026-12-07", "source": "free-for.dev"},

    # ---- GPUs / notebooks ----------------------------------------------------------------------
    {"id": "modal", "name": "Modal", "vendor": "Modal", "category": "gpu",
     "url": "https://modal.com/", "signup_url": "https://modal.com/signup", "free": "monthly credits",
     "quota": "$30 of compute credits per month (some accounts see $5); serverless GPU on demand",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["github", "google"],
     "kyc": False}, "difficulty": 2,
     "notes": "Credits, not a free VM: good for short GPU jobs. A card may be asked for larger GPUs.",
     "docs": "https://modal.com/pricing", "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "kaggle", "name": "Kaggle Notebooks", "vendor": "Kaggle (Google)", "category": "gpu",
     "url": "https://www.kaggle.com/", "signup_url": "https://www.kaggle.com/account/login",
     "free": "free GPU quota", "quota": "30 GPU hours/week (P100 or 2×T4) after phone verification; 20 "
     "TPU hours/week after identity verification; 4 CPU / 30 GB RAM notebooks", "requirements": {
     "email": True, "card": False, "phone": True, "oauth": ["google"], "kyc": False}, "difficulty": 2,
     "notes": "Phone verification is the whole gate for GPUs. Sessions are capped (9 h) and interactive.",
     "docs": "https://www.kaggle.com/docs/notebooks", "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "google-colab", "name": "Google Colab (free)", "vendor": "Google", "category": "gpu",
     "url": "https://colab.research.google.com/", "signup_url": "https://colab.research.google.com/",
     "free": "free tier", "quota": "Free T4 GPU when available (rate-limited, no guarantee), 12 h sessions",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["google"], "kyc": False},
     "difficulty": 1, "notes": "No card and no promise: GPU is best-effort and often unavailable at peak.",
     "docs": "https://research.google.com/colaboratory/faq.html", "verified": "seed", "source": "Colab FAQ"},

    # ---- AI APIs -------------------------------------------------------------------------------
    {"id": "google-ai-studio", "name": "Google AI Studio (Gemini API)", "vendor": "Google",
     "category": "ai_api", "url": "https://aistudio.google.com/",
     "signup_url": "https://aistudio.google.com/apikey", "api_key_url": "https://aistudio.google.com/apikey",
     "free": "free tier", "quota": "Gemini Flash: 5 requests/min, 20 requests/day, 250k input tokens/min; "
     "Gemma 4: 30 requests/min, 14.4k requests/day", "requirements": {"email": True, "card": False,
     "phone": False, "oauth": ["google"], "kyc": False}, "difficulty": 1,
     "notes": "No card. The daily caps are small but the models are strong; the key page is one click "
              "after a Google sign-in.", "docs": "https://ai.google.dev/gemini-api/docs/rate-limits",
     "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "groq", "name": "Groq Cloud", "vendor": "Groq", "category": "ai_api",
     "url": "https://groq.com/", "signup_url": "https://console.groq.com/login",
     "api_key_url": "https://console.groq.com/keys", "free": "free tier", "quota": "per-model rate limits "
     "on the free tier (e.g. 30 RPM / 14.4k requests/day on small models; exact table on the limits page)",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["google", "github"],
     "kyc": False}, "difficulty": 1,
     "notes": "Very fast open-model inference, no card. Limits are per model and change; the console "
              "shows the live numbers.", "docs": "https://console.groq.com/docs/rate-limits",
     "verified": "2026-12-07", "source": "Groq docs"},
    {"id": "cerebras", "name": "Cerebras Inference", "vendor": "Cerebras", "category": "ai_api",
     "url": "https://www.cerebras.ai/", "signup_url": "https://cloud.cerebras.ai/",
     "api_key_url": "https://cloud.cerebras.ai/platform", "free": "free tier", "quota": "free tier with a "
     "daily token cap (the current numbers are on the pricing page / limits page after sign-in)",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["google", "github"],
     "kyc": False}, "difficulty": 1,
     "notes": "Fastest tokens for open models; the free tier is real but the published limits move.",
     "docs": "https://www.cerebras.ai/pricing", "verified": "2026-12-07", "source": "Cerebras pricing"},
    {"id": "cloudflare-workers-ai", "name": "Cloudflare Workers AI", "vendor": "Cloudflare",
     "category": "ai_api", "url": "https://developers.cloudflare.com/workers-ai/",
     "signup_url": "https://dash.cloudflare.com/sign-up", "api_key_url": "https://dash.cloudflare.com/profile/api-tokens",
     "free": "always free", "quota": "10,000 Neurons/day on Workers Free (all limits reset 00:00 UTC)",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["google", "github"],
     "kyc": False}, "difficulty": 1,
     "notes": "No card for the free allocation; some frontier models need Paid/credits. Account id + API "
              "token are both needed by clients.", "docs": "https://developers.cloudflare.com/workers-ai/platform/pricing/",
     "verified": "2026-12-07", "source": "Cloudflare docs"},
    {"id": "openrouter", "name": "OpenRouter free models", "vendor": "OpenRouter", "category": "ai_api",
     "url": "https://openrouter.ai/", "signup_url": "https://openrouter.ai/sign-up",
     "api_key_url": "https://openrouter.ai/keys", "free": "free models (`:free`)", "quota": "Free variants "
     "are rate-limited (about 20 requests/min; a low daily cap until a $10 credit purchase raises it)",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["google", "github"],
     "kyc": False}, "difficulty": 1,
     "notes": "One key for many models; the `:free` suffix is what costs nothing. Limits are on the "
              "account, not the key.", "docs": "https://openrouter.ai/docs/api-reference/limits",
     "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "github-models", "name": "GitHub Models", "vendor": "GitHub", "category": "ai_api",
     "url": "https://github.com/marketplace/models", "signup_url": "https://github.com/signup",
     "api_key_url": "https://github.com/settings/tokens", "free": "free tier", "quota": "rate-limited free "
     "access to hosted models with a GitHub account (per-model requests/min and requests/day)",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["github"], "kyc": False},
     "difficulty": 1, "notes": "A personal access token is the API key; no card, no billing account.",
     "docs": "https://docs.github.com/en/github-models/use-github-models/prototyping-with-ai-models",
     "verified": "seed", "source": "GitHub docs"},
    {"id": "huggingface", "name": "Hugging Face", "vendor": "Hugging Face", "category": "ai_api",
     "url": "https://huggingface.co/", "signup_url": "https://huggingface.co/join",
     "api_key_url": "https://huggingface.co/settings/tokens", "free": "free account", "quota": "Free "
     "Inference Providers monthly credits, free CPU Spaces and ZeroGPU quota", "requirements": {
     "email": True, "card": False, "phone": False, "oauth": ["github", "google"], "kyc": False},
     "difficulty": 1, "notes": "Free inference credits are small; Spaces hosting is the useful part.",
     "docs": "https://huggingface.co/docs/inference-providers/pricing", "verified": "2026-12-07",
     "source": "free-for.dev"},
    {"id": "cohere", "name": "Cohere Trial key", "vendor": "Cohere", "category": "ai_api",
     "url": "https://cohere.com/", "signup_url": "https://dashboard.cohere.com/welcome/register",
     "api_key_url": "https://dashboard.cohere.com/api-keys", "free": "trial key", "quota": "trial keys "
     "are rate-limited (about 20 calls/min, 1,000 calls/month) and meant for evaluation",
     "requirements": {"email": True, "card": False, "phone": False, "oauth": ["google", "github"],
     "kyc": False}, "difficulty": 1, "notes": "No card for the trial key.",
     "docs": "https://docs.cohere.com/docs/rate-limits", "verified": "seed", "source": "Cohere docs"},
    {"id": "nvidia-nim", "name": "NVIDIA NIM API", "vendor": "NVIDIA", "category": "ai_api",
     "url": "https://build.nvidia.com/", "signup_url": "https://build.nvidia.com/",
     "api_key_url": "https://build.nvidia.com/", "free": "free developer credits", "quota": "free credits "
     "and rate-limited access to hosted open models (about 40 requests/min)", "requirements": {
     "email": True, "card": False, "phone": False, "oauth": ["google", "github"], "kyc": False},
     "difficulty": 1, "notes": "Keys start with `nvapi-`; good catalogue of open models.",
     "docs": "https://docs.api.nvidia.com/nim/", "verified": "seed", "source": "NVIDIA docs"},
    {"id": "pollinations", "name": "Pollinations.AI (image)", "vendor": "Pollinations", "category": "ai_api",
     "url": "https://pollinations.ai/", "signup_url": "", "free": "no signup", "quota": "free image "
     "generation API via URL parameters; no key required (rate-limited)", "requirements": {"email": False,
     "card": False, "phone": False, "oauth": [], "kyc": False}, "difficulty": 1,
     "notes": "No account at all — the app's IMAGE_API_URL can point here without a key.",
     "docs": "https://github.com/pollinations/pollinations", "verified": "2026-12-07", "source": "free-for.dev"},
    {"id": "mistral", "name": "Mistral (La Plateforme)", "vendor": "Mistral AI", "category": "ai_api",
     "url": "https://mistral.ai/", "signup_url": "https://console.mistral.ai/",
     "api_key_url": "https://console.mistral.ai/api-keys", "free": "free mode (status changed)",
     "quota": "reports from Nov 2026 say Free mode no longer includes API access (billing needed) — check "
     "console limits before signing up", "requirements": {"email": True, "card": False, "phone": True,
     "oauth": ["google", "microsoft", "apple"], "kyc": False}, "difficulty": 3,
     "notes": "Was a phone-verified free Experiment tier through 2026; several trackers report the free "
              "API tier was withdrawn in Nov 2026. Treat as unverified.",
     "docs": "https://docs.mistral.ai/deployment/laplateforme/tier/", "verified": "2026-12-07",
     "source": "free-for.dev + reports"},
]

DIFFICULTY = {1: "email/Google 계정만 있으면 즉시", 2: "이메일 인증(링크·코드) 필요",
              3: "OAuth·캡차·전화 인증 중 하나", 4: "카드 등록(소액 인증) 필요",
              5: "카드+전화+신원확인, 거절 잦음"}
CATEGORIES = ("vps", "hosting", "gpu", "ai_api")

FREE_FOR_DEV = "https://raw.githubusercontent.com/ripienaar/free-for-dev/master/README.md"
GITHUB_SEARCH = "https://api.github.com/search/repositories"

_transport: httpx.AsyncBaseTransport | None = None      # tests inject httpx.MockTransport
_CACHE: dict[str, tuple[float, Any]] = {}
_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _client(**kw) -> httpx.AsyncClient:
    kw.setdefault("timeout", settings.free_infra_timeout)
    return httpx.AsyncClient(transport=_transport, headers={"user-agent": _UA}, follow_redirects=True, **kw)


def catalog_entry(pid: str) -> dict | None:
    pid = str(pid or "").strip().lower()
    for e in CATALOG:
        if e["id"] == pid or e["name"].lower() == pid:
            return e
    return None


def _norm_categories(args: dict) -> list[str]:
    raw = args.get("category") or args.get("categories") or ""
    if isinstance(raw, str):
        raw = [p for p in re.split(r"[,/| ]+", raw) if p]
    alias = {"vm": "vps", "server": "vps", "compute": "vps", "vps": "vps", "iaas": "vps",
             "paas": "hosting", "web": "hosting", "host": "hosting", "hosting": "hosting",
             "gpu": "gpu", "notebook": "gpu", "ai": "ai_api", "api": "ai_api", "llm": "ai_api",
             "ai_api": "ai_api", "ai-api": "ai_api", "ai_api_key": "ai_api"}
    out = []
    for c in raw or []:
        c = alias.get(str(c).strip().lower(), str(c).strip().lower())
        if c in CATEGORIES and c not in out:
            out.append(c)
    return out


def _wants_no_card(args: dict) -> bool:
    req = args.get("requirements") if isinstance(args.get("requirements"), dict) else {}
    return bool(args.get("no_card") or args.get("without_card") or req.get("no_card") or req.get("card") is False)


def _wants_no_phone(args: dict) -> bool:
    req = args.get("requirements") if isinstance(args.get("requirements"), dict) else {}
    return bool(args.get("no_phone") or req.get("no_phone") or req.get("phone") is False)


def _wants_oauth(args: dict) -> list[str]:
    req = args.get("requirements") if isinstance(args.get("requirements"), dict) else {}
    raw = args.get("oauth") or req.get("oauth") or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(x).strip().lower() for x in raw if str(x).strip()]


_STOP = {"free", "무료", "the", "a", "an", "for", "with", "and", "find", "search", "best", "cheap", "get",
         "좋은", "싼", "찾아", "줘", "해줘", "곳", "리스트", "list"}


def _query_tokens(query: str) -> list[str]:
    return [t for t in re.findall(r"[\w가-힣]+", str(query or "").lower()) if t not in _STOP]


def _score(entry: dict, query: str) -> int:
    toks = _query_tokens(query)
    if not toks:
        return 0
    hay = " ".join(str(entry.get(k) or "") for k in ("name", "vendor", "category", "quota", "notes", "free")).lower()
    return sum(1 for tok in toks if tok in hay)


def _public(entry: dict, source: str = "catalog") -> dict:
    out = {k: entry[k] for k in ("id", "name", "vendor", "category", "url", "signup_url", "free", "quota",
                                 "requirements", "difficulty", "notes", "docs", "verified") if k in entry}
    out["difficulty_meaning"] = DIFFICULTY.get(int(entry.get("difficulty") or 3), "")
    out["source"] = source
    if entry.get("api_key_url"):
        out["api_key_url"] = entry["api_key_url"]
    return out


def filter_catalog(args: dict | None = None) -> list[dict]:
    """The catalog filtered/sorted for one request. No network: this is the deterministic half."""
    args = args or {}
    q = str(args.get("query") or "").strip()
    cats = _norm_categories(args)
    max_diff = int(args.get("max_difficulty") or 5)
    no_card, no_phone, oauths = _wants_no_card(args), _wants_no_phone(args), _wants_oauth(args)
    out = []
    for e in CATALOG:
        if cats and e["category"] not in cats:
            continue
        if int(e.get("difficulty") or 5) > max_diff:
            continue
        req = e.get("requirements") or {}
        if no_card and req.get("card"):
            continue
        if no_phone and req.get("phone"):
            continue
        if oauths and not (set(oauths) & {o.lower() for o in req.get("oauth") or []}):
            continue
        if q and _score(e, q) == 0:
            continue
        out.append(_public(e))
    out.sort(key=lambda e: (-_score(e, q), int(e.get("difficulty") or 5), e["name"]))
    return out


# ------------------------------------------------------------------------------------ live discovery
_SECTION_CATEGORY = {
    "Major Cloud Providers": "vps", "IaaS": "vps", "PaaS": "hosting", "Web Hosting": "hosting",
    "Generative AI": "ai_api", "APIs, Data, and ML": "ai_api",
}
_ITEM = re.compile(r"^\s{0,4}[*+-]\s+\[([^\]]+)\]\((https?://[^)]+)\)\s*[-–—]?\s*(.*)$")


def parse_free_for_dev(md: str, limit: int = 40) -> list[dict]:
    """`free-for.dev` markdown -> items in the categories this tool cares about (VPS/hosting/GPU/AI API)."""
    out, section = [], ""
    for line in (md or "").splitlines():
        head = re.match(r"^#{2,3}\s+(.+?)\s*$", line)
        if head:
            section = head.group(1).strip()
            continue
        if section not in _SECTION_CATEGORY:
            continue
        m = _ITEM.match(line)
        if not m:
            continue
        name, url, desc = m.group(1).strip(), m.group(2).strip(), re.sub(r"\s+", " ", m.group(3)).strip()
        hay = f"{name} {desc}".lower()
        # keep the free-infrastructure / free-AI-API part of the list, not incidental SaaS entries
        if not re.search(r"free|no credit card|credit", hay):
            continue
        cat = _SECTION_CATEGORY[section]
        if cat == "vps" and not re.search(r"\bvm\b|vps|virtual machine|server|compute|instance|kubernetes|"
                                          r"container|notebook|gpu|remote desktop|linux box", hay):
            continue
        if cat == "hosting" and not re.search(r"host|deploy|server|app|web|site|build|function", hay):
            continue
        if cat == "ai_api":
            # an AI *product* is not a free API: keep API/inference offers, drop eval/observability SaaS
            if not re.search(r"\bapi\b|inference|per (minute|day|month)|requests? (per|/)|tokens? (per|/)|"
                             r"gpu|image generation|no signup", hay):
                continue
            if re.search(r"observab|evaluat|monitor|tracing|guardrail|playground", hay) and \
                    not re.search(r"free (api|inference|tokens)", hay):
                continue
        out.append({
            "name": name, "url": url, "category": cat, "section": section, "description": desc[:400],
            "requirements_guess": {
                "card": bool(re.search(r"credit card|card required|billing", hay)) and
                        not bool(re.search(r"no credit card|without a card", hay)),
                "phone": bool(re.search(r"phone|sms", hay)),
                "email": True,
                "oauth": [w for w in ("google", "github", "microsoft") if w in hay],
                "kyc": bool(re.search(r"identity verification|kyc", hay)),
            },
            "source": "free-for.dev",
        })
        if len(out) >= limit:
            break
    return out


async def _fetch_text(url: str, timeout: float | None = None) -> tuple[str | None, str | None]:
    try:
        async with _client(timeout=timeout or settings.free_infra_timeout) as c:
            r = await c.get(url)
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}"
        return r.text, None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"[:200]


async def _github_lists(query: str, limit: int = 6) -> tuple[list[dict], str | None]:
    """Awesome-list style repos for the query (free vps / free llm api). GitHub's own search, no token."""
    q = query or "free vps free api"
    url = f"{GITHUB_SEARCH}?q={httpx.QueryParams({'q': q + ' in:name,description,readme'})}&sort=stars&order=desc&per_page={limit}"
    text, err = await _fetch_text(url, timeout=min(8.0, float(settings.free_infra_timeout)))
    if err or not text:
        return [], err
    try:
        data = json.loads(text)
    except ValueError:
        return [], "GitHub returned non-JSON"
    items = []
    for repo in (data.get("items") or [])[:limit]:
        name = repo.get("full_name") or ""
        if not name:
            continue
        items.append({"name": name, "url": repo.get("html_url") or "", "category": "list",
                      "description": (repo.get("description") or "")[:300], "stars": repo.get("stargazers_count"),
                      "source": "github"})
    return items, None


async def live_discovery(query: str = "", limit: int = 20, force: bool = False) -> dict:
    """free-for.dev + GitHub, cached for `FREE_INFRA_CACHE_SECONDS` so one question does not refetch."""
    key = "live:" + (str(limit) + ":" + query.strip().lower())
    ttl = float(settings.free_infra_cache_seconds or 6 * 3600)
    hit = _CACHE.get(key)
    if hit and not force and time.time() - hit[0] < ttl:
        return hit[1]
    sources = []
    items: list[dict] = []
    md, err = await _fetch_text(FREE_FOR_DEV)
    if md:
        got = parse_free_for_dev(md, limit=max(limit * 2, 30))
        items += got
        sources.append({"name": "free-for.dev", "url": FREE_FOR_DEV, "ok": True, "items": len(got), "error": None})
    else:
        sources.append({"name": "free-for.dev", "url": FREE_FOR_DEV, "ok": False, "items": 0, "error": err})
    lists, lerr = await _github_lists(query or "awesome free vps ai api")
    if lists:
        items += lists
        sources.append({"name": "github", "url": GITHUB_SEARCH, "ok": True, "items": len(lists), "error": None})
    else:
        sources.append({"name": "github", "url": GITHUB_SEARCH, "ok": False, "items": 0, "error": lerr})
    out = {"items": items, "sources": sources, "fetched": time.time()}
    _CACHE[key] = (time.time(), out)
    return out


def _merge_discovered(catalog: list[dict], discovered: list[dict], limit: int) -> list[dict]:
    """Catalog first: the same provider must not be listed twice (by domain or by name)."""
    hosts = {urlparse(e.get("signup_url") or e.get("url") or "").netloc.lower() for e in catalog}
    names = [e["name"].lower() for e in catalog]
    seen: set[str] = set()
    out = []
    for d in discovered:
        host = urlparse(d.get("url") or "").netloc.lower()
        name = str(d.get("name") or "").lower()
        if (host and host in hosts) or (host and host in seen):
            continue
        if any(name and (name in n or n in name) for n in names):
            continue
        if name and name in seen:
            continue
        seen.add(host or name)
        d["verify"] = "live 소스의 설명만 있음 — 가입 전 페이지에서 한도·요구사항 확인 필요"
        out.append(d)
        if len(out) >= limit:
            break
    return out


async def discover_free_infra(args: dict | None = None, ctx: Any = None) -> dict:
    """Tool body: catalog (+ optional live sources) -> structured, filtered, honest list."""
    args = args or {}
    query = str(args.get("query") or "").strip()
    limit = max(1, min(int(args.get("limit") or 20), 50))
    want_live = args.get("live", True) not in (False, 0, "0", "false", "False")
    items = filter_catalog(args)[:limit]
    result: dict[str, Any] = {
        "ok": True,
        "query": query,
        "categories": _norm_categories(args) or list(CATEGORIES),
        "catalog": items,
        "catalog_total": len(CATALOG),
        "sources": [{"name": "catalog", "ok": True, "items": len(items),
                     "note": "curated; each item carries the date its numbers were checked"}],
        "discovered": [],
        "counts": {},
        "disclaimer": "무료 한도는 자주 바뀝니다. 카탈로그의 verified 날짜와 live 결과의 description을 함께 보고, "
                      "가입 전에 해당 페이지에서 한도를 다시 확인하세요.",
    }
    if want_live:
        live = await live_discovery(query, limit=limit, force=bool(args.get("refresh")))
        result["sources"] += live["sources"]
        result["discovered"] = _merge_discovered(CATALOG, live["items"], max(5, limit))
    for e in items:
        result["counts"][e["category"]] = result["counts"].get(e["category"], 0) + 1
    result["counts"]["free_of_card"] = sum(1 for e in items if not (e.get("requirements") or {}).get("card"))
    return result


# ------------------------------------------------------------------------------------ sign-up engine
class BrowserPort(Protocol):
    """What the sign-up runner needs from a browser. Implemented by the sandbox driver and Playwright."""
    async def nav(self, url: str) -> dict: ...
    async def snapshot(self) -> dict: ...
    async def fill(self, selector: str, text: str) -> dict: ...
    async def check(self, selector: str) -> dict: ...
    async def press(self, selector: str, key: str) -> dict: ...
    async def click(self, selector: str) -> dict: ...


class SandboxPort:
    """Uses the existing sandbox browser (`browser_*` tools) so every action also lands in the live view."""

    def __init__(self, sbx: Any, ctx: Any = None):
        self.sbx, self.ctx = sbx, ctx

    async def _call(self, action: str, args: dict | None = None) -> dict:
        from . import tools as _tools              # local import: tools imports this module
        return await _tools.browser(self.sbx, action, args or {}, self.ctx)

    async def nav(self, url: str) -> dict:
        return await self._call("navigate", {"url": url})

    async def snapshot(self) -> dict:
        return await self._call("form_fields", {})

    async def fill(self, selector: str, text: str) -> dict:
        return await self._call("type", {"selector": selector, "text": text})

    async def check(self, selector: str) -> dict:
        return await self._call("check", {"selector": selector})

    async def press(self, selector: str, key: str) -> dict:
        return await self._call("press", {"selector": selector, "key": key})

    async def click(self, selector: str) -> dict:
        return await self._call("click", {"selector": selector})


class PlaywrightPort:
    """Local Playwright (no sandbox): same DOM reading, used when the backend process can run Chromium."""

    def __init__(self, page: Any, pw: Any = None, browser: Any = None):
        self.page, self._pw, self._browser = page, pw, browser

    @classmethod
    async def create(cls, headless: bool = True) -> "PlaywrightPort":
        from playwright.async_api import async_playwright
        pw = await async_playwright().start()
        browser = await pw.chromium.launch(headless=headless, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = await browser.new_page(viewport={"width": 1280, "height": 900})
        return cls(page, pw, browser)

    async def close(self) -> None:
        try:
            await self._browser.close()
        finally:
            await self._pw.stop()

    async def nav(self, url: str) -> dict:
        r = await self.page.goto(url, wait_until="domcontentloaded")
        return {"url": self.page.url, "status": r.status if r else None}

    async def snapshot(self) -> dict:
        return await self.page.evaluate(FORM_JS)

    async def fill(self, selector: str, text: str) -> dict:
        await self.page.fill(selector, text)
        return {"ok": True}

    async def check(self, selector: str) -> dict:
        await self.page.check(selector)
        return {"ok": True}

    async def press(self, selector: str, key: str) -> dict:
        await self.page.press(selector, key)
        return {"ok": True}

    async def click(self, selector: str) -> dict:
        await self.page.click(selector)
        await self.page.wait_for_load_state("domcontentloaded")
        return {"ok": True}


# The DOM reader the sandbox driver runs (kept here so both ports share one definition).
FORM_JS = r"""
() => {
  const css = el => {
    if (el.id && !/^\d/.test(el.id)) return '#' + CSS.escape(el.id);
    const n = el.getAttribute('name');
    if (n) return el.tagName.toLowerCase() + '[name="' + n.replace(/"/g, '\\"') + '"]';
    const path = []; let cur = el;
    while (cur && cur.nodeType === 1 && path.length < 6) {
      let i = 1, s = cur;
      while ((s = s.previousElementSibling)) if (s.tagName === cur.tagName) i++;
      path.unshift(cur.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
      cur = cur.parentElement;
    }
    return path.join(' > ');
  };
  const label = el => {
    if (el.labels && el.labels.length) return [...el.labels].map(l => l.innerText.trim()).join(' ').slice(0, 140);
    const a = el.getAttribute('aria-label'); if (a) return a.slice(0, 140);
    return (el.getAttribute('placeholder') || el.getAttribute('title') || '').slice(0, 140);
  };
  const fields = [...document.querySelectorAll('input,textarea,select')]
    .filter(el => (el.type || '').toLowerCase() !== 'hidden')
    .map(el => ({selector: css(el), tag: el.tagName.toLowerCase(), type: (el.type || '').toLowerCase(),
                 name: el.name || '', id: el.id || '', label: label(el),
                 placeholder: el.placeholder || '', autocomplete: (el.autocomplete || '').toLowerCase(),
                 required: !!el.required, value: (el.type === 'password' ? '' : String(el.value || '').slice(0, 80)),
                 visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
                 disabled: !!el.disabled}))
    .slice(0, 80);
  const buttons = [...document.querySelectorAll('button,input[type=submit],a[role=button]')]
    .map(b => ({selector: css(b), text: (b.innerText || b.value || '').trim().slice(0, 80),
                type: (b.type || '').toLowerCase(), visible: !!(b.offsetWidth || b.offsetHeight)}))
    .slice(0, 60);
  const oauth = [...document.querySelectorAll('a,button')]
    .map(b => (b.innerText || '').trim())
    .filter(t => /continue with|sign in with|sign up with|log in with/i.test(t)).slice(0, 10);
  return {url: location.href, title: document.title,
          text: (document.body ? document.body.innerText : '').slice(0, 6000),
          html_hint: (document.documentElement ? document.documentElement.innerHTML : '').slice(0, 12000),
          fields, buttons, oauth,
          has_captcha: !!document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], .g-recaptcha, .cf-turnstile, [data-sitekey], [class*="captcha" i]')};
}
"""

BLOCK_PATTERNS = {
    "captcha": re.compile(r"recaptcha|hcaptcha|turnstile|i'?m not a robot|로봇이 아닙니다|보안 문자", re.I),
    "otp": re.compile(r"\b(otp|one[- ]?time (code|password)|verification code|verify code|2fa|two[- ]factor|"
                      r"security code)\b|인증\s*번호|인증\s*코드", re.I),
    "email_verify": re.compile(r"check your (inbox|email)|verify your e-?mail|confirmation (email|link)|"
                               r"이메일을?\s*확인|메일함을?\s*확인", re.I),
    "phone": re.compile(r"\b(phone|mobile)\b|휴대폰|전화번호", re.I),
    "card": re.compile(r"card number|credit card|billing information|카드\s*번호", re.I),
    "oauth_only": re.compile(r"continue with (google|github|microsoft|apple)|sign in with (google|github)", re.I),
}

SUBMIT_WORDS = ("sign up", "signup", "create account", "create your account", "register", "join", "get started",
                "continue", "submit", "가입", "계정 만들기", "시작하기", "등록")
TERMS_WORDS = re.compile(r"terms|privacy|policy|agreement|i agree|동의|약관|개인정보", re.I)
MARKETING_WORDS = re.compile(r"newsletter|marketing|promotion|offer|광고|마케팅|뉴스레터", re.I)
# Only keys whose issuer the string itself names. A bare 40-char token is NOT auto-stored: plenty of
# unrelated ids look like that, and a wrong key in the vault is worse than a missed one.
KEY_PATTERNS = [
    (re.compile(r"\b(gsk_[A-Za-z0-9]{20,})"), "groq"),
    (re.compile(r"\b(csk-[A-Za-z0-9]{20,})"), "cerebras"),
    (re.compile(r"\b(nvapi-[A-Za-z0-9_\-]{20,})"), "nvidia_nim"),
    (re.compile(r"\b(hf_[A-Za-z0-9]{20,})"), "huggingface"),
    (re.compile(r"\b(sk-or-[A-Za-z0-9]{20,})"), "openrouter"),
    (re.compile(r"\b(AIza[0-9A-Za-z_\-]{30,})"), "gemini"),
    (re.compile(r"\b(tgp_v1_[A-Za-z0-9_\-]{20,})"), "together_ai"),
    (re.compile(r"\b(fw_[A-Za-z0-9]{20,})"), "fireworks_ai"),
    (re.compile(r"\b(xai-[A-Za-z0-9]{20,})"), "xai"),
    (re.compile(r"\b(sk-[A-Za-z0-9_\-]{20,})"), "openai"),
]


def generate_password(n: int = 20) -> str:
    """A strong password a sign-up form will accept (no quotes/backslashes that break selectors/forms)."""
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*-_=+"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        if (re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw)
                and re.search(r"[^A-Za-z0-9]", pw)):
            return pw


def classify_fields(fields: list[dict]) -> dict:
    """DOM fields -> the roles a sign-up form needs. Ambiguity is resolved by leaving the role empty."""
    out: dict[str, Any] = {"email": None, "username": None, "password": None, "confirm": None,
                           "phone": None, "card": None, "otp": None, "checkboxes": []}
    for f in fields or []:
        if not f.get("visible", True) or f.get("disabled"):
            continue
        t = str(f.get("type") or "").lower()
        hay = " ".join(str(f.get(k) or "") for k in ("name", "id", "label", "placeholder", "autocomplete")).lower()
        if t == "checkbox":
            out["checkboxes"].append(f)
            continue
        if t == "email" or re.search(r"e-?mail|이메일", hay):
            out["email"] = out["email"] or f
        elif t == "password" or re.search(r"password|비밀번호", hay):
            if out["password"] is None:
                out["password"] = f
            elif out["confirm"] is None:
                out["confirm"] = f
        elif t == "tel" or re.search(r"phone|mobile|전화|휴대", hay):
            out["phone"] = out["phone"] or f
        elif re.search(r"card|cvc|cvv|billing|카드", hay):
            out["card"] = out["card"] or f
        elif re.search(r"\botp\b|code|verification|인증", hay) and t in ("text", "number", "tel"):
            out["otp"] = out["otp"] or f
        elif t in ("text", "search") and re.search(r"user|login id|nickname|아이디|닉네임", hay):
            out["username"] = out["username"] or f
    return out


def _submit_button(snap: dict) -> dict | None:
    best = None
    for b in (snap or {}).get("buttons") or []:
        if not b.get("visible", True):
            continue
        text = str(b.get("text") or "").strip().lower()
        if not text:
            continue
        score = 0
        if b.get("type") == "submit":
            score += 1
        for w in SUBMIT_WORDS:
            if w in text:
                score += 3 if text == w else 2
        if score and (best is None or score > best[0]):
            best = (score, b)
    return best[1] if best else None


def _find_key(texts: list[str]) -> tuple[str, str] | None:
    for text in texts:
        for rx, prov in KEY_PATTERNS:
            m = rx.search(text or "")
            if not m:
                continue
            key = m.group(1)
            try:
                cands = detect(key)
            except Exception:  # an admin-shaped key is not a usable credential
                continue
            best, conf = (cands[0] if cands else ("", 0.0))
            provider = best if conf >= 0.6 else prov
            return key, provider
    return None


BLOCK_MESSAGES = {
    "captcha": "캡차가 있어서 자동으로 넘길 수 없어요. 브라우저 화면에서 직접 풀어 주세요.",
    "otp": "인증 코드(OTP) 입력 단계예요. 코드를 알려주시면 이어서 진행할게요.",
    "email_verify": "가입 메일이 발송됐어요. 메일함에서 인증 링크를 눌러 주세요.",
    "phone": "전화번호 인증이 필요한 가입이에요. 번호와 인증을 직접 진행해 주세요.",
    "card": "카드 등록이 필요한 무료 티어예요. 결제 정보는 제가 입력하지 않아요.",
    "oauth": "이메일 가입 폼이 없고 Google/GitHub 같은 OAuth 로그인만 있어요.",
    "email_address": "가입에 쓸 이메일 주소를 알려주세요. (추측하지 않아요)",
    "unknown_form": "가입 폼을 찾지 못했어요. 화면을 확인해 주세요.",
}


def _blocker(kind: str, snap: dict, note: str = "") -> dict:
    return {"kind": kind, "url": (snap or {}).get("url") or "", "note": note,
            "message": note or BLOCK_MESSAGES.get(kind, "")}


async def _emit(ctx: Any, event: str, data: dict) -> None:
    if ctx is None:
        return
    try:
        await ctx.emit(event, redact(data))
    except Exception:
        pass


@dataclass
class SignupResult:
    status: str
    site: str
    url: str
    account_id: str = ""
    steps: list[str] = None
    need: dict | None = None
    key_id: str = ""
    key_masked: str = ""
    provider: str = ""
    screenshot_url: str = ""
    note: str = ""

    def as_dict(self) -> dict:
        out = {"status": self.status, "site": self.site, "url": self.url, "account_id": self.account_id,
               "steps": list(self.steps or []), "screenshot_url": self.screenshot_url}
        if self.need:
            out["needs_user_action"] = self.need
        if self.key_masked:
            out.update({"api_key": self.key_masked, "key_id": self.key_id, "provider": self.provider})
        if self.note:
            out["note"] = self.note
        return redact(out)


class SignupEngine:
    """One sign-up flow against one page. All secrets stay inside: outputs carry masks only."""

    def __init__(self, port: BrowserPort, *, email: str, password: str | None = None,
                 ctx: Any = None, site: str = "", account_id: str = ""):
        self.port, self.email = port, email
        self.password = password or generate_password()
        self.ctx, self.site, self.account_id = ctx, site, account_id
        self.steps: list[str] = []

    async def _need(self, kind: str, snap: dict, note: str = "") -> SignupResult:
        need = _blocker(kind, snap, note)
        need["site"], need["account_id"] = self.site, self.account_id
        need["screenshot_url"] = snap.get("screenshot_url") or ""
        if self.account_id:
            get_db().update_signup_account(self.account_id, status="needs_user_action",
                                           needs=json.dumps({k: need.get(k) for k in ("kind", "url", "note")}),
                                           url=snap.get("url") or "")
        await _emit(self.ctx, "needs_user_action", need)
        self.steps.append(f"needs_user_action:{kind}")
        return SignupResult("needs_user_action", self.site, snap.get("url") or "", self.account_id,
                            self.steps, need=need)

    async def run(self, signup_url: str) -> SignupResult:
        nav = await self.port.nav(signup_url)
        snap = await self.port.snapshot()
        snap.setdefault("url", nav.get("url") or signup_url)
        self.steps.append("opened " + (snap.get("url") or signup_url))
        return await self._fill_and_submit(snap)

    async def _fill_and_submit(self, snap: dict) -> SignupResult:
        fields = classify_fields(snap.get("fields") or [])
        text = str(snap.get("text") or "")
        html_hint = str(snap.get("html_hint") or "")
        # 1. blocks that stop a bot before any typing
        if snap.get("has_captcha") or BLOCK_PATTERNS["captcha"].search(text + html_hint):
            return await self._need("captcha", snap)
        if fields["card"] or BLOCK_PATTERNS["card"].search(text):
            return await self._need("card", snap, "카드 번호 입력란 발견")
        if fields["phone"] and (fields["phone"].get("required") or BLOCK_PATTERNS["phone"].search(text)):
            return await self._need("phone", snap, "전화번호 입력란 발견")
        if not fields["password"]:
            oauth = BLOCK_PATTERNS["oauth_only"].search(text) or (snap.get("oauth") or [])
            if oauth:
                names = [str(x) for x in (snap.get("oauth") or [])[:3]]
                return await self._need("oauth", snap, "OAuth 전용 가입: " + ", ".join(names))
            return await self._need("unknown_form", snap, "비밀번호 입력란 없음")
        if not self.email:
            return await self._need("email_address", snap)
        # 2. fill what is unambiguous
        filled = []
        try:
            if fields["email"]:
                await self.port.fill(fields["email"]["selector"], self.email); filled.append("email")
            if fields["username"]:
                await self.port.fill(fields["username"]["selector"], self.email.split("@")[0][:30]); filled.append("username")
            await self.port.fill(fields["password"]["selector"], self.password); filled.append("password")
            if fields["confirm"]:
                await self.port.fill(fields["confirm"]["selector"], self.password); filled.append("confirm")
            for cb in fields["checkboxes"]:
                label = " ".join(str(cb.get(k) or "") for k in ("label", "name", "id"))
                if TERMS_WORDS.search(label) and not MARKETING_WORDS.search(label):
                    try:
                        await self.port.check(cb["selector"]); filled.append("terms")
                    except Exception:
                        pass
        except Exception as e:
            return SignupResult("failed", self.site, snap.get("url") or "", self.account_id, self.steps,
                                note=f"폼 입력 실패: {type(e).__name__}: {str(e)[:160]}")
        self.steps.append("filled " + ",".join(filled))
        # 3. submit
        btn = _submit_button(snap)
        try:
            if btn:
                await self.port.click(btn["selector"])
            else:
                await self.port.press(fields["password"]["selector"], "Enter")
        except Exception as e:
            return SignupResult("failed", self.site, snap.get("url") or "", self.account_id, self.steps,
                                note=f"제출 실패: {type(e).__name__}: {str(e)[:160]}")
        self.steps.append("submitted")
        after = await self.port.snapshot()
        after.setdefault("url", snap.get("url"))
        return await self._judge(after)

    async def _judge(self, snap: dict) -> SignupResult:
        text = str(snap.get("text") or "")
        fields = classify_fields(snap.get("fields") or [])
        if BLOCK_PATTERNS["captcha"].search(text) or snap.get("has_captcha"):
            return await self._need("captcha", snap)
        if fields["otp"] or BLOCK_PATTERNS["otp"].search(text):
            return await self._need("otp", snap)
        if BLOCK_PATTERNS["email_verify"].search(text):
            return await self._need("email_verify", snap, "메일 인증 대기")
        low = text.lower()
        for bad in ("already registered", "already exists", "이미 가입", "invalid email", "유효하지 않은",
                    "invalid code", "incorrect code", "code is invalid", "잘못된 인증", "인증번호가"):
            if bad in low:
                return SignupResult("failed", self.site, snap.get("url") or "", self.account_id, self.steps,
                                    note=text[:200])
        # success: the page or its inputs carry an API key
        texts = [text, snap.get("html_hint") or ""]
        texts += [str(f.get("value") or "") for f in snap.get("fields") or []]
        found = _find_key(texts)
        shot = snap.get("screenshot_url") or ""
        if self.account_id:
            get_db().update_signup_account(self.account_id, status="completed", url=snap.get("url") or "",
                                           needs="")
        if found:
            key, provider = found
            try:
                rec = keychat.store_key(key, provider)
                masked = keychat.mask(key)
                self.steps.append("api key stored")
            except Exception as e:  # store failure must not lose the account result
                rec, masked = {}, ""
                self.steps.append(f"key found but store failed: {type(e).__name__}")
            return SignupResult("completed", self.site, snap.get("url") or "", self.account_id, self.steps,
                                key_id=str((rec or {}).get("id") or ""), key_masked=masked,
                                provider=str((rec or {}).get("provider") or provider), screenshot_url=shot,
                                note="API 키를 암호화해 저장했어요. 값은 마스킹해서만 보여요.")
        ok = re.search(r"welcome|dashboard|console|api key|get started|환영|대시보드", text, re.I)
        return SignupResult("completed" if ok else "unknown", self.site, snap.get("url") or "",
                            self.account_id, self.steps, screenshot_url=shot,
                            note="" if ok else "제출은 했지만 성공 화면을 확신할 수 없어요. 화면을 확인해 주세요.")

    async def resume_otp(self, account: dict, code: str) -> SignupResult:
        """Continue an OTP-pending sign-up: the code is typed once into the single OTP field and never kept."""
        url = account.get("url") or ""
        code = str(code or "").strip()
        if not re.fullmatch(r"\d{4,8}", code):
            return SignupResult("failed", self.site, url, self.account_id, self.steps,
                                note="OTP는 숫자 4~8자리여야 해요.")
        await self.port.nav(url)
        snap = await self.port.snapshot()
        fields = classify_fields(snap.get("fields") or [])
        if not fields["otp"]:
            return await self._need("otp", snap, "OTP 입력란을 다시 찾지 못했어요")
        await self.port.fill(fields["otp"]["selector"], code)
        self.steps.append("otp filled")
        btn = _submit_button(snap)
        if btn:
            await self.port.click(btn["selector"])
        else:
            await self.port.press(fields["otp"]["selector"], "Enter")
        after = await self.port.snapshot()
        return await self._judge(after)


# -------------------------------------------------------------------------------------- tool bodies
def _site_of(url: str) -> str:
    return (urlparse(url).netloc or url).lower()


async def _open_port(sbx: Any, ctx: Any) -> tuple[BrowserPort, Callable[[], Any]]:
    if sbx is not None:
        return SandboxPort(sbx, ctx), lambda: None
    port = await PlaywrightPort.create()
    return port, port.close


async def auto_signup_service(args: dict | None = None, ctx: Any = None, sbx: Any = None) -> dict:
    """Tool body: sign up for a free tier precisely, stopping at anything only a human can do."""
    args = args or {}
    db = get_db()
    target = str(args.get("provider") or args.get("site") or args.get("url") or "").strip()
    entry = catalog_entry(target)
    signup_url = str(args.get("signup_url") or (entry or {}).get("signup_url") or "").strip()
    if not signup_url and target.startswith("http"):
        signup_url = target
    email = str(args.get("email") or settings.signup_email or "").strip()
    site = _site_of(signup_url)
    resume = args.get("resume") if isinstance(args.get("resume"), dict) else None
    account_id = str(args.get("account_id") or (resume or {}).get("account_id") or "")
    account = db.get_signup_account(account_id) if account_id else None
    port = None
    close = None
    try:
        # ---- resume an OTP handover: the user typed the code, so this is the one path that may use it
        if resume:
            if not account:
                return {"ok": False, "status": "failed", "error": "resume에는 유효한 account_id가 필요합니다."}
            port, close = await _open_port(sbx, ctx)
            eng = SignupEngine(port, email=account.get("email") or email, ctx=ctx,
                               site=account.get("site") or site, account_id=account_id)
            if account.get("pass_enc"):
                try:
                    eng.password = dec(account["pass_enc"])
                except Exception:
                    pass
            res = await eng.resume_otp(account, str(resume.get("code") or resume.get("otp") or ""))
            return {"ok": True, **res.as_dict()}

        if not signup_url:
            return {"ok": False, "status": "failed",
                    "error": "provider id 또는 signup_url이 필요합니다.",
                    "known_providers": [e["id"] for e in CATALOG]}
        if not entry and target.startswith("http"):
            entry = {"id": site.split(".")[0], "name": site, "signup_url": signup_url}
        provider = (entry or {}).get("id") or site
        name = (entry or {}).get("name") or site

        # ---- gates the catalog already knows: hand over before touching the site
        req = (entry or {}).get("requirements") or {}
        if req.get("card"):
            need = {"kind": "card", "site": site, "url": signup_url, "screenshot_url": "",
                    "message": "이 무료 티어는 카드 등록이 필요해요. 결제 정보는 제가 입력하지 않아요."}
            await _emit(ctx, "needs_user_action", need)
            return {"ok": True, "status": "needs_user_action", "site": site, "url": signup_url,
                    "needs_user_action": need,
                    "note": "카탈로그 기준: 카드 등록 필요. 원하시면 직접 결제 정보를 넣고 이어서 진행할 수 있어요."}
        if not email:
            acct = db.add_signup_account(provider, site, signup_url, "", status="needs_user_action",
                                         needs='{"kind": "email_address"}')
            need = {"kind": "email_address", "site": site, "url": signup_url, "screenshot_url": "",
                    "account_id": acct,
                    "message": "가입에 쓸 이메일 주소를 알려주세요. (추측하지 않아요)"}
            await _emit(ctx, "needs_user_action", need)
            return {"ok": True, "status": "needs_user_action", "site": site, "url": signup_url,
                    "account_id": acct, "needs_user_action": need}

        # ---- the real run
        eng = SignupEngine(None, email=email, ctx=ctx, site=site)   # the browser opens after the row exists
        account_id = db.add_signup_account(provider, site, signup_url, email,
                                           user_enc=enc(email), pass_enc=enc(eng.password), status="started")
        port, close = await _open_port(sbx, ctx)
        eng.port, eng.account_id = port, account_id
        await _emit(ctx, "thinking", {"text": f"{name} 가입 페이지를 여는 중"})
        res = await eng.run(signup_url)
        cur = db.get_signup_account(account_id) or {}
        if cur.get("status") not in ("needs_user_action", "completed", "failed"):
            db.update_signup_account(account_id, status=res.status)
        return {"ok": True, "site": site, "provider": provider, **res.as_dict()}
    except Exception as e:
        return {"ok": False, "status": "failed", "site": site, "url": signup_url,
                "error": redact(f"{type(e).__name__}: {str(e)[:300]}")}
    finally:
        if close:
            try:
                await close()
            except Exception:
                pass
