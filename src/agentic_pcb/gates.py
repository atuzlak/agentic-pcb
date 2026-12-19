"""Gates: the only way a phase becomes "done". Agent-agnostic; hooks of any agent are extras.

start  -> toolchain gate, freeze spec + config, record the run
check  -> run the phase's checks (after the variant is applied)
done   -> deps done, frozen files unchanged, checks green, review ends with VERDICT: PASS,
          attempt limit not exceeded; then freeze what the phase froze
"""
from __future__ import annotations

import subprocess

from . import checks as C
from .config import Project
from .freeze import Frozen, human_confirms, limits_changes
from .phases import State, validate
from .recorder import Recorder, now


def review_findings(text: str) -> list[dict]:
    """Findings of a review: lines that name a severity (blocker / major / minor)."""
    import re
    out = []
    for line in text.splitlines():
        m = re.search(r"\b(blocker|major|minor)\b", line, re.I)
        if m and len(line.strip()) > 10 and not line.lstrip().startswith("|---"):
            out.append({"severity": m.group(1).lower(), "text": line.strip()[:300]})
    return out[:200]


def review_summary(text: str) -> str:
    """The reviewer's own summary in one or two sentences: the start of the review's summary or conclusion
    section, else of a closing paragraph right before the verdict. '' when the review has neither."""
    import re
    try:
        lines = [l.strip() for l in text.splitlines()]
        para: list[str] = []
        head = next((i for i, l in enumerate(lines)
                     if re.match(r"^#{1,6}\s*(\d+[.)]?\s*)?(summary|conclusion|overall)\b", l, re.I)), None)
        if head is not None:
            for l in lines[head + 1:]:
                if not l and para or l.startswith(("#", "|", "```", "VERDICT:")):
                    break
                if l:
                    para.append(re.sub(r"^([-*]|\d+[.)])\s+", "", l))
        else:
            end = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].startswith("VERDICT:")), len(lines))
            i = end - 1
            while i >= 0 and not lines[i]:
                i -= 1
            while i >= 0 and lines[i]:
                para.insert(0, lines[i])
                i -= 1
            if not para or para[0].startswith(("#", "|", "-", "*", ">", "```")) or re.match(r"^\d+[.)]\s", para[0]):
                return ""
        s = re.sub(r"\*\*|`", "", " ".join(para)).strip()
        m = re.match(r"(.{40,}?[.!?])(\s|$)", s)
        return (m.group(1) if m else s)[:300]
    except Exception:  # noqa: BLE001  a summary is a convenience of the record, never a reason to fail
        return ""


class Engine:
    def __init__(self, project: Project):
        self.p = project
        errs = validate(project.phases)
        if errs:
            raise ValueError("invalid phase graph: " + "; ".join(errs))
        self.state = State.load(project.state_dir, project.phases)
        run = self.state.data.get("run") or {}
        self.rec = Recorder(project.state_dir, run.get("id"))
        self.frozen = Frozen(project.state_dir, project.root)

    # ---------------------------------------------------------------- helpers
    def context(self) -> C.Context:
        self.p.build.mkdir(parents=True, exist_ok=True)
        return C.Context(root=self.p.root, build=self.p.build, paths=self.p.paths, python=self.p.python,
                         state_dir=self.p.state_dir)

    def review_path(self, phase: str):
        return self.p.reviews / f"{self.p.resolve_phase(phase)}.md"

    def verdict(self, phase: str) -> str | None:
        f = self.review_path(phase)
        if not f.is_file():
            return None
        lines = [l.strip() for l in f.read_text().splitlines() if l.strip()]
        return lines[-1] if lines else None

    def git_commit(self) -> str | None:
        try:
            r = subprocess.run(["git", "-C", str(self.p.root), "rev-parse", "HEAD"], capture_output=True, text=True,
                               timeout=20)
            return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None
        except OSError:
            return None

    # ---------------------------------------------------------------- commands
    def run_checks(self, phase: str, record: bool = True) -> tuple[bool, list[C.Result]]:
        phase = self.p.phase_key(phase)          # also an old name (jlcpcb -> release); KeyError outside the scope
        ctx = self.context()
        for c in self.p.gate_checks(phase):
            params = {k: v for k, v in c.items() if k not in ("check", "id")}
            C.run_check(ctx, c["check"], params)
        ok = all(r.ok for r in ctx.results)
        if record:
            self.rec.log("check", phase=phase, ok=ok, passed=sum(r.ok for r in ctx.results),
                         failed=[r.name for r in ctx.results if not r.ok],
                         warnings=[r.name for r in ctx.results if r.warning],
                         results=[{"check": r.check, "ok": r.ok, "name": r.name, "detail": r.detail[:300]}
                                  for r in ctx.results])
        return ok, ctx.results

    def start(self, offline: bool = False) -> tuple[bool, list[C.Result]]:
        """First gate of every run: toolchain policy; then freeze spec/config and open the run log."""
        ctx = self.context()
        tc = self.p.profile.get("toolchain_policy")
        if tc:
            C.run_check(ctx, "toolchain", {"policy_file": str(self.p.profile_file(tc)), "offline": offline,
                                           **self.p.raw.get("toolchain", {})})
        for c in self.p.missing_parameters():      # limits a gate needs from the project file: before any work
            C.run_check(ctx, "project_parameters", {k: v for k, v in c.items() if k != "check"})
        ok = all(r.ok for r in ctx.results)
        if not ok:
            return False, ctx.results
        run_id = Recorder.new_id()
        self.rec = Recorder(self.p.state_dir, run_id)
        self.state.start_run(run_id, {"variant": self.p.variant.name, "toolchain_ok": True})
        # the profile's list plus the project's own (`freeze:` in the project file, e.g. the files of its spec)
        for rel in list(self.p.profile.get("freeze", {}).get("on_start", [])) + list(self.p.raw.get("freeze") or []):
            rel = ctx.fmt(rel)
            if (self.p.root / rel).is_file():
                self.frozen.freeze(rel, "start", now())
        from .tracking import run_config
        cfg = run_config(self)
        self.rec.log("run_start", profile=self.p.profile.get("name"), variant=self.p.variant.raw, config=cfg,
                     frozen=list(self.frozen.data))
        (self.p.build / "runs" / run_id).mkdir(parents=True, exist_ok=True)
        (self.p.build / "runs" / run_id / "config.json").write_text(__import__("json").dumps(cfg, indent=1) + "\n")
        return True, ctx.results

    def done(self, phase: str) -> tuple[bool, str]:
        phase = self.p.phase_key(phase)
        st = self.state
        if self.p.variant.require_toolchain_gate and not (st.data.get("run") or {}).get("toolchain_ok"):
            return False, "no run started: `agentic-pcb start` runs the toolchain gate first"
        missing = [d for d in self.p.phases[phase].get("deps", []) if st.status(d) != "done"]
        if missing:
            return False, f"dependencies not done: {missing}"
        changed = self.frozen.changed()
        if changed:
            self.rec.log("frozen_violation", phase=phase, files=changed)
            return False, (f"frozen files changed: {changed}. Restore them, or run `agentic-pcb refreeze <file>` "
                           "(tightening a limits file is accepted; anything else needs a person at a terminal).")
        ok, results = self.run_checks(phase)
        if not ok:
            return False, "checks fail:\n" + C.format_results([r for r in results if not r.ok], phase)
        gates_only = self.p.review_role(phase) is None      # variant review_policy: the gate checks decide alone
        if gates_only and st.data["phases"][phase].get("last_verdict") != "GATES PASS":
            self.record_gate_verdict(phase, results)
        v = self.verdict(phase)
        attempts = st.data["phases"][phase].get("attempts", 0)
        if v != "VERDICT: PASS" and not gates_only:
            if v == "VERDICT: FAIL" and attempts >= self.attempt_limit(phase):
                st.set(phase, status="blocked")
                self.rec.log("phase_blocked", phase=phase, attempts=attempts)
                return False, (f"'{phase}' failed review {attempts} times (limit {self.attempt_limit(phase)}): "
                               "blocked. Record it as OPEN in the risks file and finish independent phases.")
            return False, f"{self.review_path(phase).name} must end with 'VERDICT: PASS' (found: {v})"
        for rel in self.p.phases[phase].get("freeze", []):
            self.frozen.freeze(self.context().fmt(rel), phase, now())
        st.set(phase, status="done", done_at=now())
        self.rec.log("phase_done", phase=phase, attempts=attempts)
        if st.all_done():
            self.rec.log("run_complete", cost_usd=self.spend_status()["run_usd"])
        return True, f"phase '{phase}' done"

    def record_verdict(self, phase: str, reviewer: str | None = None) -> str | None:
        phase = self.p.phase_key(phase)
        v = self.verdict(phase)
        if v in ("VERDICT: PASS", "VERDICT: FAIL"):
            a = self.state.data["phases"][phase].get("attempts", 0) + 1
            self.state.set(phase, attempts=a, last_verdict=v)
            text = self.review_path(phase).read_text()
            extra = {"reviewer": reviewer} if reviewer else {}
            self.rec.log("review_verdict", phase=phase, verdict=v.split()[-1], attempt=a,
                         summary=review_summary(text), findings=review_findings(text), **extra)
        return v

    def record_gate_verdict(self, phase: str, results: list | None = None) -> int:
        """A phase that the variant's review_policy leaves to its gate checks (``gates``): passing checks are the
        verdict of the attempt. Counted and recorded like a review verdict (reviewer "gates", no findings), so
        attempts stay bounded and the record of the run shows how the phase passed."""
        phase = self.p.phase_key(phase)
        a = self.state.data["phases"][phase].get("attempts", 0) + 1
        self.state.set(phase, attempts=a, last_verdict="GATES PASS")
        n = len(results or [])
        self.rec.log("review_verdict", phase=phase, verdict="PASS", attempt=a, reviewer="gates", findings=[],
                     summary=f"No review session: the variant's review policy leaves this phase to its gate checks"
                             + (f" ({n}/{n} passed)." if n else "."))
        return a

    def record_check_failure(self, phase: str, failed: list[str]) -> int:
        """A work session that leaves the checks failing is an attempt too (run driver): the number of
        paid sessions per phase stays bounded by the attempt limit."""
        a = self.state.data["phases"][phase].get("attempts", 0) + 1
        self.state.set(phase, attempts=a, last_verdict="CHECKS FAIL")
        self.rec.log("attempt_checks_failed", phase=phase, attempt=a, failed=failed[:60])
        return a

    def block(self, phase: str, reason: str) -> None:
        """Attempt limit reached: the phase is blocked, phases that do not depend on it go on."""
        attempts = self.state.data["phases"][phase].get("attempts", 0)
        self.state.set(phase, status="blocked", blocked_reason=reason)
        self.rec.log("phase_blocked", phase=phase, attempts=attempts, reason=reason)

    def refreeze(self, rel: str) -> tuple[bool, str]:
        import json
        e = self.frozen.data.get(rel)
        if e is None:
            return False, f"{rel} is not frozen"
        p = self.p.root / rel
        if "content" in e and p.is_file():
            try:
                tight, loose = limits_changes(e["content"], json.loads(p.read_text()))
            except (ValueError, AttributeError):
                tight, loose = [], ["not a limits file"]
            if not loose:
                self.frozen.freeze(rel, e["phase"], now())
                self.rec.log("refreeze", file=rel, by="tool", tightened=tight)
                return True, f"{rel}: only tightened ({len(tight)} changes), frozen again"
            if human_confirms(f"{rel} loosens limits: {loose[:5]}."):
                self.frozen.freeze(rel, e["phase"], now())
                self.rec.log("refreeze", file=rel, by="human", loosened=loose)
                return True, f"{rel}: loosened with a person's confirmation, recorded"
            self.rec.log("guard_block", file=rel, reason="loosening without confirmation", loosened=loose)
            return False, f"{rel} loosens limits ({loose[:5]}); only a person at a terminal can accept that"
        if human_confirms(f"{rel} changed after it was frozen."):
            self.frozen.freeze(rel, e["phase"], now())
            self.rec.log("refreeze", file=rel, by="human")
            return True, f"{rel} frozen again (confirmed by a person)"
        return False, f"{rel} changed after it was frozen; only a person at a terminal can accept that"

    # ---------------------------------------------------------------- budget
    def _ledger(self):
        """Month ledger. By default in the project's build folder; AGENTIC_PCB_LEDGER (or `ledger_dir` in the
        project file) names one shared folder, so that the month and provider caps hold across projects."""
        import os
        from .budget import Ledger
        return Ledger(self.p.build, os.environ.get("AGENTIC_PCB_LEDGER") or self.p.raw.get("ledger_dir"))

    def spend_status(self) -> dict:
        from .budget import headroom, provider_month_usd
        run = self.state.data.get("run") or {}
        led = self._ledger()
        run_usd = led.run_usd(run["id"]) if run.get("id") else 0.0
        month_usd = led.month_usd()
        v = self.p.variant
        ok, why = headroom(run_usd, month_usd, v.budget_usd_per_run, v.budget_usd_per_month)
        prov = {}
        for name, cap in (v.budget_usd_per_provider_month or {}).items():
            used = provider_month_usd(led, name)
            prov[name] = {"month_usd": round(used, 4), "cap": cap}
            if ok and cap is not None and used >= cap and used > 0:
                ok, why = False, f"monthly budget for provider {name} reached: USD {used:.2f} of {cap:g}"
        return {"run_usd": round(run_usd, 4), "month_usd": round(month_usd, 4), "budget_usd_per_run":
                v.budget_usd_per_run, "budget_usd_per_month": v.budget_usd_per_month, "providers": prov,
                "ok": ok, "reason": why, "paused": run.get("paused")}

    def provider_allowed(self, provider: str) -> tuple[bool, str]:
        """Before starting a session of an agent/model: is this provider's monthly cap left?"""
        from .budget import provider_month_usd
        caps = self.p.variant.budget_usd_per_provider_month or {}
        if provider not in caps:
            return True, ""
        cap, used = caps[provider], provider_month_usd(self._ledger(), provider)
        if cap is not None and (cap <= 0 or used >= cap):
            return False, f"provider {provider}: USD {used:.2f} used of a {cap:g} monthly cap"
        return True, ""

    def record_usage(self, role: str, model: str, usage: dict, source: str = "",
                     reported_usd: float | None = None, **extra) -> dict:
        """Price one usage block, add it to the month ledger and the run log; pause the run at the cap.
        Models without a row in the price table are charged what the agent reported (``reported_usd``)."""
        from .budget import cost, load_prices, normalise_usage, resolve
        prices = load_prices(self.p.variant.price_table)
        pr = resolve(prices, model)
        norm = normalise_usage(usage) if ("input_tokens" in usage or "inputTokens" in usage) else usage
        if pr is not None and not any(norm.values()) and reported_usd:
            pr = None                  # the agent reported a cost but no token counts: take its figure
        usd = cost(pr, norm) if pr else float(reported_usd or 0.0)
        run = self.state.data.get("run") or {}
        entry = {"t": now(), "run": run.get("id"), "role": role, "model": model, "usd": round(usd, 6),
                 "priced": pr is not None, "tokens": norm, "source": source}
        if pr is None:
            entry["priced_by"] = "agent report" if reported_usd is not None else "unpriced"
        entry.update({k: v for k, v in extra.items() if v is not None})
        self._ledger().add(entry)
        self.rec.log("usage", **entry)
        st = self.spend_status()
        if not st["ok"] and run and not run.get("paused"):
            self.pause(st["reason"])
        return {**entry, **st}

    def pause(self, reason: str) -> None:
        run = self.state.data.get("run")
        if run is not None:
            run["paused"] = reason
            run["paused_at"] = now()
            self.state.save()
        self.rec.log("budget_pause", reason=reason)

    def resume(self) -> tuple[bool, str]:
        run = self.state.data.get("run")
        if not run:
            return False, "no run to resume"
        st = self.spend_status()
        if not st["ok"]:
            return False, f"still no budget: {st['reason']} (raise the cap in the variant or wait for the next month)"
        run.pop("paused", None)
        self.state.save()
        self.rec.log("resume", **{k: st[k] for k in ("run_usd", "month_usd")})
        return True, f"run {run['id']} resumed (run USD {st['run_usd']:.2f}, month USD {st['month_usd']:.2f})"

    def attempt_limit(self, phase: str) -> int:
        """The variant's attempt limit plus one attempt per reopening of the phase by a person."""
        phase = self.p.phase_key(phase)
        return self.p.max_attempts(phase) + int(self.state.data["phases"][phase].get("extra_attempts", 0))

    def reopen(self, phase: str, reason: str) -> tuple[bool, str]:
        """A person asks for a change after a phase was done: the phase becomes active again, every phase that
        depends on it (directly or not) goes back to pending, and the request becomes the findings of the
        phase's next attempt. Recorded as a human input, so a benchmark counts it."""
        phases = self.state.data["phases"]
        phase = self.p.resolve_phase(phase)
        if phase not in self.p.phases:
            return False, f"unknown phase '{phase}' (known: {', '.join(self.p.phases)})"
        if not reason.strip():
            return False, "give the reason (the change the person asks for)"
        deps = {p: list((self.p.phases.get(p) or {}).get("deps") or []) for p in self.p.phases}
        down, todo = set(), [phase]
        while todo:
            cur = todo.pop()
            for p, d in deps.items():
                if cur in d and p not in down:
                    down.add(p)
                    todo.append(p)
        st = phases[phase]
        st["status"] = "active"
        st["extra_attempts"] = int(st.get("extra_attempts", 0)) + 1    # the change gets its own attempt
        for k in ("done_at", "last_verdict", "driver", "blocked_reason"):
            st.pop(k, None)
        reset = []
        for p in sorted(down):
            if phases[p].get("status") in ("done", "active", "blocked"):
                reset.append(p)
            phases[p]["status"] = "pending"
            for k in ("done_at", "last_verdict", "driver", "started"):
                phases[p].pop(k, None)
        f = self.p.build / "driver" / f"{phase}.findings.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"A person reopened phase '{phase}' after it was done and asks for this change:\n\n"
                     f"{reason.strip()}\n\nKeep everything else that passed; the gate checks and an independent "
                     "review run again.\n")
        self.state.save()
        self.rec.log("human_input", kind="change request", text=reason.strip(), phase=phase)
        self.rec.log("phase_reopened", phase=phase, reason=reason.strip(), reset=reset)
        return True, (f"phase '{phase}' reopened (attempts so far: {st.get('attempts', 0)})"
                      + (f"; back to pending: {', '.join(reset)}" if reset else ""))

    def can_start_session(self) -> tuple[bool, str]:
        run = self.state.data.get("run") or {}
        if run.get("paused"):
            return False, f"run paused: {run['paused']}. State is saved; `agentic-pcb resume` continues."
        st = self.spend_status()
        if not st["ok"]:
            self.pause(st["reason"])
            return False, st["reason"]
        return True, ""

    def summary(self) -> dict:
        s = self.rec.summary()
        st = self.spend_status()
        completed = self.state.all_done()
        from .scope import label
        s.update({"cost_usd": st["run_usd"], "completed": completed,
                  "cost_per_completed_board": st["run_usd"] if completed else None,
                  "scope": label(self.p.scope), "outside_scope": list(self.p.out_of_scope),
                  "phases": {n: self.state.status(n) for n in self.p.phases}})
        return s

    # ---------------------------------------------------------------- tracking per attempt
    def begin_attempt(self, phase: str, snapshot: bool = True) -> int:
        """Attempt n of a phase starts when its work goes to review: record it, commit the design state."""
        phase = self.p.phase_key(phase)
        ph = self.state.data["phases"][phase]
        n = ph.get("attempts", 0) + 1
        if ph.get("status") == "pending":
            self.state.set(phase, status="active", started=now())
            self.rec.log("phase_start", phase=phase)
        commit = self.snapshot(phase, n) if snapshot else None
        self.rec.log("attempt", phase=phase, attempt=n, commit=commit)
        return n

    def snapshot(self, phase: str, n: int, message: str | None = None) -> str | None:
        """git commit of the whole project per attempt, so every intermediate design can be restored."""
        if not self.p.variant.raw.get("git_snapshots", True) or not (self.p.root / ".git").exists():
            return None
        g = ["git", "-C", str(self.p.root)]
        who = subprocess.run(g + ["config", "user.email"], capture_output=True, text=True, timeout=20)
        if who.returncode != 0 or not who.stdout.strip():      # no identity configured: commit as the tool
            g += ["-c", "user.name=agentic-pcb", "-c", "user.email=agentic-pcb@localhost"]
        subprocess.run(g + ["add", "-A"], capture_output=True, timeout=300)
        subprocess.run(g + ["commit", "--allow-empty", "-q", "-m", message or f"agentic-pcb: {phase} attempt {n}"],
                       capture_output=True, timeout=300)
        return self.git_commit()

    def keep_attempt_artifacts(self, phase: str, n: int) -> None:
        """Copy the schematic render and readability metrics of this attempt for a visual replay."""
        import shutil
        src = self.p.build / "readability"
        if not (src / "report.json").is_file():
            return
        dst = self.p.build / "attempts" / f"{phase}-{n:02d}"
        dst.mkdir(parents=True, exist_ok=True)
        for f in ("report.json", "report.md", "schematic.pdf"):
            if (src / f).is_file():
                shutil.copy2(src / f, dst / f)
        for png in sorted((src / "png").glob("page-*.png")):
            (dst / "png").mkdir(exist_ok=True)
            shutil.copy2(png, dst / "png" / png.name)
        import json as _j
        rep = _j.loads((src / "report.json").read_text())
        self.rec.log("attempt_artifacts", phase=phase, attempt=n, path=str(dst.relative_to(self.p.build)),
                     readability_score=rep.get("score"), categories=rep.get("categories"))

    def ingest_result(self, role: str, agent: str, meta: dict) -> None:
        """Usage and latency of a session the core started."""
        from .budget import usage_from_claude_json
        data = meta.get("result_json") or {}
        self.rec.log("model_session", role=role, agent=agent, returncode=meta.get("returncode"),
                     duration_s=meta.get("duration_s"), is_error=data.get("is_error"),
                     num_turns=data.get("num_turns"), reported_cost_usd=data.get("total_cost_usd"))
        if agent in ("claude", "claude-sdk") and data:       # same result shape (adapters/claude_sdk_runner.py)
            for model, usage in usage_from_claude_json(data):
                self.record_usage(role, model, usage, source=f"{agent} result")
