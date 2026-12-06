#!/usr/bin/env python3
"""Audit explicit contrast pairs and static UI dimensions in local token files."""

import argparse
from dataclasses import dataclass, field, replace
import colorsys
import io
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import xml.etree.ElementTree as ET


FILES = {".md", ".css", ".scss", ".json", ".xml"}
NUMBER = r"[+-]?(?:[0-9]*\.[0-9]+|[0-9]+)(?:e[+-]?[0-9]+)?"
JS_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
CSS_SPACE = " \t\r\n\f"
NAMED_COLORS = {"black": "#000", "white": "#fff", "transparent": "#0000"}
NAME = r"[\w-]+"
SCRIPT_FILES = {".js", ".cjs", ".mjs", ".ts"}
KINDS = {"text": 4.5, "normal": 4.5, "large": 3.0, "icon": 3.0, "icons": 3.0}


class InputError(ValueError):
    """The input is unsafe, malformed, or cannot be read."""


class UncertainCascade(ValueError):
    """A competing declaration prevents a reliable measurement."""


@dataclass(frozen=True)
class Token:
    value: str
    source: str
    line: int
    platform: str = "web"
    color: bool = False
    css: bool = False


@dataclass(frozen=True)
class Pair:
    foreground: str
    background: str
    kind: str
    underlay: str | None
    theme: str | None
    source: str
    line: int


@dataclass(frozen=True)
class StyleDimension:
    rule: str
    token: Token
    subject: str
    context: tuple
    selector: str
    theme: str | None
    measurable: bool
    reason: str | None


@dataclass
class RuleSizing:
    properties: dict[str, int] = field(default_factory=dict)
    min_height: StyleDimension | None = None


def windows_drive_type(root):
    import ctypes

    get_drive_type = ctypes.WinDLL("kernel32").GetDriveTypeW
    get_drive_type.argtypes = [ctypes.c_wchar_p]
    get_drive_type.restype = ctypes.c_uint
    return get_drive_type(root)


def local_file(raw):
    windows_path = PureWindowsPath(raw)
    if (
        not raw or raw.startswith(("\\", "//"))
        or (".." in windows_path.parts or ".." in Path(raw).parts)
        or (":" in raw and not re.fullmatch(r"[a-zA-Z]:[\\/][^:]+", raw))
        or any(
            part.endswith((" ", "."))
            or PureWindowsPath(part).is_reserved()
            for part in windows_path.parts if part != windows_path.anchor
        )
    ):
        raise InputError("expected an explicit local file path without traversal or device names")
    path = Path(raw).absolute()
    if path.suffix.lower() not in FILES | SCRIPT_FILES:
        raise InputError("unsupported file extension")
    if sys.platform == "win32":
        drive = PureWindowsPath(str(path))
        if not re.fullmatch(r"[a-zA-Z]:", drive.drive):
            raise InputError("expected a local Windows drive")
        kind = windows_drive_type(drive.anchor)
        if kind == 4:  # DRIVE_REMOTE
            raise InputError("Windows network drives are not allowed")
        if kind not in {2, 3, 5, 6}:  # Removable, fixed, optical, RAM disk.
            raise InputError("could not identify a local Windows drive")
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise InputError("symbolic links and reparse points are not allowed")
    if not stat.S_ISREG(info.st_mode):
        raise InputError("expected a regular file")
    return path, info


def read_input(raw):
    path, info = local_file(raw)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), encoding="utf-8-sig") as file:
        opened = os.fstat(file.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
            raise InputError("file changed while opening")
        return path.suffix.lower(), file.read()


def fraction(raw, scale, percentage=False):
    if not re.fullmatch(rf"{NUMBER}%?", raw):
        raise ValueError(f"unsupported color channel {raw!r}")
    if raw.endswith("%"):
        value = float(raw[:-1]) / 100
    elif percentage:
        raise ValueError("expected a percentage")
    else:
        value = float(raw) / scale
    if not math.isfinite(value):
        raise ValueError("nonfinite channel")
    return min(1.0, max(0.0, value))


def hue(raw):
    match = re.fullmatch(rf"({NUMBER})(deg|grad|rad|turn)?", raw)
    if not match:
        raise ValueError("unsupported hue")
    value, unit = match.groups()
    degrees = float(value) * {"deg": 1, "grad": 0.9, "rad": 180 / math.pi, "turn": 360}[unit or "deg"]
    if not math.isfinite(degrees):
        raise ValueError("nonfinite hue")
    return (degrees % 360) / 360


def parse_color(value):
    """Return straight-alpha sRGB channels in the interval [0, 1]."""
    value = value.strip(CSS_SPACE).lower()
    value = NAMED_COLORS.get(value, value)
    if re.fullmatch(r"#[0-9a-f]{3,8}", value):
        digits = value[1:]
        if len(digits) in (3, 4):
            digits = "".join(char * 2 for char in digits)
        if len(digits) in (6, 8):
            digits = digits.ljust(8, "f")
            return tuple(int(digits[index:index + 2], 16) / 255 for index in range(0, 8, 2))
    match = re.fullmatch(r"(rgba?|hsla?)\(([^()]*)\)", value, re.DOTALL)
    if match:
        function, arguments = match.groups()
        comma_syntax = "," in arguments
        if comma_syntax:
            parts = [part.strip(CSS_SPACE) for part in arguments.split(",")]
            if len(parts) == 4:
                alpha = parts.pop()
            else:
                alpha = "1"
        else:
            channels, divider, opacity = arguments.partition("/")
            parts = re.split(r"[ \t\r\n\f]+", channels.strip(CSS_SPACE))
            alpha = opacity.strip(CSS_SPACE) if divider else "1"
        if len(parts) == 3:
            if function.startswith("rgb"):
                if comma_syntax and len({part.endswith("%") for part in parts}) != 1:
                    raise ValueError("comma-separated RGB channels must use the same units")
                rgb = tuple(fraction(part, 255) for part in parts)
            else:
                angle, saturation, lightness = parts
                rgb = colorsys.hls_to_rgb(hue(angle), fraction(lightness, 100, True),
                                           fraction(saturation, 100, True))
            return (*rgb, fraction(alpha, 1))
    raise ValueError(f"unsupported color {value!r}")


def over(foreground, background):
    """Composite straight-alpha colors with the source-over operation."""
    weight = foreground[3]
    alpha = weight + background[3] * (1 - weight)
    if alpha == 0:
        return (0.0, 0.0, 0.0, 0.0)
    remaining = background[3] * (1 - weight)
    rgb = tuple((top * weight + bottom * remaining) / alpha
                for top, bottom in zip(foreground[:3], background[:3]))
    return (*rgb, alpha)


def luminance(color):
    linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
              for channel in color[:3]]
    return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(foreground, background):
    lighter, darker = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def token_name(name):
    name = name.strip().removeprefix("--").removeprefix("$")
    if name.startswith(("@color/", "@dimen/")):
        return name.split("/", 1)[1].replace("_", "-")
    return name


VAR = re.compile(rf"var\(\s*(--{NAME})\s*(?:,\s*(.*))?\)", re.I | re.S)
VAR_REFERENCE = re.compile(rf"(?<![\w-])var\(\s*(--{NAME})\s*(?=[,)])", re.I)


def parse_var(value):
    match = VAR.fullmatch(value)
    if not match:
        return None
    depth = 0
    for symbol in LEXEME.finditer(value):
        if symbol[0] == "(":
            depth += 1
        elif symbol[0] == ")":
            depth -= 1
            if depth == 0:
                return match if symbol.end() == len(value) else None
    return None


def cyclic_tokens(tokens):
    """Find strongly connected components, including edges inside var() fallbacks."""
    graph = {}
    reverse = {name: [] for name in tokens}
    for name, token in tokens.items():
        value = token.value.strip()
        references = {token_name(match[1]) for match in VAR_REFERENCE.finditer(without_strings(value))}
        if not references and value.lower() not in NAMED_COLORS and (not token.css or value.startswith("$")):
            references.add(token_name(value))
        graph[name] = references & tokens.keys()
        for reference in graph[name]:
            reverse[reference].append(name)

    finished, seen = [], set()
    for name in graph:
        if name in seen:
            continue
        seen.add(name)
        stack = [(name, iter(graph[name]))]
        while stack:
            node, edges = stack[-1]
            dependency = next(edges, None)
            if dependency is None:
                finished.append(node)
                stack.pop()
            elif dependency not in seen:
                seen.add(dependency)
                stack.append((dependency, iter(graph[dependency])))

    cycles = {}
    while finished:
        name = finished.pop()
        if name not in seen:
            continue
        component, pending = [], [name]
        seen.remove(name)
        while pending:
            node = pending.pop()
            component.append(node)
            for parent in reverse[node]:
                if parent in seen:
                    seen.remove(parent)
                    pending.append(parent)
        if len(component) > 1 or name in graph[name]:
            reason = "cyclic token reference involving " + ", ".join(sorted(component))
            cycles.update(dict.fromkeys(component, reason))
    return cycles


def resolve(raw, tokens, *, token_value=False, css=False, issues=None, cycles=None):
    issues = issues or {}
    cycles = cyclic_tokens(tokens) if cycles is None else cycles
    active = {}
    fallbacks = []
    cycle_reason = None
    while True:
        value = raw.strip()
        if token_value and value.lower() in NAMED_COLORS:
            if cycle_reason:
                raise UncertainCascade(cycle_reason)
            return value
        variable = parse_var(value)
        reference = variable[1] if variable else value
        fallback = variable[2] if variable else None
        key = token_name(reference)
        if css and not variable and not value.startswith("$"):
            if cycle_reason:
                raise UncertainCascade(cycle_reason)
            return value
        if key in issues:
            raise UncertainCascade(issues[key])
        if key in cycles or key in active:
            cycle_reason = cycles.get(key, f"cyclic token reference involving {key}")
            reason = cycle_reason
            if fallback is not None:
                raw, token_value = fallback, True
                continue
        elif key in tokens:
            if fallback is not None:
                fallbacks.append((len(active), fallback, css))
            active[key] = None
            raw, token_value, css = tokens[key].value, True, tokens[key].css
            continue
        elif fallback is not None:
            raw, token_value = fallback, True
            continue
        elif variable or value.startswith(("--", "$", "@color/", "@dimen/")):
            reason = f"unresolved token {reference}"
        else:
            if cycle_reason:
                raise UncertainCascade(cycle_reason)
            return value
        if not fallbacks:
            raise ValueError(cycle_reason or reason)
        depth, raw, css = fallbacks.pop()
        while len(active) > depth:
            active.popitem()
        token_value = True


def dimension_rule(name):
    if name == "touch-min":
        return "touch-target"
    if name in {"font-min", "font-size", "text-size"} or name.startswith(("font-size-", "text-size-")):
        return "font-size"


def color_candidate(name, value):
    return (
        bool(re.search(r"(?:^|-)colors?(?:-|$)", name))
        or bool(re.match(r"^(?:#|(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix|"
                         r"(?:repeating-)?(?:linear|radial|conic)-gradient)\()", value, re.I))
    )


class Audit:
    def __init__(self):
        self.design = {None: {}}
        self.runtime = {None: {}}
        self.pairs = []
        self.dimensions = {}
        self.style_competitors = []
        self.style_scopes = {}
        self.css_tokens = {}
        self.style_token_order = 0
        self.token_issues = {}
        self.pair_issues = {}
        self.checks = []
        self.skipped = []
        self.errors = []

    def tokens(self, theme):
        return {
            **self.design[None], **self.runtime[None],
            **self.design.get(theme, {}), **self.runtime.get(theme, {}),
        }

    def skip(self, rule, source, line, subject, theme, reason):
        self.skipped.append(dict(rule=rule, source=source, line=line, subject=subject,
                                 theme=theme, reason=reason))

    def measure(self, rule, token, subject, theme, actual, minimum, unit, *, css=False):
        status = "pass" if actual >= minimum else "candidate" if css else "fail"
        self.checks.append(dict(rule=rule, source=token.source, line=token.line, subject=subject,
                                theme=theme, actual=round(actual, 6), minimum=minimum, unit=unit,
                                status=status))

    def check_dimension(self, rule, token, name, theme, resolve_value=None, *, css=False):
        android = token.platform == "android"
        unit = ("dp" if rule == "touch-target" else "sp") if android else "px"
        allowed = {unit} if android else {"px", "pt"}
        minimum = (48 if android else 44) if rule == "touch-target" else 12
        try:
            value = (resolve_value(token.value, token_value=True, css=token.css)
                     if resolve_value else token.value)
            match = re.fullmatch(rf"({NUMBER})([a-z]+)?", value, re.I)
            if match:
                amount = float(match[1])
                suffix = match[2].lower() if match[2] else unit if amount == 0 else None
                if math.isfinite(amount) and amount >= 0 and suffix in allowed:
                    self.measure(rule, token, name, theme, amount, minimum, suffix, css=css)
                    return
            raise ValueError(f"unsupported dimension {value!r}; expected {' or '.join(sorted(allowed))}")
        except ValueError as error:
            self.skip(rule, token.source, token.line, name, theme, str(error))

    def token_context(self, theme, context=()):
        tokens = self.tokens(theme)
        issues = {}
        local = {}
        for depth in range(1, len(context) + 1):
            local.update(self.style_scopes.get(context[:depth], {}))
        tokens.update(local)
        for scope, scope_tokens in self.style_scopes.items():
            if scope == context[:len(scope)]:
                continue
            if theme and not media_overlap(scope, (f"@media (prefers-color-scheme: {theme})",)):
                continue
            for name, token in scope_tokens.items():
                if name not in tokens or token.value != tokens[name].value:
                    issues[name] = f"scoped tokens require cascade ({name} at {token.source}:{token.line})"
        for variant in (None, theme):
            for name, (token, reason) in self.token_issues.get(variant, {}).items():
                issues[name] = f"{reason} ({name} at {token.source}:{token.line})"
        if theme is not None:
            explicit = theme in self.design or any(pair.theme == theme for pair in self.pairs)
            for name in self.runtime.get(theme, {}):
                shared = self.css_tokens.get((None, name))
                themed = self.css_tokens.get((theme, name))
                if (shared and themed and shared[1].value != themed[1].value
                        and not themed_override_wins(shared, themed, theme, explicit)):
                    reason = (f"later shared declaration may override the {theme} value"
                              if shared[2] > themed[2]
                              else "shared and themed custom-property selectors require cascade inspection")
                    issues.setdefault(name, f"{reason} ({name})")
        cycles = cyclic_tokens(tokens)

        def resolve_value(raw, *, token_value=False, css=False):
            return resolve(raw, tokens, token_value=token_value, css=css, issues=issues, cycles=cycles)

        return tokens, issues, resolve_value

    def check_styles(self, themes, token_contexts):
        blockers = {}
        for declaration in self.style_competitors:
            blockers.setdefault(declaration.rule, []).append(declaration)
            if declaration.measurable:
                self.skip(declaration.rule, declaration.token.source, declaration.token.line,
                          declaration.subject, declaration.theme, declaration.reason)
        visible = []
        later = {}
        for declaration in reversed(self.dimensions.values()):
            contexts = later.setdefault((declaration.rule, declaration.selector), [])
            if not any(media_covers(context, declaration.context) for context in contexts):
                contexts.append(declaration.context)
                visible.append(declaration)
        by_rule = {}
        for declaration in visible:
            if media_overlap(declaration.context, ()):
                by_rule.setdefault(declaration.rule, []).append(declaration)
        for declaration in reversed(visible):
            context, rule = declaration.context, declaration.rule
            token = declaration.token
            if not declaration.measurable:
                continue
            if not media_overlap(context, ()):
                self.skip(rule, token.source, token.line, declaration.subject, declaration.theme,
                          "enclosing media conditions cannot overlap")
                continue
            for blocker in blockers.get(rule, ()):
                if (media_overlap(context, blocker.context)
                        and selectors_may_overlap(declaration.selector, blocker.selector)):
                    self.skip(rule, token.source, token.line, declaration.subject, declaration.theme,
                              f"{blocker.reason} competes at {blocker.token.source}:{blocker.token.line}")
                    break
            else:
                competitor = next((other for other in by_rule[rule]
                                   if other.selector != declaration.selector
                                   and other.token.value != token.value
                                   and media_overlap(context, other.context)
                                   and selectors_may_overlap(declaration.selector, other.selector)), None)
                if competitor:
                    self.skip(rule, token.source, token.line, declaration.subject, declaration.theme,
                              f"competing selectors require cascade inspection at "
                              f"{competitor.token.source}:{competitor.token.line}")
                    continue
                variants = [declaration.theme]
                if declaration.theme is None and token.value.lower().startswith(("var(", "$")):
                    variants = themes
                for variant in variants:
                    resolve_value = None
                    if token.value.lower().startswith(("var(", "$")):
                        resolve_value = (self.token_context(variant, context)[2]
                                         if self.style_scopes or variant not in token_contexts
                                         else token_contexts[variant][2])
                    self.check_dimension(rule, token, declaration.subject, variant, resolve_value, css=True)

    def run(self):
        named_themes = (self.design.keys() | self.runtime.keys()
                        | self.token_issues.keys() | self.pair_issues.keys()) - {None}
        if "dark" in named_themes:
            named_themes.add("light")
        themes = sorted(named_themes) or [None]
        token_contexts = {theme: self.token_context(theme) for theme in {None, *themes}}
        for pair in self.pairs:
            name = f"{pair.foreground} on {pair.background}"
            if pair.theme is not None and pair.theme not in themes:
                self.skip("contrast", pair.source, pair.line, name, pair.theme, "theme is not defined")
                continue
            for theme in [pair.theme] if pair.theme is not None else themes:
                resolve_value = token_contexts[theme][2]
                try:
                    pair_issue = self.pair_issues.get(None) or self.pair_issues.get(theme)
                    if pair_issue:
                        raise UncertainCascade(pair_issue)
                    foreground = parse_color(resolve_value(pair.foreground))
                    background = parse_color(resolve_value(pair.background))
                    if background[3] < 1:
                        if not pair.underlay:
                            raise ValueError("translucent background needs an opaque underlay")
                        underlay = parse_color(resolve_value(pair.underlay))
                        if underlay[3] != 1:
                            raise ValueError("underlay must be opaque")
                        background = over(background, underlay)
                    actual = contrast(over(foreground, background), background)
                    self.measure("contrast", pair, name, theme, actual, KINDS[pair.kind], "ratio")
                except ValueError as error:
                    self.skip("contrast", pair.source, pair.line, name, theme, str(error))
        if not self.pairs:
            self.skip("contrast", "", 0, "foreground/background pairs", None,
                      "no explicit pairs supplied in a design document")
        for theme in themes:
            tokens, issues, resolve_value = token_contexts[theme]
            for variant in (None, theme) if theme else (None,):
                for name, (token, _) in self.token_issues.get(variant, {}).items():
                    if name not in tokens and (rule := dimension_rule(name)):
                        self.skip(rule, token.source, token.line, name, theme, issues[name])
            for name, token in tokens.items():
                rule = dimension_rule(name)
                if rule:
                    if name in issues:
                        self.skip(rule, token.source, token.line, name, theme, issues[name])
                    else:
                        self.check_dimension(rule, token, name, theme, resolve_value,
                                             css=token.css or token.source.lower().endswith(".scss"))
                elif token.color or color_candidate(name, token.value):
                    try:
                        if name in issues:
                            raise UncertainCascade(issues[name])
                        parse_color(resolve_value(token.value, token_value=True, css=token.css))
                    except ValueError as error:
                        self.skip("color", token.source, token.line, name, theme, str(error))
        self.check_styles(themes, token_contexts)
        covered = {item["rule"] for item in self.checks + self.skipped}
        if "touch-target" in covered:
            self.skip("touch-target", "", 0, "rendered hit area", None,
                      "only touch-min tokens and supported CSS min-height declarations are "
                      "checked statically; measure both axes in a browser or on a device")
        for rule, subject in (("touch-target", "target minimum"), ("font-size", "minimum type size")):
            if rule not in covered:
                self.skip(rule, "", 0, subject, None, "no matching token or supported declaration supplied")


def strict_json(data):
    def unique_keys(items):
        result = {}
        for key, value in items:
            if key in result:
                raise InputError(f"duplicate JSON key {key!r}")
            result[key] = value
        return result

    def reject_constant(value):
        raise InputError(f"invalid JSON number {value}")

    result = json.loads(data, object_pairs_hook=unique_keys, parse_constant=reject_constant)
    pending = [result]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value)
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str) and re.search(r"[\ud800-\udfff]", value):
            raise InputError("JSON strings cannot contain unpaired Unicode surrogates")
    return result


def add_tokens(target, values, source, line, platform="web"):
    if not isinstance(values, dict):
        raise InputError("tokens must be an object")
    for raw, value in values.items():
        name = token_name(raw)
        if not re.fullmatch(NAME, name):
            raise InputError(f"invalid token name {raw!r}")
        if isinstance(value, dict):
            value = value.get("value")
        if type(value) in (int, float) and dimension_rule(name):
            unit = "px" if platform == "web" else "dp" if name == "touch-min" else "sp"
            value = f"{value}{unit}"
        if not isinstance(value, str) or not value.strip():
            raise InputError(f"{name!r} needs a string value or a numeric size")
        target[name] = Token(value.strip(), source, line, platform)


def add_pair(audit, data, source, line):
    if not isinstance(data, dict):
        raise InputError("each pair must be an object")
    foreground, background = data.get("foreground"), data.get("background")
    kind = data.get("kind", "text")
    theme, underlay = data.get("theme"), data.get("underlay")
    if not all(isinstance(item, str) and item.strip() for item in (foreground, background, kind)):
        raise InputError("pairs require foreground and background strings and a valid kind")
    kind = kind.lower()
    if kind not in KINDS:
        raise InputError(f"invalid pair kind {kind!r}")
    if any(item is not None and (not isinstance(item, str) or not item.strip()) for item in (theme, underlay)):
        raise InputError("pair theme and underlay must be nonempty strings when supplied")
    audit.pairs.append(Pair(foreground, background, kind, underlay, theme, source, line))


def add_design(audit, data, source, line):
    if not isinstance(data, dict):
        raise InputError("tokens JSON must be an object")
    platform = data.get("platform", "web")
    if platform not in ("web", "android"):
        raise InputError("platform must be web or android")
    values = data.get("tokens", {})
    add_tokens(audit.design[None], values, source, line, platform)
    themes, pairs = data.get("themes", {}), data.get("pairs", [])
    if not isinstance(themes, dict) or not isinstance(pairs, list):
        raise InputError("themes must be an object and pairs must be an array")
    for theme, tokens in themes.items():
        if not re.fullmatch(NAME, theme):
            raise InputError(f"invalid theme name {theme!r}")
        add_tokens(audit.design.setdefault(theme, {}), tokens, source, line, platform)
    for pair in pairs:
        add_pair(audit, pair, source, line)


def markdown_rows(data):
    headers = None
    for line, text in enumerate(data.splitlines(), 1):
        if not text.lstrip().startswith("|"):
            headers = None
            continue
        cells = [cell.strip().strip(chr(96)).strip() for cell in text.strip().strip("|").split("|")]
        columns = [cell.lower() for cell in cells]
        if {"token", "value"} <= set(columns) or {"foreground", "background"} <= set(columns):
            headers = columns
        elif headers and not all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            if len(cells) != len(headers):
                raise InputError(f"unexpected column count at line {line}")
            yield line, dict(zip(headers, cells))


def read_design(audit, data, source):
    fence = chr(96) * 3
    block = re.compile(rf"^ {{0,3}}{fence}tokens[ \t]*\r?\n(.*?)^ {{0,3}}{fence}[ \t]*$", re.M | re.S)
    matches = list(block.finditer(data))
    if len(matches) != len(re.findall(rf"^ {{0,3}}{fence}tokens[ \t]*$", data, re.M)):
        raise InputError("unclosed tokens fence")
    if matches:
        for match in matches:
            line = data.count("\n", 0, match.start()) + 1
            add_design(audit, strict_json(match[1]), source, line)
        return
    found = False
    for line, row in markdown_rows(data):
        found = True
        theme = row.get("theme") or None
        platform = row.get("platform") or "web"
        if platform not in ("web", "android"):
            raise InputError(f"invalid platform at line {line}")
        if "token" in row:
            add_tokens(audit.design.setdefault(theme, {}), {row["token"]: row["value"]},
                       source, line, platform)
        else:
            pair = {key: value for key, value in row.items() if value}
            add_pair(audit, pair, source, line)
    if not found:
        raise InputError("no tokens JSON block or recognized token or pair table")


QUOTED = r'"(?:\\.|[^"\\])*"' + "|" + r"'(?:\\.|[^'\\])*'"
JS_TEMPLATE = r"\x60(?:\\.|[^\x60\\])*\x60"
CSS_ESCAPE = r"\\(?:[0-9a-fA-F]{1,6}(?:\r\n|[ \t\r\n\f])?|[^\r\n\f])"
CSS_DECLARATION = re.compile(rf"\s*((?:[\w$-]|{CSS_ESCAPE})+)\s*:", re.S)
LEXEME = re.compile(rf"{QUOTED}|{CSS_ESCAPE}|[!();{{}}\[\]]", re.S)
SELECTOR_LEXEME = re.compile(rf"{QUOTED}|{CSS_ESCAPE}|[(),\[\]]|[\s>+~]+", re.S)
THEME_ATTR = re.compile(r"""\[data-(?:theme|color-scheme)\s*=\s*(['"]?)([-\w]+)\1\s*\]""", re.I)
THEME_CLASS = re.compile(r"\.(light|dark)(?![\w-])", re.I)
THEME_MEDIA = re.compile(r"@media\s*\(\s*prefers-color-scheme\s*:\s*(light|dark)\s*\)", re.I)
MEDIA_FEATURE = re.compile(r"@media\s*\(\s*([a-z][a-z-]*)\s*:\s*([a-z0-9.+%-]+)\s*\)", re.I)
MEDIA_WIDTH = re.compile(rf"@media \((min|max)-width: ({NUMBER})px\)")
CONTROL_ROLE = re.compile(r"""(?i)\[role\s*=\s*['"]?button['"]?(?:\s+[is])?\s*\]""")


def remove_comments(data, line_comments=False, *, script=False):
    comments = r"/\*.*?\*/"
    if line_comments:
        comments += r"|(?<![:\w])//[^\r\n]*"
    quoted = f"{QUOTED}|{JS_TEMPLATE}" if script else f"{QUOTED}|{CSS_ESCAPE}"
    pattern = re.compile(rf"{quoted}|{comments}", re.S)
    return pattern.sub(lambda match: re.sub(r"[^\r\n]", " ", match[0])
                       if match[0].startswith("/") else match[0], data)


def css_statements(data):
    """Split CSS at structural delimiters while keeping strings and functions intact."""
    cursor, depth, line = 0, 0, 1
    value_blocks = 0
    for match in LEXEME.finditer(data):
        symbol = match[0]
        if symbol in {"(", "["}:
            depth += 1
        elif symbol in {")", "]"}:
            depth = max(0, depth - 1)
        if depth == 0 and symbol == "{":
            declaration = CSS_DECLARATION.match(data, cursor, match.start())
            if value_blocks or (declaration and unescape_css_identifier(declaration[1]).startswith("--")):
                value_blocks += 1
                continue
        if depth == 0 and symbol == "}" and value_blocks:
            value_blocks -= 1
            continue
        if depth == 0 and value_blocks == 0 and symbol in {"{", ";", "}"}:
            raw = data[cursor:match.start()]
            leading = raw[:len(raw) - len(raw.lstrip())]
            yield raw.strip(), symbol, line + leading.count("\n")
            line += raw.count("\n")
            cursor = match.end()
    tail = data[cursor:]
    if tail.strip():
        yield tail.strip(), ";", line + tail[:len(tail) - len(tail.lstrip())].count("\n")


def css_theme(selector):
    media = THEME_MEDIA.fullmatch(selector)
    if media:
        return media[1].lower()
    if selector.startswith("@"):
        return None
    attribute = THEME_ATTR.search(selector)
    named = THEME_CLASS.search(selector)
    if attribute:
        return attribute[2]
    if named:
        return named[1].lower()


def selector_parts(selector, separators):
    """Split at top-level commas or combinators, preserving selector arguments."""
    cursor, depth = 0, 0
    for match in SELECTOR_LEXEME.finditer(selector):
        symbol = match[0]
        if symbol in {"(", "["}:
            depth += 1
        elif symbol in {")", "]"}:
            depth = max(0, depth - 1)
        elif depth == 0 and separators.fullmatch(symbol):
            yield selector[cursor:match.start()].strip()
            cursor = match.end()
    yield selector[cursor:].strip()


SELECTOR_LIST = re.compile(",")
COMBINATOR = re.compile(r"[\s>+~]+")


def global_themes(selectors):
    branches = None
    media_themes = set()
    for selector in selectors:
        if THEME_MEDIA.fullmatch(selector):
            media_themes.add(css_theme(selector))
        elif re.fullmatch(r"@(?:layer|theme)(?:\s+[^{}]+)?", selector, re.I):
            continue
        elif selector.startswith("@") or branches is not None:
            return {}, True
        else:
            branches = list(selector_parts(selector, SELECTOR_LIST))
    themes = {}
    ambiguous = False
    for branch in branches if branches is not None else [""]:
        root = THEME_CLASS.sub("", THEME_ATTR.sub("", branch))
        constraints = media_themes | {match[2] for match in THEME_ATTR.finditer(branch)}
        constraints.update(match[1].lower() for match in THEME_CLASS.finditer(branch))
        if (root in {"", ":root", "html", "body", ":host"} and len(constraints) <= 1
                and (branch or branches is None)):
            themes.setdefault(next(iter(constraints), None), []).append(branch)
        else:
            ambiguous = True
    return themes, ambiguous


def themed_override_wins(shared, themed, theme, explicit):
    """Prove precedence for the supported root and exact theme selectors."""
    _, _, shared_order, shared_branches = shared
    context, _, themed_order, themed_branches = themed
    if len(shared_branches) != 1 or len(themed_branches) != 1:
        return False
    base, override = shared_branches[0], themed_branches[0]
    later = themed_order > shared_order
    if base == override:
        return later
    if base == "html" and override == ":root":
        return True
    if any(THEME_MEDIA.fullmatch(frame) for frame in context):
        return False

    match = re.fullmatch(r"(:root|html|body)?(.+)", override)
    if not match:
        return False
    element, qualifier = match.groups()
    attribute = THEME_ATTR.fullmatch(qualifier)
    named_class = THEME_CLASS.fullmatch(qualifier)
    if not ((attribute and attribute[2] == theme and (explicit or element is None))
            or (explicit and named_class and named_class[1] == theme)):
        return False
    if base == "body":
        return element == "body"
    if base not in {"html", ":root"}:
        return False
    # A descendant's own value wins over inheritance. On the root itself the
    # exact qualifier ties :root only when it has no additional selector.
    return base == "html" or element is not None or later


def control_selector(selector):
    """Recognize controls in the subject compound, including simple :is/:where."""
    ambiguous = False
    for branch in selector_parts(selector, SELECTOR_LIST):
        leaf = list(selector_parts(branch, COMBINATOR))[-1]
        plain = re.sub(r":[\w-]+\([^()]*\)", "", leaf)
        if CONTROL_ROLE.search(plain) or re.match(r"^(?:button|a)(?![\w-])", leaf, re.I):
            return True
        function = re.fullmatch(r":(?:is|where)\(([^()]*)\)", leaf, re.I)
        if function:
            if control_selector(function[1]):
                return True
        elif re.search(r":(?:is|where)\(", leaf, re.I):
            ambiguous = True
    return None if ambiguous else False


def style_context(selectors):
    context = []
    for selector in selectors:
        feature = MEDIA_FEATURE.fullmatch(selector)
        if feature:
            name, value = feature.groups()
            selector = f"@media ({name.lower()}: {value.lower()})"
        context.append(selector)
    return tuple(context)


def media_bounds(context):
    schemes = set()
    lower, upper = 0, math.inf
    for frame in context:
        if scheme := THEME_MEDIA.fullmatch(frame):
            schemes.add(scheme[1].lower())
        if width := MEDIA_WIDTH.fullmatch(frame):
            value = float(width[2])
            if width[1] == "min":
                lower = max(lower, value)
            else:
                upper = min(upper, value)
    return schemes, lower, upper


def media_overlap(left, right):
    schemes, lower, upper = media_bounds((*left, *right))
    return len(schemes) <= 1 and lower <= upper


def media_covers(later, earlier):
    # Other selectors are compared separately. Selectors' named themes still
    # belong to their exact selector, while these bounds describe only @media.
    schemes, lower, upper = media_bounds(later)
    earlier_schemes, earlier_lower, earlier_upper = media_bounds(earlier)
    return schemes <= earlier_schemes and lower <= earlier_lower and earlier_upper <= upper


def selectors_may_overlap(left, right):
    def element_types(selector):
        if not selector or "\\" in selector:
            return set()
        names = set()
        for branch in selector_parts(selector, SELECTOR_LIST):
            leaf = list(selector_parts(branch, COMBINATOR))[-1]
            match = re.match(r"^([a-z][\w-]*)(?=[.#\[:]|$)", leaf, re.I)
            if match:
                names.add(match[1].lower())
                continue
            function = re.fullmatch(r":(?:is|where)\(([^()]*)\)", leaf, re.I)
            types = element_types(function[1]) if function else set()
            if not types:
                return set()
            names.update(types)
        return names

    left_types, right_types = element_types(left), element_types(right)
    return not left_types or not right_types or bool(left_types & right_types)


def cascade_reason(context):
    selectors = [frame for frame in context if not frame.startswith("@")]
    for frame in context:
        if frame.startswith("@") and not (re.fullmatch(r"@theme", frame, re.I)
                                          or THEME_MEDIA.fullmatch(frame) or MEDIA_WIDTH.fullmatch(frame)):
            name = re.match(r"@[\w-]*", frame.lower())[0]
            if name == "@layer":
                return "@layer order requires cascade inspection"
            return f"{name} requires evaluation or preprocessing"
    if len(selectors) > 1 or any("&" in without_strings(frame) for frame in selectors):
        return "nested CSS requires selector expansion"
    if any("\\" in without_strings(frame) for frame in selectors):
        return "escaped selector requires CSS selector parsing"


def without_strings(css):
    return re.sub(QUOTED, '""', css, flags=re.S)


def has_top_level_bang(value):
    depth = 0
    for symbol in LEXEME.findall(value):
        if symbol in {"(", "[", "{"}:
            depth += 1
        elif symbol in {")", "]", "}"}:
            depth = max(0, depth - 1)
        elif symbol == "!" and depth == 0:
            return True
    return False


def unescape_css_identifier(identifier):
    def decode(match):
        escaped = match[0][1:]
        if re.fullmatch(r"[a-fA-F0-9]{1,6}", escaped.rstrip(CSS_SPACE)):
            code = int(escaped, 16)
            return chr(code) if 0 < code <= 0x10ffff and not 0xd800 <= code <= 0xdfff else "\ufffd"
        return escaped

    return re.sub(CSS_ESCAPE, decode, identifier)


DIMENSION_KEYWORDS = {
    "font-size": set("xx-small x-small small medium large x-large xx-large xxx-large smaller larger math".split()),
    "min-height": set("auto min-content max-content fit-content stretch contain".split()),
}
LENGTH_UNITS = set(("px pt pc in cm mm q em rem ex rex ch rch cap rcap ic ric lh rlh "
                    "vw vh vi vb vmin vmax svw svh svi svb svmin svmax lvw lvh lvi lvb lvmin lvmax "
                    "dvw dvh dvi dvb dvmin dvmax cqw cqh cqi cqb cqmin cqmax %").split())
PHYSICAL_SIDES = {"top", "right", "bottom", "left"}
LOGICAL_SIDES = {"block", "block-start", "block-end", "inline", "inline-start", "inline-end"}
SIZING_PROPERTY_GROUPS = (
    ({f"{bound}{axis}" for bound in ("", "min-", "max-") for axis in ("height", "width")},
     {f"{bound}{axis}-size" for bound in ("", "min-", "max-") for axis in ("block", "inline")}),
    *(({family} | {f"{family}-{side}" for side in PHYSICAL_SIDES},
       {f"{family}-{side}" for side in LOGICAL_SIDES})
      for family in ("padding", "margin")),
    ({"inset"} | PHYSICAL_SIDES, {f"inset-{side}" for side in LOGICAL_SIDES}),
    ({"border", "border-width"} | {f"border-{side}{suffix}" for side in PHYSICAL_SIDES
                                  for suffix in ("", "-width")},
     {f"border-{side}{suffix}" for side in LOGICAL_SIDES for suffix in ("", "-width")}),
)
SIZING_PROPERTIES = set().union(*(names for group in SIZING_PROPERTY_GROUPS for names in group))


def invalid_dimension(key, value):
    """Reject values outside the size grammar before considering source order."""
    if value.startswith(("$", "#{")) or "(" in value or "\\" in value:
        return False  # A function or preprocessor expression needs runtime validation.
    if value.lower() in DIMENSION_KEYWORDS[key] | {"initial", "inherit", "unset", "revert", "revert-layer"}:
        return False
    match = re.fullmatch(rf"({NUMBER})([a-z]+|%)?", value, re.I)
    if match:
        number = float(match[1])
        return number < 0 or (match[2] is None and number != 0) or (
            match[2] is not None and match[2].lower() not in LENGTH_UNITS
        )
    return True


def read_styles(audit, data, source, scss=False):
    frames = []
    sizing = []
    for statement, delimiter, line in css_statements(remove_comments(data, scss)):
        if delimiter == "{":
            if registration := re.fullmatch(rf"@property\s+(--(?:[\w-]|{CSS_ESCAPE})+)", statement, re.I):
                name = token_name(unescape_css_identifier(registration[1]))
                audit.token_issues.setdefault(None, {})[name] = (
                    Token("", source, line), "@property registration requires CSS evaluation"
                )
            frames.append(statement)
            sizing.append(RuleSizing())
            continue
        if statement:
            directive = re.match(r"@(?:import|use|forward|config|reference)\b", statement, re.I)
            if directive:
                audit.skip("stylesheet", source, line, directive[0], None,
                           "referenced files must be passed explicitly")
            else:
                declaration = CSS_DECLARATION.match(statement)
                if declaration:
                    key = unescape_css_identifier(declaration[1])
                    dimension = read_declaration(audit, tuple(frames), key, statement[declaration.end():],
                                                 source, line, scss)
                    if sizing and key.lower() in SIZING_PROPERTIES:
                        sizing[-1].properties[key.lower()] = line
                        if dimension is not None:
                            sizing[-1].min_height = dimension
        if delimiter == "}":
            if not frames:
                raise InputError(f"unmatched closing brace at line {line}")
            check_mixed_sizing(audit, frames, source, sizing.pop())
            frames.pop()
    if frames:
        raise InputError("unclosed stylesheet block")


def style_subject(selectors, default):
    rules = [frame for frame in selectors if not frame.startswith("@")]
    conditions = [frame for frame in selectors if frame.startswith("@")]
    return " in ".join([" / ".join(rules) or default, *conditions])


def check_mixed_sizing(audit, selectors, source, sizing):
    if len(sizing.properties) < 2 or all(frame.startswith("@") for frame in selectors):
        return
    for physical, logical in SIZING_PROPERTY_GROUPS:
        physical_key = next((key for key in sizing.properties if key in physical), None)
        logical_key = next((key for key in sizing.properties if key in logical), None)
        if not (physical_key and logical_key):
            continue
        theme = next((name for name in map(css_theme, reversed(selectors)) if name), None)
        audit.skip("touch-target", source, sizing.properties[logical_key],
                   style_subject(selectors, physical_key), theme,
                   f"{physical_key} and {logical_key} may affect the same axis; writing-mode is unknown")
        if sizing.min_height is not None:
            identity = (sizing.min_height.context, "touch-target")
            if audit.dimensions.get(identity) is sizing.min_height:
                audit.dimensions[identity] = replace(sizing.min_height, measurable=False)
        break


def read_declaration(audit, selectors, key, value, source, line, scss):
    property_name = key.lower()
    custom = key.startswith(("--", "$"))
    if not custom and property_name not in {"font", "font-size", "min-height", "background",
                                            "background-color", "color", "all"}:
        return
    theme = next((name for name in map(css_theme, reversed(selectors)) if name), None)
    context = style_context(selectors)
    reason = cascade_reason(context)
    value = value.strip(CSS_SPACE)
    if re.search(r"!\s*important$", value, re.I):
        reason = reason or "!important priority requires cascade inspection"
        value = re.sub(r"\s*!\s*important$", "", value, flags=re.I)
    if scss and key.startswith("$"):
        value = re.sub(r"\s*!\s*default$", "", value, flags=re.I)
    if "\\" in without_strings(value):
        reason = reason or "escaped value requires CSS syntax evaluation"
    token = Token(value, source, line, css=not key.startswith("$"))
    if custom:
        if key.startswith("--") and has_top_level_bang(value):
            reason = reason or "invalid custom-property value discarded before cascade"
        read_style_token(audit, key, token, selectors, context, theme, reason)
        return
    if property_name in {"background", "all"} or (property_name in {"background-color", "color"} and reason):
        issue = reason or f"{property_name} shorthand requires rendered color and background inspection"
        schemes, lower, upper = media_bounds(context)
        if len(schemes) <= 1 and lower <= upper:
            audit.pair_issues[next(iter(schemes), None)] = f"{issue} ({source}:{line})"
    if property_name in {"background", "background-color", "color"}:
        return
    rule_selectors = [frame for frame in selectors if not frame.startswith("@")]
    if not rule_selectors and not reason:
        return
    selector = rule_selectors[-1] if rule_selectors else ""
    subject = style_subject(selectors, key)
    control = control_selector(selector)
    if len(rule_selectors) > 1:
        # A nested rule can target its parent, a descendant, or another element.
        selector = ""
    keys = ("font-size", "min-height") if property_name == "all" else (
        "font-size" if property_name == "font" else property_name,
    )
    for size_key in keys:
        size_reason = reason
        if property_name in {"font", "all"}:
            size_reason = size_reason or f"{property_name} shorthand can replace {size_key}"
        elif invalid_dimension(size_key, value):
            size_reason = size_reason or f"invalid {size_key} declaration {value!r} discarded before cascade"
        rule = "font-size" if size_key == "font-size" else "touch-target"
        measurable = rule == "font-size" or bool(control)
        if control is None and rule == "touch-target" and not size_reason:
            size_reason = "cannot identify the control in this selector"
            measurable = True
        if size_reason and (reason or property_name in {"font", "all"}):
            measurable = measurable or rule == "touch-target"
        declaration = StyleDimension(rule, token, subject, context, selector, theme, measurable, size_reason)
        if size_reason:
            audit.style_competitors.append(declaration)
        else:
            identity = (context, rule)
            audit.dimensions.pop(identity, None)
            audit.dimensions[identity] = declaration
            if size_key == "min-height":
                return declaration


def read_style_token(audit, key, token, selectors, context, theme, reason):
    name = token_name(key)
    names = [name]
    if any(re.match(r"@theme\b", selector, re.I) for selector in selectors):
        if name.startswith("text-") and "--" not in name:
            name = "font-size-" + name.removeprefix("text-")
            names.insert(0, name)
    themes, scoped = global_themes(selectors)
    if token.value.lower() in {"initial", "inherit", "unset", "revert", "revert-layer"}:
        reason = reason or f"{token.value} needs CSS-wide keyword evaluation"
    if reason:
        for variant in themes or {None}:
            issues = audit.token_issues.setdefault(variant, {})
            for alias in names:
                issues[alias] = (token, reason)
        audit.skip(dimension_rule(name) or "color", token.source, token.line, key, theme, reason)
        return
    audit.style_token_order += 1
    for variant in themes:
        tokens = audit.runtime.setdefault(variant, {})
        for alias in names:
            identity = (variant, alias)
            previous = audit.css_tokens.get(identity)
            if previous and previous[0] != context and previous[1].value != token.value:
                audit.token_issues.setdefault(variant, {})[alias] = (
                    token, "competing custom-property selectors require cascade inspection"
                )
            audit.css_tokens[identity] = (context, token, audit.style_token_order, themes[variant])
            tokens[alias] = token
    if scoped and selectors:
        local = audit.style_scopes.setdefault(context, {})
        local.update(dict.fromkeys(names, token))
        rule = dimension_rule(name)
        selector = next((part for part in reversed(selectors) if not part.startswith("@")), "")
        if rule or color_candidate(name, token.value) or len(list(selector_parts(selector, SELECTOR_LIST))) > 1:
            audit.skip(rule or "color", token.source, token.line, key, theme,
                       "scoped tokens require cascade or preprocessing")


def read_android(audit, data, source):
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", data, re.I):
        raise InputError("XML document types and entities are not supported")
    root = ET.fromstring(data)
    if root.tag != "resources":
        raise InputError("expected an Android resources XML file")
    night = any(re.fullmatch(r"values(?:-[\w]+)*-night(?:-[\w]+)*", part)
                for part in PureWindowsPath(source).parts)
    theme = "dark" if night else None
    tokens = audit.runtime.setdefault(theme, {})
    for element in root:
        kind = element.get("type") if element.tag == "item" else element.tag
        if kind not in {"color", "dimen"}:
            continue
        name = element.get("name", "").replace("_", "-")
        if not re.fullmatch(NAME, name):
            raise InputError("Android color and dimen resources require valid names")
        value = (element.text or "").strip()
        if kind == "color":
            if re.fullmatch(r"#(?:[0-9a-f]{4}|[0-9a-f]{8})", value, re.I):
                width = (len(value) - 1) // 4
                value = "#" + value[width + 1:] + value[1:width + 1]
            if len(element):
                value = f"<{element[0].tag}>"
        tokens[name] = Token(value, source, 0, "android", kind == "color")


def tailwind_theme(audit, config, source):
    def color_tokens(colors, prefix="color"):
        for key, value in colors.items():
            name = prefix if key == "DEFAULT" and prefix != "color" else f"{prefix}-{key}"
            if isinstance(value, dict):
                yield from color_tokens(value, name)
            else:
                yield name, value

    def add_group(group, tokens):
        colors, fonts = group.get("colors", {}), group.get("fontSize", {})
        if not isinstance(colors, dict) or not isinstance(fonts, dict):
            raise InputError("Tailwind colors and fontSize must be literal objects")
        values = dict(color_tokens(colors))
        for name, value in fonts.items():
            values[f"font-size-{name}"] = value[0] if isinstance(value, list) and value else value
        if "touch-min" in group:
            values["touch-min"] = group["touch-min"]
        supported = {}
        for name, value in values.items():
            if isinstance(value, str) or (type(value) in (int, float) and dimension_rule(name)):
                supported[name] = value
            else:
                audit.skip(dimension_rule(name) or "color", source, 0, name, None,
                           "expected a static Tailwind token value")
        add_tokens(tokens, supported, source, 0)

    if not isinstance(config, dict):
        raise InputError("expected a Tailwind theme object")
    theme = config.get("theme", config)
    if not isinstance(theme, dict) or not isinstance(theme.get("extend", {}), dict):
        raise InputError("Tailwind theme and extend must be literal objects")
    tokens = {}
    add_group(theme, tokens)
    add_group(theme.get("extend", {}), tokens)
    audit.runtime[None].update(tokens)


JS_TOKEN = re.compile(rf"{QUOTED}|{JS_TEMPLATE}|{JS_NUMBER}|[a-zA-Z_$][\w$-]*|[^\s]", re.S)


def js_top_level(parts):
    """Yield token indices outside nested objects, arrays, and calls."""
    closing = {"{": "}", "[": "]", "(": ")"}
    stack = []
    for index, part in enumerate(parts):
        if part in closing:
            if not stack:
                yield index
            stack.append(closing[part])
        elif part in closing.values():
            if not stack or part != stack.pop():
                raise ValueError("unbalanced config delimiters")
            if not stack:
                yield index
        elif not stack:
            yield index
    if stack:
        raise ValueError("unbalanced config delimiters")


def read_tailwind_script(audit, data, source):
    """Read a literal theme object without importing or executing a config."""
    parts = JS_TOKEN.findall(remove_comments(data, line_comments=True, script=True))
    if any((part == "import" and parts[index + 1:index + 2] not in ([":"], ["."]))
           or (part == "require" and parts[index + 1:index + 2] == ["("])
           for index, part in enumerate(parts)):
        audit.skip("tailwind", source, 0, "imports", None,
                   "JavaScript and TypeScript imports and require calls are not followed")

    def read_literal(index):
        item = parts[index]
        if item in {"{", "["}:
            close = "}" if item == "{" else "]"
            values = {} if item == "{" else []
            index += 1
            while parts[index] != close:
                if isinstance(values, dict):
                    key = parts[index]
                    if not (key.startswith(("'", '"')) or re.fullmatch(r"[\w$-]+", key)):
                        raise ValueError("computed or spread keys are not supported")
                    if parts[index + 1] != ":":
                        raise ValueError("expected a literal key and value")
                    value, index = read_literal(index + 2)
                    values[key.strip("'\"")] = value
                else:
                    value, index = read_literal(index)
                    values.append(value)
                if parts[index] == ",":
                    index += 1
                elif parts[index] != close:
                    raise ValueError("expected a literal value")
            return values, index + 1
        if item.startswith(("'", '"')) and "\\" not in item:
            return item[1:-1], index + 1
        if re.fullmatch(JS_NUMBER, item):
            return float(item), index + 1
        if item in {"true", "false", "null"}:
            return {"true": True, "false": False, "null": None}[item], index + 1
        raise ValueError("computed, imported, or escaped theme values are not supported")

    try:
        top_level = list(js_top_level(parts))
        exports = []
        for index in top_level:
            if parts[index:index + 2] == ["export", "default"]:
                exports.append(index + 2)
            if (parts[index:index + 4] == ["module", ".", "exports", "="]
                    and (index == 0 or parts[index - 1] != ".")):
                exports.append(index + 4)
        if len(exports) != 1 or parts[exports[0]:exports[0] + 1] != ["{"]:
            raise ValueError("expected one directly exported object literal")
        opening = exports[0]
        closing = top_level[top_level.index(opening) + 1]
        tail = parts[closing + 1:closing + 2]
        if tail and tail[0] not in {";", "satisfies", "as"}:
            raise ValueError("exported object is followed by an unsupported expression")
        members = parts[opening + 1:closing]
        starts = [0] + [index + 1 for index in js_top_level(members) if members[index] == ","]
        theme_fields = []
        for offset in starts:
            field = members[offset:offset + 2]
            if not field:
                continue
            if len(field) != 2 or field[1] != ":":
                raise ValueError("expected explicit exported property names and values")
            key = field[0].strip("'\"")
            if "\\" in key:
                raise ValueError("escaped property names are not supported")
            if key == "theme":
                theme_fields.append(opening + 1 + offset + 2)
            if key == "presets":
                audit.skip("tailwind", source, 0, "presets", None, "Tailwind presets are not applied")
        if len(theme_fields) != 1 or parts[theme_fields[0]] != "{":
            raise ValueError("expected one literal theme property on the exported object")
        theme, end = read_literal(theme_fields[0])
        if end != closing and parts[end] != ",":
            raise ValueError("expected a literal theme value")
        tailwind_theme(audit, {"theme": theme}, source)
    except (ValueError, IndexError, RecursionError) as error:
        audit.skip("tailwind", source, 0, "theme", None, f"cannot read literal theme ({error})")


def markdown(report):
    def row(*values):
        return "| " + " | ".join(str(value).replace("|", "&#124;").replace("\n", " ")
                                 for value in values) + " |"

    def location(item):
        return f"{item['source']}:{item['line']}" if item["line"] else item["source"] or "—"

    lines = ["# Tesselvane token report", "",
             f"Passed {report['passed']} | Failed {report['failed']} | Candidates {report['candidates']} | "
             f"Not checked {len(report['not_checked'])} | Input errors {len(report['errors'])}"]
    if report["candidates"]:
        lines += ["", report["candidate_guidance"]]
    if report["checks"]:
        lines += ["", row("Result", "Rule", "Subject", "Theme", "Measured", "Minimum", "Source"),
                  row("---", "---", "---", "---", "---", "---", "---")]
        for item in report["checks"]:
            lines.append(row(item["status"], item["rule"], item["subject"], item["theme"] or "base",
                             f"{item['actual']:.3f} {item['unit']}", item["minimum"], location(item)))
    if report["not_checked"]:
        lines += ["", "## Not checked", "", row("Rule", "Subject", "Theme", "Reason", "Source"),
                  row("---", "---", "---", "---", "---")]
        for item in report["not_checked"]:
            lines.append(row(item["rule"], item["subject"], item["theme"] or "base",
                             item["reason"], location(item)))
    if report["errors"]:
        lines += ["", "## Input errors", ""]
        lines.extend(f"- {item['source']}: {item['reason']}" for item in report["errors"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("markdown", "json", "both"), default="markdown",
                        help="report format (default: markdown)")
    parser.add_argument("paths", nargs="+", help="explicit local input files")
    args = parser.parse_args(argv)
    audit = Audit()
    for source in args.paths:
        try:
            suffix, data = read_input(source)
            if suffix == ".md":
                read_design(audit, data, source)
            elif suffix in {".css", ".scss"}:
                read_styles(audit, data, source, suffix == ".scss")
            elif suffix == ".xml":
                read_android(audit, data, source)
            elif suffix == ".json":
                tailwind_theme(audit, strict_json(data), source)
            else:
                read_tailwind_script(audit, data, source)
        except (ValueError, OSError, ET.ParseError, RecursionError) as error:
            audit.errors.append(dict(source=source, reason=str(error)))
    if not audit.errors:
        audit.run()
    failed = sum(item["status"] == "fail" for item in audit.checks)
    candidates = sum(item["status"] == "candidate" for item in audit.checks)
    exit_code = 2 if audit.errors or not audit.checks else 1 if failed or candidates else 0
    report = dict(exit_code=exit_code, passed=len(audit.checks) - failed - candidates,
                  failed=failed, candidates=candidates,
                  checks=audit.checks, not_checked=audit.skipped, errors=audit.errors)
    if candidates:
        report["candidate_guidance"] = (
            "Verify that each CSS candidate matches an element in use or a token it uses, "
            "and check its computed style."
        )
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    if args.format in {"markdown", "both"}:
        print(markdown(report))
    if args.format in {"json", "both"}:
        if args.format == "both":
            print("\n" + chr(96) * 3 + "json")
        print(json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False))
        if args.format == "both":
            print(chr(96) * 3)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
