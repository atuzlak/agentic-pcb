"""Guards that agent hooks can call (Claude Code: PreToolUse, Stop, UserPromptSubmit).

They are conveniences: the real enforcement is in ``gates`` (``done`` re-runs the checks and
verifies the frozen hashes; the budget is checked by the core), which works with any agent.
The guards stop a bad edit earlier and record what happened.
"""
from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from .config import Project
from .freeze import Frozen, limits_changes
from .phases import State
from .recorder import Recorder

WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
BASH_WRITE = re.compile(r"(>|>>|\btee\b|\bsed\s+-i|\bmv\b|\bcp\b|\brm\b|\btruncate\b|\bgit\s+(checkout|restore)\b|"
                        r"open\([^)]*['\"][wa]['\"])")


def _rel(project: Project, path: str) -> str | None:
    try:
        return str(Path(path).resolve().relative_to(project.root))
    except ValueError:
        return None


def protected(project: Project) -> list[str]:
    st = _rel(project, str(project.state_dir)) or ".agentic-pcb"
    return [f"{st}/*", "agentic-pcb.yaml"] + list(project.raw.get("protected", []))


def new_content(tool: str, inp: dict, path: Path) -> str:
    if tool == "Write":
        return inp.get("content", "")
    text = path.read_text() if path.is_file() else ""
    for e in inp.get("edits") or [inp]:
        o, n = e.get("old_string", ""), e.get("new_string", "")
        if o and o in text:
            text = text.replace(o, n) if e.get("replace_all") else text.replace(o, n, 1)
    return text


def pre_tool_use(project: Project, tool: str, inp: dict, agent_type: str = "") -> tuple[bool, str]:
    """(allow, reason) for one tool call."""
    frozen = Frozen(project.state_dir, project.root)
    reviews = _rel(project, str(project.reviews)) or "reviews"
    if tool in WRITE_TOOLS:
        rel = _rel(project, inp.get("file_path") or inp.get("notebook_path") or "")
        if rel is None:
            return True, ""
        if any(fnmatch.fnmatch(rel, p) for p in protected(project)):
            return False, f"{rel} is managed by agentic-pcb (state, config); use the agentic-pcb commands"
        if fnmatch.fnmatch(rel, f"{reviews}/*") and "review" not in agent_type:
            return False, f"only the independent reviewer writes {reviews}/ (through `agentic-pcb review`)"
        if rel in frozen.data:
            e = frozen.data[rel]
            if "content" not in e:
                return False, f"{rel} was frozen in phase '{e['phase']}'; changes need the user's OK (agentic-pcb refreeze)"
            try:
                tight, loose = limits_changes(e["content"], json.loads(new_content(tool, inp, project.root / rel)))
            except (ValueError, TypeError, AttributeError):
                return False, f"{rel} is frozen and the edit does not leave valid limits JSON"
            if loose:
                return False, (f"never weaken a check: this edit loosens frozen limits ({'; '.join(loose[:4])}). "
                               "Fix the design instead, or ask the user and record a decision.")
        return True, ""
    if tool == "Bash":
        cmd = inp.get("command", "")
        if BASH_WRITE.search(cmd):
            targets = list(frozen.data) + [p.rstrip("*").rstrip("/") for p in protected(project)]
            hit = [t for t in targets if t and t in cmd]
            if hit:
                return False, f"shell command would modify protected or frozen files {hit}; use agentic-pcb commands"
    return True, ""


def stop(project: Project, max_blocks: int = 8) -> tuple[bool, str]:
    """(allow_stop, reason). Blocks while a run is active and phases are pending (not blocked).
    A run paused by its budget may always stop: its state is saved and it can be resumed."""
    import os
    if os.environ.get("AGENTIC_PCB_DRIVER"):     # a session of `agentic-pcb run` works on one phase, then ends
        return True, ""
    st = State.load(project.state_dir, project.phases)
    run = st.data.get("run")
    if not run or run.get("paused") or (project.state_dir / "gate_disabled").exists():
        return True, ""
    pending = [n for n, p in st.data["phases"].items() if p["status"] not in ("done", "blocked")]
    if not pending:
        return True, ""
    n = int(run.get("stop_blocks", 0)) + 1
    if n > max_blocks:
        run["stop_blocks"] = 0
        st.save()
        return True, f"stop guard gave up after {max_blocks} blocks; pending: {pending}"
    run["stop_blocks"] = n
    st.save()
    Recorder(project.state_dir, run.get("id")).log("stop_block", pending=pending, n=n)
    return False, (f"The run is not finished. Pending phases: {', '.join(pending)}. Continue with "
                   "`agentic-pcb ready`. A phase that failed review too often is blocked: record it as OPEN in "
                   f"the risks file and finish the phases that do not depend on it. (stop guard {n}/{max_blocks})")


CONTINUE_RE = re.compile(r"^\s*(continue|go on|weiter|mach weiter|resume|proceed|ok|yes)\b", re.I)
SETUP_RE = re.compile(r"sandbox|permission|install|not found|network|proxy|venv|\bpath\b|disk|quota|login|token",
                      re.I)


def classify_prompt(text: str) -> str:
    """Rough class of a human input, for the run record: continue | setup | design."""
    if CONTINUE_RE.match(text) and len(text) < 120:
        return "continue"
    if SETUP_RE.search(text):
        return "setup"
    return "design"
