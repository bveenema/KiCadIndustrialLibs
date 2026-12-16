#!/usr/bin/env python3
"""Symbol rules for KiCadIndustrialLibs.

Checks .kicad_sym libraries for the symbol rules used on new IEC parts:
reference and value centered at 0,0; keywords filled in; descriptions that
do not mention where a symbol came from; pins on a 200 mil (5.08 mm) grid,
150 mil (3.81 mm) long, bidirectional, with numbers shown and the inner end
on the body; winding curls at an approved radius; a symbol that names a
parent needs that parent in the same library; a single orderable part
stands alone; manufacturer parts stay out of
*-IEC libraries; a datasheet link is a document, not a web page; separate
windings on one baseline sit no more than one grid step apart (two grid
steps when the symbol has only two winding sections); global power symbols
follow KLC S7.1 (visible power_in, length 0, hidden #PWR) instead of the
device pin rules. A winding
curl is a run of semicircles chained on a straight line. Other arcs are not
checked.

Existing violations are listed in tools/kicad-sym-lint-baseline.txt and do
not fail the run. Symbols that still need a redraw are listed in
tools/kicad-sym-lint-ignore.txt, one symbol and one rule per line, each
citing the issue that tracks the fix. Delete that line when the symbol is
fixed. The libraries in LOCKED_LIBS (Power-Murrelektronik) and the
transformer symbols in LOCKED_SYMBOLS (the IEC transformer drawings in
Power-IEC) are never grandfathered and cannot be suppressed or ignored.

    python tools/kicad_sym_lint.py [files...]
    python tools/kicad_sym_lint.py --write-baseline

Exit 1 when any error is not suppressed, not in the baseline, and not
covered by a tracked ignore.
"""
import argparse
import math
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("kicad_sym_lint needs PyYAML. pip install pyyaml")

GRID = 5.08  # 200 mil
PIN_STD = 3.81  # 150 mil
PIN_IO = 7.62  # 300 mil, PLC and panel IO cards
# Default winding curl. Transformer windings and the two-hump coil on the
# PowerEntryModule symbols are this radius.
CURL_R = 0.635
CURL_TOL = 0.02
# Endpoints this close are the same point. A 0.254 mm pigtail gap is not a join.
JOIN_TOL = 0.05
# How far an endpoint may sit off the straight baseline of a run.
LINE_TOL = 0.05
# |chord - 2r| for an arc to count as a semicircle.
CHORD_TOL = 0.05
# Other winding-curl radii measured in symbol/. 0.508 mm is 20 mil, the
# semicircle on cable pigtail tails (CablesConnectors Pigtail_* and the
# AutomationDirect M12 cable symbols). Those drawings leave a 0.254 mm gap,
# so the rule does not call them a winding. A winding that does chain at
# this radius is the tight curl those symbols already use. No larger chained
# winding radius is present in the libraries.
APPROVED_WINDING_CURLS = (0.508,)
WINDING_CURL_RE = re.compile(
    r"^\s*([0-9]*\.?[0-9]+)\s+reason:\s*(\S.*?)\s*$"
)
EPS = 0.02
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# Whole libraries kept on the house rules. No baseline, no suppressions.
# The IEC transformer drawings moved into Power-IEC, which also holds the
# older Power-Line symbols, so those drawings are locked by name below.
LOCKED_LIBS = ("Power-Murrelektronik.kicad_sym",)
LOCKED_SYMBOLS = {
    "Power-IEC.kicad_sym": frozenset((
        "AutoTransformer 1P",
        "AutoTransformer 1P Voltage Regulation",
        "AutoTransformer 3P",
        "Control Transformer 1P",
        "Current Transformer",
        "Current Transformer 1 Core 2 Windings",
        "Current Transformer 2 Cores 2 Windings",
        "Transformer 1P",
        "Transformer 3P",
        "Transformer 3P Bank",
    )),
}
# Generic libraries. Every symbol in one is a generic drawn to the IEC
# standards, so it carries no manufacturer or part number.
GENERIC_LIB_RE = re.compile(r"-IEC$", re.I)
# Largest empty span between two windings on one baseline. It depends on how
# many winding sections the whole symbol draws. A part with three or more
# sections (a multi-tap primary in two sections plus two secondaries) gets
# wide fast, so its sections sit one grid step apart. A part with only two
# sections (a current transformer with two secondaries) may leave two grid
# steps between them.
WINDING_GAP_TIGHT = GRID
WINDING_GAP_LOOSE = 2 * GRID
WINDING_GAP_TIGHT_FROM = 3

RULES = (
    "parse",
    "field-center",
    "pin-grid",
    "pin-length",
    "keywords",
    "description",
    "extends-parent",
    "pin-number-visible",
    "pin-end-on-body",
    "pin-bidirectional",
    "arc-radius",
    "generic-lib-manufacturer",
    "datasheet-document",
    "winding-gap",
    "terminal-row",
    "power-symbol",
)

MESSAGES = {
    "parse": "This library is not valid KiCad s-expression and was not checked.",
    "field-center": "Put Reference and Value at 0,0.",
    "pin-grid": "Move this pin onto the 5.08 mm (200 mil) grid.",
    "pin-length": "Pin length must be 3.81 mm (150 mil). PLC and panel IO symbols may use 7.62 mm (300 mil). Global power symbols and PWR_FLAG use length 0.",
    "keywords": "Fill in ki_keywords.",
    "description": "Write a description, and do not say what the symbol was derived from.",
    "extends-parent": "A symbol that extends another needs that parent in the same library.",
    "pin-number-visible": "Show pin numbers. Do not hide pin_numbers.",
    "pin-end-on-body": "The inner end of this pin does not meet the symbol body.",
    "pin-bidirectional": "Use bidirectional pins rather than passive, input, or output.",
    "arc-radius": "This winding curl is not an approved radius. The default is 0.635 mm. Set ki_winding_curl with a reason to allow another size on this symbol.",
    "generic-lib-manufacturer": "This symbol names a manufacturer (MFG or MPN) but sits in a *-IEC generic library. Move it to a <Category>-<Manufacturer> library.",
    "datasheet-document": "Datasheet must link the document itself: a .pdf URL, or a download URL listed under datasheet_downloads in tools/kicad-sym-lint.yaml. A bare domain or a product page is not a datasheet.",
    "winding-gap": "Two windings on one baseline are too far apart. With 3 or more winding sections in the symbol the gap is at most 5.08 mm (one grid step); with 2 sections it is at most 10.16 mm.",
    "terminal-row": "A pin listed in ki_terminal_rows is missing, off its row, facing another way, or out of order. Every terminal on one strip, shield and PE included, sits in that strip's row in strip order.",
    "power-symbol": "A global power symbol needs (power global), one visible power_in pin of length 0 named ~, hidden #PWR, Value equal to the symbol name with do_not_autoplace, no body graphics, and Description matching that net name. PWR_FLAG needs a visible power_out pin with an empty pin name like stock KiCad, is not a global power net, and is excluded from BOM and board. Do not keep a leftover _0_1 unit.",
    "suppress-missing-reason": "A kicad-sym-lint suppression has no reason.",
}

DERIVED_RE = re.compile(
    r"\b(derived from|extends|based on|copied from|upstream of|cloned from)\b",
    re.I,
)
SUPPRESS_RE = re.compile(
    r"kicad-sym-lint:\s*suppress\s+([a-z0-9-]+)(?:\s+reason:\s*([^\n\"]+))?",
    re.I,
)
# A tracked ignore cites either #123 or the issue's GitHub URL.
ISSUE_RE = re.compile(
    r"^(?:#\d+|https://github\.com/[^/\s]+/[^/\s]+/issues/\d+)/?$"
)
IO_LIB = re.compile(r"^(PLC|Panel)(-|$)", re.I)


def tokenize(text):
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c in "()":
            yield c
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                else:
                    buf.append(text[j])
                    j += 1
            yield ("S", "".join(buf))
            i = j + 1
        else:
            j = i
            while j < n and text[j] not in " \t\r\n()":
                j += 1
            yield text[i:j]
            i = j


def parse(text):
    stack = [[]]
    for tok in tokenize(text):
        if tok == "(":
            stack.append([])
        elif tok == ")":
            node = stack.pop()
            stack[-1].append(node)
        else:
            stack[-1].append(tok[1] if isinstance(tok, tuple) else tok)
    if len(stack) != 1 or not stack[0]:
        raise ValueError("unbalanced s-expression")
    return stack[0][0]


def kids(node, name):
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == name]


def kid(node, name):
    found = kids(node, name)
    return found[0] if found else None


def atom(node, index, default=""):
    if node is None or len(node) <= index:
        return default
    return node[index]


def fnum(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def prop_value(node, name):
    for prop in kids(node, "property"):
        if len(prop) > 2 and prop[1] == name:
            return prop[2] if isinstance(prop[2], str) else ""
    return ""


def prop_node(node, name):
    for prop in kids(node, "property"):
        if len(prop) > 2 and prop[1] == name:
            return prop
    return None


def on_grid(value):
    return abs(value / GRID - round(value / GRID)) * GRID < 0.01


def near(a, b, tol=0.05):
    return abs(a - b) <= tol


class Finding:
    def __init__(self, rule, path, where):
        self.rule = rule
        self.path = path
        self.where = where

    @property
    def message(self):
        return MESSAGES[self.rule]

    def key(self):
        return f"{self.rule}\t{self.path}\t{self.where}"

    def format(self):
        return f"{self.rule}\t{self.path}\t{self.where}\t{self.message}"


def load_config(path):
    data = {}
    if path.is_file():
        data = yaml.safe_load(path.read_text()) or {}
    severity = {rule: "error" for rule in RULES}
    for rule, level in (data.get("severity") or {}).items():
        if rule in severity and level in ("error", "warn", "off"):
            severity[rule] = level
    suppress = []
    for item in data.get("suppress") or []:
        if isinstance(item, dict):
            suppress.append(item)
    downloads = []
    for item in data.get("datasheet_downloads") or []:
        if isinstance(item, dict) and item.get("pattern") and reason_ok(item.get("reason", "")):
            downloads.append(item["pattern"])
    DATASHEET_DOWNLOADS[:] = downloads
    return severity, suppress


def load_baseline(path):
    keys = set()
    if not path.is_file():
        return keys
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 3:
            keys.add("\t".join(parts[:3]))
    return keys


def load_ignores(path):
    """Tracked per-symbol ignores.

    Each line is rule, library path, symbol name, and the issue that tracks
    the fix. Returns (entries, problems). An entry is (rule, path, symbol,
    issue). A line that is not a comment and lacks a real issue is a problem,
    not an ignore.
    """
    entries = []
    problems = []
    if not path.is_file():
        return entries, problems
    for lineno, line in enumerate(path.read_text().splitlines(), 1):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 4 or not ISSUE_RE.match(parts[3].strip()):
            problems.append(
                f"{path.name}:{lineno}: want rule, path, symbol, and an issue URL or #number"
            )
            continue
        entries.append(tuple(part.strip() for part in parts))
    return entries, problems


def finding_ignored(finding, entries):
    """True when this finding's symbol and rule are on the tracked ignore list.

    A parse error is never ignored. LOCKED_LIBS cannot be ignored.
    """
    if finding.rule == "parse" or locked(Path(finding.path), where_symbol(finding.where)):
        return False
    symbol = where_symbol(finding.where)
    for rule, file, name, _issue in entries:
        if rule != finding.rule:
            continue
        if not file_matches(file, finding.path):
            continue
        if name == symbol:
            return True
    return False


def reason_ok(reason):
    return bool(reason and str(reason).strip())


def file_suppressions(text):
    found = []
    for match in SUPPRESS_RE.finditer(text):
        found.append((match.group(1), (match.group(2) or "").strip(), match.start()))
    return found


def symbol_spans(text):
    spans = []
    for match in re.finditer(r'\(symbol\s+"([^"]+)"', text):
        name = match.group(1)
        if re.search(r"_\d+_\d+$", name):
            continue
        start = match.start()
        depth = 0
        i = start
        in_str = False
        while i < len(text):
            c = text[i]
            if in_str:
                if c == "\\":
                    i += 2
                    continue
                if c == '"':
                    in_str = False
                i += 1
                continue
            if c == '"':
                in_str = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    spans.append((name, start, i + 1))
                    break
            i += 1
    return spans


def top_symbols(tree):
    if not isinstance(tree, list):
        return []
    return [c for c in tree[1:] if isinstance(c, list) and c and c[0] == "symbol"]


def is_unit(name):
    return bool(re.search(r"_\d+_\d+$", name))


def rel(path):
    try:
        return str(path.resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def locked(path, symbol=None):
    text = str(path).replace("\\", "/")
    if any(text.endswith(name) for name in LOCKED_LIBS):
        return True
    if not symbol:
        return False
    for name, symbols in LOCKED_SYMBOLS.items():
        if text.endswith(name) and symbol in symbols:
            return True
    return False


def pin_inner(x, y, length, angle):
    """Body end of a KiCad pin. `at` is the connection point; the pin is drawn
    from there along `angle` (0 = +x, 90 = +y) into the body.
    """
    rad = math.radians(angle)
    return (x + length * math.cos(rad), y + length * math.sin(rad))


def body_primitives(symbol):
    segs = []

    def add_rect(x1, y1, x2, y2):
        pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            segs.append(("seg", a, b))

    def walk(node):
        if not isinstance(node, list) or not node:
            return
        kind = node[0]
        if kind == "rectangle":
            start, end = kid(node, "start"), kid(node, "end")
            if start is not None and end is not None:
                add_rect(fnum(start[1]), fnum(start[2]), fnum(end[1]), fnum(end[2]))
        elif kind == "polyline":
            pts = kid(node, "pts")
            if pts is not None:
                xy = [(fnum(p[1]), fnum(p[2])) for p in kids(pts, "xy")]
                for a, b in zip(xy, xy[1:]):
                    segs.append(("seg", a, b))
        elif kind == "circle":
            center, radius = kid(node, "center"), kid(node, "radius")
            if center is not None and radius is not None:
                segs.append(("circle", (fnum(center[1]), fnum(center[2]), fnum(radius[1]))))
        elif kind == "arc":
            start, mid, end = kid(node, "start"), kid(node, "mid"), kid(node, "end")
            if start is not None and mid is not None and end is not None:
                segs.append((
                    "arc",
                    (fnum(start[1]), fnum(start[2])),
                    (fnum(mid[1]), fnum(mid[2])),
                    (fnum(end[1]), fnum(end[2])),
                ))
        if kind != "pin":
            for child in node[1:]:
                if isinstance(child, list):
                    walk(child)

    walk(symbol)
    return segs


def dist_point_seg(px, py, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def circle_radius(start, mid, end):
    """Radius of the circle through three points. None if they are colinear."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return None
    a2 = ax * ax + ay * ay
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return math.hypot(ax - ux, ay - uy)


def same_point(a, b, tol=JOIN_TOL):
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= tol


def semicircle_radius(start, mid, end):
    """Radius if this arc is a semicircle, else None.

    The ends are a diameter when the chord equals twice the radius of the
    circle through start, mid, and end.
    """
    radius = circle_radius(start, mid, end)
    if radius is None or radius < 1e-6:
        return None
    chord = math.hypot(end[0] - start[0], end[1] - start[1])
    if abs(chord - 2 * radius) > CHORD_TOL:
        return None
    return radius


def points_on_line(points, tol=LINE_TOL):
    """Every point is within tol of the line through the two farthest points."""
    far = 0.0
    ends = None
    for i, a in enumerate(points):
        for b in points[i + 1:]:
            dist = math.hypot(a[0] - b[0], a[1] - b[1])
            if dist > far:
                far = dist
                ends = (a, b, dist)
    if ends is None or ends[2] < 1e-9:
        return True
    a, b, dist = ends
    dx, dy = (b[0] - a[0]) / dist, (b[1] - a[1]) / dist
    for point in points:
        off = abs((point[0] - a[0]) * (-dy) + (point[1] - a[1]) * dx)
        if off > tol:
            return False
    return True


def winding_curl_groups(arcs):
    """Winding curls among arc primitives, as lists of (start, end, radius).

    A winding curl is a chain of 2 or more equal-radius semicircles whose
    endpoints meet and lie on one straight line. A repeated copy of the same
    semicircle is not a second curl. arcs are ("arc", start, mid, end).
    """
    humps = []
    for prim in arcs:
        if prim[0] != "arc":
            continue
        radius = semicircle_radius(prim[1], prim[2], prim[3])
        if radius is None:
            continue
        ends = (prim[1], prim[3])
        duplicate = False
        for prev in humps:
            if same_point(prev[0], ends[0]) and same_point(prev[1], ends[1]):
                duplicate = True
                break
            if same_point(prev[0], ends[1]) and same_point(prev[1], ends[0]):
                duplicate = True
                break
        if not duplicate:
            humps.append((ends[0], ends[1], radius))
    count = len(humps)
    parent = list(range(count))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left, right):
        left, right = find(left), find(right)
        if left != right:
            parent[left] = right

    for i in range(count):
        for j in range(i + 1, count):
            if abs(humps[i][2] - humps[j][2]) > CURL_TOL:
                continue
            shared = False
            for a in humps[i][:2]:
                for b in humps[j][:2]:
                    if same_point(a, b):
                        shared = True
            if not shared:
                continue
            if points_on_line([humps[i][0], humps[i][1], humps[j][0], humps[j][1]]):
                union(i, j)
    groups = {}
    for index in range(count):
        groups.setdefault(find(index), []).append(humps[index])
    return [group for group in groups.values() if len(group) >= 2]


def winding_curl_runs(arcs):
    """Radii of winding curls among arc primitives. See winding_curl_groups."""
    return [sum(item[2] for item in group) / len(group) for group in winding_curl_groups(arcs)]


def run_extent(group):
    """The two farthest-apart endpoints of one winding run."""
    points = [p for hump in group for p in hump[:2]]
    best = (points[0], points[0], 0.0)
    for i, a in enumerate(points):
        for b in points[i + 1:]:
            dist = math.hypot(a[0] - b[0], a[1] - b[1])
            if dist > best[2]:
                best = (a, b, dist)
    return best


def winding_gaps(arcs):
    """Empty spans between neighbouring windings that share one baseline.

    Two runs share a baseline when both are parallel and their ends lie
    within LINE_TOL of one line. Returns the gaps in millimetres between
    neighbours along that line. Overlapping or touching runs give no gap.
    """
    runs = []
    for group in winding_curl_groups(arcs):
        a, b, dist = run_extent(group)
        if dist < 1e-9:
            continue
        dx, dy = (b[0] - a[0]) / dist, (b[1] - a[1]) / dist
        if dx < -1e-9 or (abs(dx) <= 1e-9 and dy < 0):
            dx, dy = -dx, -dy
        runs.append((a, b, dx, dy))
    lines = []
    for run in runs:
        a, b, dx, dy = run
        for line in lines:
            la, lb, ldx, ldy, members = line
            if abs(dx * ldy - dy * ldx) > 1e-3:
                continue
            if points_on_line([la, lb, a, b]):
                members.append(run)
                break
        else:
            lines.append((a, b, dx, dy, [run]))
    gaps = []
    for la, _lb, ldx, ldy, members in lines:
        if len(members) < 2:
            continue
        spans = []
        for a, b, _dx, _dy in members:
            ta = (a[0] - la[0]) * ldx + (a[1] - la[1]) * ldy
            tb = (b[0] - la[0]) * ldx + (b[1] - la[1]) * ldy
            spans.append((min(ta, tb), max(ta, tb)))
        spans.sort()
        reach = spans[0][1]
        for lo, hi in spans[1:]:
            if lo > reach + JOIN_TOL:
                gaps.append(lo - reach)
            reach = max(reach, hi)
    return gaps


def curl_allowed(radius, exceptions):
    if abs(radius - CURL_R) <= CURL_TOL:
        return True
    for approved in APPROVED_WINDING_CURLS:
        if abs(radius - approved) <= CURL_TOL:
            return True
    for allowed in exceptions:
        if abs(radius - allowed) <= CURL_TOL:
            return True
    return False


def winding_curl_exceptions(symbol, prop_name="ki_winding_curl"):
    """Sizes allowed on this symbol by a ki_winding_curl (or ki_winding_gap)
    property.

    The property value is "<millimetres> reason: <why>". A missing reason
    is reported and does not allow the size.
    """
    allowed = []
    missing = False
    for prop in kids(symbol, "property"):
        if len(prop) < 3 or prop[1] != prop_name:
            continue
        value = prop[2] if isinstance(prop[2], str) else ""
        match = WINDING_CURL_RE.match(value.strip())
        if match is None or not reason_ok(match.group(2)):
            missing = True
            continue
        allowed.append(float(match.group(1)))
    return allowed, missing


def arc_samples(start, mid, end, steps=16):
    """Approximate a KiCad three-point arc. KiCad arcs are circular."""
    (x1, y1), (x2, y2), (x3, y3) = start, mid, end

    def circ(a, b, c):
        (ax, ay), (bx, by), (cx, cy) = a, b, c
        d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
        if abs(d) < 1e-9:
            return None
        a2 = ax * ax + ay * ay
        b2 = bx * bx + by * by
        c2 = cx * cx + cy * cy
        ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
        uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
        return ux, uy, math.hypot(ax - ux, ay - uy)

    center = circ(start, mid, end)
    if center is None:
        return [start, mid, end]
    cx, cy, r = center
    if r < 1e-6:
        return [start, mid, end]
    a1 = math.atan2(y1 - cy, x1 - cx)
    a2 = math.atan2(y2 - cy, x2 - cx)
    a3 = math.atan2(y3 - cy, x3 - cx)

    def wrap(delta):
        while delta <= -math.pi:
            delta += 2 * math.pi
        while delta > math.pi:
            delta -= 2 * math.pi
        return delta

    # Travel start -> mid -> end, so the mid point picks the direction.
    d12 = wrap(a2 - a1)
    d23 = wrap(a3 - a2)
    total = d12 + d23
    pts = []
    for i in range(steps + 1):
        ang = a1 + total * (i / steps)
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def near_body(point, prims, tol=0.6):
    if not prims:
        return False
    px, py = point
    for prim in prims:
        kind = prim[0]
        if kind == "seg":
            if dist_point_seg(px, py, prim[1], prim[2]) <= tol:
                return True
        elif kind == "circle":
            cx, cy, r = prim[1]
            if abs(math.hypot(px - cx, py - cy) - r) <= tol:
                return True
        elif kind == "arc":
            samples = arc_samples(prim[1], prim[2], prim[3])
            for a, b in zip(samples, samples[1:]):
                if dist_point_seg(px, py, a, b) <= tol:
                    return True
    return False


def hidden_pin_numbers(symbol):
    numbers = kid(symbol, "pin_numbers")
    if numbers is None:
        return False
    hide = kid(numbers, "hide")
    if hide is None:
        return False
    return atom(hide, 1, "yes") != "no"


def number_hidden(pin):
    number = kid(pin, "number")
    if number is None:
        return False
    effects = kid(number, "effects")
    if effects is None:
        return False
    return kid(effects, "hide") is not None


def at_origin(prop):
    at = kid(prop, "at")
    if at is None or len(at) < 3:
        return False
    if not near(fnum(at[1]), 0.0) or not near(fnum(at[2]), 0.0):
        return False
    if len(at) > 3 and not near(fnum(at[3]), 0.0):
        return False
    return True


def pins_of(symbol):
    found = []

    def walk(node):
        if not isinstance(node, list) or not node:
            return
        if node[0] == "pin":
            found.append(node)
            return
        for child in node[1:]:
            if isinstance(child, list):
                walk(child)

    walk(symbol)
    return found


def index_libraries(paths):
    index = {}
    for path in paths:
        try:
            tree = parse(path.read_text(errors="replace"))
        except ValueError:
            continue
        for symbol in top_symbols(tree):
            if len(symbol) > 1 and isinstance(symbol[1], str) and not is_unit(symbol[1]):
                index[(path, symbol[1])] = symbol
    return index


# Download URLs that return a document without ending in .pdf. Filled from
# datasheet_downloads in tools/kicad-sym-lint.yaml. Each entry has a reason.
DATASHEET_DOWNLOADS = []


def datasheet_ok(url, downloads=None):
    """An empty or ~ datasheet is fine on a generic. A filled one is a document.

    The URL is http(s), has a path past the domain, and either the path ends
    in .pdf or the whole URL matches an approved download pattern.
    """
    if not url or url == "~":
        return True
    match = re.match(r"^https?://[^/?#]+(/[^?#]*)?(\?[^#]*)?", url, re.I)
    if match is None:
        return False
    path = match.group(1) or ""
    if path.lower().endswith(".pdf"):
        return True
    for pattern in DATASHEET_DOWNLOADS if downloads is None else downloads:
        if re.search(pattern, url):
            return True
    return False


def terminal_row_findings(symbol, name):
    """Where-tags for pins that break this symbol's ki_terminal_rows.

    ki_terminal_rows lists each terminal strip as pin numbers in strip order,
    strips separated by ";", for example "1 2 3 4 5 6 7 8 PE; 9 10 11 12".
    The pins of one strip face the same way, their connection points sit on
    one line across that direction, and they run in the listed order.
    """
    value = prop_value(symbol, "ki_terminal_rows").strip()
    if not value:
        return []
    pins = {}
    for pin in pins_of(symbol):
        at = kid(pin, "at")
        number = kid(pin, "number")
        if at is None or len(at) < 3 or number is None:
            continue
        angle = fnum(at[3]) if len(at) > 3 else 0.0
        pins[atom(number, 1, "?")] = (fnum(at[1]), fnum(at[2]), round(angle) % 360)
    bad = []
    for index, row in enumerate(value.split(";")):
        numbers = row.split()
        if not numbers:
            continue
        missing = [n for n in numbers if n not in pins]
        if missing:
            bad.extend(f"{name}#row{index + 1}:{n}" for n in missing)
            continue
        first = pins[numbers[0]]
        across_x = first[2] in (90, 270)
        for n in numbers[1:]:
            x, y, angle = pins[n]
            if angle != first[2]:
                bad.append(f"{name}#row{index + 1}:{n}")
            elif across_x and not near(y, first[1], 0.01):
                bad.append(f"{name}#row{index + 1}:{n}")
            elif not across_x and not near(x, first[0], 0.01):
                bad.append(f"{name}#row{index + 1}:{n}")
        along = [pins[n][0] if across_x else pins[n][1] for n in numbers]
        steps = [b - a for a, b in zip(along, along[1:])]
        if steps and not (all(s > 0.01 for s in steps) or all(s < -0.01 for s in steps)):
            bad.append(f"{name}#row{index + 1}:order")
    return bad


POWER_PORT_DESCRIPTION = 'Power symbol creates a global label with name "{0}"'
SAFE_PORT_DESCRIPTION = "{0} after a safety device (safety contactor, STO output)"


def expected_power_port_description(name):
    if name.endswith("_Safe"):
        return SAFE_PORT_DESCRIPTION.format(name[: -len("_Safe")])
    return POWER_PORT_DESCRIPTION.format(name)


def prop_hidden(prop):
    if prop is None:
        return False
    hide = kid(prop, "hide")
    if hide is not None:
        return atom(hide, 1, "yes") != "no"
    effects = kid(prop, "effects")
    if effects is None:
        return False
    return kid(effects, "hide") is not None


def prop_do_not_autoplace(prop):
    if prop is None:
        return False
    node = kid(prop, "do_not_autoplace")
    if node is None:
        return False
    return atom(node, 1, "yes") != "no"


def pin_hidden(pin):
    hide = kid(pin, "hide")
    if hide is None:
        return False
    return atom(hide, 1, "yes") != "no"


def power_mode(symbol):
    """'global', 'local', 'flag', or None.

    A flag is a single power_out pin excluded from BOM and board, used to
    drive ERC on a net that already has a name. It is not a global power net.
    """
    node = kid(symbol, "power")
    if node is not None:
        if atom(node, 1, "global") == "local":
            return "local"
        return "global"
    pins = pins_of(symbol)
    if len(pins) != 1 or atom(pins[0], 1, "") != "power_out":
        return None
    in_bom = kid(symbol, "in_bom")
    on_board = kid(symbol, "on_board")
    if in_bom is None or on_board is None:
        return None
    if atom(in_bom, 1, "") == "no" and atom(on_board, 1, "") == "no":
        return "flag"
    return None


def check_power_symbol(symbol, where_file, findings, mode):
    name = symbol[1]

    def hit(tag):
        findings.append(Finding("power-symbol", where_file, f"{name}#{tag}"))

    pins = pins_of(symbol)
    if len(pins) != 1:
        hit("pin-count")
    pin = pins[0] if pins else None

    in_bom = kid(symbol, "in_bom")
    on_board = kid(symbol, "on_board")
    if in_bom is None or atom(in_bom, 1, "") != "no":
        hit("in_bom")
    if on_board is None or atom(on_board, 1, "") != "no":
        hit("on_board")

    val = prop_node(symbol, "Value")
    if not prop_do_not_autoplace(val):
        hit("Value-autoplace")
    if prop_hidden(val):
        hit("Value-hidden")

    if pin is not None:
        if pin_hidden(pin):
            hit("pin-hidden")
        length = kid(pin, "length")
        if length is None or not near(fnum(atom(length, 1)), 0.0, 0.05):
            hit("pin-length")
        pname = kid(pin, "name")
        if mode == "flag":
            if atom(pname, 1, "") != "":
                hit("pin-name")
        elif atom(pname, 1, "") != "~":
            hit("pin-name")
        number = kid(pin, "number")
        if atom(number, 1, "") != "1":
            hit("pin-number")

    for child in kids(symbol, "symbol"):
        if len(child) > 1 and child[1] == f"{name}_0_1":
            hit("unit0")
            break

    if mode == "flag":
        if kid(symbol, "power") is not None:
            hit("not-global-net")
        ref = prop_node(symbol, "Reference")
        if prop_value(symbol, "Reference") != "#FLG" or not prop_hidden(ref):
            hit("Reference")
        if pin is not None and atom(pin, 1, "") != "power_out":
            hit("pin-type")
        return

    power = kid(symbol, "power")
    if power is None or atom(power, 1, "global") == "local":
        hit("global")
    ref = prop_node(symbol, "Reference")
    if prop_value(symbol, "Reference") != "#PWR" or not prop_hidden(ref):
        hit("Reference")
    if prop_value(symbol, "Value") != name:
        hit("Value")
    expected = expected_power_port_description(name)
    if prop_value(symbol, "Description") != expected:
        hit("Description")
    if pin is not None and atom(pin, 1, "") != "power_in":
        hit("pin-type")
        if atom(pin, 1, "") == "power_out":
            hit("not-global-net")
    if not hidden_pin_numbers(symbol):
        hit("pin-numbers")
    if body_primitives(symbol):
        hit("graphics")


def check_symbol(path, symbol, where_file, findings):
    if len(symbol) < 2 or not isinstance(symbol[1], str):
        return
    name = symbol[1]
    if is_unit(name):
        return
    lib_name = path.stem
    extends = kid(symbol, "extends")
    parent_name = atom(extends, 1, "") if extends is not None else ""
    mode = power_mode(symbol)

    if mode is None:
        for field in ("Reference", "Value"):
            prop = prop_node(symbol, field)
            if prop is None or not at_origin(prop):
                findings.append(Finding("field-center", where_file, f"{name}#{field}"))
    else:
        check_power_symbol(symbol, where_file, findings, mode)

    keywords = prop_value(symbol, "ki_keywords").strip()
    if not keywords:
        findings.append(Finding("keywords", where_file, name))

    description = prop_value(symbol, "Description").strip()
    if not description or DERIVED_RE.search(description):
        findings.append(Finding("description", where_file, name))

    mpn = prop_value(symbol, "MPN").strip()
    mfg = prop_value(symbol, "MFG").strip()
    if (mpn or mfg) and GENERIC_LIB_RE.search(lib_name):
        findings.append(Finding("generic-lib-manufacturer", where_file, name))

    datasheet = prop_value(symbol, "Datasheet").strip()
    if not datasheet_ok(datasheet):
        findings.append(Finding("datasheet-document", where_file, name))
    # A single orderable part stands alone. extends-parent only checks that
    # a named parent exists (see check_parents) and that a symbol does not
    # extend itself. A base is drawn only when two or more parts share it.
    if parent_name and parent_name == name:
        findings.append(Finding("extends-parent", where_file, name + "#self"))

    if mode is None and hidden_pin_numbers(symbol):
        findings.append(Finding("pin-number-visible", where_file, name))

    prims = body_primitives(symbol)
    allow_io = PIN_IO if IO_LIB.match(lib_name) else None
    # Locked transformer drawings are standard symbols: 150 mil only.
    if locked(path, name):
        allow_io = None
    for pin in pins_of(symbol):
        at = kid(pin, "at")
        length = kid(pin, "length")
        number = kid(pin, "number")
        num = atom(number, 1, "?") if number is not None else "?"
        tag = f"{name}#{num}"
        if mode is None and number_hidden(pin):
            findings.append(Finding("pin-number-visible", where_file, tag))
        ptype = atom(pin, 1, "")
        if mode is None and ptype != "bidirectional":
            findings.append(Finding("pin-bidirectional", where_file, tag))
        if at is None or len(at) < 3:
            findings.append(Finding("pin-grid", where_file, tag))
            continue
        x, y = fnum(at[1]), fnum(at[2])
        if not on_grid(x) or not on_grid(y):
            findings.append(Finding("pin-grid", where_file, tag))
        if length is None:
            findings.append(Finding("pin-length", where_file, tag))
            continue
        plen = fnum(atom(length, 1))
        if mode is not None:
            ok_len = near(plen, 0.0, 0.05)
        else:
            ok_len = near(plen, PIN_STD, 0.05) or (
                allow_io is not None and near(plen, allow_io, 0.05)
            )
        if not ok_len:
            findings.append(Finding("pin-length", where_file, tag))
        angle = fnum(at[3]) if len(at) > 3 else 0.0
        inner = pin_inner(x, y, plen, angle)
        if prims and not near_body(inner, prims):
            findings.append(Finding("pin-end-on-body", where_file, tag))

    for tag in terminal_row_findings(symbol, name):
        findings.append(Finding("terminal-row", where_file, tag))

    gap_allowed, gap_missing = winding_curl_exceptions(symbol, "ki_winding_gap")
    if gap_missing:
        findings.append(Finding("suppress-missing-reason", where_file, name + "#winding-gap"))
    sections = len(winding_curl_groups(prims))
    gap_max = WINDING_GAP_TIGHT if sections >= WINDING_GAP_TIGHT_FROM else WINDING_GAP_LOOSE
    for gap in winding_gaps(prims):
        if gap <= gap_max + JOIN_TOL:
            continue
        if any(abs(gap - ok) <= CURL_TOL for ok in gap_allowed):
            continue
        findings.append(Finding("winding-gap", where_file, f"{name}#{gap:.2f}"))
        break

    # Only a chained winding curl is checked. A lone semicircle, a sine-wave
    # arc, a dot, or an arrow is left alone. Body size is not checked.
    allowed, missing_reason = winding_curl_exceptions(symbol)
    if missing_reason:
        findings.append(Finding("suppress-missing-reason", where_file, name + "#winding-curl"))
    seen = set()
    for radius in winding_curl_runs(prims):
        if curl_allowed(radius, allowed):
            continue
        key = round(radius, 3)
        if key in seen:
            continue
        seen.add(key)
        findings.append(Finding("arc-radius", where_file, f"{name}#{key:.3f}"))


def check_parents(path, symbols, where_file, findings):
    names = set()
    for symbol in symbols:
        if len(symbol) > 1 and isinstance(symbol[1], str):
            names.add(symbol[1])
    for symbol in symbols:
        if len(symbol) < 2 or not isinstance(symbol[1], str) or is_unit(symbol[1]):
            continue
        extends = kid(symbol, "extends")
        if extends is None:
            continue
        parent = atom(extends, 1, "")
        if parent not in names:
            findings.append(Finding("extends-parent", where_file, symbol[1]))


def check_file(path, findings):
    text = path.read_text(errors="replace")
    where = rel(path)
    try:
        tree = parse(text)
    except ValueError:
        findings.append(Finding("parse", where, path.name))
        return
    symbols = top_symbols(tree)
    for symbol in symbols:
        check_symbol(path, symbol, where, findings)
    check_parents(path, symbols, where, findings)


def where_symbol(where):
    return where.split("#", 1)[0]


def file_matches(wanted, path):
    wanted = str(wanted).replace("\\", "/").lstrip("./")
    path = str(path).replace("\\", "/")
    return path == wanted or path.endswith("/" + wanted)


def symbol_matches(wanted, where):
    return where_symbol(where) == wanted


def suppressed(finding, file_text, spans, yaml_suppress):
    # A broken file is always an error. Severity, baseline, and suppressions
    # cannot hide it.
    if finding.rule == "parse":
        return None
    if locked(Path(finding.path), where_symbol(finding.where)):
        return None
    for item in yaml_suppress:
        if item.get("rule") != finding.rule:
            continue
        wanted_file = item.get("file")
        if wanted_file and not file_matches(wanted_file, finding.path):
            continue
        wanted_symbol = item.get("symbol")
        if wanted_symbol and not symbol_matches(wanted_symbol, finding.where):
            continue
        if not reason_ok(item.get("reason", "")):
            return "missing"
        return "yaml"
    for rule, reason, pos in file_suppressions(file_text):
        if rule != finding.rule:
            continue
        owner = None
        for name, start, end in spans:
            if start <= pos < end:
                owner = name
                break
        if owner and not symbol_matches(owner, finding.where):
            continue
        if not reason_ok(reason):
            return "missing"
        return "inline"
    return None


def default_paths():
    folder = ROOT / "symbol"
    return sorted(folder.glob("*.kicad_sym"))


def main():
    parser = argparse.ArgumentParser(description="KiCadIndustrialLibs symbol linter")
    parser.add_argument("files", nargs="*")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--config", default=str(HERE / "kicad-sym-lint.yaml"))
    parser.add_argument("--baseline", default=str(HERE / "kicad-sym-lint-baseline.txt"))
    parser.add_argument("--ignore", default=str(HERE / "kicad-sym-lint-ignore.txt"))
    args = parser.parse_args()
    severity, yaml_suppress = load_config(Path(args.config))
    baseline_path = Path(args.baseline)
    baseline = load_baseline(baseline_path)
    ignore_entries, ignore_problems = load_ignores(Path(args.ignore))
    if args.files:
        paths = [Path(p) for p in args.files]
    else:
        paths = default_paths()
    findings = []
    for item in yaml_suppress:
        if item.get("rule") and not reason_ok(item.get("reason", "")):
            findings.append(Finding(
                "suppress-missing-reason",
                item.get("file") or "tools/kicad-sym-lint.yaml",
                item.get("rule") or "suppress",
            ))
    for path in paths:
        if path.suffix != ".kicad_sym" or not path.is_file():
            continue
        check_file(path, findings)
        text = path.read_text(errors="replace")
        for rule, reason, _pos in file_suppressions(text):
            if not reason_ok(reason):
                findings.append(Finding("suppress-missing-reason", rel(path), rule))
    if args.write_baseline:
        lines = [
            "# Existing violations. rule, path, where. Delete a line when you fix that one.",
            "# Power-Murrelektronik and the locked transformer symbols in Power-IEC are not listed and are not grandfathered.",
        ]
        for finding in findings:
            if finding.rule == "parse":
                continue
            if severity.get(finding.rule, "error") == "off":
                continue
            if locked(Path(finding.path), where_symbol(finding.where)):
                continue
            lines.append(finding.key())
        baseline_path.write_text("\n".join(lines) + "\n")
        print(f"wrote {len(lines) - 2} baseline entries to {baseline_path}")
        return 0
    texts = {}
    spans = {}
    errors = 0
    warned = 0
    kept = 0
    ignored = 0
    for problem in ignore_problems:
        print(f"error\tignore\t{problem}\tAn ignore line needs a rule, a library path, a symbol, and an issue.", file=sys.stderr)
        errors += 1
    for finding in findings:
        level = "error" if finding.rule == "parse" else severity.get(finding.rule, "error")
        if level == "off":
            continue
        path = ROOT / finding.path if not Path(finding.path).is_absolute() else Path(finding.path)
        if path not in texts and path.is_file():
            texts[path] = path.read_text(errors="replace")
            spans[path] = symbol_spans(texts[path])
        how = suppressed(finding, texts.get(path, ""), spans.get(path, []), yaml_suppress)
        if how == "missing":
            extra = Finding("suppress-missing-reason", finding.path, finding.rule)
            print(extra.format(), file=sys.stderr)
            errors += 1
            continue
        if how:
            continue
        if finding_ignored(finding, ignore_entries):
            ignored += 1
            continue
        if finding.rule != "parse" and finding.key() in baseline and not locked(Path(finding.path), where_symbol(finding.where)):
            kept += 1
            continue
        print(f"{level}\t{finding.format()}", file=sys.stderr)
        if level == "error":
            errors += 1
        else:
            warned += 1
    if ignored:
        print(f"kicad-sym-lint: {ignored} tracked ignore(s) not blocking")
    if kept:
        print(f"kicad-sym-lint: {kept} baseline violation(s) not blocking")
    if errors:
        print(f"kicad-sym-lint: {errors} error(s), {warned} warning(s)", file=sys.stderr)
        return 1
    print(f"kicad-sym-lint: ok ({warned} warning(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
