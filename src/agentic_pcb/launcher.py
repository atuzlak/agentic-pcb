"""Start a role (above all the reviewer) as a fresh headless session of the configured agent.

Independence of the review must not depend on whether an agent supports subagents: the core
starts a new process with a fresh context, the reviewer gets read-only tools, and the core
writes reviews/<phase>.md from the reviewer's final message. Default is a dry run that only
prints the command; ``execute=True`` really starts the agent (not used by the tests).
"""
from __future__ import annotations

import hashlib
import json
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

from .budget import provider_of
from .config import PKG, Project, find_resource

PLACEHOLDERS = ("prompt_file", "prompt", "model", "root", "output", "max_turns", "base_url", "provider", "effort",
                "budget_usd", "python")


def launchers(project: Project | None = None) -> dict:
    data = yaml.safe_load((PKG / "data" / "launchers.yaml").read_text())
    if project:
        data.update(project.raw.get("launchers", {}))
    return data


def expand(template: list, values: dict) -> list[str]:
    out: list[str] = []
    for item in template:
        if isinstance(item, list):
            used = [p for p in PLACEHOLDERS if any("{" + p + "}" in str(t) for t in item)]
            if any(values.get(p) in (None, "", "inherit") for p in used):
                continue
            out += expand(item, values)
        else:
            s = str(item)
            for p in PLACEHOLDERS:
                s = s.replace("{" + p + "}", str(values.get(p, "") or ""))
            out.append(s)
    return out


def scope_lines(project: Project, review: bool = False) -> list[str]:
    """What a session must know about the project's scope (scope.py): nothing for a full project."""
    from .scope import is_full, label
    if is_full(project.scope) or not project.out_of_scope:
        return []
    out = [f"- Scope of this project: **{label(project.scope)}**. Its phases: {', '.join(project.phases)}. Not part of "
           f"this project: {', '.join(project.out_of_scope)}."]
    if review:
        out.append("- Review only what is in the scope. Outputs of the phases outside it (for example a board, an order "
                   "package, firmware or documents those phases would make) are not expected: their absence is no "
                   "finding, and SPEC.md requirements that only they could meet are out of scope (say so in one line).")
    else:
        out.append("- Do not produce the outputs of phases outside the scope.")
    return out


def manufacturing_text(project: Project) -> str:
    """The section 'Manufacturing and parts' (fab.py) of AGENTS.md and of every session prompt."""
    from .fab import describe
    return describe(project.fab, project.fab.get("dir", "jlcpcb"), project.design,
                    package=project.resolve_phase("release") in project.phases)


def review_prompt(project: Project, phase: str) -> str:
    tmpl = find_resource("agents", "reviewer").read_text()
    body = tmpl.split("---", 2)[-1] if tmpl.startswith("---") else tmpl
    phase = project.phase_key(phase)
    strict = project.variant.reviewer.get("strictness", "strict")
    checks = [c.get("check") for c in project.gate_checks(phase)]
    visual = project.variant.reviewer.get("visual_schematic_review", True) and phase in (
        "schematic", "final") or "schematic_readability" in checks
    lines = [body.strip(), "", "## This review", "",
             f"- Phase: **{phase}**. Project root: `{project.root}`.",
             f"- Gate checks of this phase: {', '.join(dict.fromkeys(checks))}. The tool ran them just before "
             f"starting you; the output is in `build/checks/{phase}.txt`. Re-run with `agentic-pcb check {phase}` "
             "if your tools allow it.",
             f"- Strictness: **{strict}** ({STRICTNESS[strict]}).",
             "- You have read-only tools. Your final message IS the review: the tool writes it to "
             f"`reviews/{phase}.md`. It must end with the line `VERDICT: PASS` or `VERDICT: FAIL`."]
    if project.phases[phase].get("brief"):
        lines.append(f"- What this phase is to produce (the profile's brief, given to the role too): "
                     f"{' '.join(str(project.phases[phase]['brief']).split())}")
    lines += scope_lines(project, review=True)
    if visual:
        lines.append("- This phase includes the schematic: do the readability and maintainability review with the "
                     "rendered pages in `build/readability/png/` and `build/readability/report.md` (section "
                     "\"Schematic readability and maintainability\" above).")
    lines += ["", manufacturing_text(project)]
    for frag in project.variant.prompt_fragments:
        p = project.profile_file(f"prompts/{frag}.md")
        if p.is_file():
            lines += ["", p.read_text().strip()]
    return "\n".join(lines) + "\n"


FALLBACK_ROLE = ("You are an engineer working on one phase of a gated PCB design workflow. Read SPEC.md, AGENTS.md, "
                 "DECISIONS.md and docs/00_assumptions.md first, then the outputs of the phases this one depends on.")


def role_text(role: str) -> str:
    """Body of agents/<role>.md without its front matter; a short generic text for roles without a template."""
    from .config import SEARCH
    f = next((b / "agents" / f"{role}.md" for b in SEARCH if (b / "agents" / f"{role}.md").is_file()), None)
    if f is None:                      # (not find_resource: a role name such as "docs" is also a folder name)
        return FALLBACK_ROLE
    tmpl = f.read_text()
    return (tmpl.split("---", 2)[-1] if tmpl.startswith("---") else tmpl).strip()


def work_prompt(project: Project, phase: str, role: str, attempt: int = 1, findings: str = "",
                fix_only: bool = False, limit: int | None = None) -> str:
    """Prompt of a work session started by the run driver: role, phase, gates, earlier findings."""
    phase = project.phase_key(phase)
    spec = project.phases[phase]
    checks = list(dict.fromkeys(c.get("check") for c in project.gate_checks(phase)))
    deps = spec.get("deps", [])
    lines = [role_text(role), "", "## This session", "",
             f"- Phase: **{phase}** (attempt {attempt} of at most {limit or project.max_attempts(phase)}). "
             f"Project root: `{project.root}`. Work only on this phase.",
             f"- Phases already done that this one builds on: {', '.join(deps) or 'none'}."]
    if spec.get("requirements"):
        lines.append(f"- SPEC.md requirements that this phase must cover: {spec['requirements']}.")
    if spec.get("brief"):            # what the profile wants from this phase (it may narrow the role's description)
        lines.append(f"- What this phase produces (this takes precedence over the role description above): "
                     f"{' '.join(str(spec['brief']).split())}")
    lines += [f"- Gate checks of this phase: {', '.join(checks) or 'none'}. Run `agentic-pcb check {phase}` yourself and "
              "keep working until it passes; the run driver runs it again after your session.",
              "- An independent reviewer (a fresh session) reviews the phase after the checks pass. Do not write "
              f"`reviews/`, do not run `agentic-pcb done` or `agentic-pcb review`, do not edit `.agentic-pcb/`, "
              "`agentic-pcb.yaml`, SPEC.md or frozen limits.",
              "- This is an unattended run: do not ask questions; decide, and record assumptions in "
              "`docs/00_assumptions.md` and decisions in `DECISIONS.md`.",
              "- End with a short summary of what you produced and what is still open."]
    lines += scope_lines(project)
    if fix_only:
        lines.append("- This phase has no design role of its own: fix exactly the findings below, in whichever files "
                     "they concern, with the smallest change that resolves them.")
    if findings.strip():
        lines += ["", f"## Findings to resolve (from attempt {attempt - 1})", "",
                  "The previous attempt did not pass. Resolve every finding; never weaken a check to do so.", "",
                  findings.strip()[:20000]]
    lines += ["", manufacturing_text(project)]
    for frag in project.variant.prompt_fragments:
        p = project.profile_file(f"prompts/{frag}.md")
        if p.is_file():
            lines += ["", p.read_text().strip()]
    return "\n".join(lines) + "\n"


STRICTNESS = {
    "strict": "FAIL on any blocker or major finding",
    "standard": "FAIL on any blocker, or on more than two major findings",
    "lenient": "FAIL on blockers only",
}


@dataclass
class Launch:
    role: str
    agent: str
    command: list[str]
    result: str
    output: Path
    prompt_file: Path
    env: dict | None = None
    provider: str = "other"
    parser: str = ""               # how the driver reads the final message and the usage (adapters/cli_agent.py)

    def shell(self) -> str:
        cmd = [c if len(c) < 200 else f"$(cat {shlex.quote(str(self.prompt_file))})" for c in self.command]
        envs = [f"{k}={shlex.quote(v)}" for k, v in (self.env or {}).items()]
        return " ".join(envs + [c if c.startswith("$(") else shlex.quote(c) for c in cmd])


def plan(project: Project, role: str, phase: str, prompt: str, kind: str | None = None,
         budget_usd: float | None = None, tag: str | None = None) -> Launch:
    """Command of one headless session. ``kind`` is "review" (read-only template) or "work"; by default the
    reviewer role reviews and every other role works. ``budget_usd`` is what the session may still spend."""
    r = project.variant.role(role)
    agents = launchers(project)
    if r["agent"] not in agents:
        raise KeyError(f"no launcher for agent '{r['agent']}' (known: {', '.join(agents)})")
    spec = agents[r["agent"]]
    outdir = project.build / "sessions"
    outdir.mkdir(parents=True, exist_ok=True)
    stem = tag or f"{role}-{phase}"
    pf = outdir / f"{stem}.prompt.md"
    pf.write_text(prompt)
    out = outdir / f"{stem}.out.md"
    model = r.get("model")
    vals = {"prompt": prompt, "model": model, "root": str(project.root), "output": str(out),
            "max_turns": r.get("max_turns"), "base_url": r.get("base_url"), "prompt_file": str(pf),
            "provider": (model or "").split("/", 1)[0] if model and "/" in model else r.get("provider"),
            "effort": r.get("effort"), "budget_usd": f"{budget_usd:.2f}" if budget_usd else None,
            "python": sys.executable}
    # the reviewer always gets the read-only template; other roles the "work" template if there is one
    # (a second reviewer role of a review policy, e.g. reviewer-light, reviews like the reviewer)
    work = (kind == "work") if kind else not (role == "reviewer" or role.startswith("reviewer-"))
    tmpl = spec.get("work", spec["command"]) if work else spec["command"]
    env = {}
    for k, v in {**(spec.get("env") or {}), **((spec.get("work_env") or {}) if work else {})}.items():
        val = expand([v], vals)[0] if not isinstance(v, list) else "".join(expand(v, vals))
        if val:
            env[k] = val
    provider = r.get("provider") or spec.get("provider") or provider_of(model)
    return Launch(role, r["agent"], expand(tmpl, vals), spec.get("result", "stdout"), out, pf, env, provider,
                  spec.get("usage", ""))


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def execute(launch: Launch, project: Project, timeout: int = 7200) -> tuple[str, dict]:
    """Really start the agent -> (final message, metadata for the recorder). Never called in dry-run mode."""
    t0 = time.time()
    import os
    proc = subprocess.run(launch.command, cwd=project.root, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, **(launch.env or {})})
    meta = {"agent": launch.agent, "returncode": proc.returncode, "duration_s": round(time.time() - t0, 1),
            "stderr_tail": proc.stderr[-500:]}
    (project.build / "sessions" / f"{launch.role}.stdout.txt").write_text(proc.stdout)
    kind, _, arg = launch.result.partition(":")
    if kind == "stdout_json":
        try:
            data = json.loads(proc.stdout)
            meta["result_json"] = data
            return str(data.get(arg, "")), meta
        except ValueError:
            return proc.stdout, meta
    if kind == "file":
        return (launch.output.read_text() if launch.output.is_file() else proc.stdout), meta
    return proc.stdout, meta
