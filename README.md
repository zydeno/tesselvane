# Tesselvane

Tesselvane is a frontend design plugin for Claude Code. It turns a brief into a visual direction, records the design system in the project, and checks the measurable parts of that system locally.

The direction skill compares at least two ways to express the same product. Color, mark, layout, background, headline, and mood all contribute to the choice. A team might choose a ledger layout for a reconciliation screen because it keeps records and discrepancies in view, then derive the spacing, headings, icons, and state treatments from that layout. The selected direction, token roles, and rationale live in `DESIGN.md`. A later session can read that file before making changes and trace updates through its Decisions section.

The states skill asks for empty, loading, error, and success before implementation. Each case documents what the user sees, what they can do, and how the interface recovers. The same checklist covers offline behavior and long strings, and serves as a record of what was exercised after coding.

## Install

Once published, use the dedicated Tesselvane repository. Its repository root is the plugin root and contains `.claude-plugin/marketplace.json`, with the plugin source set to `./`.

```text
/plugin marketplace add https://github.com/zydeno/tesselvane.git
/plugin install tesselvane@zydeno
```

## Use in a project

```text
/tesselvane:direction Use "/repo/packages/ui/DESIGN.md" to design the inventory dashboard.
/tesselvane:states Use "/repo/packages/ui/DESIGN.md" to implement receiving and offline recovery.
/tesselvane:check Use "/repo/packages/ui/DESIGN.md" to audit the dashboard's implementation tokens.
/tesselvane:evolve Use "/repo/packages/ui/DESIGN.md" to introduce a compact workstation layout.
```

Resolve the selected package and pass the same absolute path to its `DESIGN.md` in each skill invocation and handoff. Commit the file alongside the code so future sessions can use the same decisions.

## What it does and touches

The skills guide the Claude Code assistant. It can search the selected package and read relevant project files. Direction saves `DESIGN.md`. Evolve updates that file and the implementation. States edits the implementation and can use a browser, device, or emulator to exercise the UI. Check asks the assistant to locate token sources and run Python. It reports findings by default and edits the design contract or implementation when the user requests fixes.

The standalone script uses Python 3.10 or later and the standard library. It opens only the input files explicitly passed to it and writes its report to stdout. The script does not launch subprocesses, modify project files, or execute the input.

```sh
python -I -B "/path/to/tesselvane/scripts/tokens_check.py" --format both "/repo/packages/ui/DESIGN.md" "/repo/packages/ui/src/tokens.css"
```

## Write the token contract

Put a fenced `tokens` block in `DESIGN.md`. A token can be a string or an object with a `value` and an optional `role`. Shared tokens go in `tokens`. Put overrides directly under each name in `themes`. Pairs apply to all themes unless they supply a `theme`. A pair can reference a token or a literal color. Use `kind: "large"` for qualifying large text and `kind: "icon"` for meaningful icons. The default `kind` is `text`. Supply an opaque `underlay` for text on a translucent background.

```tokens
{
  "tokens": {
    "canvas": {"value": "#ffffff", "role": "Page surface"},
    "ink": {"value": "#24221f", "role": "Primary text"},
    "touch-min": "44px",
    "font-size-caption": "12px"
  },
  "themes": {
    "light": {},
    "dark": {"canvas": "#24221f", "ink": "#ffffff"}
  },
  "pairs": [{"foreground": "ink", "background": "canvas", "kind": "text"}]
}
```

Alternatively use Markdown tables headed `Token | Value` and `Foreground | Background`. The token table accepts optional `Theme` and `Platform` columns. The pair table accepts `Kind`, `Theme`, and `Underlay`. For Android design tokens set the JSON `platform` to `android`, or set that value in the token table. Bare JSON size numbers use px for web, and dp for targets or sp for text on Android.

Color literals include 3-, 4-, 6-, and 8-digit hex, numeric or percentage RGB channels, HSL with percentage saturation and lightness, and optional numeric or percentage alpha. RGB and HSL accept comma or space syntax, with slash alpha in space syntax. Comma-separated RGB channels must all use the same units. The supported named colors are `black`, `white`, and `transparent`. A bare name in a pair selects a matching token first. These three names are literals inside token values. Use `var(--white)` to alias a token named `white`, or hex for an unambiguous literal in a pair.

## Read the audit

The checker reports contrast for the colour pairs it can resolve and static values for `touch-min`, CSS `min-height`, and type sizes. WCAG 2.x contrast thresholds are 4.5:1 for text and 3:1 for qualifying large text and icons. This plugin's size floors are 44 px or pt for web touch-related values, 48 dp for Android `touch-min`, and 12 px or pt for web text or 12 sp for Android text. The checker applies the thresholds before rounding the displayed values. The `touch-target` rows cover the token or declaration shown in the report. Measure both axes of the rendered hit area in a browser or on a device.

- CSS and SCSS support shared custom properties, top-level SCSS variables, common theme selectors such as `[data-theme="dark"]`, and simple `prefers-color-scheme` blocks. Shared and themed branches of a selector list are read separately. The checker reads `font-size` declarations and checks `min-height` for recognized controls such as `button`, `a`, and `[role=button]`, including simple terminal `:is()` and `:where()`. Numeric sizes require adjacent units, with unitless zero also accepted.
- Static size checks use source order for identical selectors in supported contexts, including simple `min-width` and `max-width` media features in px and `prefers-color-scheme`. Affected pairs and targets go in **Not checked** when the checker encounters priority markers, layers, nested or escaped selectors, other conditional rules, competing selectors it cannot distinguish, relevant shorthands, invalid sizes, or variable cycles. The checker discards invalid size declarations before selecting a value. A `background` shorthand leaves explicit contrast pairs unverified because the contract cannot map the shorthand to a rendered surface.
- A below-threshold size from CSS or SCSS is a **candidate**. Check that an element in use matches the selector or consumes the token. Verify its computed style before proposing a fix.
- Tailwind supports CSS `@theme` and literal `theme` and `theme.extend` objects in JSON or directly exported JS/TS object literals (`module.exports = { ... }` or `export default { ... }`). Color names are prefixed with `color-`, and named font sizes become `font-size-*`. JS/TS imports, require calls, presets, and unsupported theme structures are reported in **Not checked** when detected. Configs are read as data. Supply dependencies' token definitions in supported input files if needed.
- Android accepts explicitly passed resource XML files with colors and dimensions, including `values-night` overrides. XML uses Android alpha-first hex when alpha is present. CSS and the design document use alpha-last hex.
- In the design token model, a theme override takes precedence over a shared value. Within each scope, implementation tokens take precedence over design tokens of the same name. Pass matching implementation sources in order. A dark override also activates the shared light defaults when the contract has no light theme.

Output defaults to Markdown. Use `--format json` for automation or `--format both` for Markdown and a fenced JSON report on stdout. Exit `0` means at least one value was measured and all measured values passed. Exit `1` indicates a failed measurement or a CSS candidate. Exit `2` indicates an input error or an audit with no measurements. Review **Not checked** even when the exit code is zero. The script reports CSS and SCSS dependency directives such as `@import`, `@use`, and `@forward` as coverage gaps. Pass any required dependencies explicitly.

The checker rejects traversal, symbolic links, reparse points, and UNC paths. On Windows it checks the drive type before reading file metadata and rejects mapped network drives and unidentified volumes. On other platforms it does not identify network-mounted filesystems.

Tesselvane does not draw images or replace testing in a browser or on a device. Relative sizes, computed styles, gradients, images, dynamic theme values, and many CSS cascade effects require runtime inspection. The state checklist is a record of behavior to exercise with real content and interactions.

Run the bundled tests from the plugin directory with `python -I -B -m unittest discover -s tests`.
