# Board gallery

A static website that lists every board designed with agentic-pcb: pictures, the models and method used,
what the design cost and how far the board got. It is generated from what the runs recorded (event log,
phase states, reviews, cost summary), so a new run, and later every benchmark run, is added with one
command. Nothing is uploaded by any command here: the site is a folder of plain files.

The public gallery is built from the repository [atuzlak/agentic-pcb-gallery](https://github.com/atuzlak/agentic-pcb-gallery):
one folder per board, sent as a pull request by whoever designed it (see "Boards from other people" below).

```bash
agentic-pcb gallery build          # gallery/entries.yaml + this machine's collection -> build/gallery/
xdg-open build/gallery/index.html  # preview; the folder works from file:// and under any web address
agentic-pcb costs                  # in a project: the cost card of that device as text (--json)
```

## What a page shows

| Page | Content |
|---|---|
| `index.html` | The boards and nothing else: each board as a 3D render of its top side, cut out of its background, standing directly on the page (no tile, frame, backdrop or shadow). The boards are small (four in a row on a desktop, three on a small one, two on a tablet, one on a phone) and drawn to one scale, see below. A click opens the board's page. The name appears on hover and keyboard focus, and as a small caption on touch screens. A board that has no PCB yet is its name in light text where the board will be; such boards come last, otherwise the order is that of the registry. |
| `compare.html` | The sortable comparison table: models, variant, status, attempts, design cost, active time, cost per unit, batch cost, total to the first batch. This table becomes the comparison view of the benchmark. |
| `about.html` | The introduction (`site.lead`, `site.intro`). |
| `boards/<slug>/index.html` | One board, see below. |

Every page has the same frame: the wordmark (`site.title`) top left, and one footer line: About · Compare ·
GitHub · author. The page is one flat colour that follows the visitor's light or dark setting. There are no
boxes, borders, panels or shadows anywhere on the site: text and pictures stand on the page.

The page of a board is one column and deliberately short:

1. the board: the same cut-out render of the top side at a moderate size, centred (a click enlarges); one quiet
   line instead while there is no PCB;
2. the name and the one-line description;
3. the board, computed from its KiCad files (see "Board facts"): one plain list of up to five lines, Board ("38 ×
   24 mm, 2 layers, 1.6 mm"), Parts ("20 (15 SMD, 5 through-hole), smallest 0603, 60 solder joints"), Power ("5 V,
   3.3 V"), Chips ("U201 AP62200WU-7 (buck converter)"), Connectors ("J101 USB-C, J301 pin header 1×3"); for a
   submitted board a sixth, Checks: ERC and DRC as the gallery re-ran them, *verified (re-checked)*. A line is left out
   when there is nothing to say;
4. how it was made, one plain list (for a submitted board with a last line Submitted by, and a quiet note under it
   that these figures are *reported by the submitter*):

   | Line | Content |
   |---|---|
   | Status | the highest step of the status ladder, with its date if one was stated; for a run in progress also the phases done |
   | Models | the models of the run |
   | Design cost | the API cost of the run; for a design that was not billed per use: "not billed" and the stated list-price equivalent |
   | Manufacturing | cost per unit and for the batch (estimate of the project), and the invoice if the owner entered one |
   | Design time | active time (gaps under 15 minutes between recorded events) and the time from first to last event |
   | Attempts | tries of all phases, and how many failed the gate checks or the review |
   | Workflow | agentic-pcb version and variant, or the name of the predecessor workflow |

5. one line of links: Specification · Decisions · Reviews · Schematic · Repository · the links the registry
   names · Data (JSON) · Download all (ZIP), see "The download of a board". Specification and Decisions are the
   project's SPEC.md and DECISIONS.md as pages;
   `reviews.html` lists every review (each attempt, with its verdict) and links the full text; `schematic.html`
   shows the schematic sheets one under the other (SVG; a click opens the file). A link is left out when there
   is nothing behind it. For a design whose documents are elsewhere, a registry link with the same label
   (`Specification`, `Reviews`, …) takes that place.

Everything else that was recorded (the status ladder with its rules, cost by role, model and phase, tokens, the
phases with gates and review results, the method, stated facts with their sources) is not shown on the page: it
is in the board's `entry.json`, which the page links as Data (JSON), and `agentic-pcb costs` prints the cost
card. Photos and figures named with `images:` are kept in the entry but are not published for now.

A value that was not recorded is shown as *not recorded*; a value that a later phase will produce is shown as
*not yet*. The generator estimates nothing.

**One scale for all boards.** With the render, the size of the board is recorded (`board` in `entry.json`: the
outline in millimetres from `kicad-cli pcb export stats`, and what the picture shows, which is larger where
connectors stand over the edge). The pages use it without saying so:

- index: the largest board of the site fills a cell of 300 px; every other board is drawn to the same scale,
  so a 38 × 24 mm supply looks small beside a 100 × 100 mm audio interface. A very small board stays 120 px
  wide.
- board page: the largest board is 520 px on its longer side, a smaller board smaller by the same scale but at
  least 300 px wide; never wider than the page, and never higher than 60 % of the window.
- a board whose size is not known (a `cover:` picture, a board file without an outline) is drawn like a
  largest board.

## The download of a board

"Download all (ZIP)" at the end of the line of links is one archive, `boards/<slug>/<slug>.zip`, made at
every build from the project folder:

| In the archive (where it exists) | Never in it |
|---|---|
| `SPEC.md`, `spec/`, `DECISIONS.md`, `docs/`, `reviews/` | hidden files and folders (`.git`, `.agentic-pcb/`, …), the project file, the rules for the agents |
| the KiCad project: `hardware/` (and the folders that `paths:` of the project file names) | `build/` and caches, KiCad backups, lock files and local settings (`*-backups/`, `*.lck`, `*.kicad_prl`, `fp-info-cache`) |
| `sim/`, `firmware/` | session prompts, transcripts and run logs (`*.log`, `*.jsonl`, folders `sessions`, `transcripts`, `prompts`, `logs`) |
| the manufacturing package (`jlcpcb/`, or the folder of the project's house) | links, and anything outside the project folder |
| licence files (`LICENSE*`, `LICENSES/`, `COPYING*`, `NOTICE*`, `THIRD_PARTY*`) | photos, audio and video; pictures above 1 MB; a single file above 32 MB |
| `entry.json` of the page, and a `README.txt` (name, content, origin, generator and date, licence) | |

**Every file is checked before it goes in.** A text file is searched for home folder paths (`/home/…`,
`/Users/…`, `C:\Users\…`, `~/…`), e-mail addresses, keys and tokens, account, organisation and session ids,
and the user and host name of this machine; a file that is not text for the same strings in its bytes (a PDF
also in its compressed parts); a ZIP inside, such as the Gerbers, file by file. Then:

- a path that points into the project itself is made relative (`<project>/hardware/x` → `hardware/x`; in a
  KiCad file `${KIPRJMOD}/…`, which still works; in a KiCad file a path to another place below a home folder is
  cut down to its file name). The build report names these files;
- a file that still holds such a string is **left out** and named in the build report with the kind of string
  and its line (`LEFT OUT, private data: e-mail address (line 911): docs/…`). The string itself is not printed.
  An archive that cannot be opened (`.tar.gz`, `.7z`) is left out as well. Nothing of this kind is published
  as it is; to get such a file into the archive, change the file.

After the build, the check of the finished site opens the archives again.

Options, in the `gallery:` block or the registry entry:

```yaml
license: "CERN-OHL-S-2.0"             # stated in README.txt; without it: "Licence: not stated yet"
download: false                       # no archive and no link
download:
  include: [enclosure]                # further top-level folders
  exclude: ["jlcpcb/inspection/*"]    # paths that are left out
  note: "The measurement data: https://…"      # a sentence for README.txt
  from: ~/my-design-public            # kind: predecessor only, see below
```

The build report prints, for every board, the size of the archive and its number of files, the files that were
changed or left out, and a reminder while no licence is stated. A design without a run log (`kind:
predecessor`) is packed only from the folder that `download.from` or `images_from` names, the public copy of
the project, never from its working folder; without such a folder it has no download. A board whose project is
not on this machine has no download either.

## Cost card

The card is part of every entry (`cost_card` in `entry.json`). The board's page shows its main figures in the
list above, the comparison table has them as columns, and `agentic-pcb costs [--json]` prints the whole card
(reads only, writes nothing; the design numbers are those of `agentic-pcb summary`).

1. **Design cost.** API cost in USD: total, by role, by model, by phase (failed attempts included) and the part
   spent in attempts that failed; sessions, attempts, wall and active time, human inputs.
2. **Status ladder.** The card shows the highest step reached.

   | Step | Rule |
   |---|---|
   | in progress | a run exists |
   | designed | every design phase passed its gate and review: the run's phases up to its final review, without the release phase and `docs` (`general`: architecture, schematic, pcb, firmware; `general-fine`: requirements, architecture, parts, schematic, simulation, placement, routing, firmware; phases listed after `final`, such as bass-interface's round-1 phases, do not count) |
   | ready to order (called production-ready until 2026-12-19) | phases `release` (`jlcpcb` in older runs) and `final` passed, and the order package holds what the house and assembly mode need: with JLCPCB assembly `gerbers.zip`, `bom.csv`, `cpl.csv` and `stock_check.csv`; with another house `gerbers.zip`, plus `bom.csv` unless `assembly: none`, plus `cpl.csv` for `assembly: house`. The date of the stock data is the newest value of the date column of the stock check (`checked_at`, `date`, …); without such a column it is *not recorded* |
   | ordered, built, measured | stated by the owner, as `true` or a date |

   A project with `scope: schematic` has the steps in progress and **schematic done**; `scope: pcb` has in
   progress, **layout done**, ordered, built, measured. Done means every phase of the scope passed
   ([manufacturing_and_scope.md](manufacturing_and_scope.md)).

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
```

Further keys that the block (and a registry entry) understands: `links: [{label: "Paper", url: "https://…"}]`
(short labels: they form the line of links on the board's page), `repository: "https://…"`, `render: false`,
`docs: false`, `cover: docs/photos/top.jpg` (another picture on the index instead of the render), `images:
[{file: docs/photos/top.jpg, kind: photo, caption: "Assembled board"}]` (kept in the entry, not shown for now),
and `license:` and `download:` (see "The download of a board").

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
the folder (its public copy) that the board file for the render and the files of the download come from.

## Rebuilding and options

```bash
agentic-pcb gallery build [--out build/gallery] [--registry gallery/entries.yaml] [--entries DIR ...]
                          [--no-render] [--skip-missing] [--site-url URL] [--repo-url URL] [--force]
```

- Reads the design projects only. KiCad runs on a temporary copy of the KiCad files, never inside a project,
  so a run in progress is not disturbed.
- Board renders: every board is shown by its top side only, rendered with the same settings, so that the
  boards look alike: `kicad-cli pcb render --side top --quality high --background transparent --width 2000
  --height 2000 --zoom 0.7` (orthogonal view from straight above; the zoom leaves room for connectors that
  stand over the board edge). The high quality is ray traced and lays a soft shadow around the board. A
  second, basic render of the same view has no shadow and gives the board's outline: everything outside it is
  made transparent, the board itself opaque, and the picture is cropped to the board. Saved as WebP with
  transparency: `board_top` (at most 1600 px, the board's page) and `cover` (at most 1200 px, the index).
  This needs Pillow (`pip install 'agentic-pcb[gallery]'`). Ray tracing takes seconds for a small board and a
  few minutes for a dense one; the renders are kept in the cache and made again only when the board file or
  these settings (`RENDER_VERSION` in `gallery/media.py`) change. The size of the board in millimetres is
  recorded with the render (`kicad-cli pcb export stats`).
- `cover:` in the registry or the `gallery:` block names another picture for the index (a photo, say). It is
  not used by default: the index shows the same kind of render for every board.
- Schematic: `kicad-cli sch export svg --no-background-color`, one SVG per sheet, shown on `schematic.html`
  directly on the page (in the dark setting the drawing's dark lines are turned light with a CSS filter).
- Photos and figures (`images:`) are reduced to at most 1600 px and saved without metadata in the entry
  (without Pillow an image with EXIF data is refused); the site does not show them for now.
- The output folder is rebuilt from scratch; a folder that this command did not create is refused without
  `--force`. `<out>-cache/` keeps the entries between builds.
- The site is plain HTML and CSS with one small script (sorting the table, enlarging a render); no CDN, no
  external font, no tracker, relative links only, light and dark, readable on a phone.

## Privacy

The site is meant to be public. Only whitelisted fields of the event log reach an entry (no session ids,
process ids, error output, prompts or host data); a path inside the project is written project-relative
(`build/erc.json`), and every text is masked like `summary --public` (home folder, user name, host name);
pictures lose their metadata. After every build the output is scanned for machine paths (`/home/…`, and paths
from the home folder, `~/…`) and the user and host name, and the download archives are opened and checked file
by file: a hit is printed as `PRIVATE DATA`, and the command exits with 1. The footer names
the author and two links (`site.author`, `site.home`, `site.repository`), nothing else. Copied documents
(SPEC.md, DECISIONS.md, reviews) are the project's own text: read them before publishing, or set `docs: false`.

The download of a board holds the project's own files. They are checked as described above, but a check for
patterns does not read: look through an archive before the site goes online, and state a licence for it.

## Hosting (not automated: nothing here publishes)

The folder `build/gallery/` is the whole site. Two ways to put it online, both done by hand:

- **ETH personal page** (static Apache): copy the folder, e.g.
  `rsync -av --delete --exclude _shots build/gallery/ <user>@<host>:public_html/agentic-pcb/`
  (or `scp -r`). It then answers under `https://people.ee.ethz.ch/~<user>/agentic-pcb/`. All links are
  relative, so any subfolder works.
- **GitHub Pages** from the gallery repository (atuzlak/agentic-pcb-gallery): its workflow builds the site
  from the submissions in the repository at every push to `main`, never from a run folder on anyone's machine.
  A board reaches that repository only as a pull request (see below), so what goes public is still decided by a
  person: the designer who opens the pull request and the maintainer who merges it.

## Later, when there are about ten boards

Left out on purpose while there are two boards:

- filters by category and other facets, and pages per category (the category is a plain label in the comparison
  table for now).

## Board facts

The board block of a page is computed from the KiCad files (`gallery/boardfacts.py`, the s-expression reader of the
package; KiCad does not have to be installed). It is stored as `board_facts` in `entry.json`, with the detail
behind each line.

| Line | From |
|---|---|
| Board | the extent of everything on Edge.Cuts (also inside footprints; arcs and circles to their true extent), the copper layers of the layer table, `general.thickness` |
| Parts | footprints that are SMD or through-hole and fitted: not `board_only`, not DNP. A footprint without a part on it (test pad, net tie, mounting hole, logo: no SMD or through-hole type) is no part; these are counted apart (`parts.not_counted`). The smallest chip size (01005 … 2920) from the footprint names |
| solder joints | the copper pads of the parts (`pads.solder_joints`); a non-plated hole is a pad of KiCad's but no joint (`pads.total`, `pads.npth`). pilot-01: 62 pads, 2 of them the locating holes of the USB-C connector: 60 joints. These agree with `kicad-cli pcb export stats` where every footprint is a fitted part |
| Power | supply rails from net names that carry a voltage (`+3V3`, `USB_5V`, `OUT_3V3`, `-7V8_B`, `+3.3V`); a net with a signal word (FB, SENSE, REF, EN, PG, …) is no rail, `VBUS` names no voltage. What the registry, the project's `gallery:` block or a submission states (`power: {input, output, current}`) follows as *stated* |
| Chips | `U*` (and `IC*`) references with their value, the largest first (by pads), the same value grouped ("2 × OPA1679IDR"); four groups on the page, all in `entry.json`. A plain type (buck converter, op-amp, microcontroller, DAC, …) only where the symbol's library name, description or keywords in the schematic say so; otherwise only the part number |
| Connectors | `J*` references with a plain kind from the footprint (USB-C, Micro-USB, pin header 1×3, 6.35 mm jack, XLR, JST PH, …; otherwise "connector") |

## Boards from other people

Anyone who designed a board with agentic-pcb can submit it to the gallery repository
(https://github.com/atuzlak/agentic-pcb-gallery, its README and CONTRIBUTING say how). Nothing is uploaded by a
command: the submitter copies a folder into a fork and opens a pull request.

```bash
agentic-pcb gallery export [PROJECT] --out DIR --name "Your Name" [--github HANDLE] [--homepage URL] [--license L]
agentic-pcb gallery export --registry gallery/entries.yaml --slug bass-interface --out DIR --name …   # a registry entry
agentic-pcb gallery check DIR [DIR ...] [--kicad auto|yes|no]
agentic-pcb gallery build --registry gallery.yaml --submissions submissions --out _site [--verify auto|yes|no]
```

**`export`** writes `DIR/<slug>/` and checks it:

| File | Content |
|---|---|
| `submission.yaml` | the submitter as they name themselves (`name` and/or `github`, optional `homepage`; never an e-mail address), `license` (required: from `--license`, the `gallery:` block or the registry), where the KiCad files are, `power` if stated |
| `entry.json` | the entry as `gallery add` makes it (only whitelisted, masked data of the run), with the licence and the board facts |
| `img/`, `docs/` | the render of the top side and its smaller copy, the schematic pages (SVG); SPEC.md, DECISIONS.md and the reviews |
| `kicad/` | the files the check needs: project, root sheet and every sheet it uses, board, design rules, library tables and the libraries they name with `${KIPRJMOD}` (symbols, footprints; no 3D models). Paths into the project are made relative; a KiCad file that still holds private data stops the export |
| `<slug>.zip` | the download of the board, made as for the site ("The download of a board") |

**`check`** is what the pull request runs (and what `build --submissions` runs for every board):

- the folder: only the files above, of the allowed kinds (pictures .webp/.png/.jpg/.svg, Markdown, KiCad files);
  at most 25 MB a file, 60 MB and 1500 files in all, 3 MB a picture; no links or hidden files; pictures without
  EXIF data; SVG without scripts, event handlers or links to elsewhere (a click on a schematic opens the SVG
  itself on the gallery's address);
- the schema of `entry.json` (the fields and types the site reads; the category is one of the list; links are
  http(s)) and of `submission.yaml`; a licence is stated; the submitter has a name or a GitHub handle;
- privacy, with the rules of the site build: no e-mail address, key or token, home folder path, account,
  organisation or session id in any file, also inside the archive. User names of a CI runner (root, runner, …)
  are no private data;
- ERC (errors) and DRC at every severity with schematic parity and zones refilled, on a copy of `kicad/` (with
  `--kicad yes` KiCad is required, as in CI). It fails on an ERC error, a DRC error or unconnected item, and on any
  difference between board and schematic whatever its severity (as the gate `schematic_parity`); warnings are
  counted. Rules that the project switches off beyond KiCad 10's defaults are named. The result is kept in the
  build cache for the same files, KiCad version and check.

**`build --submissions`** checks every folder (a folder that fails stops the build: nothing is published), reads
its `entry.json`, and puts in what the check found: `verified` (KiCad version, date, ERC and DRC counts) and
`board_facts` from the KiCad files, `submission` (the submitter) and `license` from `submission.yaml`, and the list
`reported` of the parts of the entry that come from the submitter's run. The collection of this machine is not
read in this mode; a registry entry without a project only sets the order of the boards (and may add what only
the maintainer states, `publish: false` hides a board). `site.submit` adds the footer link *Submit a board*.

The gallery repository's workflows run in the official KiCad image (`kicad/kicad:10.0.9`) and install agentic-pcb
pinned to one commit; see its README.
