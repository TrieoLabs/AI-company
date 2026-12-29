import os
import json
import re
import time
import random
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
MAX_INNER_ITERS = int(os.getenv("MAX_INNER_ITERS", "8"))
MAX_MILESTONE_FAILURES = int(os.getenv("MAX_MILESTONE_FAILURES", "3"))
MAX_HISTORY_ENTRIES = 10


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
    gen_cfg = {"temperature": 0.2, "maxOutputTokens": 8192}
    if json_mode:
        gen_cfg["response_mime_type"] = "application/json"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": gen_cfg,
    }

    max_retries = 4
    last_err = ""
    for attempt in range(max_retries):
        resp = requests.post(url, json=payload, timeout=120)
        if resp.status_code == 200:
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini returned no candidates: {str(data)[:300]}")
            parts = candidates[0].get("content", {}).get("parts") or []
            text = parts[0].get("text") if parts else None
            if not text:
                raise RuntimeError(f"Gemini returned empty text: {str(candidates[0])[:300]}")
            return text

        last_err = f"Gemini HTTP {resp.status_code}: {resp.text[:300]}"
        if resp.status_code in (429, 503) and attempt < max_retries - 1:
            delay = (2 ** (attempt + 1)) + random.uniform(0.2, 1.2)
            print(f"[Gemini] HTTP {resp.status_code} (attempt {attempt + 1}/{max_retries}). Retrying in {delay:.1f}s...")
            time.sleep(delay)
            continue
        raise RuntimeError(last_err)
    raise RuntimeError(last_err)


def get_first_groq_model() -> str:
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    r = requests.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=30)
    r.raise_for_status()
    skip = ("whisper", "guard", "orpheus", "tts", "audio")
    models = [
        m["id"]
        for m in r.json().get("data", [])
        if not any(s in m["id"].lower() for s in skip)
    ]
    preferred = [
        m for m in models if any(k in m.lower() for k in ("llama", "qwen", "mixtral"))
    ]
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
    max_tokens_steps = [4096, 2048, 1024]
    token_idx = 0
    switched_model = False
    last_err = ""

    for attempt in range(4):
        current_max_tokens = max_tokens_steps[min(token_idx, len(max_tokens_steps) - 1)]
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": current_max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        resp = requests.post(url, headers=headers, json=payload, timeout=90)
        if resp.status_code == 200:
            data = resp.json()
            choices = data.get("choices") or []
            content = choices[0].get("message", {}).get("content") if choices else None
            if content:
                return content
            last_err = f"Groq returned empty/None content ({model}): {str(data)[:300]}"
            continue

        last_err = f"Groq HTTP {resp.status_code}: {resp.text[:300]}"
        if resp.status_code in (400, 404) and not switched_model:
            model = get_first_groq_model()
            switched_model = True
            print(f"[Groq] Switching to available model: {model}")
            continue
        if resp.status_code == 429 and attempt < 3:
            retry_after = resp.headers.get("Retry-After")
            try:
                delay = float(retry_after) if retry_after else (2 ** (attempt + 1)) + random.uniform(0.2, 1.0)
            except ValueError:
                delay = (2 ** (attempt + 1)) + random.uniform(0.2, 1.0)
            if token_idx < len(max_tokens_steps) - 1:
                token_idx += 1
            next_tokens = max_tokens_steps[token_idx]
            print(f"[Groq] HTTP 429 (attempt {attempt + 1}/4). Reducing max_tokens to {next_tokens} and retrying in {delay:.1f}s...")
            time.sleep(min(delay, 30.0))
            continue
        raise RuntimeError(last_err)
    raise RuntimeError(last_err)


def get_openrouter_free_models(limit: int = 5) -> list[str]:
    r = requests.get("https://openrouter.ai/api/v1/models", timeout=30)
    r.raise_for_status()
    free = [m["id"] for m in r.json().get("data", []) if m["id"].endswith(":free")]
    return free[:limit] if free else [OPENROUTER_MODEL]


def call_openrouter(system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }
    candidates = [OPENROUTER_MODEL]
    discovered_done = False
    last_err = ""

    for idx in range(5):
        model = candidates[idx] if idx < len(candidates) else candidates[-1]
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 4096,
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=90)
        if resp.status_code == 200:
            data = resp.json()
            choices = data.get("choices") or []
            msg = choices[0].get("message", {}) if choices else {}
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content
            last_err = f"OpenRouter returned None/empty content ({model}): {str(msg)[:300]}"
            print(f"[OpenRouter] {last_err}")
            if not discovered_done:
                discovered = [m for m in get_openrouter_free_models() if m not in candidates]
                candidates.extend(discovered)
                discovered_done = True
            if idx + 1 >= len(candidates):
                break
            print(f"[OpenRouter] Retrying with fallback free model: {candidates[idx + 1]}")
            continue

        last_err = f"OpenRouter HTTP {resp.status_code} ({model}): {resp.text[:300]}"
        if resp.status_code in (404, 429) and not discovered_done:
            discovered = [m for m in get_openrouter_free_models() if m not in candidates]
            candidates.extend(discovered)
            discovered_done = True
        if idx + 1 >= len(candidates):
            break
        print(f"[OpenRouter] Retrying with fallback free model: {candidates[idx + 1]}")
    raise RuntimeError(last_err)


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


def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def get_go_module_line(app_dir: Path) -> str:
    go_mod_path = app_dir / "go.mod"
    if go_mod_path.exists():
        for line in go_mod_path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("module "):
                return line.strip()
    return ""


def sanitize_go_mod(app_dir: Path) -> None:
    """Removes accidental self-referencing require lines in go.mod."""
    go_mod_path = app_dir / "go.mod"
    if not go_mod_path.exists():
        return
    lines = go_mod_path.read_text(encoding="utf-8").splitlines()
    mod_name = ""
    for line in lines:
        if line.strip().startswith("module "):
            mod_name = line.strip().split()[1]
            break
    if not mod_name:
        return
    cleaned = []
    changed = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(mod_name + " ") and not stripped.startswith("module "):
            changed = True
            continue
        cleaned.append(line)
    if changed:
        go_mod_path.write_text("\n".join(cleaned) + "\n", encoding="utf-8")
        print(f"[Sanitize] Removed self-import of {mod_name} from go.mod")


def inspect_codebase(app_dir: Path) -> str:
    files = [p for p in sorted(app_dir.rglob("*")) if p.is_file()]
    if not files:
        return "(empty repo)"
    lines = []
    for p in files:
        rel = str(p.relative_to(app_dir))
        try:
            nlines = sum(1 for _ in p.open("r", encoding="utf-8", errors="ignore"))
        except Exception:
            nlines = 0
        lines.append(f"- {rel} ({nlines} lines)")
    return "\n".join(lines)


def run_go_checks(app_dir: Path) -> tuple[bool, str]:
    if not (app_dir / "go.mod").exists():
        return True, "No go.mod yet; skipping Go build check."
    if not any(app_dir.rglob("*.go")):
        return True, "No .go files yet; skipping go build/test."
    sanitize_go_mod(app_dir)
    for cmd in [["go", "mod", "tidy"], ["go", "build", "./..."], ["go", "test", "./..."]]:
        proc = subprocess.run(cmd, cwd=app_dir, capture_output=True, text=True)
        if proc.returncode != 0:
            err = (proc.stdout + "\n" + proc.stderr).strip()
            return False, f"Command {' '.join(cmd)} failed:\n{err[-2000:]}"
    return True, "go build & go test PASSED"


def extract_error_files(app_dir: Path, error_text: str) -> list[str]:
    """Finds relative .go file paths referenced in Go compiler errors."""
    if not error_text:
        return []
    found = set()
    for m in re.findall(r"([a-zA-Z0-9_./-]+\.go)", error_text):
        p = app_dir / m
        if p.exists():
            found.add(m)
        else:
            parts = m.split("/")
            for i in range(len(parts)):
                candidate = "/".join(parts[i:])
                if (app_dir / candidate).exists():
                    found.add(candidate)
                    break
    return sorted(found)


def get_imported_internal_files(app_dir: Path, source_files: list[str]) -> list[str]:
    """Finds .go files in internal packages imported by source_files."""
    go_mod_line = get_go_module_line(app_dir)
    if not go_mod_line:
        return []
    mod_path = go_mod_line.split()[1].strip()
    extra = []
    for rel in source_files:
        fp = app_dir / rel
        if not fp.exists() or not rel.endswith(".go"):
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for imp in re.findall(r'"(' + re.escape(mod_path) + r'/[^"]+)"', text):
            pkg_dir = app_dir / imp.replace(mod_path + "/", "")
            if pkg_dir.is_dir():
                for go_file in sorted(pkg_dir.glob("*.go")):
                    if not go_file.name.endswith("_test.go"):
                        extra.append(str(go_file.relative_to(app_dir)))
    return extra


def load_round_docs(project_dir: Path) -> str:
    docs = []
    for fname in ["01_VISION_AND_PRD.md", "02_ARCH_DEBATE.md", "03_TASK_BREAKDOWN.md"]:
        p = project_dir / fname
        if p.exists():
            docs.append(f"### {fname}\n{trim(p.read_text(encoding='utf-8'), 3000)}")
    return "\n\n".join(docs)


# ---------------------------------------------------------------------------
# 4. Single-Milestone Adaptive Planner
# ---------------------------------------------------------------------------
def plan_milestones(
    project_dir: Path,
    app_dir: Path,
    brief_text: str,
    milestones_data: dict,
    state: dict,
) -> dict:
    print("=== PLANNER MODE | Planning next independent milestone ===")
    codebase_summary = inspect_codebase(app_dir)
    go_mod_line = get_go_module_line(app_dir)
    docs_text = load_round_docs(project_dir)
    recent_history = state.get("history", [])[-MAX_HISTORY_ENTRIES:]

    sys_prompt = (
        "You are a Principal Technical Manager planning ONE independent, self-contained milestone for the next workflow run. "
        "The GOAL and CONSTRAINTS in PROJECT_BRIEF.txt are immutable — never drift from them and never over-engineer. "
        "Inspect the current codebase, previously DONE milestones, and recent run outcomes. "
        "Preserve all existing DONE milestones unchanged. "
        "If there is still unbuilt work required by PROJECT_BRIEF.txt, append EXACTLY ONE new, broad, value-delivering "
        "milestone as PENDING (e.g., M06) that can be built, tested, and merged independently in this run. "
        "Only if every requirement in PROJECT_BRIEF.txt is already implemented in app/, set \"project_complete\": true "
        "and do not add any new milestone. "
        "Output ONLY valid JSON matching:\n"
        '{"project_complete": false, "planner_notes": "brief rationale", "milestones": [{'
        '"id": "M01", "title": "...", "goal": "...", "files": ["..."], '
        '"acceptance_criteria": "...", "status": "PENDING|ACTIVE|DONE|BLOCKED"}]}'
    )
    user_parts = [
        f"### PROJECT_BRIEF.txt\n{trim(brief_text, 2500)}",
        f"### Current Codebase (app/)\n{codebase_summary}",
        f"### Existing Milestones\n{json.dumps(milestones_data, indent=2)}",
        f"### Recent Run History\n{json.dumps(recent_history, indent=2)}",
    ]
    if go_mod_line:
        user_parts.append(f"### EXACT GO MODULE PATH\n{go_mod_line}")
    if state.get("last_error"):
        user_parts.append(f"### Last Build/Test Error\n{state['last_error']}")
    if docs_text:
        user_parts.append(docs_text)

    raw = run_llm(sys_prompt, "\n\n---\n\n".join(user_parts), "Planner", json_mode=True)
    planned = extract_json(raw)
    if "milestones" not in planned or not isinstance(planned["milestones"], list):
        raise ValueError("Planner LLM did not return a valid 'milestones' list.")
    return planned


# ---------------------------------------------------------------------------
# 5. Iterative Milestone Build -> Test -> Fix Engine
# ---------------------------------------------------------------------------
def main():
    project_name, brief_text = parse_brief()
    project_dir = Path("projects") / project_name
    app_dir = project_dir / "app"
    project_dir.mkdir(parents=True, exist_ok=True)
    app_dir.mkdir(parents=True, exist_ok=True)

    state_file = project_dir / "STATE.json"
    milestones_file = project_dir / "MILESTONES.json"
    handover_file = project_dir / "HANDOVER.md"

    state = load_json(
        state_file,
        {
            "status": "PLANNING",
            "runs": 0,
            "last_error": None,
            "last_milestone_id": None,
            "consecutive_failures": 0,
            "history": [],
        },
    )
    milestones_data = load_json(milestones_file, {"planner_notes": "", "milestones": []})
    milestones = milestones_data.get("milestones", [])

    # Step A: Resume ACTIVE/failed milestone on error/blocker; otherwise plan 1 new independent milestone
    pending = [m for m in milestones if m.get("status") not in ("DONE", "BLOCKED")]
    active = [m for m in pending if m.get("status") == "ACTIVE"]
    has_blocker_or_error = (
        bool(state.get("last_error"))
        or bool(active)
        or state.get("consecutive_failures", 0) > 0
    )

    if not has_blocker_or_error:
        milestones_data = plan_milestones(project_dir, app_dir, brief_text, milestones_data, state)
        milestones = milestones_data.get("milestones", [])
        save_json(milestones_file, milestones_data)
        pending = [m for m in milestones if m.get("status") not in ("DONE", "BLOCKED")]

        if not pending:
            if milestones_data.get("project_complete") or (
                milestones and all(m.get("status") == "DONE" for m in milestones)
            ):
                state["status"] = "DONE"
                save_json(state_file, state)
                print(f"All milestones complete for '{project_name}'. Status: DONE")
                return
            state["status"] = "BLOCKED"
            save_json(state_file, state)
            print(f"No pending milestone planned for '{project_name}'. Status: BLOCKED")
            return
    elif not pending and state.get("last_error") and milestones:
        reopen = next(
            (m for m in milestones if m.get("id") == state.get("last_milestone_id")),
            milestones[-1],
        )
        reopen["status"] = "ACTIVE"
        pending = [reopen]
        save_json(milestones_file, milestones_data)
        print(f"[Resume] Reopening {reopen['id']} to fix last_error.")

    target = next((m for m in pending if m.get("status") == "ACTIVE"), pending[0])
    target["status"] = "ACTIVE"
    save_json(milestones_file, milestones_data)

    # Step B: Iterative Build -> Test -> Fix loop within this milestone
    written_all = []
    last_summary = ""
    ok = False
    output = ""
    mode = "FIX" if state.get("last_error") else "BUILD"

    for iteration in range(1, MAX_INNER_ITERS + 1):
        print(f"=== {mode} | Milestone {target['id']}: {target['title']} (iter {iteration}/{MAX_INNER_ITERS}) ===")
        codebase_summary = inspect_codebase(app_dir)
        go_mod_line = get_go_module_line(app_dir)

        base_files = list(dict.fromkeys(
            target.get("files", [])
            + (["go.mod"] if (app_dir / "go.mod").exists() else [])
            + extract_error_files(app_dir, state.get("last_error", ""))
        ))
        imported_files = get_imported_internal_files(app_dir, base_files)
        files_to_show = list(dict.fromkeys(base_files + imported_files))

        existing_snippets = []
        for rel in files_to_show:
            fp = app_dir / rel
            if fp.exists():
                existing_snippets.append(
                    f"### Existing {rel}\n{trim(fp.read_text(encoding='utf-8'), 2500)}"
                )

        sys_prompt = (
            "You are a Senior Backend Engineer completing a single project milestone. "
            "Output ONLY valid JSON matching:\n"
            '{"summary": "short 1-line summary", "blocked": false, "blocker_reason": "", '
            '"files": [{"path": "relative/path.go", "content": "full file content"}]}\n'
            "Rules: Zero hardcoding (use env/config). Write complete, compilable files. "
            "Always use the exact Go module path from go.mod for internal imports (never add the module itself to require). "
            "No over-engineering."
        )
        user_parts = [
            f"### PROJECT_BRIEF.txt\n{trim(brief_text, 2000)}",
            f"### Current Codebase (app/)\n{codebase_summary}",
            f"### ACTIVE MILESTONE ({mode})\n{json.dumps(target, indent=2)}",
        ]
        if go_mod_line:
            user_parts.append(
                f"### EXACT GO MODULE PATH (always use this prefix for internal imports)\n{go_mod_line}"
            )
        if existing_snippets:
            user_parts.append("\n\n".join(existing_snippets))
        if state.get("last_error"):
            user_parts.append(f"### BUILD/TEST ERROR TO FIX\n{state['last_error']}")

        try:
            raw = run_llm(
                sys_prompt,
                "\n\n---\n\n".join(user_parts),
                f"{mode} {target['id']}#{iteration}",
                json_mode=True,
            )
            result = extract_json(raw)
        except json.JSONDecodeError as e:
            print(f"[JSON Error on iter {iteration}]: {e}")
            state["last_error"] = (
                f"Previous response returned invalid/truncated JSON ({e}). "
                "Output smaller, more concise files and strictly valid JSON."
            )
            ok = False
            output = state["last_error"]
            mode = "FIX"
            continue

        last_summary = result.get("summary", "")

        if result.get("blocked"):
            target["status"] = "BLOCKED"
            output = result.get("blocker_reason", "Reported blocked by builder agent.")
            ok = False
            break

        for fobj in result.get("files", []):
            rel_path = fobj["path"].lstrip("/")
            dest = app_dir / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(fobj["content"], encoding="utf-8")
            if rel_path not in written_all:
                written_all.append(rel_path)

        ok, output = run_go_checks(app_dir)
        print(f"Build check (iter {iteration}): ok={ok}\n{output}")

        if ok:
            state["last_error"] = None
            break

        state["last_error"] = output
        mode = "FIX"

    # Step C: Update state, milestones, history, and HANDOVER.md
    ts_iso = datetime.now(timezone.utc).isoformat()
    ts_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    state["runs"] = state.get("runs", 0) + 1
    state["last_milestone_id"] = target["id"]
    state["last_run_utc"] = ts_iso

    if ok:
        target["status"] = "DONE"
        state["last_error"] = None
        state["consecutive_failures"] = 0
        has_more = any(m.get("status") not in ("DONE", "BLOCKED") for m in milestones)
        state["status"] = "BUILDING" if has_more else "DONE"
    else:
        state["consecutive_failures"] = state.get("consecutive_failures", 0) + 1
        if state["consecutive_failures"] >= MAX_MILESTONE_FAILURES:
            target["status"] = "BLOCKED"
        state["status"] = "FIXING" if target["status"] != "BLOCKED" else "BLOCKED"

    history = state.get("history", [])
    history.append({
        "run": state["runs"],
        "at": ts_iso,
        "milestone": target["id"],
        "mode": mode,
        "ok": ok,
        "summary": last_summary,
        "files_written": written_all,
        "error_excerpt": "" if ok else output[:400],
    })
    state["history"] = history[-MAX_HISTORY_ENTRIES:]

    save_json(milestones_file, milestones_data)
    save_json(state_file, state)

    done_count = sum(1 for m in milestones if m.get("status") == "DONE")
    err_block = f"## Error to Fix Next Run\n```\n{output}\n```\n" if not ok else ""
    handover_text = (
        f"# HANDOVER - {project_name}\n"
        f"**Updated (UTC):** {ts_str}\n"
        f"**Mode:** {mode} | **Progress:** {done_count}/{len(milestones)} milestones DONE | **Status:** {state['status']}\n"
        f"**Last Milestone:** {target['id']} - {target['title']}\n"
        f"**Files Written:** {', '.join(written_all) if written_all else '(none)'}\n"
        f"**Build Result:** {'PASS' if ok else 'FAIL'}\n\n"
        f"## Planner Notes\n{milestones_data.get('planner_notes', '')}\n\n"
        f"## Last Note\n{last_summary}\n\n"
        + err_block
    )
    handover_file.write_text(handover_text, encoding="utf-8")


if __name__ == "__main__":
    main()
