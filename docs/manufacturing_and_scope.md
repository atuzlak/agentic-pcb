# Board house, parts source and scope

Two choices in the project file `agentic-pcb.yaml`: who makes the board and where the parts come from
(`design.fab`, `design.parts`), and how much of the design the project makes (`scope:`). Both are frozen
with the project file at `agentic-pcb start`.

## Board house and assembly

```yaml
design:
  fab:
    house: jlcpcb        # jlcpcb (default), pcbway, aisler, eurocircuits, generic
    assembly: house      # house (default): the house fits the parts; hand: you do; none: bare boards
  parts:
    source: jlcpcb       # jlcpcb or lcsc (local catalogue), mouser, digikey, any
```

**Default and recommendation: JLCPCB with its assembly service and parts from its library.** It has worked
well in the runs so far: bass-interface was ordered there, built and measured, and the first pilot run
(`pilot-01`) released a complete JLCPCB package. It is also the only house with a local parts catalogue
(stock, price, Basic/Extended), so its part choices can be checked offline.

The order package goes to a folder named after the house (`jlcpcb/`, `pcbway/`, `aisler/`, `eurocircuits/`,
or `fab/` for `generic`); `paths: {fab_dir: ...}` in the project file changes it.

### What the release gate checks

| | JLCPCB, assembly `house` | any other house, or `hand` / `none` |
|---|---|---|
| `order_settings.md`, `cost_estimate.md` | yes | yes |
| `gerbers.zip` with copper, outline and drill files | yes (`jlcpcb_package`) | yes (`fab_package`) |
| Gerbers match the board: copper layer count, outline size, drill hits = board holes, outline within `design.board` | yes (`package_agrees`) | yes |
| `bom.csv` (column `Designator`) agrees with the board and the schematic | yes | `house` and `hand` |
| `cpl.csv` (columns `Designator`, `Layer`) agrees with the board, side included | yes | `house` only |
| every BOM line has an LCSC number, stock check covers every part with enough stock, at most N Extended types | yes, unchanged | no |

`jlcpcb_package` is the check of before, with the same results (`tests/fixtures/jlcpcb_package_golden.json`).
`package_agrees` is new for every house, JLCPCB included: a part in the BOM that is not on the board, or is
marked DNP or "exclude from BOM" there, fails. A part on the board that the BOM leaves out fails with `hand`
assembly; with `house` assembly it is a warning (it may be fitted by hand, as the connectors of
bass-interface are), and `order_settings.md` must say so.

For a house other than JLCPCB the agent is told to read the house's current upload rules, capabilities and
prices on its own website, to note the page and the date in `order_settings.md`, and to mark what it could not
check as unverified. agentic-pcb itself makes no claim about the other houses and has no check of their
specific rules yet.

### Parts source

For `jlcpcb` and `lcsc` the stock and price come from the local catalogue (`agentic-pcb parts`,
[parts_data.md](parts_data.md)), with its snapshot date. For `mouser`, `digikey` or `any` the agent reads the
supplier's product page (WebFetch) and cites the URL and the date; what it cannot reach it marks as unverified.
It never invents stock or prices. There is no scraper. Default: `jlcpcb` with the JLCPCB house, `any` with
the others.

The audio profile (`mixed-signal-audio`) reproduces the bass-interface workflow and accepts JLCPCB only.

## Scope: only part of the design

```yaml
scope: schematic              # schematic | pcb | release | full (default)
```

| Level | Phases |
|---|---|
| `schematic` | architecture, schematic, final review |
| `pcb` | + pcb (layout) |
| `release` | + release (the order package) |
| `full` | every phase of the profile: also firmware, docs (and the audio profile's enclosure) |

Single phases can be switched on or off:

```yaml
scope: {level: pcb, firmware: true}
scope: {level: full, docs: false}
```

`agentic-pcb init my-board --scope schematic` (also `--with firmware`, `--without docs`) writes the block.

Phases outside the scope are not part of the project at all: they are not listed as pending, `ready` never
offers them, `check` and `done` refuse them, and a phase that depended on one now depends on what it depended
on in turn (the final review of a `schematic` project comes after the schematic). The final review is told the
scope and reviews only what is in it. `status`, `summary`, the stop guard, the costs and the gallery treat the
project as complete when its scope is done. Its limits are only those its phases read: a `schematic` project
needs no cost limits, because the cost summary belongs to the docs phase.

In the gallery a smaller scope has a shorter status ladder: in progress, then **schematic done** or **layout
done** (then ordered, built, measured for `pcb`). Scope `release` keeps the full ladder. The manufacturing cost
of a project without a docs phase shows as "not in the scope of this project".

**Scope or `run --only`?** The scope says what the project is; it is frozen with the project file. `run
--only schematic` (or `--until`) limits one invocation of the run driver inside that scope; the next `run`
carries on with the rest.

## The phase name `release` (was `jlcpcb`)

The manufacturing phase is called `release` in the profiles since 2026-12-19. The old name keeps working:

- `jlcpcb` is an alias: `agentic-pcb check jlcpcb`, `done jlcpcb`, `run --only jlcpcb` and a `gates:` or
  `max_attempts:` entry under `jlcpcb` all mean the release phase.
- A run that began before the rename (its `.agentic-pcb/state.json` has `jlcpcb`) keeps that name, so its
  state, reviews (`reviews/jlcpcb.md`) and gallery entry stay as they are.
- `phase_names: {release: jlcpcb}` in a project file or a variant pins the old name. The variant
  `baseline-bass-interface` does this, so the reference fixture and the bass-interface replay keep `jlcpcb`.
