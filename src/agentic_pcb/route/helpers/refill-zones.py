# Copyright 2026 Copperhead Private Limited
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Source: https://github.com/copperheadhq/copperhead, file src/kicad/refill-zones.py at commit
# 95f401bb71b65c0c514bc0ac6ae3a4f387415a1f
# (sha256 of the original: 6318f273f375796a6cf22701318116e82ec2ff14b8e146c0a63934e338a2fbf1).
#
# MODIFIED by agentic-pcb (2026-12-19), see NOTICE: this licence header only. agentic-pcb uses it
# where kicad-cli cannot refill and save (`pcb drc --refill-zones --save-board`, KiCad 10 has it),
# on a scratch copy, as copperhead does.
"""Refill every zone of a KiCad board with KiCad's own filler, and save it.

  <KiCad's python> -I refill-zones.py <board.kicad_pcb>

For a kicad-cli without `pcb drc --refill-zones --save-board` (KiCad 9 has the
filler only in its Python module). src/kicad/zones.ts runs it on a scratch copy
written beside copies of the project's .kicad_pro and .kicad_dru, so the fill
uses the project's net classes and custom rules, then splices only the fill
data back into the design file. It saves the whole file, so never point it at
a design file. Prints one JSON line; exit 0 on success.
"""
import json
import sys


def emit(code, **fields):
    sys.stdout.write(json.dumps(fields, sort_keys=True) + "\n")
    sys.stdout.flush()
    sys.exit(code)


def main(argv):
    if len(argv) != 1:
        emit(2, ok=False, error="usage: refill-zones.py <board.kicad_pcb>")
    try:
        import pcbnew  # noqa: PLC0415 (only importable inside KiCad's interpreter)
    except Exception as e:  # pragma: no cover - depends on the interpreter
        emit(3, ok=False, error="pcbnew does not import: %s" % e)
    if argv[0] == "--version":
        emit(0, ok=True, version=pcbnew.Version())
    # LoadBoard reads the .kicad_pro beside the board and starts the DRC engine
    # on the .kicad_dru beside it, which the filler takes its clearances from
    board = pcbnew.LoadBoard(argv[0])
    zones = board.Zones()
    pcbnew.ZONE_FILLER(board).Fill(zones)
    if not board.Save(argv[0]):
        emit(4, ok=False, error="the refilled board could not be saved")
    emit(0, ok=True, version=pcbnew.Version(), zones=len(zones))


if __name__ == "__main__":
    main(sys.argv[1:])
