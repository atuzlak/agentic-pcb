# Board gallery

A static website that lists every board designed with agentic-pcb: pictures, the models and method used,
what the design cost and how far the board got. It is generated from what the runs recorded (event log,
phase states, reviews, cost summary), so a new run, and later every benchmark run, is added with one
command. Nothing is uploaded by any command here: the site is a folder of plain files.

```bash
agentic-pcb gallery build          # gallery/entries.yaml + this machine's collection -> build/gallery/
xdg-open build/gallery/index.html  # preview; the folder works from file:// and under any web address
agentic-pcb costs                  # in a project: the cost card of that device as text (--json)
```

## What a page shows

Index: one card per board and a sortable comparison table (models, variant, status, attempts, design cost,
active time, cost per unit, batch cost, total to the first batch). This table becomes the comparison view of
the benchmark.

Detail page of a board:

| Part | Content | From |
|---|---|---|
| Head | title, one-line purpose, category, workflow, status, phases done | project file, SPEC.md, run state |
| Cost card | status ladder, design cost, manufacturing cost, total to the first working batch | see below |
| Pictures | KiCad 3D render top and bottom, schematic pages (SVG), photos; a placeholder for a phase not reached | KiCad files, `images:` |
| Phases, gates and reviews | status, attempts, results in order (e.g. FAIL → PASS), gate result, the reviewer's summary sentence, links to the full reviews | event log, `reviews/` |
| Method | agentic-pcb version and commit, agent harness, profile, spec level, variant, limits, attempts allowed, budget cap, human inputs, model and effort per role | `run_start` event, variant |
| Tokens and checks | tokens by class and model, gate runs, ERC, DRC, readability score | event log |
| Files | SPEC.md, DECISIONS.md and every review as pages; links; the data of the page as JSON | project |

A value that was not recorded is shown as *not recorded*; a value that a later phase will produce is shown as
*not yet*. The generator estimates nothing.

## Cost card

The same card on the page, in the comparison table and from `agentic-pcb costs [--json]` (reads only, writes
nothing; the design numbers are those of `agentic-pcb summary`).

1. **Design cost.** API cost in USD: total, by role, by model, by phase (failed attempts included) and the part
   spent in attempts that failed; sessions, attempts, wall and active time, human inputs.
2. **Status ladder.** The card shows the highest step reached.

   | Step | Rule |
   |---|---|
   | in progress | a run exists |
   | designed | every design phase passed its gate and review: `architecture`, `schematic`, `pcb`, `firmware`, `enclosure`, those the profile has (all phases if it has none of them) |
   | production-ready | phases `jlcpcb` and `final` passed, and `jlcpcb/` holds `gerbers.zip`, `bom.csv`, `cpl.csv` and `stock_check.csv`. The date of the stock data is the newest value of the date column of the stock check (`checked_at`, `date`, …); without such a column it is *not recorded* |
   | ordered, built, measured | stated by the owner, as `true` or a date |

3. **Manufacturing cost.** From `docs/cost_summary.json` (written in the docs phase): per unit and total at its
   quantity, its currency, its own items, and its `quantity_breaks` if it has any
   (`[{units: 20, per_unit_chf: 3.4, total_chf: 68.0}]`); marked as an estimate. An invoice is a separate
   figure that the owner enters (`invoice:`), never derived.
4. **Total to first working batch** = design cost + manufacturing total (the invoice if there is one, else the
   estimate). Amounts in different currencies are shown side by side: nothing is converted or added up across
   currencies.

## Adding a board

**A run adds itself.** `agentic-pcb init` writes this block into `agentic-pcb.yaml`:

```yaml
gallery:
  title: "USB-C 3.3 V supply (prototype v1)"   # default: the heading of SPEC.md
  description: ""                               # one line; empty: the first requirement of SPEC.md
  category: "Power"                             # Power, Microcontroller boards, Sensors & measurement,
                                                # Audio, Interfaces & USB, Other (a plain label for now)
  publish: true                                 # false keeps the project out of every gallery
  # stated by the owner when it happens:
  # ordered: 2027-01-15
  # built: false
  # measured: false
  # invoice: {total: 41.20, currency: USD, units: 5, date: 2027-01-15, note: "boards and parts"}
  # optional: images: [{file: docs/photos/top.jpg, kind: photo, caption: "Assembled board"}]
  #           links: [{label: "Repository", url: "https://…"}]   render: false   docs: false
```

Whenever a phase is done and whenever the run pauses or ends, the driver writes the project's entry (one
folder: `entry.json`, compressed pictures, copies of SPEC.md, DECISIONS.md and the reviews) into the
**collection folder** of this machine:

- default `~/.local/share/agentic-pcb/gallery/entries/<project folder name>/` (`$XDG_DATA_HOME` is respected);
- `AGENTIC_PCB_GALLERY=<folder>` names another folder, `AGENTIC_PCB_GALLERY=off` switches it off;
- a failure there is logged as a `gallery_error` event and never stops or fails a run;
- `agentic-pcb gallery add [PROJECT] [--to DIR] [--no-render]` does the same by hand, `agentic-pcb gallery list`
  shows the collection.

Projects from before the block existed work without it (title from SPEC.md, category Other).

The project file is frozen while a run is going (profile `general`). Set the block before `agentic-pcb start`;
afterwards use `agentic-pcb refreeze`, or state the value in the registry file, which wins over the block.

**The registry file** `gallery/entries.yaml` holds what a tool cannot know and the order of the boards:

```yaml
site: {title: …, lead: …, intro: …, author: …, home: …, repository: …}
entries:
  - slug: pilot-01
    project: ~/agentic-runs/pilot-01      # ~ or relative to this file; no machine paths in this file
    category: Power
    description: "…"
    # ordered / built / measured / invoice / images / links / publish as in the block above
```

`gallery build` reads a registry project again from its recorded data at every build, so a rebuild shows the
phases finished since (pictures are rendered again only when the KiCad files changed). Entries of the
collection that the registry does not name are appended. A registry project that is not on this machine is
taken from the collection, otherwise the build stops (`--skip-missing` builds without it).

**A design that was not made with agentic-pcb** (`kind: predecessor`; bass-interface is the only one) has no
event log. Its phases, review results, order package and cost estimate are still read from its files; the
models, times and amounts are stated in the registry, each with the published document it comes from, and the
page shows them as stated facts with that source. Nothing is copied out of such a project; `images_from` names
the folder its pictures may come from.

## Rebuilding and options

```bash
agentic-pcb gallery build [--out build/gallery] [--registry gallery/entries.yaml] [--entries DIR ...]
                          [--no-render] [--skip-missing] [--site-url URL] [--repo-url URL] [--force]
```

- Reads the design projects only. KiCad runs on a temporary copy of the KiCad files, never inside a project,
  so a run in progress is not disturbed.
- Renders: `kicad-cli pcb render` (top and bottom) and `kicad-cli sch export svg`. Photos and renders are
  reduced to at most 1600 px and saved without metadata (needs Pillow: `pip install 'agentic-pcb[gallery]'`;
  without it an image with EXIF data is refused). Schematic pages stay SVG.
- The output folder is rebuilt from scratch; a folder that this command did not create is refused without
  `--force`. `<out>-cache/` keeps the entries between builds.
- The site is plain HTML and CSS with one small script for sorting the table; no CDN, no external font, no
  tracker, relative links only, light and dark, readable on a phone.

## Privacy

The site is meant to be public. Only whitelisted fields of the event log reach an entry (no session ids,
process ids, error output, prompts or host data); every text is masked like `summary --public` (home folder,
user name, host name); pictures lose their metadata. After every build the output is scanned for machine paths
and the user and host name: a hit is printed as `PRIVATE DATA`, and the command exits with 1. The footer names
the author and two links (`site.author`, `site.home`, `site.repository`), nothing else. Copied documents
(SPEC.md, DECISIONS.md, reviews) are the project's own text: read them before publishing, or set `docs: false`.

## Hosting (not automated: nothing here publishes)

The folder `build/gallery/` is the whole site. Two ways to put it online, both done by hand:

- **ETH personal page** (static Apache): copy the folder, e.g.
  `rsync -av --delete --exclude _shots build/gallery/ <user>@<host>:public_html/agentic-pcb/`
  (or `scp -r`). It then answers under `https://people.ee.ethz.ch/~<user>/agentic-pcb/`. All links are
  relative, so any subfolder works.
- **GitHub Pages** from the public repository: copy the folder into a branch or a `docs/` folder that Pages
  serves, and commit it by hand. There is deliberately no workflow that builds and publishes automatically:
  the entries come from run folders on the owner's machine, and what goes public is the owner's decision.

## Later, when there are about ten boards

Left out on purpose while there are two boards:

- filters by category and other facets, and pages per category (the category is a plain label on the card);
- boards by other people: a submission flow, `gallery export` (pack an entry for sending) and `gallery check`
  (verify a received entry before it is listed).
