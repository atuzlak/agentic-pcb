#!/usr/bin/env python3
"""Copy the role templates from the repository's agents/ into this plugin (plugin paths must stay
inside the plugin folder). tests/test_plugin.py checks that the copies are current."""
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "agents"
for f in sorted(SRC.glob("*.md")):
    shutil.copy2(f, HERE / "agents" / f.name)
    print("copied", f.name)
