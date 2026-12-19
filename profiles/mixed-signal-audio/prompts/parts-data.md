## Part data: look it up, never from memory
- Stock, price and Basic/Extended status come from the local JLCPCB catalogue: `agentic-pcb parts search <part number or words> [--basic] [--in-stock N] [--package 0402]` and `agentic-pcb parts show C123456 ...` (`--json` for scripts). Every output names the snapshot date; cite it wherever you use the numbers (DECISIONS.md, BOM, stock check, cost estimate).
- Electrical facts (pinout, limits, recommended circuit, package) come from the datasheet: the catalogue gives its URL; read it with WebFetch, or find it with WebSearch. Note the datasheet and page you used.
- A part with low stock is a risk: prefer one with stock for at least 10 boards, and name a second source or fallback.
- If the catalogue or the datasheet cannot be reached, say so and mark the fact as unverified; never present remembered values as checked.
