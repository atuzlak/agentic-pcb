from conftest import make_project
from agentic_pcb import launcher, rules
from agentic_pcb.config import Project

VAR = """name: mixed
require_toolchain_gate: false
git_snapshots: false
roles:
  default: {agent: claude, model: sonnet}
  reviewer: {agent: codex, model: inherit}
  docs: {agent: gemini, model: flash}
"""


def test_dry_run_commands(tmp_path):
    p = Project.load(config=make_project(tmp_path, "phases:\n  schematic: {deps: []}\n", variant=VAR))
    prompt = launcher.review_prompt(p, "schematic")
    assert "VERDICT: PASS" in prompt and "build/readability/png" in prompt
    rev = launcher.plan(p, "reviewer", "schematic", prompt)
    assert rev.command[:2] == ["codex", "exec"] and "-m" not in rev.command       # model inherit -> no flag
    assert "read-only" in rev.command
    doc = launcher.plan(p, "docs", "schematic", "hi")
    assert doc.command[:3] == ["gemini", "-p", "hi"] and doc.command[doc.command.index("-m") + 1] == "flash"
    cl = launcher.plan(p, "schematic", "schematic", "hi")
    assert cl.command[0] == "claude" and cl.command[cl.command.index("--model") + 1] == "sonnet"
    assert "acceptEdits" in cl.command                                            # worker template
    p.variant.roles["reviewer"] = {"agent": "claude"}
    cr = launcher.plan(p, "reviewer", "schematic", "hi")
    assert "Write" not in cr.command and "Edit" not in cr.command and "dontAsk" in cr.command


def test_rules_one_source(tmp_path):
    p = Project.load(config=make_project(tmp_path, "phases:\n  a: {deps: [], agent: architect}\n", variant=VAR))
    a, c = rules.write(p)
    text = a.read_text()
    assert "| a | architect | - |" in text and "Never weaken a check" in text
    assert c.read_text().startswith("@AGENTS.md")


def test_harness_arm_with_local_model_and_provider_caps(tmp_path):
    var = ("name: arm\nrequire_toolchain_gate: false\nbudget_usd_per_provider_month: {anthropic: 100, openai: 0}\n"
           "roles:\n  default: {agent: goose, model: vllm/qwen3-coder-30b, base_url: 'http://127.0.0.1:8000/v1'}\n"
           "  reviewer: {agent: opencode, model: anthropic/claude-sonnet-5-5}\n")
    from agentic_pcb.gates import Engine
    p = Project.load(config=make_project(tmp_path, "phases:\n  a: {deps: []}\n", variant=var))
    w = launcher.plan(p, "schematic", "a", "go")
    assert w.env == {"GOOSE_PROVIDER": "vllm", "GOOSE_MODEL": "vllm/qwen3-coder-30b", "GOOSE_MODE": "auto"}
    assert w.provider == "local" and w.shell().startswith("GOOSE_PROVIDER=vllm")
    r = launcher.plan(p, "reviewer", "a", "review")
    assert "--agent" in r.command and "--auto" not in r.command and r.provider == "anthropic"
    e = Engine(p)
    assert e.provider_allowed("anthropic")[0] and not e.provider_allowed("openai")[0]


def test_benchmark_arm_variants_load_and_plan(tmp_path):
    from agentic_pcb.config import Variant
    for name, agent in [("bench-opencode-sonnet", "opencode"), ("bench-opencode-euler-qwen3coder", "opencode"),
                        ("bench-product-claude-code", "claude"), ("bench-product-codex", "codex")]:
        v = Variant.load(name)
        assert v.role("schematic")["agent"] == agent and v.role("reviewer")["agent"] == agent
        assert v.raw["bench"]["repetitions"] == 3
    q = Variant.load("bench-opencode-euler-qwen3coder")
    assert q.budget_usd_per_run is None and q.role("layout")["base_url"].startswith("http://127.0.0.1")
    assert q.budget_usd_per_provider_month["anthropic"] == 0
