#!/usr/bin/env python3
"""Point a consumer project's sym-lib-table at this KiCadIndustrialLibs checkout.

The script is run by hand. It is not a hook. Library names come from the
``symbol/`` directory next to this file, so run the copy that lives in the
checkout you want projects to use (the git submodule in the consumer repo).

With no arguments, ask git for the superproject that contains this checkout
and update every ``sym-lib-table`` under that root except tables inside the
submodule. The working directory does not matter:

    python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py

Or pass KiCad project directories, ``sym-lib-table`` paths, or both:

    python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py schematic/loader
    python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py schematic/loader/sym-lib-table

A KIL row is any library whose URI points at this checkout's ``symbol/``
directory, or whose name is one of those libraries. Missing libraries are
added. A KIL row whose file is gone is removed. A KIL row that points at the
wrong place is rewritten to ``${KIPRJMOD}/<relative>/symbol/<Name>.kicad_sym``
with forward slashes. Paths are never absolute. Project-local libraries and
other submodules are copied through unchanged, including options and
description. A kept KIL row keeps a filled-in options and description. A
blank description becomes ``KiCadIndustrialLibs``.

Rows are sorted by name with the same key as washline's
``tools/fix_lib_tables.py``: casefold, then the original spelling, then the
original position. A rewrite uses LF line endings. ``--check`` compares
lines, so a Windows checkout of the same lines with CRLF is not out of date.
The ``(version N)`` line is left as it is.

``--dry-run`` prints the summary and does not write. ``--check`` prints a
diff and exits nonzero when a table would change, for a consumer pre-commit
or CI job. ``--backup`` writes ``sym-lib-table.bak`` before a table is
replaced. A normal run prints what it added, removed, and path-fixed.

``*.kicad_sch`` files beside the table are only read. A ``lib_id`` whose
library is not in the updated table is a warning when that library was in
the old table or in the rename map from PR #16. The warning names the
replacement library, and ``Fuse`` / ``Transformer_1P_1S`` when those symbols
moved.
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import subprocess
import sys
from pathlib import Path


DEFAULT_DESCR = "KiCadIndustrialLibs"

# Library nicknames removed or folded in PR #16, and the library that now
# holds those symbols. Symbol renames apply on top of the library rename.
LIBRARY_RENAMES = {
    "Power-Line": "Power-IEC",
    "Fuse-IEC": "Power-IEC",
    "Transformer-IEC": "Power-IEC",
    "Fuse-Eaton": "Power-Eaton",
    "Fuse-Littelfuse": "Power-Littelfuse",
    "Fuse-AutomationDirect": "Power-AutomationDirect",
    "Transformer-Murrelektronik": "Power-Murrelektronik",
}

SYMBOL_RENAMES = {
    "Fuse": "Fuse_1P",
    "Transformer_1P_1S": "Transformer 1P",
}

LIB_ID_RE = re.compile(r'\(lib_id\s+"([^"]*)"')
USAGE = """\
examples:
  python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py
  python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py schematic/loader
  python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py schematic/loader/sym-lib-table
  python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py --check
  python schematic/lib/KiCadIndustrialLibs/tools/sync_project_lib_table.py --dry-run schematic/loader
"""


class UsageError(Exception):
    pass


class SyncResult(object):
    def __init__(self, original, text, added, removed, path_fixed, old_names, new_names):
        self.original = original
        self.text = text
        self.added = added
        self.removed = removed
        self.path_fixed = path_fixed
        self.old_names = old_names
        self.new_names = new_names
        self.warnings = []

    @property
    def changed(self):
        # Compare lines, not raw bytes. splitlines() treats LF and CRLF as
        # the same break, which is also what the diff prints. A Windows
        # checkout with core.autocrlf stores CRLF; failing --check on that
        # alone would report a stale table and then print an empty diff.
        return self.text.splitlines() != self.original.splitlines()


def kil_root():
    return Path(__file__).resolve().parents[1]


def symbol_directory():
    return kil_root() / "symbol"


def library_names(symbol_dir):
    symbol_dir = Path(symbol_dir)
    if not symbol_dir.is_dir():
        raise ValueError("no symbol directory at {0}".format(symbol_dir))
    names = []
    for path in symbol_dir.glob("*.kicad_sym"):
        if path.is_file() and path.name.endswith(".kicad_sym"):
            names.append(path.name[: -len(".kicad_sym")])
    if not names:
        raise ValueError("no .kicad_sym files in {0}".format(symbol_dir))
    return names


def superproject_root(start):
    """Working tree of the repo that contains this checkout as a submodule."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-superproject-working-tree"],
            cwd=os.fspath(start),
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    text = result.stdout.strip()
    if not text:
        return None
    return Path(text)


def is_within(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
    except ValueError:
        return False
    return True


def iter_tables(root, kil_root_path):
    """Every sym-lib-table under root that is not inside the KIL checkout."""
    found = []
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        if current.name == ".git" or is_within(current, kil_root_path):
            dirnames[:] = []
            continue
        dirnames[:] = [name for name in dirnames if name != ".git"]
        if "sym-lib-table" in filenames:
            found.append(current / "sym-lib-table")
    return sorted(found)


def as_path(raw):
    """Accept a Windows path on a host that treats ``\\`` as a normal character."""
    path = Path(raw)
    if path.exists():
        return path
    flipped = Path(str(raw).replace("\\", "/"))
    if flipped != path and flipped.exists():
        return flipped
    return path


def tables_from_user_path(raw, kil_root_path):
    path = as_path(raw)
    if not path.exists():
        raise UsageError("{0}: not found".format(raw))
    if path.is_file():
        if path.name != "sym-lib-table":
            raise UsageError("{0}: expected a sym-lib-table file".format(raw))
        if is_within(path, kil_root_path):
            raise UsageError(
                "{0}: inside the KiCadIndustrialLibs checkout; pass a consumer project".format(raw)
            )
        return [path]
    direct = path / "sym-lib-table"
    if direct.is_file():
        if is_within(direct, kil_root_path):
            raise UsageError(
                "{0}: inside the KiCadIndustrialLibs checkout; pass a consumer project".format(raw)
            )
        return [direct]
    found = list(iter_tables(path, kil_root_path))
    if not found:
        raise UsageError("{0}: no sym-lib-table found".format(raw))
    return found


def collect_tables(paths, kil_root_path):
    if not paths:
        super_root = superproject_root(kil_root_path)
        if super_root is None:
            raise UsageError(
                "KiCadIndustrialLibs is not checked out as a submodule "
                "(git rev-parse --show-superproject-working-tree is empty). "
                "Pass a project directory or a sym-lib-table path."
            )
        found = list(iter_tables(super_root, kil_root_path))
        if not found:
            raise UsageError(
                "no sym-lib-table under {0} outside the submodule".format(super_root)
            )
        return found
    tables = []
    for raw in paths:
        tables.extend(tables_from_user_path(raw, kil_root_path))
    # A project dir and its table can both be passed. Keep the first.
    unique = []
    seen = set()
    for table in tables:
        key = os.fspath(table.resolve())
        if key in seen:
            continue
        seen.add(key)
        unique.append(table)
    return unique


def display_path(path):
    path = Path(path)
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _parse_node(text, pos):
    length = len(text)
    while pos < length and text[pos].isspace():
        pos += 1
    if pos >= length or text[pos] != "(":
        raise ValueError("expected '('")
    pos += 1
    items = []
    while True:
        while pos < length and text[pos].isspace():
            pos += 1
        if pos >= length:
            raise ValueError("unclosed '('")
        if text[pos] == ")":
            return items, pos + 1
        if text[pos] == "(":
            node, pos = _parse_node(text, pos)
            items.append(node)
            continue
        if text[pos] == '"':
            pos += 1
            chars = []
            while pos < length:
                char = text[pos]
                if char == "\\":
                    pos += 1
                    if pos >= length:
                        raise ValueError("dangling escape")
                    chars.append(text[pos])
                    pos += 1
                    continue
                if char == '"':
                    pos += 1
                    break
                chars.append(char)
                pos += 1
            else:
                raise ValueError("unterminated string")
            items.append(("s", "".join(chars)))
            continue
        end = pos
        while end < length and not text[end].isspace() and text[end] not in "()":
            end += 1
        if end == pos:
            raise ValueError("empty atom")
        items.append(("a", text[pos:end]))
        pos = end


def parse_form(text):
    form, pos = _parse_node(text, 0)
    if text[pos:].strip():
        raise ValueError("trailing junk")
    return form


def render_node(node):
    if isinstance(node, tuple) and node[0] == "s":
        escaped = node[1].replace("\\", "\\\\").replace('"', '\\"')
        return '"' + escaped + '"'
    if isinstance(node, tuple) and node[0] == "a":
        return node[1]
    if isinstance(node, list):
        return "(" + " ".join(render_node(item) for item in node) + ")"
    raise TypeError("cannot render {0!r}".format(node))


def is_lib_line(line):
    stripped = line.lstrip(" \t")
    return stripped.startswith("(lib ") or stripped.startswith("(lib(") or stripped.startswith("(lib\t")


def _prop_nodes(form):
    props = {}
    extras = []
    for item in form[1:]:
        if (
            isinstance(item, list)
            and item
            and isinstance(item[0], tuple)
            and item[0][0] == "a"
            and len(item) >= 2
            and isinstance(item[1], tuple)
            and item[1][0] in ("s", "a")
        ):
            key = item[0][1]
            if key in ("name", "type", "uri", "options", "descr") and key not in props:
                props[key] = item[1][1]
                continue
        extras.append(item)
    return props, extras


def parse_lib_line(line):
    form = parse_form(line.strip())
    if not form or form[0] != ("a", "lib"):
        raise ValueError("not a lib form")
    props, extras = _prop_nodes(form)
    if not props.get("name") or props.get("uri") is None:
        raise ValueError("lib entry needs name and uri")
    return {
        "name": props["name"],
        "uri": props["uri"],
        "options": props.get("options"),
        "descr": props.get("descr"),
        "extras": extras,
        "raw": line,
    }


def canonical_uri(project_dir, symbol_dir, name):
    target = Path(symbol_dir) / (name + ".kicad_sym")
    try:
        rel = os.path.relpath(os.fspath(target), os.fspath(project_dir))
    except ValueError as exc:
        raise ValueError(
            "cannot make a ${{KIPRJMOD}} path from {0} to {1}".format(project_dir, target)
        ) from exc
    rel = rel.replace("\\", "/")
    if rel.startswith("/") or (len(rel) >= 2 and rel[1] == ":"):
        raise ValueError("refusing an absolute library path for {0}".format(name))
    return "${KIPRJMOD}/" + rel


def resolve_uri(uri, project_dir):
    """Filesystem path a URI points at, or None when an env var hides it."""
    text = uri.strip().replace("\\", "/")
    if not text:
        return None
    if text.startswith("${") and not text.startswith("${KIPRJMOD}"):
        return None
    if text.startswith("${KIPRJMOD}"):
        rest = text[len("${KIPRJMOD}") :]
        if rest.startswith("/"):
            rest = rest[1:]
        parts = [part for part in rest.split("/") if part != ""]
        return Path(project_dir).joinpath(*parts) if parts else Path(project_dir)
    if text.lower().startswith("file:"):
        return None
    if text.startswith("/") or re.match(r"^[A-Za-z]:/", text):
        return Path(text)
    parts = [part for part in text.split("/") if part not in ("", ".")]
    return Path(project_dir).joinpath(*parts) if parts else Path(project_dir)


def path_inside(path, root):
    if path is None:
        return False
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return False
    return True


def symbol_stem(path):
    if path is None:
        return None
    name = Path(path).name
    if name.endswith(".kicad_sym"):
        return name[: -len(".kicad_sym")]
    return None


def mentions_symbol_dir(uri, symbol_dir):
    text = uri.replace("\\", "/").casefold()
    folder_names = {Path(symbol_dir).parent.name, "KiCadIndustrialLibs"}
    for folder in folder_names:
        if not folder:
            continue
        if (folder.casefold() + "/symbol/") in text:
            return True
    return False


def classify(entry, project_dir, symbol_dir, kil_names):
    """Return ``(kind, target)``.

    ``kind`` is ``keep`` (write a KIL URI for ``target``), ``drop`` (the KIL
    file is gone), or ``local`` (not a KIL row). The library name wins when
    it is a current KIL library. A different nickname that still points at a
    file in ``symbol/`` is kept and retargeted at that file.
    """
    resolved = resolve_uri(entry["uri"], project_dir)
    inside = path_inside(resolved, symbol_dir)
    stem = symbol_stem(resolved)
    if entry["name"] in kil_names:
        return "keep", entry["name"]
    if inside and stem in kil_names:
        return "keep", stem
    if inside or mentions_symbol_dir(entry["uri"], symbol_dir):
        return "drop", None
    if entry["name"] in LIBRARY_RENAMES or stem in LIBRARY_RENAMES:
        return "drop", None
    return "local", None


def kept_descr(descr):
    if descr is None or descr.strip() == "":
        return DEFAULT_DESCR
    return descr


def render_kil(entry, uri, indent):
    options = "" if entry["options"] is None else entry["options"]
    parts = [
        "(name {0})".format(render_node(("s", entry["name"]))),
        '(type "KiCad")',
        "(uri {0})".format(render_node(("s", uri))),
        "(options {0})".format(render_node(("s", options))),
        "(descr {0})".format(render_node(("s", kept_descr(entry["descr"])))),
    ]
    rendered = "(lib " + " ".join(parts)
    for extra in entry["extras"]:
        rendered += " " + render_node(extra)
    rendered += ")"
    return indent + rendered


def render_new(name, uri, indent):
    blank = {"name": name, "options": "", "descr": None, "extras": []}
    return render_kil(blank, uri, indent)


def table_indent(entries):
    for entry in entries:
        match = re.match(r"[ \t]*", entry["raw"])
        if match and match.group(0):
            return match.group(0)
    return "\t"


def assemble(original, lib_lines):
    head = []
    tail = []
    seen_lib = False
    for line in original.splitlines():
        if is_lib_line(line):
            seen_lib = True
            continue
        if seen_lib:
            tail.append(line)
        else:
            head.append(line)
    if not seen_lib and head and head[-1].strip() == ")":
        tail = [head.pop()]
    return "\n".join(head + list(lib_lines) + tail) + "\n"


def sort_key(name, index):
    # Same key as washline tools/fix_lib_tables.py. Case-sensitive ordinal
    # would put PLC-AutomationDirect before Panel and the two tools would
    # keep resorting the table.
    return (name.casefold(), name, index)


def unique_sorted(names):
    return sorted(set(names), key=lambda name: (name.casefold(), name))


def sync_text(text, project_dir, symbol_dir):
    if "(sym_lib_table" not in text:
        raise ValueError("not a sym_lib_table")
    kil_names = set(library_names(symbol_dir))
    project_dir = Path(project_dir)
    entries = []
    for index, line in enumerate(text.splitlines()):
        if not is_lib_line(line):
            continue
        try:
            entry = parse_lib_line(line)
        except ValueError as exc:
            raise ValueError("line {0}: {1}".format(index + 1, exc)) from exc
        entry["index"] = index
        entries.append(entry)

    indent = table_indent(entries)
    rows = []
    removed = []
    path_fixed = []
    seen_names = set()
    for entry in entries:
        kind, target = classify(entry, project_dir, symbol_dir, kil_names)
        if kind == "local":
            rows.append((entry["name"], entry["index"], entry["raw"]))
            seen_names.add(entry["name"])
            continue
        if kind == "drop":
            removed.append(entry["name"])
            continue
        nickname = entry["name"]
        if nickname in seen_names and nickname == target:
            continue
        uri = canonical_uri(project_dir, symbol_dir, target)
        if entry["uri"] != uri:
            path_fixed.append(nickname)
        # An alias keeps its nickname and points at `target`'s file.
        rendered_entry = dict(entry)
        rendered_entry["name"] = nickname
        rows.append((nickname, entry["index"], render_kil(rendered_entry, uri, indent)))
        seen_names.add(nickname)

    added = []
    extra_index = 10**9
    for name in kil_names:
        if name in seen_names:
            continue
        added.append(name)
        uri = canonical_uri(project_dir, symbol_dir, name)
        rows.append((name, extra_index, render_new(name, uri, indent)))
        extra_index += 1
        seen_names.add(name)

    rows.sort(key=lambda row: sort_key(row[0], row[1]))
    new_text = assemble(text, [row[2] for row in rows])
    return SyncResult(
        original=text,
        text=new_text,
        added=unique_sorted(added),
        removed=unique_sorted(removed),
        path_fixed=unique_sorted(path_fixed),
        old_names=set(entry["name"] for entry in entries),
        new_names=set(row[0] for row in rows),
    )


def suggested_replacement(lib, symbol):
    new_lib = LIBRARY_RENAMES.get(lib)
    if new_lib is None:
        return None
    return "{0}:{1}".format(new_lib, SYMBOL_RENAMES.get(symbol, symbol))


def find_warnings(project_dir, old_names, new_names):
    """Stale ``lib_id`` values in schematics next to the project table.

    Global KiCad libraries (``Device``, ``power``, ...) are not listed in a
    project table, so a reference is reported only when the old table had
    that library or PR #16 renamed it. Schematics are not modified.
    """
    project_dir = Path(project_dir)
    interesting = set(old_names) | set(LIBRARY_RENAMES)
    warnings = []
    seen = set()
    for sch in sorted(project_dir.glob("*.kicad_sch")):
        if not sch.is_file():
            continue
        try:
            body = sch.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append("warning: {0}: {1}".format(display_path(sch), exc))
            continue
        for match in LIB_ID_RE.finditer(body):
            token = match.group(1)
            if ":" not in token:
                continue
            lib, symbol = token.split(":", 1)
            if lib in new_names or lib not in interesting:
                continue
            key = (sch.name, lib, symbol)
            if key in seen:
                continue
            seen.add(key)
            message = '{0}: lib_id "{1}" references library "{2}", which is not in the table'.format(
                display_path(sch), token, lib
            )
            replacement = suggested_replacement(lib, symbol)
            if replacement:
                message += '; suggested replacement "{0}"'.format(replacement)
            warnings.append("warning: " + message)
    warnings.sort()
    return warnings


def sync_file(table_path, symbol_dir):
    table_path = Path(table_path)
    data = table_path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("not valid UTF-8") from exc
    result = sync_text(text, table_path.parent, symbol_dir)
    result.warnings = find_warnings(table_path.parent, result.old_names, result.new_names)
    result.original_bytes = data
    return result


def summary_text(result):
    bits = []
    if result.added:
        bits.append("added " + ", ".join(result.added))
    if result.removed:
        bits.append("removed " + ", ".join(result.removed))
    if result.path_fixed:
        bits.append("path-fixed " + ", ".join(result.path_fixed))
    if result.changed and not bits:
        bits.append("normalized")
    if not bits:
        return "up to date"
    return "; ".join(bits)


def format_diff(display, old, new):
    lines = difflib.unified_diff(
        old.splitlines(),
        new.splitlines(),
        fromfile=display,
        tofile=display,
        lineterm="",
    )
    return "\n".join(lines)


def process_table(table_path, symbol_dir, check, dry_run, backup):
    display = display_path(table_path)
    try:
        result = sync_file(table_path, symbol_dir)
    except ValueError as exc:
        print("{0}: {1}".format(display, exc), file=sys.stderr)
        return 1
    line = "{0}: {1}".format(display, summary_text(result))
    if dry_run and result.changed:
        line += " (not written)"
    print(line)
    for warning in result.warnings:
        print(warning)
    if check and result.changed:
        print(format_diff(display, result.original, result.text))
    if result.changed and not check and not dry_run:
        if backup:
            backup_path = table_path.with_name(table_path.name + ".bak")
            backup_path.write_bytes(result.original_bytes)
        # Write bytes so Windows does not turn LF into CRLF.
        table_path.write_bytes(result.text.encode("utf-8"))
    if check and result.changed:
        return 1
    return 0


def run(tables, symbol_dir, check=False, dry_run=False, backup=False):
    try:
        library_names(symbol_dir)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    status = 0
    for table in tables:
        status = max(status, process_table(table, symbol_dir, check, dry_run, backup))
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Update project sym-lib-table entries for the KiCadIndustrialLibs "
            "checkout that contains this script. Run it by hand after pulling "
            "the submodule. With no paths, update every sym-lib-table in the "
            "git superproject except tables inside this checkout."
        ),
        epilog=USAGE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="KiCad project directories or sym-lib-table files. Default: every table in the superproject.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="print a diff and exit nonzero if a table would change; do not write",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print added, removed, and path-fixed rows; do not write",
    )
    parser.add_argument(
        "--backup",
        action="store_true",
        help="write sym-lib-table.bak beside a table before replacing it",
    )
    args = parser.parse_args(argv)
    try:
        tables = collect_tables(args.paths, kil_root())
    except UsageError as exc:
        print(exc, file=sys.stderr)
        return 2
    return run(
        tables,
        symbol_directory(),
        check=args.check,
        dry_run=args.dry_run,
        backup=args.backup,
    )


if __name__ == "__main__":
    sys.exit(main())
