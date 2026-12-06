import contextlib
import io
import json
from pathlib import Path, PureWindowsPath
import re
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tokens_check as checker


class ReviewRegressions(unittest.TestCase):
    def run_audit(self, *, design=None, css=None, js=None, format="json"):
        if design is None:
            design = {
                "tokens": {"touch-min": "44px"},
                "pairs": [{"foreground": "#000", "background": "#fff"}],
            }
        if not isinstance(design, str):
            design = json.dumps(design)
        sources = {"DESIGN.md": (".md", self.design_file(design))}
        if css is not None:
            sources["tokens.css"] = (".css", css)
        if js is not None:
            sources["tailwind.config.js"] = (".js", js)
        with patch.object(checker, "read_input", side_effect=sources.__getitem__), \
                patch.object(checker.os, "open") as opened, \
                io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n") as output, \
                contextlib.redirect_stdout(output):
            code = checker.main(["--format", format, *sources])
            output.flush()
            report = output.buffer.getvalue().decode("utf-8")
            opened.assert_not_called()
        return code, json.loads(report) if format == "json" else report

    @staticmethod
    def design_file(tokens):
        fence = chr(96) * 3
        return f"{fence}tokens\n{tokens}\n{fence}\n"

    def test_01_narrow_button_reports_hit_area_unchecked(self):
        design = {"pairs": [{"foreground": "#000", "background": "#fff"}]}
        code, report = self.run_audit(design=design, css="""
            button { box-sizing:border-box; width:16px; height:44px;
                     min-height:44px; padding:0; border:0; font-size:12px }
        """)
        self.assertEqual(code, 0)
        self.assertEqual([item["actual"] for item in report["checks"] if item["subject"] == "button"],
                         [44.0, 12.0])
        gap = next(item for item in report["not_checked"] if item["subject"] == "rendered hit area")
        self.assertIn("min-height", gap["reason"])
        self.assertIn("measure both axes", gap["reason"])

    def test_02_shared_root_branch_reaches_dark_theme(self):
        design = {"tokens": {"ink": "#fff", "paper": "#fff"},
                  "pairs": [{"foreground": "ink", "background": "paper"}]}
        css = """:root, [data-theme="light"] { --ink:#000; --paper:#fff }
                 [data-theme="dark"] { --paper:#000 }"""
        code, report = self.run_audit(design=design, css=css)
        self.assertEqual(code, 1)
        ratios = {item["theme"]: (item["actual"], item["status"]) for item in report["checks"]
                  if item["rule"] == "contrast"}
        self.assertEqual(ratios, {"dark": (1.0, "fail"), "light": (21.0, "pass")})

        mixed = css.replace(":root,", ':root, .item[data-label="a,b"],')
        code, report = self.run_audit(design=design, css=mixed)
        self.assertEqual(code, 0)
        self.assertEqual([(item["theme"], item["actual"]) for item in report["checks"]],
                         [("light", 21.0)])
        self.assertTrue(any(item["rule"] == "contrast" and item["theme"] == "dark"
                            for item in report["not_checked"]))
        self.assertTrue(any("scoped tokens" in item["reason"] for item in report["not_checked"]))

    def test_03_tailwind_reads_theme_on_exported_object(self):
        design = {"pairs": [{"foreground": "color-ink", "background": "#fff"}]}
        config = "module.exports = { presets:[{theme:{colors:{ink:'#000'}}}], theme:{colors:{ink:'#fff'}} }"
        code, report = self.run_audit(design=design, js=config)
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"][0]["actual"], 1.0)
        self.assertIn("presets", [item["subject"] for item in report["not_checked"]])
        unsupported = "export default { presets:[{theme:{colors:{ink:'#000'}}}] }"
        code, report = self.run_audit(design=design, js=unsupported)
        self.assertEqual(code, 2)
        self.assertEqual(report["checks"], [])
        self.assertTrue(any("exported object" in item["reason"] for item in report["not_checked"]))

    def test_04_functional_control_selectors(self):
        for pseudo in ("is", "where"):
            with self.subTest(pseudo=pseudo):
                selector = f":{pseudo}(button, a)"
                code, report = self.run_audit(css=f"""
                    {selector} {{ min-height:20px; font-size:12px }}
                    {selector} > svg {{ min-height:10px }}
                """)
                self.assertEqual(code, 1)
                self.assertEqual([(item["subject"], item["actual"]) for item in report["checks"]
                                  if item["status"] == "candidate"], [(selector, 20.0)])
                _, report = self.run_audit(css=f":{pseudo}(button:not(.plain), a) {{ min-height:18px }}")
                self.assertTrue(any("cannot identify the control" in item["reason"]
                                    for item in report["not_checked"]))

    def test_05_justera_min_height_override_in_same_media_context(self):
        code, report = self.run_audit(css="""
            .pr-tabs button { min-height: 46px; }
            @media (max-width: 700px) {
                .pr-tabs button { min-height: 42px; }
            }
            @media (max-width: 700px) {
                .pr-tabs button { min-height: 48px; }
            }
        """)
        self.assertEqual(code, 0)
        self.assertEqual([(item["subject"], item["actual"], item["line"]) for item in report["checks"]
                          if item["subject"].startswith(".pr-tabs")],
                         [(".pr-tabs button", 46.0, 2),
                          (".pr-tabs button in @media (max-width: 700px)", 48.0, 7)])

    def test_05_important_blocks_only_potentially_overlapping_media(self):
        code, report = self.run_audit(css="""
            button { min-height: 44px; font-size: 10px; font-size: 12px }
            @media (max-width: 700px) { button { min-height: 42px !important } }
            @media (max-width:700px) { button { min-height: 48px } }
            @media (max-width: 400px) { button { min-height: 40px } }
            @media (min-width: 701px) { button { min-height: 40px } }
        """)
        self.assertEqual(code, 1)
        actual = {item["subject"]: item["actual"] for item in report["checks"] if item["status"] == "candidate"}
        self.assertEqual(actual, {"button in @media (min-width: 701px)": 40.0})
        blocked = {item["subject"] for item in report["not_checked"] if "!important" in item["reason"]}
        self.assertEqual(blocked, {"button", "button in @media (max-width: 700px)",
                                   "button in @media (max-width:700px)", "button in @media (max-width: 400px)"})

    def test_06_long_alias_chain_and_nested_fallback(self):
        tokens = {f"x{i}": f"x{i + 1}" for i in range(1099)}
        tokens["x1099"] = "#000"
        tokens["cycle"] = "var(--cycle)"
        design = {"tokens": tokens, "pairs": [
            {"foreground": "x0", "background": "#fff"},
            {"foreground": "var(--missing, var(--missing-also, x0))", "background": "#fff"},
            {"foreground": "var(--cycle, var(--missing, x0))", "background": "#fff"},
        ]}
        code, report = self.run_audit(design=design)
        self.assertEqual(code, 0)
        self.assertEqual([item["actual"] for item in report["checks"]], [21.0, 21.0])
        self.assertTrue(any("cyclic token reference" in item["reason"] for item in report["not_checked"]))

    def test_06_unpaired_surrogates_return_an_input_error_in_both_formats(self):
        for surrogate in (r"\ud800", r"\udfff"):
            with self.subTest(surrogate=surrogate):
                design = '{"pairs":[{"foreground":"' + surrogate + '","background":"#fff"}]}'
                code, report = self.run_audit(design=design, format="both")
                self.assertEqual(code, 2)
                self.assertIn("JSON strings cannot contain unpaired Unicode surrogates", report)
                payload = report.split(chr(96) * 3 + "json\n")[1].removesuffix(chr(96) * 3 + "\n")
                self.assertEqual(json.loads(payload)["exit_code"], 2)
        self.assertEqual(checker.strict_json(r'"\ud83d\ude00"'), "\U0001f600")

    def test_07_white_token_can_contain_literal_white(self):
        design = {"tokens": {"white": "white", "explicit": "var(--white)",
                             "touch-min": "44px", "font-min": "12px"},
                  "pairs": [{"foreground": name, "background": "#000"}
                            for name in ("white", "explicit")]}
        code, report = self.run_audit(design=design)
        self.assertEqual(code, 0)
        self.assertEqual([item["actual"] for item in report["checks"] if item["rule"] == "contrast"],
                         [21.0, 21.0])
        self.assertFalse(any("cyclic" in item["reason"] for item in report["not_checked"]))

    def test_08_invalid_css_numbers_and_rgb_grammar(self):
        design = {"pairs": [{"foreground": value, "background": "#fff"}
                            for value in ("rgb(100%, 0, 0)", "rgb(1. 0 0)", "rgb(100% 0 0)")]}
        code, report = self.run_audit(design=design, css="button { min-height:44 px; font-size:12.0 px }")
        self.assertEqual(code, 1)
        self.assertEqual([item["subject"] for item in report["checks"]], ["rgb(100% 0 0) on #fff"])
        reasons = "\n".join(item["reason"] for item in report["not_checked"])
        for fragment in ("same units", "'1.'", "'44 px'", "'12.0 px'"):
            self.assertIn(fragment, reasons)

    def test_09_windows_unc_and_mapped_drives_are_rejected_before_lstat(self):
        paths = (r"\\example.invalid\share\tokens.css", "//example.invalid/share/tokens.css",
                 r"Z:\share\tokens.css", "tokens.css")
        for raw in paths:
            with self.subTest(raw=raw):
                path = (r"\\example.invalid\share\tokens.css" if raw == "tokens.css"
                        else r"Z:\share\tokens.css")
                with patch.object(checker.sys, "platform", "win32"), \
                        patch.object(Path, "absolute", return_value=PureWindowsPath(path)), \
                        patch.object(Path, "lstat") as metadata, \
                        patch.object(checker.os, "open") as opened, \
                        patch.object(checker, "windows_drive_type", return_value=4) as drive_type:
                    with self.assertRaises(checker.InputError):
                        checker.read_input(raw)
                    if raw.startswith("Z:"):
                        drive_type.assert_called_once_with("Z:\\")
                    else:
                        drive_type.assert_not_called()
                    metadata.assert_not_called()
                    opened.assert_not_called()

    def test_10_monorepo_handoffs_use_one_absolute_design_path(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        package_path = "/repo/packages/ui/DESIGN.md"
        skills = {}
        for skill in ("direction", "states", "check", "evolve"):
            with self.subTest(skill=skill):
                skills[skill] = (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("selected package root", skills[skill])
                self.assertIn("absolute path to its " + chr(96) + "DESIGN.md", skills[skill])
                self.assertIn("pass it explicitly in every Tesselvane handoff", skills[skill])
                example = re.search(rf'/tesselvane:{skill} Use "([^"]+)"', readme)
                self.assertEqual(example[1], package_path)
        self.assertIn("If the file is absent at the resolved path", skills["evolve"])
        self.assertIn("without editing files in audit mode", skills["check"])
        self.assertIn("If the user requests fixes", skills["check"])
        command = re.search(r'--format both "([^"]+)" "([^"]+)"', skills["check"])
        self.assertEqual(command[1], package_path)
        with patch.object(checker, "read_input", side_effect=[
                (".md", self.design_file('{"pairs":[{"foreground":"#000","background":"#fff"}]}')),
                (".css", "button { min-height:44px; font-size:12px }"),
        ]) as read_input, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(checker.main(["--format", "both", *command.groups()]), 0)
        self.assertEqual([call.args[0] for call in read_input.call_args_list], list(command.groups()))

    def test_11_css_and_js_imports_are_coverage_gaps(self):
        code, report = self.run_audit(
            css='@IMPORT "unlisted.css"; button { font-size:12px }',
            js="import unlisted from './unlisted'\nexport default { theme:{colors:{ink:'#000'}} }",
        )
        self.assertEqual(code, 0)
        gaps = {item["source"]: item["subject"] for item in report["not_checked"]}
        self.assertEqual(gaps["tokens.css"], "@IMPORT")
        self.assertEqual(gaps["tailwind.config.js"], "imports")


if __name__ == "__main__":
    unittest.main()
