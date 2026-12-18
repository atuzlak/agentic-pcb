"""Measurement helpers that need neither network nor KiCad: version mapping, file checks, the path guard,
resumption."""
import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the bench scripts are plain files

import measure as ms  # noqa: E402


def test_kicad_major():
    assert ms.kicad_major(20211123, None) == "6"
    assert ms.kicad_major(20220914, None) == "6"          # a 6.99 nightly without generator_version
    assert ms.kicad_major(20230121, None) == "7"
    assert ms.kicad_major(20231120, "8.0") == "8"
    assert ms.kicad_major(20250114, "9.0") == "9"
    assert ms.kicad_major(20260306, "10.0") == "10"
    assert ms.kicad_major(20250000, "8.99") == "9 nightly"
    assert ms.kicad_major(20200512, None) == "pre-6"
    assert ms.kicad_major(None, None) == "unknown"


def test_read_header(tmp_path):
    f = tmp_path / "a.kicad_sch"
    f.write_text('(kicad_sch\n\t(version 20250114)\n\t(generator "eeschema")\n\t(generator_version "9.0")\n)')
    assert ms.read_header(f) == {"version": 20250114, "generator": "eeschema", "generator_version": "9.0"}
    f.write_text("(kicad_sch (version 20211123) (generator eeschema)\n)")
    assert ms.read_header(f)["generator"] == "eeschema"
    f.write_text("version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 12\n")
    assert ms.read_header(f) == {"lfs_pointer": True}
    f.write_text("EESchema Schematic File Version 4\n")
    assert ms.read_header(f) == {"not_kicad_sch": True}


SHEET_OUT = """(kicad_sch (version 20231120) (generator "eeschema") (generator_version "8.0") (uuid "a1")
  (paper "A4")
  (sheet (at 50 50) (size 20 20) (uuid "b2")
    (property "Sheetname" "evil" (at 50 49 0))
    (property "Sheetfile" "../outside.kicad_sch" (at 50 71 0))))
"""


def test_sheet_paths_outside_the_clone_are_refused(tmp_path):
    clone = tmp_path / "clone"
    out = tmp_path / "out"
    clone.mkdir()
    out.mkdir()
    (clone / "top.kicad_sch").write_text(SHEET_OUT)
    (tmp_path / "outside.kicad_sch").write_text('(kicad_sch (version 20231120) (generator "eeschema"))')
    from agentic_pcb import sexpr
    orig = sexpr.parse_file
    rec = ms.measure_one(str(clone / "top.kicad_sch"), str(clone), str(out))
    assert sexpr.parse_file is orig                       # the guard is removed again
    assert rec["status"] == "skipped" and rec["error"].startswith("unsafe_path")
    assert str(tmp_path) not in rec["error"]


def test_pre_kicad6_and_lfs_are_skipped_before_parsing(tmp_path):
    (tmp_path / "old.kicad_sch").write_text("(kicad_sch (version 20200512) (host eeschema 5.99))")
    rec = ms.measure_one(str(tmp_path / "old.kicad_sch"), str(tmp_path), str(tmp_path))
    assert rec["status"] == "skipped" and rec["error"].startswith("pre_kicad6")
    (tmp_path / "lfs.kicad_sch").write_text("version https://git-lfs.github.com/spec/v1\n")
    rec = ms.measure_one(str(tmp_path / "lfs.kicad_sch"), str(tmp_path), str(tmp_path))
    assert rec["status"] == "skipped" and rec["error"].startswith("lfs_pointer")


def test_finished_repos_retries_clone_errors(tmp_path):
    (tmp_path / "tasks").mkdir()
    lines = [{"kind": "repo", "repo": "a/ok", "status": "ok"},
             {"kind": "repo", "repo": "a/skip", "status": "skipped"},
             {"kind": "repo", "repo": "a/net", "status": "clone_error"}]
    lines += [{"kind": "repo", "repo": "a/gone", "status": "clone_error"}] * 3
    (tmp_path / "tasks" / "task-0000.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines) + "{partial")
    assert ms.finished_repos(tmp_path) == {"a/ok", "a/skip", "a/gone"}


def test_git_environment_has_no_credentials_or_prompts():
    env = ms.git_env()
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["GIT_LFS_SKIP_SMUDGE"] == "1"
    assert "credential.helper=" in ms.GIT_CFG and "core.symlinks=false" in ms.GIT_CFG
    assert "core.hooksPath=/dev/null" in ms.GIT_CFG
