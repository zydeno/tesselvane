import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import tokens_check as checker


def run_css(css, design=None):
    paths = ["tokens.css"]
    inputs = [(".css", css)]
    if design is not None:
        paths.insert(0, "DESIGN.md")
        inputs.insert(0, (".md", "```tokens\n" + json.dumps(design) + "\n```\n"))
    output = io.StringIO()
    with patch.object(checker, "read_input", side_effect=inputs), contextlib.redirect_stdout(output):
        code = checker.main(["--format", "json", *paths])
    return code, json.loads(output.getvalue())


def run_theme(css, *, pair_theme=None, themes=None):
    pair = {"foreground": "ink", "background": "#000"}
    if pair_theme is not None:
        pair["theme"] = pair_theme
    design = {"pairs": [pair]}
    if themes is not None:
        design["themes"] = themes
    return run_css(css, design)


def run_encoded(css, encoding, output_format):
    child = r"""
import os
import sys
from unittest.mock import patch

# Isolated Python ignores PYTHONIOENCODING at startup, so apply it to the pipe explicitly.
sys.stdout.reconfigure(encoding=os.environ['PYTHONIOENCODING'], errors='strict')
sys.path.insert(0, sys.argv[1])
import tokens_check as checker

with patch.object(checker, 'read_input', return_value=('.css', sys.stdin.buffer.read().decode('utf-8'))):
    sys.exit(checker.main(['--format', sys.argv[2], 'tokens.css']))
"""
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", child, str(SCRIPTS), output_format],
        input=css.encode("utf-8"), capture_output=True, timeout=15,
        env={**os.environ, "PYTHONIOENCODING": encoding},
    )


class Review3Tests(unittest.TestCase):
    def assert_contrast(self, report, expected):
        self.assertEqual(report["errors"], [])
        self.assertEqual([(item["theme"], item["actual"]) for item in report["checks"]
                          if item["rule"] == "contrast"], expected)

    def assert_dark_cascade_gap(self, report):
        gaps = [item["reason"] for item in report["not_checked"]
                if item["rule"] == "contrast" and item["theme"] == "dark"]
        self.assertEqual(len(gaps), 1)
        self.assertIn("cascade inspection", gaps[0])

    def assert_sizing_gap(self, report, subject, *properties):
        self.assertEqual(report["errors"], [])
        self.assertFalse(any(item["subject"] == subject and item["rule"] == "touch-target"
                             for item in report["checks"]))
        gaps = [item["reason"] for item in report["not_checked"]
                if item["subject"] == subject and item["rule"] == "touch-target"]
        self.assertEqual(len(gaps), 1)
        for value in ("writing-mode", *properties):
            self.assertIn(value, gaps[0])

    def test_n17_dark_media_html_cannot_override_root_by_source_order(self):
        code, report = run_theme(":root{--ink:#000}@media(prefers-color-scheme:dark){html{--ink:#fff}}",
                                 pair_theme="dark")
        self.assertEqual(code, 2)
        self.assert_contrast(report, [])
        self.assert_dark_cascade_gap(report)

    def test_explicit_dark_theme_accepts_an_exact_root_attribute(self):
        _, report = run_theme(':root[data-theme="dark"]{--ink:#fff}:root{--ink:#000}', pair_theme="dark")
        self.assert_contrast(report, [("dark", 21.0)])

    def test_media_root_outranks_later_shared_html(self):
        _, report = run_theme("@media(prefers-color-scheme:dark){:root{--ink:#fff}}html{--ink:#000}",
                              pair_theme="dark")
        self.assert_contrast(report, [("dark", 21.0)])

    def test_inferred_body_class_leaves_dark_unchecked(self):
        _, report = run_theme(":root{--ink:#fff}body.dark{--ink:#000}")
        self.assert_contrast(report, [("light", 21.0)])
        self.assert_dark_cascade_gap(report)

    def test_explicit_dark_theme_accepts_an_exact_body_class(self):
        _, report = run_theme("body.dark{--ink:#fff}body{--ink:#000}", themes={"dark": {}})
        self.assert_contrast(report, [("dark", 21.0), ("light", 1.0)])

    def test_media_and_data_attribute_can_compete_in_explicit_theme(self):
        _, report = run_theme(':root{--ink:#fff} [data-theme="dark"]{--ink:#000}'
                              '@media(prefers-color-scheme:dark){:root{--ink:#eee}}', themes={"dark": {}})
        self.assert_contrast(report, [("light", 21.0)])
        self.assert_dark_cascade_gap(report)

    def test_n18_min_block_size_can_override_physical_height(self):
        code, report = run_css("button{min-height:48px;min-block-size:24px}")
        self.assertEqual(code, 2)
        self.assert_sizing_gap(report, "button", "min-height", "min-block-size")

    def test_min_inline_size_can_affect_height_in_vertical_writing(self):
        _, report = run_css("button{min-inline-size:24px;min-height:48px;font-size:13px}a{min-height:48px}")
        self.assert_sizing_gap(report, "button", "min-height", "min-inline-size")
        self.assertEqual([(item["subject"], item["rule"]) for item in report["checks"]],
                         [("button", "font-size"), ("a", "touch-target")])

    def test_block_size_can_affect_physical_width(self):
        _, report = run_css("button{width:48px;block-size:24px}")
        self.assert_sizing_gap(report, "button", "width", "block-size")

    def test_padding_inline_can_affect_physical_top_padding(self):
        _, report = run_css("button{padding-inline:0;padding-top:20px}")
        self.assert_sizing_gap(report, "button", "padding-top", "padding-inline")

    def test_logical_padding_alone_keeps_unrelated_height_check(self):
        code, report = run_css("button{min-height:48px;padding-block:2px;padding-inline-start:4px}")
        self.assertEqual(code, 0)
        self.assertEqual([(item["subject"], item["actual"]) for item in report["checks"]],
                         [("button", 48.0)])
        self.assertFalse(any("writing-mode" in item["reason"] for item in report["not_checked"]))

    def test_n13_cp1251_pipe_keeps_markdown_and_json_with_emoji(self):
        result = run_encoded("button.🧪{font-size:13px}", "cp1251", "both")
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        output = result.stdout.decode("cp1251").replace("\r\n", "\n")
        markdown, payload = output.split("\n```json\n", 1)
        self.assertIn(r"button.\U0001f9ea", markdown)
        self.assertEqual(json.loads(payload.rsplit("```", 1)[0])["checks"][0]["subject"], "button.🧪")

    def test_ascii_output_can_represent_non_ascii_selector(self):
        selector = "button.пример[data-label='青']"
        css = selector + "{font-size:14px}"
        for output_format in ("markdown", "json"):
            with self.subTest(format=output_format):
                result = run_encoded(css, "ascii", output_format)
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                output = result.stdout.decode("ascii")
                if output_format == "json":
                    self.assertEqual(json.loads(output)["checks"][0]["subject"], selector)
                else:
                    self.assertIn(selector.encode("ascii", errors="backslashreplace").decode("ascii"), output)
