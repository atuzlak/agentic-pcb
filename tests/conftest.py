import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _no_gallery_collection(monkeypatch):
    """Runs in tests do not write gallery entries into the user's data folder (docs/gallery.md); a test of
    the gallery names its own folder."""
    monkeypatch.setenv("AGENTIC_PCB_GALLERY", "off")


@pytest.fixture
def kicad():
    if not shutil.which("kicad-cli"):
        pytest.skip("kicad-cli not installed")
    return shutil.which("kicad-cli")


@pytest.fixture
def reference():
    ref = os.environ.get("AGENTIC_PCB_REFERENCE")
    if not ref or not (Path(ref) / "hardware").is_dir():
        pytest.skip("set AGENTIC_PCB_REFERENCE to a bass-interface checkout")
    return Path(ref)


def make_project(tmp_path: Path, phases_yaml: str, variant: str = "", extra: str = "") -> Path:
    """A throw-away project with its own profile; returns the project file."""
    prof = tmp_path / "profile"
    prof.mkdir()
    (prof / "profile.yaml").write_text("name: test\nfreeze:\n  on_start: [SPEC.md]\n")
    (prof / "phases.yaml").write_text(phases_yaml)
    var = tmp_path / "variant.yaml"
    var.write_text(variant or "name: t\nrequire_toolchain_gate: false\ngit_snapshots: false\nmax_attempts: 2\n")
    root = tmp_path / "proj"
    root.mkdir()
    (root / "SPEC.md").write_text("spec\n")
    cfg = root / "agentic-pcb.yaml"
    cfg.write_text(f"profile: {prof}\nvariant: {var}\nbuild: build\n{extra}")
    return cfg
