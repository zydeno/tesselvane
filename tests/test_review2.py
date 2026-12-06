import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tokens_check as checker


REVIEW2_CASES = (
    ("C01", r'button[data-label="a,b];{}"]::before{content:"\"}/*;{";font-size:12px}',
     "#000", "font-size", 12),
    ("C02", "button{font-size:10px !/**/ImPoRtAnT;font-size:14px}",
     "#000", "font-size", "!important"),
    ("C03", "@layer base,theme;@layer theme{:root{--ink:#fff}}@layer base{:root{--ink:#000}}",
     "ink", "contrast", "@layer"),
    ("C04", "button{font-size:14px}@supports not (display:block){button{font-size:9px}}",
     "#000", "font-size", "@supports"),
    ("C05", "button{min-height:48px;.wrap &{min-height:20px}}",
     "#000", "touch-target", "nested CSS"),
    ("C06", "button{min-height:calc(10px + 10px)}", "#000", "touch-target", "unsupported dimension"),
    ("C07", ":root{--ink:color-mix(in srgb,#000 5%,#fff)}", "ink", "contrast", "unsupported color"),
    ("C08", ":root{--ink:oklch(100% 0 0)}", "ink", "contrast", "unsupported color"),
    ("C09", ":root{color-scheme:light dark;--ink:light-dark(#000,#fff)}",
     "ink", "contrast", "unsupported color"),
    ("C10", ":root{color:#fff;--ink:currentColor}", "ink", "contrast", "unsupported color"),
    ("C11", ":root{--ink:#fff!important;--ink:#000}", "ink", "contrast", "!important"),
    ("C12", "button{font-size:14px;font:10px/1.2 system-ui}", "#000", "font-size", "font shorthand"),
    ("C13", ":root{--x:var(--y,#000);--y:var(--x)}",
     "var(--x,#fff)", "contrast", "cyclic token reference involving x, y"),
    ("C14", "button{font-size:10px;font-size:bogus}", "#000", "font-size", "discarded before cascade"),
    ("C15", r".foo\}bar{font-size:14px}", "#000", "font-size", "escaped selector"),
)


def run_css(css, *foregrounds, themes=None, format="json"):
    contract = {
        "tokens": {"touch-min": "44px"},
        "pairs": [{"foreground": foreground, "background": "#fff"}
                  for foreground in foregrounds or ("#000",)],
    }
    if themes:
        contract["themes"] = themes
    design = "```tokens\n" + json.dumps(contract) + "\n```\n"
    output = io.StringIO()
    with patch.object(checker, "read_input", side_effect=[(".md", design), (".css", css)]), \
            contextlib.redirect_stdout(output):
        code = checker.main(["--format", format, "DESIGN.md", "tokens.css"])
    return code, json.loads(output.getvalue()) if format == "json" else output.getvalue()


class CascadeTests(unittest.TestCase):
    def test_review2_inputs(self):
        for case, css, foreground, rule, expected in REVIEW2_CASES:
            with self.subTest(case=case):
                code, report = run_css(css, foreground)
                self.assertEqual(code, 0)
                self.assertEqual(report["errors"], [])
                if isinstance(expected, int):
                    self.assertEqual([item["actual"] for item in report["checks"] if item["rule"] == rule],
                                     [expected])
                else:
                    self.assertFalse(any(item["rule"] == rule and item["subject"] != "touch-min"
                                         for item in report["checks"]))
                    self.assertTrue(any(expected in item["reason"] and item["rule"] == rule
                                        for item in report["not_checked"]), report["not_checked"])
                self.assertIn("touch-min", [item["subject"] for item in report["checks"]])

    def test_important_in_an_alias_blocks_only_users_of_that_alias(self):
        _, report = run_css(":root{--ink:#000;--strong:#000 !important;--strong:#fff;"
                            "--alias:var(--strong,#000)}", "ink", "alias")
        self.assertEqual([item["subject"] for item in report["checks"] if item["rule"] == "contrast"],
                         ["ink on #fff"])
        self.assertTrue(any("!important" in item["reason"] and item["subject"] == "alias on #fff"
                            for item in report["not_checked"]))

    def test_container_can_compete_with_a_different_selector(self):
        _, report = run_css("button{min-height:44px;font-size:12px}"
                            "@container card (width > 30px){.compact{min-height:20px}}")
        self.assertEqual([item["rule"] for item in report["checks"]],
                         ["contrast", "touch-target", "font-size"])
        self.assertTrue(any(item["subject"] == "button" and "@container" in item["reason"]
                            for item in report["not_checked"]))

    def test_unchecked_media_blocks_a_token_and_its_fallback(self):
        _, report = run_css(":root{--ink:#000}"
                            "@media screen and (width >= 20px){:root{--ink:#fff}}",
                            "var(--ink,#000)")
        self.assertFalse(any(item["rule"] == "contrast" for item in report["checks"]))
        self.assertTrue(any("@media" in item["reason"] and item["rule"] == "contrast"
                            for item in report["not_checked"]))

    def test_background_shorthand_blocks_pairs_and_preserves_static_size(self):
        _, report = run_css("button{background-color:#fff;background:red;font-size:12px}")
        self.assertFalse(any(item["rule"] == "contrast" for item in report["checks"]))
        self.assertTrue(any(item["actual"] == 12 for item in report["checks"]))
        self.assertTrue(any("background shorthand" in item["reason"] and item["rule"] == "contrast"
                            for item in report["not_checked"]))
        _, report = run_css("@media (prefers-color-scheme: dark){button{background:#000}}")
        self.assertEqual([item["theme"] for item in report["checks"] if item["rule"] == "contrast"],
                         ["light"])

    def test_important_in_checked_dark_media_keeps_light_pair(self):
        _, report = run_css(":root{--ink:#000}"
                            "@media (prefers-color-scheme:dark){:root{--ink:#fff !important}}",
                            "ink", themes={"light": {}, "dark": {}})
        self.assertEqual([item["theme"] for item in report["checks"] if item["rule"] == "contrast"],
                         ["light"])
        self.assertTrue(any(item["theme"] == "dark" and "!important" in item["reason"]
                            for item in report["not_checked"]))
        _, report = run_css('[data-theme="dark"]{--ink:#fff}:root{--ink:#000}', "ink")
        self.assertEqual([item["theme"] for item in report["checks"] if item["rule"] == "contrast"],
                         ["light"])
        self.assertTrue(any("later shared declaration" in item["reason"]
                            for item in report["not_checked"]))

    def test_invalid_earlier_value_stays_out_of_the_cascade(self):
        _, report = run_css("button{min-height:-20px;min-height:44px}a{min-height:44px}")
        self.assertEqual([item["subject"] for item in report["checks"] if item["source"] == "tokens.css"],
                         ["a"])
        self.assertTrue(any("invalid min-height declaration '-20px'" in item["reason"]
                            for item in report["not_checked"]))
        _, report = run_css(":root{--ink:#fff!important extra;--ink:#000}", "ink")
        self.assertFalse(any(item["rule"] == "contrast" for item in report["checks"]))
        self.assertTrue(any("invalid custom-property value" in item["reason"]
                            for item in report["not_checked"]))

    def test_cycles_include_references_in_an_unused_fallback(self):
        _, report = run_css(":root{--base:#000;--ink:var(--base,var(--loop));--loop:var(--ink)}",
                            "var(--ink,#fff)", "var(--loop,#fff)", "base")
        self.assertEqual([item["subject"] for item in report["checks"] if item["rule"] == "contrast"],
                         ["base on #fff"])
        self.assertEqual(2, sum("cyclic token reference involving ink, loop" in item["reason"]
                                for item in report["not_checked"]))
        _, report = run_css(":root{--base:#000;--ink:var(--base,#fff) var(--base)}", "ink")
        self.assertFalse(any(item["rule"] == "contrast" for item in report["checks"]))

    def test_escaped_openers_and_separators_keep_unrelated_rules_readable(self):
        _, report = run_css(r".a\{b\;c\,d,.hex\7b e{font-size:10px}button{min-height:44px}")
        self.assertEqual(report["errors"], [])
        self.assertTrue(any(item["subject"] == "button" for item in report["checks"]))
        self.assertTrue(any("escaped selector" in item["reason"] for item in report["not_checked"]))

    def test_property_registration_can_change_validity_and_fallback(self):
        _, report = run_css(":root{--ink:#000}@property --ink{syntax:'<color>';inherits:false;"
                            "initial-value:#fff}", "var(--ink,#000)")
        self.assertFalse(any(item["rule"] == "contrast" for item in report["checks"]))
        self.assertTrue(any("@property registration" in item["reason"] and item["rule"] == "contrast"
                            for item in report["not_checked"]))

    def test_competing_selectors_are_skipped_and_isolated_css_failure_is_candidate(self):
        code, report = run_css("button{font-size:10px}.compact{font-size:14px}a{min-height:20px}")
        self.assertEqual(code, 1)
        self.assertEqual([item["subject"] for item in report["checks"] if item["status"] == "candidate"],
                         ["a"])
        self.assertEqual(report["failed"], 0)
        self.assertIn("matches an element in use", report["candidate_guidance"])
        self.assertEqual(2, sum("competing selectors" in item["reason"] for item in report["not_checked"]))
        _, output = run_css("a{min-height:20px}", format="markdown")
        self.assertIn("| candidate | touch-target | a |", output)
        self.assertIn("matches an element in use", output)
        _, report = run_css(":root{--font-size-caption:8px}")
        self.assertTrue(any(item["subject"] == "font-size-caption" and item["status"] == "candidate"
                            for item in report["checks"]))


if __name__ == "__main__":
    unittest.main()
