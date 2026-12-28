import os
import json
import re
import time
import subprocess
from datetime import datetime, timezone
from pathlib import Path
import requests

# ---------------------------------------------------------------------------
# 1. Config & Environment
# ---------------------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemma-3-27b-it:free")

BRIEF_PATH = Path("PROJECT_BRIEF.txt")
MAX_CONTEXT_CHARS = 14000


# ---------------------------------------------------------------------------
# 2. Multi-Provider Fallback LLM Router (with Auto-Discovery & JSON mode)
# ---------------------------------------------------------------------------
def call_gemini(system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY not set")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    )
    gen_cfg = {"temperature": 0.2, "maxOutputTokens": 3000}
    if json_mode:
        gen_cfg["response_mime_type"] = "application/json"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": gen_cfg,
    }
    resp = requests.post(url, json=payload, timeout=120)
    if resp.status_code != 200:
        raise RuntimeError(f"Gemini HTTP {resp.status_code}: {resp.text[:300]}")
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"]

def get_first_groq_model() -> str:
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    r = requests.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=30)
    r.raise_for_status()
    skip = ("whisper", "guard", "orpheus", "tts", "audio")
    models = [m["id"] for m in r.json().get("data", []) if not any(s in m["id"].lower() for s in skip)]
    preferred = [m for m in models if "llama" in m.lower() or "qwen" in m.lower()]
    return (preferred[0] if preferred else models[0]) if models else GROQ_MODEL

def call_groq(system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    model = GROQ_MODEL
    for attempt in range(2):
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 3000,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        resp = requests.post(url, headers=headers, json=payload, timeout=90)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"]
        if resp.status_code == 404 and attempt == 0:
            model = get_first_groq_model()
            print(f"[Groq] Switching to available model: {model}")
            continue
        raise RuntimeError(f"Groq HTTP {resp.status_code}: {resp.text[:300]}")


def get_first_openrouter_free_model() -> str:
    r = requests.get("https://openrouter.ai/api/v1/models", timeout=30)
    r.raise_for_status()
    free = [m["id"] for m in r.json().get("data", []) if m["id"].endswith(":free")]
    return free[0] if free else OPENROUTER_MODEL


def call_openrouter(system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }
    model = OPENROUTER_MODEL
    for attempt in range(2):
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 3000,
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=90)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"]
        if resp.status_code == 404 and attempt == 0:
            model = get_first_openrouter_free_model()
            print(f"[OpenRouter] Switching to available free model: {model}")
            continue
        raise RuntimeError(f"OpenRouter HTTP {resp.status_code}: {resp.text[:300]}")


def run_llm(system_prompt: str, user_prompt: str, label: str, json_mode: bool = False) -> str:
    providers = [
        ("Gemini", call_gemini),
        ("Groq", call_groq),
        ("OpenRouter", call_openrouter),
    ]
    errors = []
    for name, fn in providers:
        try:
            print(f"[{label}] Calling {name} (json={json_mode})...")
            out = fn(system_prompt, user_prompt, json_mode=json_mode)
            print(f"[{label}] Success via {name} ({len(out)} chars)")
            time.sleep(2)
            return out.strip()
        except Exception as e:
            print(f"[{label}] {name} failed: {e}")
            errors.append(f"{name}: {e}")
    raise RuntimeError(f"All providers failed for {label}:\n" + "\n".join(errors))


# ---------------------------------------------------------------------------
# 3. Helpers
# ---------------------------------------------------------------------------
def parse_brief() -> tuple[str, str]:
    text = BRIEF_PATH.read_text(encoding="utf-8")
    match = re.search(r"^PROJECT_NAME:\s*(.+)$", text, flags=re.MULTILINE | re.IGNORECASE)
    name = match.group(1).strip() if match else "default-project"
    return re.sub(r"[^a-zA-Z0-9_-]", "-", name), text


def trim(text: str, limit: int = MAX_CONTEXT_CHARS) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "\n\n...[trimmed]...\n\n" + text[-half:]


def extract_json(raw: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def run_go_checks(app_dir: Path) -> tuple[bool, str]:
    """Runs go build and go test only once Go files exist."""
    if not (app_dir / "go.mod").exists():
        return True, "No go.mod yet; skipping Go build check."
    if not any(app_dir.rglob("*.go")):
        return True, "No .go files yet; skipping go build/test."
    for cmd in [["go", "mod", "tidy"], ["go", "build", "./..."], ["go", "test", "./..."]]:
        proc = subprocess.run(cmd, cwd=app_dir, capture_output=True, text=True)
        if proc.returncode != 0:
            err = (proc.stdout + "\n" + proc.stderr).strip()
            return False, f"Command {' '.join(cmd)} failed:\n{err[:2000]}"
    return True, "go build & go test PASSED"



def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# 4. Continuous Build -> Test -> Fix Engine
# ---------------------------------------------------------------------------
def build_backlog(project_dir: Path, brief_text: str, backlog_file: Path):
    print("=== Bootstrapping BACKLOG.json from Rounds 1-3 ===")
    docs = []
    for fname in ["01_VISION_AND_PRD.md", "02_ARCH_DEBATE.md", "03_TASK_BREAKDOWN.md"]:
        p = project_dir / fname
        if p.exists():
            docs.append(f"### {fname}\n{trim(p.read_text(encoding='utf-8'), 4000)}")

    sys_prompt = (
        "You are a Principal Technical Manager. Convert the PRD, Architecture, and Task Breakdown "
        "into a strict, ordered JSON backlog of small, concrete coding tasks for a lean Go + Postgres MVP. "
        "Output ONLY valid JSON matching: "
        '{"tasks": [{"id": "T01", "title": "...", "files": ["go.mod", "..."], "description": "...", "status": "PENDING"}]}'
    )
    user_prompt = (
        f"### PROJECT_BRIEF.txt\n{brief_text}\n\n"
        + "\n\n".join(docs)
        + "\n\nCreate 8-12 ordered tasks starting with go.mod & DB migrations, ending with unit tests. "
        "Keep strictly config-driven (no hardcoded business names, numbers, or templates)."
    )
    raw = run_llm(sys_prompt, user_prompt, "Backlog", json_mode=True)
    data = extract_json(raw)
    if "tasks" not in data or not isinstance(data["tasks"], list):
        raise ValueError("LLM did not return a valid 'tasks' list.")
    save_json(backlog_file, data)
    print(f"Created BACKLOG.json with {len(data['tasks'])} tasks.")


def main():
    project_name, brief_text = parse_brief()
    project_dir = Path("projects") / project_name
    app_dir = project_dir / "app"
    project_dir.mkdir(parents=True, exist_ok=True)
    app_dir.mkdir(parents=True, exist_ok=True)

    state_file = project_dir / "STATE.json"
    backlog_file = project_dir / "BACKLOG.json"
    handover_file = project_dir / "HANDOVER.md"

    state = load_json(state_file, {"status": "BUILDING", "runs": 0, "last_error": None})

    # Step A: If no BACKLOG.json yet, generate it from completed Rounds 1-3
    if not backlog_file.exists():
        build_backlog(project_dir, brief_text, backlog_file)
        state["status"] = "BUILDING"
        state["runs"] = state.get("runs", 0) + 1
        state["last_run_utc"] = datetime.now(timezone.utc).isoformat()
        save_json(state_file, state)
        return

    backlog = load_json(backlog_file, {"tasks": []})
    tasks = backlog.get("tasks", [])
    last_error = state.get("last_error")

    # Find current target task
    pending = [t for t in tasks if t.get("status") != "DONE"]
    if not pending and not last_error:
        print(f"ALL TASKS DONE and build passing for '{project_name}'!")
        state["status"] = "DONE"
        save_json(state_file, state)
        return

    if last_error:
        mode = "FIX"
        target = next(
            (t for t in tasks if t.get("id") == state.get("last_task_id")),
            pending[0] if pending else tasks[-1],
        )
        print(f"=== FIX MODE | Task {target['id']}: {target['title']} ===")
    else:
        mode = "BUILD"
        target = pending[0]
        print(f"=== BUILD MODE | Task {target['id']}: {target['title']} ===")

    # Gather existing file list (compact)
    existing_files = [
        str(p.relative_to(app_dir)) for p in sorted(app_dir.rglob("*")) if p.is_file()
    ]
    files_summary = "\n".join(existing_files) if existing_files else "(empty repo)"

    # Gather current content of target files if they already exist
    existing_snippets = []
    for rel in target.get("files", []):
        fp = app_dir / rel
        if fp.exists():
            content = trim(fp.read_text(encoding="utf-8"), 2500)
            existing_snippets.append(f"### Existing {rel}\n{content}")

    sys_prompt = (
        "You are a Senior Go Backend Engineer writing production code directly into a repository. "
        "Output ONLY valid JSON matching:\n"
        '{"summary": "short 1-line summary", "files": [{"path": "relative/path.go", "content": "full file content"}]}\n'
        "Rules: Zero hardcoding (use env/config). Write complete, compilable Go files."
    )
    user_parts = [
        f"### PROJECT_BRIEF.txt\n{trim(brief_text, 2000)}",
        f"### Existing files in app/\n{files_summary}",
        f"### CURRENT TASK ({mode})\n{json.dumps(target, indent=2)}",
    ]
    if existing_snippets:
        user_parts.append("\n\n".join(existing_snippets))
    if last_error:
        user_parts.append(f"### BUILD/TEST ERROR TO FIX\n{last_error}")

    prompt_body = "\n\n---\n\n".join(user_parts)
    raw = run_llm(sys_prompt, prompt_body, f"{mode} {target['id']}", json_mode=True)
    result = extract_json(raw)

    written = []
    for fobj in result.get("files", []):
        rel_path = fobj["path"].lstrip("/")
        dest = app_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(fobj["content"], encoding="utf-8")
        written.append(rel_path)
    print(f"Wrote {len(written)} files: {written}")

    # Step B: Verify real compilation & tests
    ok, output = run_go_checks(app_dir)
    print(f"Build check: ok={ok}\n{output}")

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    state["runs"] = state.get("runs", 0) + 1
    state["last_task_id"] = target["id"]
    state["last_run_utc"] = datetime.now(timezone.utc).isoformat()

    if ok:
        target["status"] = "DONE"
        state["last_error"] = None
        has_more = any(t.get("status") != "DONE" for t in tasks)
        state["status"] = "BUILDING" if has_more else "DONE"
    else:
        state["last_error"] = output
        state["status"] = "FIXING"

    save_json(backlog_file, backlog)
    save_json(state_file, state)

    done_count = sum(1 for t in tasks if t.get("status") == "DONE")
    err_block = f"## Error to Fix Next Run\n```\n{output}\n```\n" if not ok else ""
    handover_text = (
        f"# HANDOVER - {project_name}\n"
        f"**Updated (UTC):** {ts}\n"
        f"**Mode:** {mode} | **Progress:** {done_count}/{len(tasks)} tasks DONE | **Status:** {state['status']}\n"
        f"**Last Task:** {target['id']} - {target['title']}\n"
        f"**Files Written:** {', '.join(written)}\n"
        f"**Build Result:** {'PASS' if ok else 'FAIL'}\n\n"
        f"## Last Note\n{result.get('summary', '')}\n\n"
        + err_block
    )
    handover_file.write_text(handover_text, encoding="utf-8")


if __name__ == "__main__":
    main()
