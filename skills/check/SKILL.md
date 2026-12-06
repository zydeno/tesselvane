---
name: check
description: >-
  Locate token files and run the Python checker for resolvable colour pairs,
  touch-min tokens, CSS min-height, and font sizes. Apply fixes and repeat the
  audit when requested.
---

# Audit design tokens

Resolve the selected package root and the absolute path to its `DESIGN.md` first. Use the path provided in the invocation or previous handoff. Otherwise determine the selected package from the task and ask which path to use if ambiguous. State the absolute path and pass it explicitly in every Tesselvane handoff.

Read the design file at that path and the plugin README at `${CLAUDE_PLUGIN_ROOT}/README.md`. Locate the selected package's relevant CSS, SCSS, Tailwind theme, or Android resource files. Pass individual files explicitly. Start with the absolute design path, followed by implementation token sources in their intended override order.

```sh
python -I -B "${CLAUDE_PLUGIN_ROOT}/scripts/tokens_check.py" --format both "/repo/packages/ui/DESIGN.md" "/repo/packages/ui/src/tokens.css"
```

Use the available Python 3 executable and shell-appropriate quoting. On PowerShell, use `$env:CLAUDE_PLUGIN_ROOT` if expanding the path in the shell. Read the Markdown for findings and JSON for the measured values and locations. For every explicit foreground/background pair, verify the intended role and themes. Declare an opaque underlay for translucent backgrounds when applicable. For missing checks, supply explicit pairs, resolvable local tokens, or measurable dimensions where the project supports them.

Report findings and coverage gaps without editing files in audit mode. Exit `0` means all measurements passed, `1` means a failed measurement or CSS candidate, and `2` means invalid input or no measurements. For each CSS candidate, find an element in markup, a template, or UI code that matches the selector or consumes the token. Confirm it is used in the relevant state and check its computed style before proposing a fix. When you cannot verify it, report it as a candidate. Review every `Not checked` entry and verify rendered hit areas and composited visuals in a browser, on a device, or in an emulator when available.

If the user requests fixes, update the design decision at the resolved path first when it changes, then align the implementation. Preserve visual roles, retest related states, and repeat the audit with the same design path and token sources. Report remaining failures and coverage gaps.
