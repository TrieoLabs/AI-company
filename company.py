import os
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
import requests

# ---------------------------------------------------------------------------
# 1. Config & Environment
# ---------------------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")

BRIEF_PATH = Path("PROJECT_BRIEF.txt")
MAX_CONTEXT_CHARS = 12000


# ---------------------------------------------------------------------------
# 2. Multi-Provider Fallback LLM Router (Gemini -> Groq -> OpenRouter)
# ---------------------------------------------------------------------------
def call_gemini(system_prompt: str, user_prompt: str) -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY not set")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 4096},
    }
    resp = requests.post(url, json=payload, timeout=90)
    if resp.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"Gemini transient HTTP {resp.status_code}: {resp.text[:200]}")
    resp.raise_for_status()
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"]


def call_groq(system_prompt: str, user_prompt: str) -> str:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.3,
        "max_tokens": 3000,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=60)
    if resp.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"Groq transient HTTP {resp.status_code}: {resp.text[:200]}")
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def call_openrouter(system_prompt: str, user_prompt: str) -> str:
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.3,
        "max_tokens": 3000,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=90)
    if resp.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"OpenRouter transient HTTP {resp.status_code}: {resp.text[:200]}")
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def run_llm(system_prompt: str, user_prompt: str, label: str) -> str:
    providers = [
        ("Gemini", call_gemini),
        ("Groq", call_groq),
        ("OpenRouter", call_openrouter),
    ]
    errors = []
    for name, fn in providers:
        try:
            print(f"[{label}] Calling {name}...")
            out = fn(system_prompt, user_prompt)
            print(f"[{label}] Success via {name} ({len(out)} chars)")
            time.sleep(2)
            return out.strip()
        except Exception as e:
            print(f"[{label}] {name} failed: {e}")
            errors.append(f"{name}: {e}")
    raise RuntimeError(f"All providers failed for {label}:\n" + "\n".join(errors))


# ---------------------------------------------------------------------------
# 3. Brief & State Helpers
# ---------------------------------------------------------------------------
def parse_brief() -> tuple[str, str]:
    if not BRIEF_PATH.exists():
        raise FileNotFoundError("PROJECT_BRIEF.txt not found.")
    text = BRIEF_PATH.read_text(encoding="utf-8")
    match = re.search(r"^PROJECT_NAME:\s*(.+)$", text, flags=re.MULTILINE | re.IGNORECASE)
    project_name = match.group(1).strip() if match else "default-project"
    project_name = re.sub(r"[^a-zA-Z0-9_-]", "-", project_name)
    return project_name, text


def trim(text: str, limit: int = MAX_CONTEXT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[: limit // 2] + "\n\n...[trimmed for context budget]...\n\n" + text[-limit // 2 :]


def load_state(state_file: Path) -> dict:
    if state_file.exists():
        return json.loads(state_file.read_text(encoding="utf-8"))
    return {"round": 1, "runs": 0, "last_run_utc": None}


def save_state(state_file: Path, state: dict):
    state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# 4. Lean 6-Agent Core Process (1 Round per Workflow Run)
# ---------------------------------------------------------------------------
ROUNDS = [
    {
        "num": 1,
        "output_file": "01_VISION_AND_PRD.md",
        "role": "Product Manager & Domain Lead",
        "system": (
            "You are the Product Manager of a lean AI IT Company. "
            "Turn the brief into a sharp, non-bloated PRD focused on P0 revenue features. "
            "Challenge weak assumptions directly. Strictly enforce zero hardcoding."
        ),
        "task": (
            "Read the PROJECT_BRIEF and any previous HANDOVER. Produce:\n"
            "1. Clear P0 scope vs explicitly deferred P1/P2.\n"
            "2. Exact user flows and edge cases.\n"
            "3. Config-driven parameters (what lives in DB/env/config).\n"
            "4. Measurable acceptance criteria."
        ),
    },
    {
        "num": 2,
        "output_file": "02_ARCH_DEBATE.md",
        "role": "Principal Architect (challenged by DevOps/Cost Lead)",
        "system": (
            "You are a Principal Backend Architect debating with a pragmatic Cost/DevOps Lead. "
            "Both voices must appear explicitly in the output—disagree on over-engineering, "
            "single points of failure, API costs, and compliance risks, then converge on the simplest solid design."
        ),
        "task": (
            "Review the PROJECT_BRIEF and 01_VISION_AND_PRD.md. Produce:\n"
            "1. Architecture debate (risks & simpler alternatives).\n"
            "2. Exact folder layout and database schema (SQL DDL).\n"
            "3. External integration adapters (webhooks, retry/outbox, auth).\n"
            "4. Exact API endpoints (method, path, request/response JSON)."
        ),
    },
    {
        "num": 3,
        "output_file": "03_TASK_BREAKDOWN.md",
        "role": "Technical Manager",
        "system": (
            "You are a Technical Manager planning sprints for a solo owner with 2-3 hours/day. "
            "Break work into tiny, testable, copy-pasteable coding tasks."
        ),
        "task": (
            "Based on 01_VISION_AND_PRD.md and 02_ARCH_DEBATE.md, produce a numbered day-by-day "
            "execution plan (Day 1 to Day 7) with exact file paths, deliverables, and test commands for each day."
        ),
    },
    {
        "num": 4,
        "output_file": "04_BACKEND_BUILD.md",
        "role": "Senior Backend Engineer",
        "system": (
            "You are a Senior Backend Engineer. Write clean, runnable, config-driven code with no hardcoded "
            "secrets, messages, or business names. Include exact file paths and test commands."
        ),
        "task": (
            "Following 02_ARCH_DEBATE.md and 03_TASK_BREAKDOWN.md, generate the core P0 backend files "
            "(config loader, DB migration/schema, webhook handler, outbox worker, scoring logic). "
            "Output full code blocks labeled with their exact file path."
        ),
    },
    {
        "num": 5,
        "output_file": "05_FRONTEND_AND_QA.md",
        "role": "Frontend Engineer + Strict QA Reviewer",
        "system": (
            "You are a Frontend Engineer followed by a strict QA Reviewer who actively tries to BLOCK the build "
            "for hardcoding, security bugs, missing error handling, or breaking changes."
        ),
        "task": (
            "Part A: Provide the mobile-first MVP UI structure and core page code.\n"
            "Part B (QA GATE): Audit 04_BACKEND_BUILD.md line-by-line for hardcoding, race conditions, "
            "webhook verification bugs, retry flaws, and missing tests. Mark status as PASS or BLOCK with exact fixes."
        ),
    },
    {
        "num": 6,
        "output_file": "06_GTM_AND_LAUNCH.md",
        "role": "Sales & Growth Lead",
        "system": (
            "You are a pragmatic B2B Sales & Growth Lead in India focused on fast first paying customers "
            "with zero ad spend."
        ),
        "task": (
            "Produce:\n"
            "1. Simple pricing tiers with estimated per-customer unit economics.\n"
            "2. Exact cold WhatsApp / in-person pitch script for the first target vertical.\n"
            "3. Onboarding checklist for Customer #1.\n"
            "4. 7-day outreach target to land the first 3 paying pilots."
        ),
    },
]


def main():
    project_name, brief_text = parse_brief()
    project_dir = Path("projects") / project_name
    project_dir.mkdir(parents=True, exist_ok=True)

    state_file = project_dir / "STATE.json"
    handover_file = project_dir / "HANDOVER.md"
    state = load_state(state_file)

    current_round_num = state["round"]
    if current_round_num > len(ROUNDS):
        print(f"All {len(ROUNDS)} rounds already completed for '{project_name}'. Reset STATE.json to rerun.")
        return

    round_cfg = ROUNDS[current_round_num - 1]
    print(f"=== Running Project: {project_name} | Round {round_cfg['num']}/{len(ROUNDS)} ({round_cfg['role']}) ===")

    context_parts = [f"### PROJECT_BRIEF.txt\n{brief_text}"]
    if handover_file.exists():
        context_parts.append(f"### PREVIOUS HANDOVER.md\n{handover_file.read_text(encoding='utf-8')}")

    for prev_file in sorted(project_dir.glob("0*.md")):
        if prev_file.name != round_cfg["output_file"]:
            content = prev_file.read_text(encoding="utf-8")
            context_parts.append(f"### {prev_file.name}\n{trim(content, 2500)}")

    user_prompt = trim("\n\n---\n\n".join(context_parts)) + f"\n\n---\n\n### YOUR TASK\n{round_cfg['task']}"

    result = run_llm(round_cfg["system"], user_prompt, f"Round {round_cfg['num']}")

    out_path = project_dir / round_cfg["output_file"]
    header = (
        f"# Round {round_cfg['num']}: {round_cfg['role']}\n"
        f"**Project:** `{project_name}`  \n"
        f"**Generated (UTC):** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n\n---\n\n"
    )
    out_path.write_text(header + result + "\n", encoding="utf-8")
    print(f"Saved: {out_path}")

    handover_prompt = (
        f"Summarize the completed Round {round_cfg['num']} output below in 8-12 crisp bullet points for the next run. "
        f"Include: key decisions locked, unresolved risks, and exact focus for Round {current_round_num + 1}.\n\n"
        + trim(result, 6000)
    )
    handover_summary = run_llm(
        "You are a concise Technical Manager writing a daily HANDOVER.md. No fluff.",
        handover_prompt,
        "Handover",
    )
    handover_file.write_text(
        f"# HANDOVER — {project_name}\n"
        f"**Last Completed Round:** {round_cfg['num']}/{len(ROUNDS)} (`{round_cfg['output_file']}`)\n"
        f"**Updated (UTC):** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n\n"
        + handover_summary
        + "\n",
        encoding="utf-8",
    )

    state["round"] = current_round_num + 1
    state["runs"] = state.get("runs", 0) + 1
    state["last_run_utc"] = datetime.now(timezone.utc).isoformat()
    save_state(state_file, state)
    print(f"Updated STATE.json -> next round is {state['round']}")


if __name__ == "__main__":
    main()
