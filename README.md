# Tesselvane

Tesselvane is a frontend design plugin for Claude Code. It turns a brief into a visual direction, records the design system in the project, and audits the measurable parts of that system.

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

The plugin contains skills only: Markdown instructions for the Claude Code assistant. It ships no scripts or programs. The assistant can search the selected package and read relevant project files. Direction saves `DESIGN.md`. Evolve updates that file and the implementation. States edits the implementation and can use a browser, device, or emulator to exercise the UI. Check reads token sources and computes contrast and static sizes itself, using whatever tools your Claude Code session already has. It reports findings by default and edits the design contract or implementation when the user requests fixes.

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

Check reports contrast for the colour pairs it can resolve and static values for `touch-min`, CSS `min-height`, and type sizes. WCAG 2.x contrast thresholds are 4.5:1 for text and 3:1 for qualifying large text and icons. This plugin's size floors are 44 px or pt for web touch-related values, 48 dp for Android `touch-min`, and 12 px or pt for web text or 12 sp for Android text. Thresholds apply before rounding the displayed values. Measure both axes of the rendered hit area in a browser or on a device.

- A below-threshold size from CSS or SCSS is a **candidate**. Check that an element in use matches the selector or consumes the token. Verify its computed style before proposing a fix.
- Anything that cannot be determined statically goes in **Not checked**: layered or conditional rules, shorthands, gradients, images, dynamic theme values, unresolved imports and presets.
- In the design token model, a theme override takes precedence over a shared value, and implementation tokens take precedence over design tokens of the same name.

Tesselvane does not draw images or replace testing in a browser or on a device. The state checklist is a record of behavior to exercise with real content and interactions.
