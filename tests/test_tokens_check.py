import contextlib
import io
import json
from pathlib import Path
import stat
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tokens_check as checker


class FixtureTests(unittest.TestCase):
    def cli(self, paths, format="json"):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = checker.main(["--format", format, *paths])
        return code, output.getvalue()

    def test_exact_planted_failures(self):
        expected = json.loads((ROOT / "fixtures/EXPECTED.json").read_text(encoding="utf-8"))
        code, output = self.cli(["fixtures/DESIGN.md", "fixtures/tokens.css"])
        report = json.loads(output)
        failures = [{key: value for key, value in item.items() if key not in {"line", "status"}}
                    for item in report["checks"] if item["status"] == "fail"]
        candidates = [{key: value for key, value in item.items() if key not in {"line", "status"}}
                      for item in report["checks"] if item["status"] == "candidate"]
        self.assertEqual(code, expected["exit_code"])
        self.assertEqual(report["exit_code"], code)
        self.assertEqual(failures, expected["failures"])
        self.assertEqual(candidates, expected["candidates"])
        self.assertEqual(report["candidates"], len(candidates))
        self.assertEqual(report["not_checked"], expected["not_checked"])
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["passed"], 12)

    def test_clean_table_and_stylesheet(self):
        code, output = self.cli(["fixtures/clean/DESIGN.md", "fixtures/clean/tokens.css"])
        report = json.loads(output)
        self.assertEqual(code, 0)
        self.assertEqual(report["failed"], 0)
        self.assertEqual([item["subject"] for item in report["not_checked"]], ["rendered hit area"])
        self.assertEqual(report["passed"], 9)

    def test_markdown_and_json_output_with_absolute_path(self):
        source = str(ROOT / "fixtures/clean/DESIGN.md")
        code, output = self.cli([source], format="both")
        self.assertEqual(code, 0)
        fence = chr(96) * 3
        markdown, payload = output.split(fence + "json\n")
        self.assertIn("# Tesselvane token report", markdown)
        self.assertIn("4.542 ratio", markdown)
        self.assertEqual(json.loads(payload.removesuffix(fence + "\n"))["exit_code"], 0)

    def test_only_explicit_files_are_opened(self):
        sources = ["fixtures/DESIGN.md", "fixtures/tokens.css"]
        with patch.object(checker.os, "open", wraps=checker.os.open) as opened:
            code, _ = self.cli(sources)
        self.assertEqual(code, 1)
        self.assertEqual([call.args[0] for call in opened.call_args_list],
                         [ROOT / source for source in sources])

    def test_invalid_paths_fail_before_opening(self):
        invalid = [
            "../tokens.css", r"fixtures\..\tokens.css", "https://example.test/tokens.css",
            r"\\server\share\tokens.css", "//server/share/tokens.css",
            "fixtures/tokens.css:stream", "fixtures/NUL.css", "fixtures/missing.css",
            "fixtures/*.css", "README.md.", "bad\x00.css",
        ]
        with patch.object(checker.os, "open") as opened:
            for path in invalid:
                with self.subTest(path=path):
                    code, output = self.cli([path])
                    self.assertEqual(code, 2)
                    self.assertEqual(len(json.loads(output)["errors"]), 1)
            opened.assert_not_called()

    def test_symlinks_junctions_and_nonregular_files(self):
        file = ROOT / "fixtures/tokens.css"
        original = Path.lstat
        denied = (
            (file, stat.S_IFLNK, 0),
            (file.parent, stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT),
            (file, stat.S_IFDIR, 0),
            (file, stat.S_IFIFO, 0),
        )
        for path, mode, attrs in denied:
            def lstat(candidate):
                if candidate == path:
                    return type("Metadata", (), {"st_mode": mode, "st_file_attributes": attrs})()
                return original(candidate)

            with self.subTest(path=path, mode=mode), patch.object(Path, "lstat", lstat):
                with patch.object(checker.os, "open") as opened:
                    with self.assertRaises(checker.InputError):
                        checker.read_input(str(file))
                    opened.assert_not_called()

    def test_no_measurements_returns_two(self):
        source = str(ROOT / "fixtures/tokens.css")
        with patch.object(checker, "read_input", return_value=(".css", "/* No declarations */")):
            code, output = self.cli([source])
        self.assertEqual(code, 2)
        self.assertEqual(len(json.loads(output)["not_checked"]), 3)


class ColorTests(unittest.TestCase):
    def test_reference_ratios(self):
        white = checker.parse_color("#fff")
        values = (("#000", 21.0), ("#ffffff", 1.0), ("#777777", 4.478089),
                  ("#767676", 4.542225), ("#ff0000", 3.998477))
        for value, expected in values:
            with self.subTest(value=value):
                self.assertAlmostEqual(checker.contrast(checker.parse_color(value), white), expected, places=6)

    def test_srgb_gamma_cutoff(self):
        sample = (0.04, 0.04, 0.04, 1.0)
        self.assertAlmostEqual(checker.luminance(sample), 0.04 / 12.92, places=15)

    def test_supported_color_syntax(self):
        red_at_half_opacity = (1.0, 0.0, 0.0, 0.5)
        for value in ("rgb(255 0 0 / 50%)", "rgba(100%, 0%, 0%, .5)",
                      "hsl(1turn 100% 50% / 50%)", "hsla(400grad, 100%, 50%, .5)"):
            with self.subTest(value=value):
                self.assertEqual(checker.parse_color(value), red_at_half_opacity)
        self.assertEqual(checker.parse_color("#f008"), checker.parse_color("#ff000088"))
        self.assertEqual(checker.parse_color("#abc"), checker.parse_color("#aabbcc"))

    def test_layering_and_missing_underlay(self):
        audit = checker.Audit()
        checker.add_design(audit, {"pairs": [
            {"foreground": "#fff", "background": "rgba(0 0 0 / 50%)", "underlay": "#fff"},
            {"foreground": "#fff", "background": "rgba(0 0 0 / 50%)"},
            {"foreground": "#fff", "background": "rgba(0 0 0 / 50%)", "underlay": "#fff8"},
        ]}, "DESIGN.md", 1)
        audit.run()
        self.assertEqual(audit.checks[0]["actual"], 3.976653)
        self.assertEqual(audit.checks[0]["status"], "fail")
        self.assertIn("needs an opaque underlay", audit.skipped[0]["reason"])
        self.assertIn("must be opaque", audit.skipped[1]["reason"])

    def test_unknown_colors_and_cycles_are_explicit(self):
        audit = checker.Audit()
        checker.add_design(audit, {
            "tokens": {"ink": "var(--alias)", "alias": "var(--ink)",
                       "color-accent": "oklch(55% .2 125)"},
            "pairs": [{"foreground": "ink", "background": "#fff"}],
        }, "DESIGN.md", 1)
        audit.run()
        self.assertEqual(audit.checks, [])
        self.assertIn("cyclic token reference", audit.skipped[0]["reason"])
        self.assertIn("unsupported color", audit.skipped[1]["reason"])


class SourceTests(unittest.TestCase):
    def test_scss_and_theme_media(self):
        audit = checker.Audit()
        checker.add_design(audit, {"pairs": [{"foreground": "ink", "background": "paper"}]},
                           "DESIGN.md", 1)
        checker.read_styles(audit, """
            $base: #000 !default;
            :root { --ink: $base; --paper: #fff; }
            @media (prefers-color-scheme: dark) {
                :root { --ink: #fff; --paper: #000; }
            }
            .item > button[data-label="a; b"] { min-height: var(--tap); --tap: 44px; }
            button > svg { min-height: 12px; }
            a:not(.unstyled) { min-height: var(--unset, 44px); }
            .copy { font-size: 13px; }
        """, "theme.scss", scss=True)
        audit.run()
        self.assertEqual([(item["theme"], item["actual"]) for item in audit.checks[:2]],
                         [("dark", 21.0), ("light", 21.0)])
        self.assertEqual(sum(item["rule"] == "touch-target" for item in audit.checks), 4)
        self.assertTrue(all(item["status"] == "pass" for item in audit.checks))
        self.assertEqual([item["subject"] for item in audit.skipped], ["rendered hit area"])

    def test_tailwind_css_json_and_static_config(self):
        for format in ("css", "json", "ts"):
            with self.subTest(format=format):
                audit = checker.Audit()
                checker.add_design(audit, {
                    "tokens": {"touch-min": "44px"},
                    "pairs": [{"foreground": "color-ink-700", "background": "#fff"}],
                }, "DESIGN.md", 1)
                if format == "css":
                    checker.read_styles(audit, "@theme { --color-ink-700: #000; --text-caption: 12px; }", "tw.css")
                elif format == "json":
                    checker.tailwind_theme(audit, {"theme": {"colors": {"ink": {"700": "#000"}},
                                                   "fontSize": {"caption": ["12px", "1.5"]}}}, "tw.json")
                else:
                    checker.read_tailwind_script(audit, """
                        import plugin from './missing'
                        export default {
                          theme: { extend: { colors: { ink: { 700: '#000' } },
                                            fontSize: { caption: ['12px', { lineHeight: '1.5' }] } } },
                          plugins: [plugin()],
                        }
                    """, "tw.ts")
                audit.run()
                self.assertEqual({item["rule"]: item["actual"] for item in audit.checks},
                                 {"contrast": 21.0, "touch-target": 44.0, "font-size": 12.0})
                gaps = ["imports"] if format == "ts" else []
                self.assertEqual([item["subject"] for item in audit.skipped], gaps + ["rendered hit area"])

    def test_android_argb_dimensions_and_night(self):
        audit = checker.Audit()
        checker.add_design(audit, {
            "platform": "android",
            "pairs": [{"foreground": "@color/primary_ink", "background": "canvas"}],
        }, "DESIGN.md", 1)
        checker.read_android(audit, """
            <resources>
              <color name="primary_ink">#FF000000</color>
              <color name="canvas">#FFFF</color>
              <item type="dimen" name="touch_min">47dp</item>
              <dimen name="font_size_caption">12sp</dimen>
            </resources>
        """, "values/colors.xml")
        checker.read_android(audit, """
            <resources>
              <color name="primary_ink">@color/night_ink</color>
              <color name="night_ink">#FFFF</color>
              <color name="canvas">#F000</color>
              <dimen name="touch_min">48dp</dimen>
            </resources>
        """, "values-night/colors.xml")
        audit.run()
        self.assertEqual([(item["theme"], item["actual"]) for item in audit.checks[:2]],
                         [("dark", 21.0), ("light", 21.0)])
        failures = [item for item in audit.checks if item["status"] == "fail"]
        self.assertEqual([(item["subject"], item["actual"], item["minimum"]) for item in failures],
                         [("touch-min", 47.0, 48)])
        self.assertEqual([item["subject"] for item in audit.skipped], ["rendered hit area"])

    def test_unsupported_css_and_dynamic_tailwind_are_reported(self):
        audit = checker.Audit()
        with patch.object(checker.os, "open") as opened:
            checker.read_styles(audit, """
                @import "unlisted.css";
                :root { --color-accent: color(display-p3 1 0 0); }
                button { min-height: calc(3rem - 1px); font-size: 1em; }
            """, "theme.css")
            checker.read_tailwind_script(
                audit, "export default { theme: { colors: buildColors() } }", "tw.ts")
            audit.run()
            opened.assert_not_called()
        self.assertEqual({item["rule"] for item in audit.skipped},
                         {"stylesheet", "tailwind", "contrast", "color", "touch-target", "font-size"})
        self.assertEqual(audit.checks, [])

    def test_invalid_sources_do_not_run_audit(self):
        fence = chr(96) * 3
        invalid = [
            (".md", fence + 'tokens\n{"tokens":{"ink":"#000","ink":"#fff"}}\n' + fence),
            (".md", fence + 'tokens\n{"themes":{}}'),
            (".xml", '<!DOCTYPE resources SYSTEM "file:///unlisted.xml"><resources/>'),
            (".css", "button { font-size: 12px;"),
        ]
        for suffix, data in invalid:
            with self.subTest(suffix=suffix), patch.object(checker, "read_input", return_value=(suffix, data)):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    code = checker.main(["--format", "json", "bad" + suffix])
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(output.getvalue())["checks"], [])


if __name__ == "__main__":
    unittest.main()
