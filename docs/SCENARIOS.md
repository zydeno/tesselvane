# Review scenarios — Tesselvane

Test project: `fixtures/` in this repository. No account or login is needed.

1. **Brief to saved design.** In an empty project run `/tesselvane:direction` with the brief "A booking page for a small ceramics studio". Expected: the assistant asks about audience and constraints, compares at least two directions across the six dimensions, selects one, and writes `DESIGN.md` with tokens, an `## Avoid` section and a `## Decisions` entry.
2. **Defective tokens.** Run `python -I -B scripts/tokens_check.py fixtures/DESIGN.md fixtures/tokens.css`. Expected: exit code 1, two contrast failures and two CSS candidates (a 40 px control against the 44 px minimum and an 11 px text size), as listed in `fixtures/EXPECTED.json`.
3. **Clean tokens.** Run the same command on `fixtures/clean/DESIGN.md fixtures/clean/tokens.css`. Expected: exit code 0 and nine passing measurements.

Limits: the script reads token values and CSS, not rendered pages. Real tap areas and anything it lists under "Not checked" need a browser or device.
