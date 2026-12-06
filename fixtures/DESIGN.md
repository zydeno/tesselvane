# Dispatch board

Records use a dense, left-aligned ledger with muted paper surfaces, tab-shaped
icons, and terse action headlines. System UI is supplied under the platform
license. Use a 12-column desktop grid, one column on mobile, a spacing scale of
4/8/16/24 px, a 4 px radius, and a single border instead of card shadows.
Transitions use 150 ms ease-out with an immediate reduced-motion variant.

## Avoid

Keep the primary action beside the record it applies to. Avoid decorative card
grids and glow behind status labels.

## Tokens

```tokens
{
  "tokens": {
    "canvas": {"value": "#ffffff", "role": "Page surface"},
    "body": {"value": "#767676", "role": "Primary record text"},
    "secondary": {"value": "#767676", "role": "Secondary label"},
    "mark": {"value": "#767676", "role": "Record icon"},
    "overlay": "hsl(0 0% 100% / 40%)",
    "scrim": "rgba(0, 0, 0, 0.9)",
    "touch-min": "44px",
    "font-size-caption": "12px"
  },
  "themes": {
    "light": {},
    "dark": {
      "canvas": "#131f27",
      "body": "#fff",
      "secondary": "#fff",
      "mark": "#fff"
    }
  },
  "pairs": [
    {"foreground": "body", "background": "canvas"},
    {"foreground": "secondary", "background": "canvas", "kind": "text"},
    {"foreground": "mark", "background": "canvas", "kind": "icon"},
    {"foreground": "overlay", "background": "scrim", "underlay": "#000", "kind": "icon", "theme": "light"}
  ]
}
```

## Decisions

- Use a ledger so people can compare records directly across rows.
