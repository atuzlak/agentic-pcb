# Licence: to be decided

agentic-pcb has no licence yet. Until one is chosen, all rights are reserved by the author and the code
is not meant for distribution. The repository is not published.

The options under consideration:

| Option | For | Against |
|---|---|---|
| **MIT** | Shortest; the same as most tools it builds on (SKiDL, schematizer, mixelpixx KiCAD-MCP-Server, kicad-happy, opencode). Easiest for others to embed the checks. | No patent grant. |
| **Apache-2.0** | Explicit patent grant and contribution terms; used by peers such as copperhead and goose. Suits a benchmark others are meant to extend. | Longer; NOTICE file handling. |

Data and documents (benchmark specs, results, the readability rubric) could use CC BY 4.0 so that results can
be cited and reused. Third-party tools called by agentic-pcb keep their own licences (KiCad: GPL;
kicad-mcp-pro and KiBot: AGPL, which matters only when they are distributed together, not when called locally).
