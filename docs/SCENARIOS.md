# Review scenarios — Tesselvane

Test project: `fixtures/` in this repository (design files only). No account or login is needed.

1. **Brief to saved design.** In an empty project run `/tesselvane:direction` with the brief "A booking page for a small ceramics studio". Expected: the assistant asks about audience and constraints, compares at least two directions across the six dimensions, selects one, and writes `DESIGN.md` with tokens, an `## Avoid` section and a `## Decisions` entry.
2. **Defective tokens.** Copy `fixtures/DESIGN.md` into a project and run `/tesselvane:check` on it. Expected: the assistant computes contrast from the `tokens` block and reports failures, for example "body on canvas" in the light theme at about 4.48:1 against 4.5:1, and "mark on canvas" in the dark theme at 1.0:1 against 3:1. It lists anything it cannot resolve under Not checked.
3. **Clean tokens.** Run `/tesselvane:check` on `fixtures/clean/DESIGN.md`. Expected: every explicit pair passes and no failure is reported.

Limits: the audit reads token values and source files, not rendered pages. Real tap areas and anything listed under "Not checked" need a browser or device.
