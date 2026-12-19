"""Run driver: ``agentic-pcb run`` drives the whole phase loop unattended.

It is the loop of the bass-interface run (its CLAUDE.md), made generic::

    while phases are ready (independent ones in parallel):
        work session of the phase's role           (an agent adapter: a headless CLI, the Agent SDK, replay)
        optional post-work steps                   (e.g. redraw the schematic readable)
        agentic-pcb check                          -> fails: the output goes back to the role, next attempt
        review by a fresh session                  -> reviews/<phase>.md, VERDICT: PASS | FAIL
        FAIL: back to the role with the findings   (at most max_attempts attempts, then the phase is blocked)
        PASS: agentic-pcb done (re-runs the checks, frozen files) and one git commit for the phase

Rules that keep it safe to leave alone:

* The driver decides nothing about the design. A phase is done only through ``Engine.done``.
* Every attempt is bounded: a work session that leaves the checks failing counts as an attempt, like a
  failed review, so the number of paid sessions per phase cannot exceed the attempt limit.
* Budget: before every session the caps are checked; at a cap the run pauses with its state saved
  (exit code 3) and ``agentic-pcb resume`` followed by ``agentic-pcb run --execute`` continues exactly
  where it stopped. The remaining budget is also handed to agents that can enforce it themselves.
* A session that did not run at all (agent not installed, no credentials) stops the run instead of
  burning attempts.
* Without ``--execute`` nothing is started: the plan and the exact commands are printed.

Everything goes to the event log: ``driver_start``, ``session_start``, ``model_session``, ``usage``,
``check``, ``attempt``, ``attempt_checks_failed``, ``review_verdict``, ``phase_done``, ``phase_commit``,
``phase_blocked``, ``budget_pause``, ``post_step``, ``driver_stop``.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import adapters, launcher
from . import checks as C
from .recorder import now

EXIT = {"complete": 0, "target-reached": 0, "not-started": 1, "paused": 3, "blocked": 4, "error": 5, "stopped": 6}
DEFAULTS = {"max_parallel": 2, "session_timeout_s": 7200, "session_retries": 1, "commit": True}


class Driver:
    def __init__(self, engine, execute: bool = False, max_parallel: int | None = None, until: str | None = None,
                 only: list[str] | None = None, max_sessions: int | None = None, max_hours: float | None = None,
                 offline: bool = False, out=print):
        self.e, self.execute, self.offline, self.out = engine, execute, offline, out
        self.cfg = {**DEFAULTS, **(engine.p.variant.raw.get("driver") or {})}
        self.max_parallel = max(1, int(max_parallel or self.cfg["max_parallel"]))
        # --until/--only name phases of the project (an old name such as jlcpcb is accepted); they limit this
        # invocation, while the project's scope says which phases the project has at all (scope.py)
        self.until = engine.p.phase_key(until) if until else None
        self.only = [engine.p.phase_key(p) for p in only] if only else None
        self.max_sessions, self.max_hours = max_sessions, max_hours
        self.lock = threading.RLock()
        self.sessions = 0
        self.t0 = time.time()
        self.stop: tuple[str, str] | None = None        # (status, reason): no new sessions after this

    # ------------------------------------------------------------------ which phases
    def targets(self) -> list[str]:
        phases = self.e.p.phases
        if self.only:
            want = set(self.only)
        elif self.until:
            want, todo = set(), [self.until]
            while todo:
                p = todo.pop()
                if p not in want:
                    want.add(p)
                    todo += phases[p].get("deps", [])
        else:
            want = set(phases)
        from .phases import topo_order
        return [p for p in topo_order(phases) if p in want]

    def worker_role(self, phase: str) -> str | None:
        """Role that does the phase's work; None for a phase that is only checked and reviewed (final)."""
        spec = self.e.p.phases[phase]
        role = spec.get("agent", "default")
        return None if role == "reviewer" or spec.get("work") is False else role

    def fix_role(self, phase: str) -> str:
        return self.worker_role(phase) or self.e.p.phases[phase].get("fix_agent", "fixer")

    # ------------------------------------------------------------------ dry run
    def plan_text(self) -> str:
        e, L = self.e, []
        run = e.state.data.get("run") or {}
        sp = e.spend_status()
        L.append(f"project {e.p.root}  profile {e.p.profile.get('name')}  variant {e.p.variant.name}  "
                 f"run {run.get('id', '(not started: `run --execute` starts it with the toolchain gate)')}")
        L.append(scope_line(e.p))
        L.append(f"budget: run USD {sp['run_usd']:.2f} of {sp['budget_usd_per_run']}, month USD {sp['month_usd']:.2f} "
                 f"of {sp['budget_usd_per_month']}" + (f"  PAUSED: {run['paused']}" if run.get("paused") else ""))
        L.append(f"parallel phases: {self.max_parallel}, attempts per phase: {e.p.variant.max_attempts}, "
                 f"session timeout: {self.cfg['session_timeout_s']} s")
        for ph in self.targets():
            st = e.state.data["phases"][ph]
            deps = ", ".join(e.p.phases[ph].get("deps", [])) or "-"
            L.append(f"\n{ph}  [{st['status']}, attempts {st.get('attempts', 0)}/{e.attempt_limit(ph)}, deps: {deps}]")
            if st["status"] in ("done", "blocked"):
                continue
            checks = list(dict.fromkeys(c.get("check") for c in e.p.gate_checks(ph)))
            role = self.worker_role(ph)
            for kind, r in (("work", role), ("review", e.p.review_role(ph))):
                if r is None and kind == "review":
                    L.append("  review: none: the gate checks decide alone (review_policy of the variant: gates)")
                    continue
                if r is None:
                    L.append("  work:   none (the phase is checked and reviewed; findings go to role "
                             f"'{self.fix_role(ph)}')")
                    L.append(f"  gate:   {', '.join(checks) or '(no checks)'}")
                    continue
                cfg = e.p.variant.role(r)
                try:
                    agent = adapters.get(e.p, r)
                    prompt = (launcher.work_prompt(e.p, ph, r) if kind == "work" else launcher.review_prompt(e.p, ph))
                    req = adapters.Request(kind, ph, r, st.get("attempts", 0) + 1, prompt,
                                           budget_usd=self.remaining(agent.provider), tag=f"plan-{ph}-{kind}")
                    ok, why = e.provider_allowed(agent.provider)
                    L.append(f"  {kind + ':':7} role {r} -> {cfg['agent']} (model {cfg.get('model')}, effort "
                             f"{cfg.get('effort', '-')}), billed to {agent.provider}"
                             + ("" if ok else f"  NOT ALLOWED: {why}"))
                    L.append(f"          $ {agent.describe(req)}")
                except (KeyError, FileNotFoundError) as ex:
                    L.append(f"  {kind + ':':7} role {r} -> {cfg['agent']}: cannot be planned: {ex}")
                if kind == "work":
                    for s in (self.cfg.get("post_work") or {}).get(ph, []):
                        L.append(f"  then:   {s.get('step')} {({k: v for k, v in s.items() if k != 'step'}) or ''}")
                    L.append(f"  gate:   {', '.join(checks) or '(no checks)'}")
        L.append("\ndry run: nothing was started. `agentic-pcb run --execute` starts the sessions above "
                 "(agents that call a model spend API credits).")
        return "\n".join(L)

    # ------------------------------------------------------------------ budget
    def remaining(self, provider: str) -> float | None:
        """What a session may still spend: the smallest head room of the run, month and provider caps."""
        st = self.e.spend_status()
        room = []
        if st["budget_usd_per_run"] is not None:
            room.append(st["budget_usd_per_run"] - st["run_usd"])
        if st["budget_usd_per_month"] is not None:
            room.append(st["budget_usd_per_month"] - st["month_usd"])
        p = st["providers"].get(provider)
        if p and p.get("cap") is not None:
            room.append(p["cap"] - p["month_usd"])
        return max(0.01, round(min(room), 2)) if room else None

    def may_start(self, provider: str) -> tuple[bool, str, str]:
        """(ok, status, reason) before a paid step."""
        if self.stop:
            return False, self.stop[0], self.stop[1]
        if self.max_sessions is not None and self.sessions >= self.max_sessions:
            return False, "stopped", f"session limit of this invocation reached ({self.max_sessions})"
        if self.max_hours is not None and time.time() - self.t0 > self.max_hours * 3600:
            return False, "stopped", f"time limit of this invocation reached ({self.max_hours:g} h)"
        ok, why = self.e.can_start_session()
        if ok:
            ok, why = self.e.provider_allowed(provider)
            if not ok:
                self.e.pause(why)
        return (True, "", "") if ok else (False, "paused", why)

    # ------------------------------------------------------------------ one session
    def session(self, kind: str, phase: str, role: str, attempt: int, findings: str = "",
                checks_ok: bool | None = None, checks_text: str = "", fix_only: bool = False):
        """Run one session -> adapters.Result, or (status, reason) if it may not start."""
        e = self.e
        with self.lock:
            agent = adapters.get(e.p, role)
            ok, status, why = self.may_start(agent.provider)
            if not ok:
                self.stop = self.stop or (status, why)
                return status, why
            prompt = (launcher.review_prompt(e.p, phase) if kind == "review"
                      else launcher.work_prompt(e.p, phase, role, attempt, findings, fix_only=fix_only,
                                           limit=e.attempt_limit(phase)))
            cfg = e.p.variant.role(role)
            req = adapters.Request(kind, phase, role, attempt, prompt, findings, checks_ok, checks_text,
                                   budget_usd=self.remaining(agent.provider),
                                   timeout_s=int(cfg.get("timeout_s") or self.cfg["session_timeout_s"]),
                                   tag=f"{phase}-a{attempt:02d}-{kind}")
            self.sessions += 1
            e.rec.log("session_start", phase=phase, kind=kind, role=role, attempt=attempt, agent=cfg["agent"],
                      model=cfg.get("model"), effort=cfg.get("effort"), provider=agent.provider,
                      budget_usd=req.budget_usd, prompt_sha256=launcher.sha(prompt))
        self.out(f"[{phase}] {kind} session, attempt {attempt}: role {role} -> {cfg['agent']}"
                 + (f" ({cfg.get('model')})" if cfg.get("model") not in (None, "inherit") else ""))
        try:
            res = agent.run(req)
        except Exception as ex:  # noqa: BLE001  an adapter that crashes did not run a session
            res = adapters.Result(ok=False, produced=False, error=f"{type(ex).__name__}: {ex}")
        with self.lock:
            meta = dict(res.meta)
            if meta.get("error"):
                meta["agent_error"] = meta.pop("error")        # what the agent itself reported
            fields = {**meta, "phase": phase, "kind": kind, "role": role, "attempt": attempt, "agent": cfg["agent"],
                      "ok": res.ok, "produced": res.produced, "returncode": res.returncode,
                      "duration_s": res.duration_s, "reported_cost_usd": res.reported_usd,
                      "synthetic": res.synthetic or None, "error": res.error or None}
            for k in ("t", "type"):
                fields.pop(k, None)
            e.rec.log("model_session", **fields)
            share = (res.reported_usd / len(res.usage)) if (res.reported_usd is not None and res.usage) else None
            src = f"{cfg['agent']} session" + (" (synthetic: replay, no model was called)" if res.synthetic else "")
            for model, u in res.usage:
                e.record_usage(role, model or cfg.get("model") or "", u, source=src,
                               reported_usd=u.get("costUSD", share) if isinstance(u, dict) else share,
                               phase=phase, kind=kind, synthetic=res.synthetic or None)
            if res.meta.get("usage_unknown"):
                e.rec.log("usage_unknown", phase=phase, role=role, agent=cfg["agent"],
                          note="no usage parser for this agent: its cost is not counted against the caps")
        return res

    # ------------------------------------------------------------------ one phase
    def run_phase(self, phase: str) -> tuple[str, str]:
        e = self.e
        worker = self.worker_role(phase)
        bad_sessions = 0
        while True:
            with self.lock:
                ph = e.state.data["phases"][phase]
                if ph["status"] in ("done", "blocked"):
                    return ph["status"], ""
                if ph.get("attempts", 0) >= e.attempt_limit(phase):
                    why = (f"{ph.get('attempts')} attempts without a passing gate and review "
                           f"(limit {e.attempt_limit(phase)}); last result: {ph.get('last_verdict')}")
                    e.block(phase, why)
                    self.out(f"[{phase}] BLOCKED: {why}")
                    return "blocked", why
                if ph["status"] == "pending":
                    e.state.set(phase, status="active", started=now())
                    e.rec.log("phase_start", phase=phase)
                d = ph.setdefault("driver", {})
                stage = d.get("stage") or ("work" if worker else "review")
                attempt = ph.get("attempts", 0) + 1
                findings = self.read_findings(phase)
            if stage == "work":
                role = worker or self.fix_role(phase)
                res = self.session("work", phase, role, attempt, findings, fix_only=worker is None)
                if isinstance(res, tuple):
                    return res
                if not res.produced:
                    bad_sessions += 1
                    if bad_sessions > int(self.cfg["session_retries"]):
                        return self.fail(phase, f"work session of role '{role}' did not run: {res.error}")
                    continue
                bad_sessions = 0
                with self.lock:
                    self.stage(phase, "review", session_error=None if res.ok else res.error, post_notes=None)
                    for step in (self.cfg.get("post_work") or {}).get(phase, []):
                        self.post_step(phase, attempt, step)
            # gate
            with self.lock:
                ok, results = e.run_checks(phase)
                text = C.format_results(results, phase)
                out = e.p.build / "checks" / f"{phase}.txt"
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(text + "\n")
                self.out(f"[{phase}] checks: {sum(r.ok for r in results)}/{len(results)} passed")
                if not ok:
                    failed = [r for r in results if not r.ok]
                    n = e.record_check_failure(phase, [r.name for r in failed])
                    dstate = e.state.data["phases"][phase].get("driver", {})
                    note, steps = dstate.get("session_error"), dstate.get("post_notes") or []
                    self.write_findings(phase, f"The gate checks of phase '{phase}' fail after attempt {n}:\n\n"
                                        + C.format_results(failed, phase)
                                        + (f"\n\nThe previous session ended with an error: {note}" if note else "")
                                        + "".join(f"\n\n{x}" for x in steps))
                    self.commit(phase, f"agentic-pcb: {phase} attempt {n} (checks fail)", "attempt")
                    self.stage(phase, "work")
                    continue
                n = attempt
                if e.state.data["phases"][phase].get("driver", {}).get("begun") != n:
                    n = e.begin_attempt(phase, snapshot=False)
                    self.commit(phase, f"agentic-pcb: {phase} attempt {n}", "attempt")
                    e.keep_attempt_artifacts(phase, n)
                    self.stage(phase, "review", begun=n)
                reviewer = e.p.review_role(phase)
                if reviewer is None:            # variant review_policy: the gate checks are the whole verdict
                    e.record_gate_verdict(phase, results)
                    self.out(f"[{phase}] no review session (review policy: gates only)")
                    done, msg = e.done(phase)
                    if done:
                        return self.finish_phase(phase, n)
                    self.write_findings(phase, f"The gate checks passed, but `agentic-pcb done {phase}` refused:\n\n{msg}")
                    self.stage(phase, "work")
                    continue
            # independent review
            res = self.session("review", phase, reviewer, n, checks_ok=ok, checks_text=text)
            if isinstance(res, tuple):
                return res
            with self.lock:
                rv = e.review_path(phase)
                rv.parent.mkdir(parents=True, exist_ok=True)
                if res.produced and res.text.strip():
                    rv.write_text(res.text.rstrip() + "\n")
                else:
                    rv.unlink(missing_ok=True)
                verdict = e.verdict(phase) or ""
            if verdict not in ("VERDICT: PASS", "VERDICT: FAIL"):
                bad_sessions += 1
                if bad_sessions > int(self.cfg["session_retries"]):
                    return self.fail(phase, "the reviewer gave no verdict: "
                                     + (res.error or f"last line {verdict[:80]!r}"))
                continue
            bad_sessions = 0
            with self.lock:
                v = e.record_verdict(phase, reviewer=reviewer)
                self.out(f"[{phase}] review, attempt {n}: {v}")
                if v == "VERDICT: PASS":
                    done, msg = e.done(phase)
                    if done:
                        return self.finish_phase(phase, n)
                    self.write_findings(phase, f"The review passed, but `agentic-pcb done {phase}` refused:\n\n{msg}")
                else:
                    self.write_findings(phase, f"The independent review of attempt {n} ended with VERDICT: FAIL. "
                                        f"The full review is in `reviews/{phase}.md`:\n\n{res.text.strip()}")
                self.stage(phase, "work")

    def finish_phase(self, phase: str, n: int) -> tuple[str, str]:
        """After `done` accepted the phase: driver state and findings cleared, one commit."""
        e = self.e
        e.state.data["phases"][phase].pop("driver", None)
        e.state.save()
        self.clear_findings(phase)
        self.commit(phase, f"{phase}: done after {n} attempt{'s' if n != 1 else ''} "
                    f"(agentic-pcb run {e.rec.run_id})", "done")
        self.out(f"[{phase}] DONE")
        return "done", ""

    def fail(self, phase: str, why: str) -> tuple[str, str]:
        with self.lock:
            self.stop = self.stop or ("error", f"{phase}: {why}")
            self.e.rec.log("driver_error", phase=phase, reason=why)
        self.out(f"[{phase}] STOP: {why}")
        return "error", why

    # ------------------------------------------------------------------ state kept for a resume
    def stage(self, phase: str, stage: str, **kv) -> None:
        d = self.e.state.data["phases"][phase].setdefault("driver", {})
        d["stage"] = stage
        for k, v in kv.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        self.e.state.save()

    def findings_file(self, phase: str):
        return self.e.p.build / "driver" / f"{phase}.findings.md"

    def read_findings(self, phase: str) -> str:
        f = self.findings_file(phase)
        return f.read_text() if f.is_file() else ""

    def write_findings(self, phase: str, text: str) -> None:
        f = self.findings_file(phase)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text.rstrip() + "\n")

    def clear_findings(self, phase: str) -> None:
        self.findings_file(phase).unlink(missing_ok=True)

    def commit(self, phase: str, message: str, kind: str) -> None:
        if not self.cfg.get("commit", True):
            return
        c = self.e.snapshot(phase, 0, message=message)
        if c:
            self.e.rec.log("phase_commit", phase=phase, kind=kind, commit=c, message=message)

    def post_step(self, phase: str, attempt: int, step: dict) -> None:
        from . import poststeps
        try:
            info = poststeps.run(self.e, phase, attempt, step)
        except Exception as ex:  # noqa: BLE001  a failing step never stops the run: the gates judge the result
            info = {"ok": False, "error": f"{type(ex).__name__}: {ex}"}
        self.e.rec.log("post_step", phase=phase, attempt=attempt, step=step.get("step"), **info)
        d = self.e.state.data["phases"][phase].setdefault("driver", {})
        if info.get("note") or info.get("error"):           # reaches the next session if the gate fails
            d.setdefault("post_notes", []).append(info.get("note") or f"step {step.get('step')} failed: {info['error']}")
            self.e.state.save()
        self.out(f"[{phase}] step {step.get('step')}: " + ", ".join(f"{k} {v}" for k, v in info.items()
                                                                     if k in ("ok", "adopted", "reason", "error")))

    # ------------------------------------------------------------------ the loop
    def run(self) -> dict:
        e = self.e
        if not self.execute:
            self.out(self.plan_text())
            return {"status": "dry-run", "exit": 0}
        if not (e.state.data.get("run") or {}).get("id"):
            ok, results = e.start(offline=self.offline)
            self.out(C.format_results(results, "start (toolchain gate)"))
            if not ok:
                self.out("run not started: fix the toolchain (upgrades only with the user's OK)")
                return {"status": "not-started", "exit": EXIT["not-started"]}
            self.out(f"run {e.rec.run_id} started")
        targets = self.targets()
        e.rec.log("driver_start", targets=targets, max_parallel=self.max_parallel, until=self.until,
                  max_sessions=self.max_sessions, max_hours=self.max_hours, pid=os.getpid(),
                  agents={r: e.p.variant.role(r).get("agent") for r in
                          sorted({self.fix_role(p) for p in targets}
                                 | ({e.p.review_role(p) for p in targets} - {None} or {"reviewer"}))})
        ok, why = e.can_start_session()
        if not ok:
            self.stop = ("paused", why)
        outcome: dict[str, tuple[str, str]] = {}
        running: dict = {}
        with ThreadPoolExecutor(max_workers=self.max_parallel) as pool:
            while True:
                with self.lock:
                    ready = [] if self.stop else [p for p in e.state.ready(e.p.phases) if p in targets
                                                  and p not in running.values() and p not in outcome]
                for p in ready[: self.max_parallel - len(running)]:
                    running[pool.submit(self.run_phase, p)] = p
                if not running:
                    break
                finished, _ = wait(running, return_when=FIRST_COMPLETED)
                for f in finished:
                    p = running.pop(f)
                    try:
                        outcome[p] = f.result()
                    except Exception as ex:  # noqa: BLE001
                        outcome[p] = self.fail(p, f"driver error: {type(ex).__name__}: {ex}")
                    if outcome[p][0] == "done":
                        self.gallery(f"phase {p} done")
        return self.finish(targets, outcome)

    def gallery(self, reason: str) -> None:
        """Add or update the gallery entry of this project in the collection folder of this machine
        (docs/gallery.md). A by-product: whatever goes wrong here is logged and never stops the run."""
        try:
            from . import gallery
            info = gallery.register(project=self.e.p)
            if info is not None:
                self.e.rec.log("gallery_entry", reason=reason, slug=info.get("slug"),
                               published=info.get("published"), images=info.get("images"))
        except Exception as ex:  # noqa: BLE001
            try:
                self.e.rec.log("gallery_error", reason=reason, error=f"{type(ex).__name__}: {ex}"[:300])
            except Exception:  # noqa: BLE001
                pass

    def finish(self, targets: list[str], outcome: dict) -> dict:
        from . import tracking
        e = self.e
        st = {p: e.state.status(p) for p in targets}
        blocked = [p for p, s in st.items() if s == "blocked"]
        if all(s == "done" for s in st.values()):
            status = "complete" if e.state.all_done() else "target-reached"
            reason = "every phase is done" if status == "complete" else f"phases done: {', '.join(targets)}"
        elif self.stop:
            status, reason = self.stop
        elif blocked:
            status = "blocked"
            reason = "; ".join(f"{p}: {e.state.data['phases'][p].get('blocked_reason', 'attempt limit')}" for p in blocked)
        else:
            status, reason = "stopped", "nothing left that can start"
        e.rec.log("driver_stop", status=status, reason=reason, phases=st, sessions=self.sessions,
                  wall_s=round(time.time() - self.t0, 1))
        summary = tracking.finish_summary(e)
        self.gallery(f"run {status}")
        self.out(f"\nrun {e.rec.run_id}: {status.upper()} ({reason})")
        for p in targets:
            a = e.state.data["phases"][p].get("attempts", 0)
            self.out(f"  {st[p]:8} {p:16} attempts {a}/{e.attempt_limit(p)}")
        self.out(f"  sessions in this invocation: {self.sessions}, cost of the run: USD {summary['cost_usd']:.2f}, "
                 f"summary: {e.p.build / 'runs' / str(e.rec.run_id) / 'summary.json'}")
        if status == "paused":
            self.out("  state is saved. Continue with `agentic-pcb resume` (needs budget again: a higher cap in the "
                     "variant or a new month), then `agentic-pcb run --execute`.")
        if status == "blocked":
            self.out("  blocked phases need a person: record them as OPEN in the risks file; "
                     "phases that do not depend on them were finished.")
        return {"status": status, "reason": reason, "exit": EXIT.get(status, 1), "phases": st,
                "sessions": self.sessions, "summary": summary, "finished_at": now()}


def scope_line(p) -> str:
    """One line on the scope and the manufacturer of a project, for `run` and `status`."""
    from .fab import LABEL
    from .scope import label
    out = f"scope {label(p.scope)}" + (f" (not part of this project: {', '.join(p.out_of_scope)})" if p.out_of_scope else "")
    out += f"; made by {LABEL[p.fab['house']]}, assembly {p.fab['assembly']}, parts from {p.fab['source']}"
    return out + (f", order package in {p.fab['dir']}/" if p.resolve_phase("release") in p.phases else "")


def main_cli(engine, a) -> int:
    d = Driver(engine, execute=a.execute, max_parallel=a.max_parallel, until=a.until,
               only=[p for p in (a.only or "").split(",") if p] or None, max_sessions=a.max_sessions,
               max_hours=a.max_hours, offline=a.offline)
    return d.run()["exit"]
