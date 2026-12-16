"""Winding-curl checks for tools/kicad_sym_lint.py.

    python -m unittest tools/test_kicad_sym_lint.py
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kicad_sym_lint as lint


def semicircle(x, radius, y=0.0, sign=1):
    return (
        f"(arc (start {x} {y}) (mid {x + radius} {y + sign * radius}) "
        f"(end {x + 2 * radius} {y}) (stroke (width 0) (type default)) "
        f"(fill (type none)))"
    )


def chain(radius, count=2):
    parts = []
    x = 0.0
    for index in range(count):
        sign = 1 if index % 2 == 0 else -1
        parts.append(semicircle(x, radius, sign=sign))
        x += 2 * radius
    return parts


def library(arcs, extra=""):
    body = "\n".join(arcs)
    return f"""(kicad_symbol_lib
  (version 20241209)
  (symbol "CurlFixture"
    (property "Reference" "T" (at 0 0 0) (effects (font (size 1.27 1.27))))
    (property "Value" "CurlFixture" (at 0 0 0) (effects (font (size 1.27 1.27))))
    (property "Description" "fixture" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (property "ki_keywords" "test" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    {extra}
    (symbol "CurlFixture_0_1"
      {body}
    )
  )
)
"""


def arc_findings(text):
    tree = lint.parse(text)
    symbol = lint.top_symbols(tree)[0]
    findings = []
    lint.check_symbol(Path("fixture.kicad_sym"), symbol, "fixture.kicad_sym", findings)
    return [item for item in findings if item.rule == "arc-radius"]


class WindingCurlTests(unittest.TestCase):
    def test_default_curl_passes(self):
        self.assertEqual(arc_findings(library(chain(0.635, 4))), [])

    def test_approved_alternate_passes(self):
        # 0.508 mm is the tight curl measured on cable pigtail tails.
        self.assertEqual(arc_findings(library(chain(0.508, 3))), [])

    def test_unapproved_size_fails(self):
        found = arc_findings(library(chain(1.27, 2)))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule, "arc-radius")
        self.assertIn("1.270", found[0].where)

    def test_exception_allows_unapproved_size(self):
        extra = (
            '(property "ki_winding_curl" '
            '"1.27 reason: the source pitch needs a wider hump on this symbol" '
            "(at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))"
        )
        self.assertEqual(arc_findings(library(chain(1.27, 2), extra)), [])

    def test_exception_without_reason_does_not_pass(self):
        extra = (
            '(property "ki_winding_curl" "1.27" '
            "(at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))"
        )
        self.assertEqual(len(arc_findings(library(chain(1.27, 2), extra))), 1)

    def test_gapped_semicircles_are_not_a_winding(self):
        # Cable pigtails leave a 0.254 mm gap. That is not a chained curl.
        gapped = [semicircle(0, 0.508), semicircle(0.508 * 2 + 0.254, 0.508)]
        self.assertEqual(arc_findings(library(gapped)), [])

    def test_non_winding_arc_is_ignored(self):
        # One semicircle is not a run. A shallow arc is not a semicircle.
        lone = [semicircle(0, 1.27)]
        shallow = [
            "(arc (start 0 0) (mid 0.5 0.2) (end 1 0) "
            "(stroke (width 0) (type default)) (fill (type none)))"
        ]
        self.assertEqual(arc_findings(library(lone)), [])
        self.assertEqual(arc_findings(library(shallow)), [])
        self.assertIsNone(lint.semicircle_radius((0, 0), (0.5, 0.2), (1, 0)))


def symbol_library(name, props="", body=""):
    return f"""(kicad_symbol_lib
  (version 20241209)
  (symbol "{name}"
    (property "Reference" "T" (at 0 0 0) (effects (font (size 1.27 1.27))))
    (property "Value" "{name}" (at 0 0 0) (effects (font (size 1.27 1.27))))
    (property "Description" "fixture" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (property "ki_keywords" "test" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    {props}
    (symbol "{name}_0_1"
      {body}
    )
  )
)
"""


def findings_for(text, filename, rule):
    tree = lint.parse(text)
    found = []
    for symbol in lint.top_symbols(tree):
        lint.check_symbol(Path(filename), symbol, filename, found)
    return [item for item in found if item.rule == rule]


def chain_at(x0, radius, count, y=0.0):
    parts = []
    x = x0
    for index in range(count):
        parts.append(semicircle(x, radius, y=y, sign=1 if index % 2 == 0 else -1))
        x += 2 * radius
    return parts


class GenericLibraryTests(unittest.TestCase):
    MFG = '(property "MFG" "Murrelektronik" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))'

    def test_manufacturer_part_in_iec_library_fails(self):
        text = symbol_library("86149", self.MFG)
        self.assertEqual(len(findings_for(text, "Power-IEC.kicad_sym", "generic-lib-manufacturer")), 1)

    def test_manufacturer_part_in_manufacturer_library_passes(self):
        text = symbol_library("86149", self.MFG)
        self.assertEqual(findings_for(text, "Power-Murrelektronik.kicad_sym", "generic-lib-manufacturer"), [])

    def test_generic_in_iec_library_passes(self):
        text = symbol_library("Transformer 1P")
        self.assertEqual(findings_for(text, "Power-IEC.kicad_sym", "generic-lib-manufacturer"), [])

    def test_single_orderable_part_does_not_need_a_parent(self):
        text = symbol_library("CWB9-11-30C03", self.MFG)
        self.assertEqual(findings_for(text, "Contactor-AutomationDirect.kicad_sym", "extends-parent"), [])

    def test_manufacturer_library_is_locked(self):
        self.assertTrue(lint.locked(Path("symbol/Power-Murrelektronik.kicad_sym")))
        # Power-IEC also holds the older Power-Line drawings, so the file is
        # not locked as a whole. The IEC transformer drawings are.
        self.assertFalse(lint.locked(Path("symbol/Power-IEC.kicad_sym")))
        self.assertTrue(lint.locked(Path("symbol/Power-IEC.kicad_sym"), "Transformer 1P"))
        self.assertTrue(lint.locked(Path("symbol/Power-IEC.kicad_sym"), "Control Transformer 1P"))
        self.assertFalse(lint.locked(Path("symbol/Power-IEC.kicad_sym"), "CircuitBreaker_1P"))
        self.assertFalse(lint.locked(Path("symbol/Power-IEC.kicad_sym"), "Fuse_1P"))
        self.assertFalse(lint.locked(Path("symbol/Relay-IEC.kicad_sym")))

    def test_lone_manufacturer_part_stands_alone(self):
        text = symbol_library("EHCC1DIU", self.MFG)
        self.assertEqual(findings_for(text, "Power-Eaton.kicad_sym", "extends-parent"), [])

    def test_missing_parent_fails(self):
        text = symbol_library("EHCC1DIU", '(extends "MissingBase")')
        tree = lint.parse(text)
        found = []
        lint.check_parents(
            Path("Power-Eaton.kicad_sym"),
            lint.top_symbols(tree),
            "Power-Eaton.kicad_sym",
            found,
        )
        self.assertEqual([item.where for item in found], ["EHCC1DIU"])


class DatasheetTests(unittest.TestCase):
    MURR = r"^https://shop\.murrelektronik\.com/index\.php\?anid=\d+_\d+&cl=details&fnc=outputSpecSheet"

    def test_empty_and_tilde_pass(self):
        self.assertTrue(lint.datasheet_ok(""))
        self.assertTrue(lint.datasheet_ok("~"))

    def test_pdf_passes(self):
        self.assertTrue(lint.datasheet_ok("https://cdn.automationdirect.com/static/specs/cutsheet/86149_cutsheet.pdf"))
        self.assertTrue(lint.datasheet_ok("https://rexel-cdn.com/Products/Allen-Bradley/700-HA33A1.pdf?i=6B33"))

    def test_product_page_fails(self):
        # The first 86149 symbol pointed here. It is the shop page, not the PDF.
        self.assertFalse(lint.datasheet_ok("https://shop.murrelektronik.com/86149"))
        self.assertFalse(lint.datasheet_ok("https://www.murrelektronik.com"))
        self.assertFalse(lint.datasheet_ok("https://www.murrelektronik.com/"))

    def test_text_is_not_a_url(self):
        self.assertFalse(lint.datasheet_ok("700-HL Solid State Relay Output"))

    def test_approved_download_passes(self):
        url = "https://shop.murrelektronik.com/index.php?anid=000000000000086149_1&cl=details&fnc=outputSpecSheet&lang=1"
        self.assertFalse(lint.datasheet_ok(url, []))
        self.assertTrue(lint.datasheet_ok(url, [self.MURR]))

    def test_rule_reports_symbol(self):
        props = '(property "Datasheet" "https://shop.murrelektronik.com/86149" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))'
        text = symbol_library("Fixture", props)
        self.assertEqual(len(findings_for(text, "fixture.kicad_sym", "datasheet-document")), 1)


class WindingGapTests(unittest.TestCase):
    def body(self, gap, extra_sections=0):
        # Two four-curl windings on one baseline, gap mm of empty line between.
        # extra_sections adds windings on a second line, one grid step apart,
        # so the symbol has more sections without another gap on this line.
        parts = chain_at(0.0, 0.635, 4) + chain_at(5.08 + gap, 0.635, 4)
        for index in range(extra_sections):
            parts += chain_at(index * 10.16, 0.635, 4, y=-7.62)
        return "\n".join(parts)

    def found(self, gap, extra_sections=0, props=""):
        text = symbol_library("Fixture", props, self.body(gap, extra_sections))
        return findings_for(text, "fixture.kicad_sym", "winding-gap")

    def test_one_grid_step_passes(self):
        self.assertEqual(self.found(5.08), [])
        self.assertEqual(self.found(5.08, extra_sections=2), [])

    def test_two_sections_may_leave_two_grid_steps(self):
        # The current transformers with two secondaries keep 10.16 mm.
        self.assertEqual(self.found(10.16), [])

    def test_two_sections_beyond_two_grid_steps_fail(self):
        found = self.found(15.24)
        self.assertEqual(len(found), 1)
        self.assertIn("15.24", found[0].where)

    def test_three_sections_two_grid_steps_fail(self):
        # Three or more sections must be tight. One extra section is enough.
        self.assertEqual(len(self.found(10.16, extra_sections=1)), 1)

    def test_first_control_transformer_fails(self):
        # The first Control Transformer 1P had four sections, 10.16 mm apart.
        found = self.found(10.16, extra_sections=2)
        self.assertEqual(len(found), 1)
        self.assertIn("10.16", found[0].where)

    def test_real_current_transformers_need_no_exception(self):
        tree = lint.parse((lint.ROOT / "symbol" / "Power-IEC.kicad_sym").read_text())
        for symbol in lint.top_symbols(tree):
            if symbol[1].startswith("Current Transformer"):
                self.assertEqual(lint.prop_value(symbol, "ki_winding_gap"), "", symbol[1])
                found = []
                lint.check_symbol(Path("symbol/Power-IEC.kicad_sym"), symbol, "x", found)
                self.assertEqual([f for f in found if f.rule == "winding-gap"], [], symbol[1])

    def test_windings_on_different_lines_pass(self):
        first = chain_at(0.0, 0.635, 4)
        second = chain_at(25.4, 0.635, 4, y=-7.62)
        text = symbol_library("Fixture", body="\n".join(first + second))
        self.assertEqual(findings_for(text, "fixture.kicad_sym", "winding-gap"), [])

    def test_exception_allows_gap(self):
        props = '(property "ki_winding_gap" "15.24 reason: fixture" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))'
        self.assertEqual(self.found(15.24, props=props), [])

    def test_exception_without_reason_is_reported(self):
        props = '(property "ki_winding_gap" "15.24" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))'
        text = symbol_library("Fixture", props, self.body(15.24))
        self.assertEqual(len(findings_for(text, "fixture.kicad_sym", "winding-gap")), 1)
        self.assertEqual(len(findings_for(text, "fixture.kicad_sym", "suppress-missing-reason")), 1)


class ControlTransformerTests(unittest.TestCase):
    """Regression checks on the redrawn control transformer."""

    def pins(self, lib, name):
        path = lint.ROOT / "symbol" / lib
        tree = lint.parse(path.read_text())
        for symbol in lint.top_symbols(tree):
            if symbol[1] == name:
                found = {}
                for pin in lint.pins_of(symbol):
                    at = lint.kid(pin, "at")
                    found[lint.atom(lint.kid(pin, "number"), 1)] = (float(at[1]), float(at[2]))
                return found
        self.fail(f"{name} not in {lib}")

    def test_secondary_reads_9_10_11_12(self):
        # Murrelektronik crosses the inner leads, so 10 sits between 9 and 11.
        for lib, name in (
            ("Power-Murrelektronik.kicad_sym", "MST_208-550_2x115"),
            ("Power-IEC.kicad_sym", "Control Transformer 1P"),
        ):
            pins = self.pins(lib, name)
            xs = [pins[n][0] for n in ("9", "10", "11", "12")]
            self.assertEqual(xs, sorted(xs), name)

    def test_no_manufacturer_part_in_transformer_iec(self):
        text = (lint.ROOT / "symbol" / "Power-IEC.kicad_sym").read_text()
        self.assertNotIn('(property "MFG"', text)
        self.assertNotIn('(property "MPN"', text)


def pin_text(x, y, angle, number):
    return (f'(pin bidirectional line (at {x} {y} {angle}) (length 3.81) '
            f'(name "~" (effects (font (size 1.27 1.27)))) '
            f'(number "{number}" (effects (font (size 1.27 1.27)))))')


class TerminalRowTests(unittest.TestCase):
    ROWS = '(property "ki_terminal_rows" "1 2 PE; 9 10 11" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))'

    def text(self, pins, props=None):
        return symbol_library("Fixture", self.ROWS if props is None else props, "\n".join(pins))

    def found(self, pins, props=None):
        return findings_for(self.text(pins, props), "fixture.kicad_sym", "terminal-row")

    def good(self):
        return [
            pin_text(-5.08, 10.16, 270, "1"), pin_text(0, 10.16, 270, "2"),
            pin_text(5.08, 10.16, 270, "PE"),
            pin_text(-5.08, -10.16, 90, "9"), pin_text(0, -10.16, 90, "10"),
            pin_text(5.08, -10.16, 90, "11"),
        ]

    def test_pe_in_the_row_passes(self):
        self.assertEqual(self.found(self.good()), [])

    def test_pe_off_to_the_side_fails(self):
        # The first MST drawing had PE on the right at y=0, pointing left.
        pins = self.good()
        pins[2] = pin_text(10.16, 0, 180, "PE")
        found = self.found(pins)
        self.assertEqual(len(found), 1)
        self.assertIn(":PE", found[0].where)

    def test_pe_lower_but_same_direction_fails(self):
        pins = self.good()
        pins[2] = pin_text(5.08, 5.08, 270, "PE")
        self.assertEqual(len(self.found(pins)), 1)

    def test_out_of_order_fails(self):
        # 9, 11, 10, 12 side by side reads differently from the strip.
        pins = self.good()
        pins[4] = pin_text(5.08, -10.16, 90, "10")
        pins[5] = pin_text(0, -10.16, 90, "11")
        found = self.found(pins)
        self.assertEqual([f.where for f in found], ["Fixture#row2:order"])

    def test_missing_pin_fails(self):
        self.assertEqual(len(self.found(self.good()[:5])), 1)

    def test_no_property_is_not_checked(self):
        pins = self.good()
        pins[2] = pin_text(10.16, 0, 180, "PE")
        self.assertEqual(self.found(pins, props=""), [])

    def test_real_transformers_declare_rows(self):
        for lib, name in (
            ("Power-Murrelektronik.kicad_sym", "MST_208-550_2x115"),
            ("Power-IEC.kicad_sym", "Control Transformer 1P"),
        ):
            tree = lint.parse((lint.ROOT / "symbol" / lib).read_text())
            symbol = [s for s in lint.top_symbols(tree) if s[1] == name][0]
            self.assertIn("PE", lint.prop_value(symbol, "ki_terminal_rows"))
            self.assertEqual(lint.terminal_row_findings(symbol, name), [])


ISSUE = "https://github.com/bveenema/KiCadIndustrialLibs/issues/8"


class IgnoreTests(unittest.TestCase):
    def test_symbol_and_rule_match(self):
        entries = [(
            "pin-grid",
            "symbol/Safety-IDEM.kicad_sym",
            "SafetySwitch_Magnetic_Non-Contact_2NC_1NO",
            ISSUE,
        )]
        hit = lint.Finding(
            "pin-grid",
            "symbol/Safety-IDEM.kicad_sym",
            "SafetySwitch_Magnetic_Non-Contact_2NC_1NO#2",
        )
        self.assertTrue(lint.finding_ignored(hit, entries))
        other_rule = lint.Finding(
            "pin-length",
            "symbol/Safety-IDEM.kicad_sym",
            "SafetySwitch_Magnetic_Non-Contact_2NC_1NO#2",
        )
        self.assertFalse(lint.finding_ignored(other_rule, entries))
        other_symbol = lint.Finding(
            "pin-grid",
            "symbol/Safety-IDEM.kicad_sym",
            "Other Symbol#1",
        )
        self.assertFalse(lint.finding_ignored(other_symbol, entries))

    def test_locked_library_is_not_ignored(self):
        entries = [(
            "pin-grid",
            "symbol/Power-IEC.kicad_sym",
            "Transformer 1P",
            ISSUE,
        )]
        hit = lint.Finding(
            "pin-grid",
            "symbol/Power-IEC.kicad_sym",
            "Transformer 1P#1",
        )
        self.assertFalse(lint.finding_ignored(hit, entries))
        legacy = lint.Finding(
            "pin-grid",
            "symbol/Power-IEC.kicad_sym",
            "CircuitBreaker_1P#1",
        )
        self.assertTrue(lint.finding_ignored(legacy, [(
            "pin-grid",
            "symbol/Power-IEC.kicad_sym",
            "CircuitBreaker_1P",
            ISSUE,
        )]))

    def test_issue_is_required(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "kicad-sym-lint-ignore.txt"
            path.write_text(
                "pin-grid\tsymbol/Safety-IDEM.kicad_sym\tWidget\n"
                "# a comment\n"
                "pin-grid\tsymbol/Safety-IDEM.kicad_sym\tWidget\tnot-an-issue\n"
            )
            entries, problems = lint.load_ignores(path)
        self.assertEqual(entries, [])
        self.assertEqual(len(problems), 2)

    def test_checked_in_entries_match_a_current_finding(self):
        path = lint.HERE / "kicad-sym-lint-ignore.txt"
        entries, problems = lint.load_ignores(path)
        self.assertEqual(problems, [])
        self.assertTrue(entries)
        findings = []
        for name in (
            "Safety-IDEM.kicad_sym",
            "Safety-Banner.kicad_sym",
            "Motor-StepperOnline.kicad_sym",
        ):
            lint.check_file(lint.ROOT / "symbol" / name, findings)
        for entry in entries:
            self.assertTrue(
                any(lint.finding_ignored(item, [entry]) for item in findings),
                entry,
            )
            self.assertIn("/issues/8", entry[3])
        covered = {(rule, symbol) for rule, _file, symbol, _issue in entries}
        for item in findings:
            key = (item.rule, lint.where_symbol(item.where))
            if key in covered:
                self.assertTrue(lint.finding_ignored(item, entries), item.key())

    def test_full_lint_is_clean(self):
        result = subprocess.run(
            [sys.executable, str(lint.HERE / "kicad_sym_lint.py")],
            cwd=lint.ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertNotIn("error\t", result.stderr)


def power_port_library(name, extra_unit="", pin_type="power_in", power="(power global)", extra=""):
    pin = (
        f'(pin {pin_type} line (at 0 0 0) (length 0) '
        f'(name "~" (effects (font (size 1.27 1.27)))) '
        f'(number "1" (effects (font (size 1.27 1.27)))))'
    )
    body = pin
    desc = f'Power symbol creates a global label with name \\"{name}\\"'
    return f"""(kicad_symbol_lib
  (version 20251024)
  (symbol "{name}"
    {power}
    (pin_numbers (hide yes))
    (pin_names (offset 0) (hide yes))
    (in_bom no)
    (on_board no)
    (property "Reference" "#PWR" (at 0 0 0) (do_not_autoplace no) (hide yes)
      (effects (font (size 1.27 1.27))))
    (property "Value" "{name}" (at 0 1.27 0) (do_not_autoplace yes)
      (effects (font (size 1.27 1.27)) (justify left)))
    (property "Description" "{desc}" (at 0 0 0) (hide yes)
      (effects (font (size 1.27 1.27))))
    (property "ki_keywords" "global power" (at 0 0 0) (hide yes)
      (effects (font (size 1.27 1.27))))
    {extra}
    {extra_unit}
    (symbol "{name}_1_1"
      {body}
    )
  )
)
"""


class PowerSymbolTests(unittest.TestCase):
    def found(self, text, filename="symbol/Power-Symbols.kicad_sym"):
        return findings_for(text, filename, "power-symbol")

    def test_safe_port_description(self):
        text = power_port_library("L1_Safe").replace(
            'Power symbol creates a global label with name \\"L1_Safe\\"',
            "L1 after a safety device (safety contactor, STO output)",
        )
        self.assertEqual(self.found(text), [])

    def test_good_port_passes_device_rules(self):
        text = power_port_library("+24V")
        for rule in (
            "field-center",
            "pin-bidirectional",
            "pin-number-visible",
            "pin-length",
            "power-symbol",
        ):
            self.assertEqual(findings_for(text, "symbol/Power-Symbols.kicad_sym", rule), [])

    def test_missing_autoplace_fails(self):
        text = power_port_library("+24V").replace("(do_not_autoplace yes)", "(do_not_autoplace no)")
        found = self.found(text)
        self.assertTrue(any(item.where.endswith("#Value-autoplace") for item in found), found)

    def test_wrong_description_fails(self):
        text = power_port_library("+24V").replace(
            'Power symbol creates a global label with name \\"+24V\\"',
            "copied from power:AC",
        )
        self.assertTrue(self.found(text))
        self.assertEqual(len(findings_for(text, "symbol/Power-Symbols.kicad_sym", "description")), 1)

    def test_leftover_unit0_fails(self):
        extra = '(symbol "+24V_0_1" (circle (center 0 0) (radius 1.905) (stroke (width 0) (type solid)) (fill (type none))))'
        found = self.found(power_port_library("+24V", extra_unit=extra))
        self.assertTrue(any(item.where.endswith("#unit0") for item in found), found)

    def test_body_graphics_on_a_port_fail(self):
        extra = (
            '(polyline (pts (xy 0 0) (xy -1.27 0)) '
            '(stroke (width 0) (type solid)) (fill (type none)))'
        )
        text = power_port_library("+24V").replace(
            '(symbol "+24V_1_1"',
            '(symbol "+24V_1_1"\n      ' + extra,
        )
        found = self.found(text)
        self.assertTrue(any(item.where.endswith("#graphics") for item in found), found)

    def test_flag_must_not_be_global_power(self):
        text = power_port_library("PWR_FLAG", pin_type="power_out", power="(power global)")
        text = text.replace('"#PWR"', '"#FLG"')
        text = text.replace(
            'Power symbol creates a global label with name \\"PWR_FLAG\\"',
            "Power flag for ERC",
        )
        found = self.found(text)
        self.assertTrue(any("not-global-net" in item.where for item in found), found)

    def test_good_flag_passes(self):
        text = power_port_library("PWR_FLAG", pin_type="power_out", power="")
        text = text.replace('"#PWR"', '"#FLG"')
        text = text.replace('(name "~"', '(name ""')
        text = text.replace(
            'Power symbol creates a global label with name \\"PWR_FLAG\\"',
            "Power flag; place one at the panel feed so ERC sees a power_out driver.",
        )
        self.assertEqual(self.found(text), [])

    def test_flag_pin_name_must_be_empty(self):
        text = power_port_library("PWR_FLAG", pin_type="power_out", power="")
        text = text.replace('"#PWR"', '"#FLG"')
        text = text.replace('(name "~"', '(name ""')
        text = text.replace(
            'Power symbol creates a global label with name \\"PWR_FLAG\\"',
            "Power flag; place one at the panel feed so ERC sees a power_out driver.",
        )
        self.assertEqual(self.found(text), [])
        text = text.replace('(name ""', '(name "pwr"')
        self.assertTrue(any(item.where.endswith("#pin-name") for item in self.found(text)))
        self.assertEqual(findings_for(text, "symbol/Power-Symbols.kicad_sym", "pin-bidirectional"), [])

    def test_library_file_is_clean(self):
        path = lint.ROOT / "symbol" / "Power-Symbols.kicad_sym"
        findings = []
        lint.check_file(path, findings)
        self.assertEqual(findings, [], [item.format() for item in findings])


if __name__ == "__main__":
    unittest.main()
