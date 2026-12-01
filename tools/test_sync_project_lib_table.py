"""Tests for tools/sync_project_lib_table.py.

    python -m unittest test_sync_project_lib_table.py
"""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sync_project_lib_table as sync


WASHline = (
    '\t(lib (name "Washline") (type "KiCad") '
    '(uri "${KIPRJMOD}/lib/Washline.kicad_sym") '
    '(options "") (descr "Project symbols not yet upstream"))'
)
ALPHA = (
    '\t(lib (name "alpha") (type "KiCad") '
    '(uri "${KIPRJMOD}/lib/alpha.kicad_sym") '
    '(options "local-opt") (descr "local descr"))'
)
ZEBRA = (
    '\t(lib (name "Zebra") (type "KiCad") '
    '(uri "${KIPRJMOD}/lib/Zebra.kicad_sym") '
    '(options "") (descr "other submodule"))'
)


def lib_names(text):
    names = []
    for line in text.splitlines():
        if not sync.is_lib_line(line):
            continue
        entry = sync.parse_lib_line(line)
        names.append(entry["name"])
    return names


def capture(argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = sync.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = Path(self.tmp)
        self.symbol = self.root / "schematic" / "lib" / "KiCadIndustrialLibs" / "symbol"
        self.symbol.mkdir(parents=True)
        self.project = self.root / "schematic" / "loader"
        self.project.mkdir()
        self.libs = ("Motor-IEC", "Panel", "PLC-AutomationDirect", "Power-IEC")
        for name in self.libs:
            (self.symbol / (name + ".kicad_sym")).write_text(
                "(kicad_symbol_lib (version 20241209))\n", encoding="utf-8"
            )

    def write_table(self, text):
        path = self.project / "sym-lib-table"
        path.write_bytes(text.encode("utf-8"))
        return path

    def stale_text(self):
        # Panel's URI is the right relative path with Windows backslashes.
        # Motor-IEC's URI is a wrong path, also with backslashes.
        panel_uri = (
            "${KIPRJMOD}\\\\..\\\\lib\\\\KiCadIndustrialLibs\\\\symbol\\\\Panel.kicad_sym"
        )
        motor_uri = "${KIPRJMOD}\\\\lib\\\\KiCadIndustrialLibs\\\\symbol\\\\Motor-IEC.kicad_sym"
        lines = [
            "(sym_lib_table",
            "\t(version 7)",
            ZEBRA,
            '\t(lib (name "Power-Line") (type "KiCad") '
            '(uri "${KIPRJMOD}/../lib/KiCadIndustrialLibs/symbol/Power-Line.kicad_sym") '
            '(options "") (descr "KiCadIndustrialLibs"))',
            '\t(lib (name "Motor-IEC") (type "KiCad") (uri "{0}") '
            '(options "keep-me") (descr "note \\"keep\\""))'.format(motor_uri),
            '\t(lib (name "Fuse-IEC") (type "KiCad") '
            '(uri "${KIPRJMOD}/../lib/KiCadIndustrialLibs/symbol/Fuse-IEC.kicad_sym") '
            '(options "") (descr ""))',
            WASHline,
            ALPHA,
            '\t(lib (name "Panel") (type "KiCad") (uri "{0}") '
            '(options "") (descr ""))'.format(panel_uri),
            ")",
            "",
        ]
        return "\n".join(lines).replace("\n\n", "\n")

    def expected_uri(self, name):
        return "${KIPRJMOD}/../lib/KiCadIndustrialLibs/symbol/" + name + ".kicad_sym"

    def test_add_remove_fix_preserve_and_sort(self):
        result = sync.sync_text(self.stale_text(), self.project, self.symbol)
        self.assertEqual(
            result.added, ["PLC-AutomationDirect", "Power-IEC"]
        )
        self.assertEqual(result.removed, ["Fuse-IEC", "Power-Line"])
        self.assertEqual(result.path_fixed, ["Motor-IEC", "Panel"])
        self.assertEqual(
            lib_names(result.text),
            [
                "alpha",
                "Motor-IEC",
                "Panel",
                "PLC-AutomationDirect",
                "Power-IEC",
                "Washline",
                "Zebra",
            ],
        )
        self.assertIn(WASHline, result.text.splitlines())
        self.assertIn(ALPHA, result.text.splitlines())
        self.assertIn(ZEBRA, result.text.splitlines())
        self.assertIn('\t(version 7)', result.text.splitlines())
        self.assertNotIn("\r", result.text)
        self.assertNotIn("Power-Line", result.text)
        self.assertNotIn("Fuse-IEC", result.text)
        for name in self.libs:
            self.assertIn(self.expected_uri(name), result.text)
        self.assertIn('(options "keep-me")', result.text)
        self.assertIn('(descr "note \\"keep\\"")', result.text)
        self.assertIn('(descr "KiCadIndustrialLibs")', result.text)
        self.assertTrue(result.text.endswith("\n"))
        # Casefold puts Panel before PLC-AutomationDirect. Ordinal would not.
        names = lib_names(result.text)
        self.assertLess(names.index("Panel"), names.index("PLC-AutomationDirect"))
        self.assertLess(names.index("alpha"), names.index("Motor-IEC"))

    def test_idempotent(self):
        first = sync.sync_text(self.stale_text(), self.project, self.symbol)
        second = sync.sync_text(first.text, self.project, self.symbol)
        self.assertEqual(second.text, first.text)
        self.assertEqual(second.added, [])
        self.assertEqual(second.removed, [])
        self.assertEqual(second.path_fixed, [])
        self.assertFalse(second.changed)

    def test_crlf_input_becomes_lf_once(self):
        crlf = self.stale_text().replace("\n", "\r\n")
        first = sync.sync_text(crlf, self.project, self.symbol)
        self.assertNotIn("\r", first.text)
        second = sync.sync_text(first.text, self.project, self.symbol)
        self.assertEqual(second.text, first.text)

    def test_check_ignores_crlf_on_a_current_table(self):
        current = sync.sync_text(self.stale_text(), self.project, self.symbol).text
        table = self.write_table(current.replace("\n", "\r\n"))
        before = table.read_bytes()
        self.assertIn(b"\r\n", before)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = sync.run([table], self.symbol, check=True)
        self.assertEqual(code, 0)
        self.assertEqual(table.read_bytes(), before)
        self.assertIn("up to date", stdout.getvalue())
        self.assertNotIn("---", stdout.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            wrote = sync.run([table], self.symbol)
        self.assertEqual(wrote, 0)
        self.assertEqual(table.read_bytes(), before)

    def test_check_crlf_stale_table_prints_a_diff(self):
        table = self.write_table(self.stale_text().replace("\n", "\r\n"))
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = sync.run([table], self.symbol, check=True)
        self.assertEqual(code, 1)
        self.assertEqual(table.read_bytes().count(b"\r\n") > 0, True)
        text = stdout.getvalue()
        self.assertIn("---", text)
        self.assertIn("+", text)
        self.assertIn("Power-IEC", text)

    def test_version_header_is_kept(self):
        text = self.stale_text().replace("(version 7)", "(version 8)", 1)
        result = sync.sync_text(text, self.project, self.symbol)
        self.assertIn("\t(version 8)", result.text.splitlines())
        self.assertNotIn("(version 7)", result.text)

    def test_windows_backslash_uri(self):
        result = sync.sync_text(self.stale_text(), self.project, self.symbol)
        panel = [
            line for line in result.text.splitlines() if '(name "Panel")' in line
        ]
        self.assertEqual(len(panel), 1)
        self.assertIn(self.expected_uri("Panel"), panel[0])
        self.assertNotIn("\\", panel[0])
        self.assertIn('(descr "KiCadIndustrialLibs")', panel[0])

    def test_stale_symbol_warning_does_not_rewrite_schematic(self):
        table = self.write_table(self.stale_text())
        sch = self.project / "power.kicad_sch"
        sch.write_text(
            "\n".join(
                [
                    "(kicad_sch",
                    '(symbol (lib_id "Power-Line:Fuse") (at 0 0 0))',
                    '(symbol (lib_id "Power-Line:Fuse") (at 1 0 0))',
                    '(symbol (lib_id "Power-Line:Transformer_1P_1S") (at 0 0 0))',
                    '(symbol (lib_id "Power-Line:CircuitBreaker_1P") (at 0 0 0))',
                    '(symbol (lib_id "Transformer-IEC:Transformer 1P") (at 0 0 0))',
                    '(symbol (lib_id "Fuse-IEC:Fuse_2P") (at 0 0 0))',
                    '(symbol (lib_id "Device:R") (at 0 0 0))',
                    '(symbol (lib_id "Washline:Pot") (at 0 0 0))',
                    '(symbol (lib_id "Other:X") (at 0 0 0))',
                    ")",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        before = sch.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            code = sync.run([table], self.symbol, backup=False)
        self.assertEqual(code, 0)
        self.assertEqual(sch.read_bytes(), before)
        result = sync.sync_file(table, self.symbol)
        text = "\n".join(result.warnings)
        self.assertEqual(sum("Power-Line:Fuse\"" in line for line in result.warnings), 1)
        self.assertIn('suggested replacement "Power-IEC:Fuse_1P"', text)
        self.assertIn('suggested replacement "Power-IEC:Transformer 1P"', text)
        self.assertIn(
            'lib_id "Power-Line:CircuitBreaker_1P"',
            text,
        )
        self.assertIn('suggested replacement "Power-IEC:CircuitBreaker_1P"', text)
        self.assertIn('lib_id "Transformer-IEC:Transformer 1P"', text)
        self.assertIn('suggested replacement "Power-IEC:Transformer 1P"', text)
        self.assertIn('suggested replacement "Power-IEC:Fuse_2P"', text)
        self.assertNotIn("Device", text)
        self.assertNotIn("Other:X", text)
        self.assertNotIn("Washline", text)

    def test_check_exit_code_and_dry_run(self):
        table = self.write_table(self.stale_text())
        before = table.read_bytes()
        check_out = io.StringIO()
        with contextlib.redirect_stdout(check_out):
            code = sync.run([table], self.symbol, check=True)
        self.assertEqual(code, 1)
        self.assertEqual(table.read_bytes(), before)
        self.assertIn("---", check_out.getvalue())
        self.assertFalse((self.project / "sym-lib-table.bak").exists())

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            dry = sync.run([table], self.symbol, dry_run=True)
        self.assertEqual(dry, 0)
        self.assertEqual(table.read_bytes(), before)
        self.assertIn("added PLC-AutomationDirect, Power-IEC", stdout.getvalue())
        self.assertIn("removed Fuse-IEC, Power-Line", stdout.getvalue())
        self.assertIn("path-fixed Motor-IEC, Panel", stdout.getvalue())
        self.assertIn("(not written)", stdout.getvalue())

        with contextlib.redirect_stdout(io.StringIO()):
            wrote = sync.run([table], self.symbol, backup=True)
        self.assertEqual(wrote, 0)
        self.assertNotEqual(table.read_bytes(), before)
        backup = self.project / "sym-lib-table.bak"
        self.assertEqual(backup.read_bytes(), before)
        self.assertNotIn(b"\r", table.read_bytes())

        with contextlib.redirect_stdout(io.StringIO()):
            again = sync.run([table], self.symbol, check=True)
        self.assertEqual(again, 0)
        backup_after = backup.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            sync.run([table], self.symbol, backup=True)
        self.assertEqual(backup.read_bytes(), backup_after)


class DiscoveryTest(unittest.TestCase):
    def test_iter_tables_skips_the_submodule_and_git(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        kil = root / "schematic" / "lib" / "KiCadIndustrialLibs"
        (kil / "symbol").mkdir(parents=True)
        (kil / "sym-lib-table").write_text("(sym_lib_table)\n", encoding="utf-8")
        (root / ".git").mkdir()
        (root / ".git" / "sym-lib-table").write_text("(sym_lib_table)\n", encoding="utf-8")
        proj = root / "schematic" / "loader"
        proj.mkdir(parents=True)
        (proj / "sym-lib-table").write_text("(sym_lib_table)\n", encoding="utf-8")
        nested = root / "other" / "nested"
        nested.mkdir(parents=True)
        (nested / "sym-lib-table").write_text("(sym_lib_table)\n", encoding="utf-8")
        found = list(sync.iter_tables(root, kil))
        self.assertEqual(sorted(path.parent.name for path in found), ["loader", "nested"])

    def test_no_args_outside_a_submodule(self):
        code, _stdout, stderr = capture([])
        self.assertEqual(code, 2)
        self.assertIn("superproject", stderr)

    def test_refuses_the_checkout_table(self):
        own = sync.kil_root() / "sym-lib-table"
        code, _stdout, stderr = capture([os.fspath(own)])
        self.assertEqual(code, 2)
        self.assertIn("inside", stderr)


class CliTest(unittest.TestCase):
    def test_check_exit_code_and_windows_backslash_argument(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        project = root / "loader"
        project.mkdir()
        table = project / "sym-lib-table"
        wash = (
            "(sym_lib_table\n"
            "\t(version 7)\n"
            + WASHline
            + "\n"
            '\t(lib (name "Power-Line") (type "KiCad") '
            '(uri "${KIPRJMOD}/missing/Power-Line.kicad_sym") '
            '(options "") (descr "KiCadIndustrialLibs"))\n'
            ")\n"
        )
        table.write_bytes(wash.encode("utf-8"))
        sch = project / "sheet.kicad_sch"
        sch.write_bytes(b'(kicad_sch (symbol (lib_id "Power-Line:Fuse") (at 0 0 0)))\n')
        sch_before = sch.read_bytes()

        code, stdout, _stderr = capture(["--check", os.fspath(table)])
        self.assertEqual(code, 1)
        self.assertIn("Power-Line", stdout)
        self.assertEqual(table.read_bytes(), wash.encode("utf-8"))
        self.assertIn("---", stdout)

        windows_arg = os.fspath(project).replace("/", "\\")
        code, stdout, _stderr = capture(["--dry-run", windows_arg])
        self.assertEqual(code, 0)
        self.assertIn("not written", stdout)
        self.assertEqual(table.read_bytes(), wash.encode("utf-8"))

        code, stdout, _stderr = capture(["--backup", windows_arg])
        self.assertEqual(code, 0)
        self.assertNotEqual(table.read_bytes(), wash.encode("utf-8"))
        self.assertEqual((project / "sym-lib-table.bak").read_bytes(), wash.encode("utf-8"))
        updated = table.read_text(encoding="utf-8")
        self.assertIn(WASHline, updated.splitlines())
        self.assertNotIn("Power-Line", updated)
        self.assertIn('(name "Power-IEC")', updated)
        self.assertIn('(name "Passive-IEC")', updated)
        self.assertIn("\t(version 7)", updated.splitlines())
        self.assertNotIn("\r", updated)
        self.assertNotIn("\\", updated)
        self.assertTrue(all("${KIPRJMOD}/" in line for line in updated.splitlines() if "(uri " in line))
        self.assertEqual(sch.read_bytes(), sch_before)
        self.assertIn('suggested replacement "Power-IEC:Fuse_1P"', stdout)

        code, stdout, _stderr = capture(["--check", os.fspath(table)])
        self.assertEqual(code, 0)
        self.assertIn("up to date", stdout)
        self.assertNotIn("---", stdout)


if __name__ == "__main__":
    unittest.main()
