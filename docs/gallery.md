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
3. one plain list:

   | Line | Content |
   |---|---|
   | Status | the highest step of the status ladder, with its date if one was stated; for a run in progress also the phases done |
   | Models | the models of the run |
   | Design cost | the API cost of the run; for a design that was not billed per use: "not billed" and the stated list-price equivalent |
   | Manufacturing | cost per unit and for the batch (estimate of the project), and the invoice if the owner entered one |
   | Design time | active time (gaps under 15 minutes between recorded events) and the time from first to last event |
   | Attempts | tries of all phases, and how many failed the gate checks or the review |
   | Workflow | agentic-pcb version and variant, or the name of the predecessor workflow |

4. one line of links: Specification · Decisions · Reviews · Schematic · Repository · the links the registry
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
   | designed | every design phase passed its gate and review: `architecture`, `schematic`, `pcb`, `firmware`, `enclosure`, those the profile has (all phases if it has none of them) |
   | production-ready | phases `release` (`jlcpcb` in older runs) and `final` passed, and the order package holds what the house and assembly mode need: with JLCPCB assembly `gerbers.zip`, `bom.csv`, `cpl.csv` and `stock_check.csv`; with another house `gerbers.zip`, plus `bom.csv` unless `assembly: none`, plus `cpl.csv` for `assembly: house`. The date of the stock data is the newest value of the date column of the stock check (`checked_at`, `date`, …); without such a column it is *not recorded* |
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
- **GitHub Pages** from the public repository: copy the folder into a branch or a `docs/` folder that Pages
  serves, and commit it by hand. There is deliberately no workflow that builds and publishes automatically:
  the entries come from run folders on the owner's machine, and what goes public is the owner's decision.

## Later, when there are about ten boards

Left out on purpose while there are two boards:

- filters by category and other facets, and pages per category (the category is a plain label in the comparison
  table for now);
- boards by other people: a submission flow, `gallery export` (pack an entry for sending) and `gallery check`
  (verify a received entry before it is listed).
