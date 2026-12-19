# Part data for the agents

Agents must not choose parts from memory. Two sources are open to every Claude session of a run:

- **Local JLCPCB catalogue** (stock, price tiers, Basic/Extended, package, datasheet URL): `agentic-pcb parts`,
  a read-only front end to the parts database of kicad-jlcpcb-tools (Bouni/kicad-jlcpcb-tools, MIT;
  `parts-fts5.db`, about 5 GB, FTS5 trigram index). Existing tool first: we reuse that plugin's download
  instead of scraping JLCPCB; the module only opens the file read-only and immutable and never downloads.
  Set `AGENTIC_PCB_PARTS_DB=/path/to/parts-fts5.db` before `agentic-pcb run` (or put the file at
  `~/.cache/agentic-pcb/parts-fts5.db`). Every output names the snapshot date; stock and prices are as of
  that date.

  ```
  agentic-pcb parts info
  agentic-pcb parts search AP63203
  agentic-pcb parts search 10uF 0805 --basic --in-stock 1000
  agentic-pcb parts show C780769 C6186 --json
  ```

- **Datasheets:** WebSearch and WebFetch are allowed in work and review sessions (`data/launchers.yaml`).

The catalogue is the verified source when the project buys its parts from JLCPCB or LCSC (`design.parts.source`,
the default with the JLCPCB house). With `mouser`, `digikey` or `any` the agent reads stock and price on the
supplier's product page with WebFetch and cites the URL and the date, or marks the figure unverified
([manufacturing_and_scope.md](manufacturing_and_scope.md)).

The prompt fragment `parts-data` (in the default variant) tells the roles to cite the snapshot date and the
datasheet, prefer parts with stock for at least ten boards, and mark anything they could not check as
unverified. The reviewer may run `agentic-pcb parts` too, so it can check the claims.

Why this exists: in the first run with models (pilot-01, 2026-12-19) the architect had no part data and
chose a regulator from memory, recording the stock and Basic/Extended status as unverified. The catalogue
showed 2 pieces in stock for that part (snapshot 2026-11-26).
