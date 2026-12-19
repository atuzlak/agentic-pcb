"""Who makes the board and where the parts come from: ``fab:`` and ``parts:`` in the ``design:`` block.

    design:
      fab:
        house: jlcpcb        # jlcpcb | pcbway | aisler | eurocircuits | generic
        assembly: house      # house (the house assembles the parts) | hand | none (bare boards only)
      parts:
        source: jlcpcb       # jlcpcb | lcsc | mouser | digikey | any

Without these keys (and in every project written before they existed) a project is made by JLCPCB with its
assembly service, and its parts come from the local JLCPCB/LCSC catalogue: the gates are those of before.
The order package goes to ``<house>/`` (``fab/`` for ``generic``); ``paths: {fab_dir: ...}`` changes that.

Only JLCPCB has house-specific gates (LCSC numbers, stock check, Basic/Extended limit). Other houses get the
generic ones; their capabilities and file formats are not built in: the release role reads them on the
house's own pages and cites page and date (docs/manufacturing_and_scope.md).
"""
from __future__ import annotations

HOUSES = ("jlcpcb", "pcbway", "aisler", "eurocircuits", "generic")
ASSEMBLY = ("house", "hand", "none")
SOURCES = ("jlcpcb", "lcsc", "mouser", "digikey", "any")
CATALOGUE = ("jlcpcb", "lcsc")              # sources the local catalogue (`agentic-pcb parts`) covers
LABEL = {"jlcpcb": "JLCPCB", "pcbway": "PCBWay", "aisler": "AISLER", "eurocircuits": "Eurocircuits",
         "generic": "a board house of the project's choice"}
SOURCE_LABEL = {"jlcpcb": "JLCPCB parts library", "lcsc": "LCSC", "mouser": "Mouser", "digikey": "DigiKey",
                "any": "any distributor"}


def settings(design: dict | None) -> dict:
    """Effective manufacturing settings of a project: {house, assembly, source, dir}. Raises ValueError for a
    value that is not known (a typo must not silently select other gates)."""
    d = design if isinstance(design, dict) else {}
    fab = d.get("fab") if isinstance(d.get("fab"), dict) else {}
    parts = d.get("parts") if isinstance(d.get("parts"), dict) else {}
    house = str(fab.get("house") or "jlcpcb").strip().lower()
    assembly = str(fab.get("assembly") or "house").strip().lower()
    if house not in HOUSES:
        raise ValueError(f"design.fab.house '{house}' is not known (known: {', '.join(HOUSES)}; "
                         "use generic for any other house)")
    if assembly not in ASSEMBLY:
        raise ValueError(f"design.fab.assembly '{assembly}' is not known (known: {', '.join(ASSEMBLY)})")
    source = str(parts.get("source") or ("jlcpcb" if house == "jlcpcb" else "any")).strip().lower()
    if source not in SOURCES:
        raise ValueError(f"design.parts.source '{source}' is not known (known: {', '.join(SOURCES)}; "
                         "use any for another distributor)")
    return {"house": house, "assembly": assembly, "source": source, "dir": "fab" if house == "generic" else house}


def package_files(s: dict) -> list[tuple[str, str]]:
    """(label, file name) of the order package that the gates require for these settings."""
    out = [("Gerbers", "gerbers.zip")]
    if s.get("assembly") in ("house", "hand"):
        out.append(("BOM", "bom.csv"))
    if s.get("assembly") == "house":
        out.append(("CPL", "cpl.csv"))
        if s.get("house") == "jlcpcb":
            out.append(("stock check", "stock_check.csv"))
    return out


def describe(s: dict, fab_dir: str, design: dict | None = None, package: bool = True) -> str:
    """The section 'Manufacturing and parts' of AGENTS.md and of the session prompts. ``package``: the project
    makes an order package (its scope has the release phase)."""
    house, asm, src = s["house"], s["assembly"], s["source"]
    files = ", ".join(f"`{n}`" for _, n in package_files(s))
    who = LABEL[house]
    how = {"house": f"{who} assembles the parts (PCBA)", "hand": "the parts are fitted by hand (bare boards from "
           f"{who}, parts bought separately)", "none": f"bare boards from {who}, nothing is assembled"}[asm]
    L = ["## Manufacturing and parts (from agentic-pcb.yaml, `design.fab` and `design.parts`)", "",
         f"- Board house: **{who}**; assembly: **{asm}**: {how}."]
    if not package:
        L.append("- This project makes no order package (its scope ends earlier), but its part choices must suit "
                 "this house and assembly mode.")
    else:
        L.append(f"- Order package in `{fab_dir}/`: {files}, `order_settings.md` and `cost_estimate.md`. `gerbers.zip` "
                 "holds the Gerbers and the drill files of the current board; `bom.csv` (column `Designator`) lists "
                 "the parts to fit (with house assembly: those the house fits; name parts fitted by hand in "
                 "`order_settings.md`); `cpl.csv` (columns `Designator` and `Layer`) is the position file. The gates "
                 "check that they agree with the board and the schematic.")
    if package and house == "jlcpcb" and asm == "house":
        ext = ((design or {}).get("jlcpcb") or {}).get("max_extended")
        L.append("- JLCPCB assembly: every BOM line has an LCSC number (or a line in `global_sourcing.csv`), "
                 "`stock_check.csv` covers every LCSC part with stock and quantity needed, Basic parts wherever "
                 "possible" + (f", at most {ext} Extended part types." if ext is not None else "."))
    elif house != "jlcpcb" and package:
        L.append(f"- {who}: its current file formats, capabilities, assembly service and prices are not built into "
                 "this tool. Read them on the house's own website (WebFetch) and record the page and the date in "
                 "`order_settings.md`; mark what you could not check as unverified. Do not assume that JLCPCB's "
                 "rules (Basic/Extended parts, LCSC numbers) apply.")
    if src in CATALOGUE:
        L.append(f"- Parts source: {SOURCE_LABEL[src]}. Stock, price and Basic/Extended status come from the local "
                 "JLCPCB/LCSC catalogue (`agentic-pcb parts search|show`); cite its snapshot date wherever you use "
                 "the numbers.")
    else:
        L.append(f"- Parts source: {SOURCE_LABEL[src]}. Check stock and price on the supplier's own product page "
                 "(WebFetch) and cite the URL and the date you read it for every figure; if the page cannot be "
                 "reached, mark the figure unverified. Never invent stock or prices. The local catalogue "
                 "(`agentic-pcb parts`) holds JLCPCB/LCSC data only: a cross-check, not this project's source.")
    return "\n".join(L)
