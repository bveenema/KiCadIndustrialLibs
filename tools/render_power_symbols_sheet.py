#!/usr/bin/env python3
"""Render a review PNG of every symbol in symbol/Power-Symbols.kicad_sym."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "symbol" / "Power-Symbols.kicad_sym"
DEFAULT_OUT = ROOT / "docs" / "review" / "Power-Symbols-sheet.png"

# KiCad default schematic colors (approximate), 12 px/mm at 300 dpi scale.
PX_PER_MM = 12
MARGIN_MM = 8
CELL_W_MM = 28
CELL_H_MM = 14
COLS = 5
WIRE_MM = 10


def symbol_names(text: str) -> list[str]:
    names = []
    for match in re.finditer(r'^\s*\(symbol "([^"]+)"', text, re.MULTILINE):
        name = match.group(1)
        if "_0_" in name or "_1_" in name:
            continue
        names.append(name)
    return names


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw_port(draw: ImageDraw.ImageDraw, cx: int, cy: int, label: str, font: ImageFont.ImageFont) -> None:
    wire_len = int(WIRE_MM * PX_PER_MM)
    draw.line([(cx - wire_len, cy), (cx, cy)], fill=(0, 120, 0), width=2)
    draw.ellipse([(cx - 3, cy - 3), (cx + 3, cy + 3)], fill=(0, 120, 0), outline=(0, 90, 0))
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = cx
    ty = cy - int(1.27 * PX_PER_MM) - th
    draw.text((tx, ty), label, fill=(236, 0, 0), font=font)


def draw_flag(draw: ImageDraw.ImageDraw, cx: int, cy: int, font: ImageFont.ImageFont) -> None:
    scale = PX_PER_MM

    def pt(x_mm: float, y_mm: float) -> tuple[int, int]:
        return (cx + int(x_mm * scale), cy - int(y_mm * scale))

    diamond = [
        pt(0, 0),
        pt(0, 1.27),
        pt(-1.016, 1.905),
        pt(0, 2.54),
        pt(1.016, 1.905),
        pt(0, 1.27),
    ]
    draw.line(diamond, fill=(0, 0, 0), width=2)
    bbox = draw.textbbox((0, 0), "PWR_FLAG", font=font)
    tw = bbox[2] - bbox[0]
    value_y = cy - int(3.81 * scale)
    draw.text((cx - tw // 2, value_y - (bbox[3] - bbox[1])), "PWR_FLAG", fill=(0, 0, 180), font=font)


def render(out_path: Path) -> None:
    text = LIB.read_text(encoding="utf-8")
    names = symbol_names(text)
    rows = (len(names) + COLS - 1) // COLS
    width_px = int((MARGIN_MM * 2 + COLS * CELL_W_MM) * PX_PER_MM)
    height_px = int((MARGIN_MM * 2 + rows * CELL_H_MM + 6) * PX_PER_MM)

    img = Image.new("RGB", (width_px, height_px), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    title_font = load_font(int(1.5 * PX_PER_MM))
    label_font = load_font(int(1.27 * PX_PER_MM))
    draw.text(
        (int(MARGIN_MM * PX_PER_MM), int(2 * PX_PER_MM)),
        "Power-Symbols (text ports at 12 px/mm; PWR_FLAG graphic scaled)",
        fill=(0, 0, 0),
        font=title_font,
    )

    cell_w_px = int(CELL_W_MM * PX_PER_MM)
    cell_h_px = int(CELL_H_MM * PX_PER_MM)
    top = int((MARGIN_MM + 6) * PX_PER_MM)

    for index, name in enumerate(names):
        col = index % COLS
        row = index // COLS
        x0 = int(MARGIN_MM * PX_PER_MM) + col * cell_w_px
        y0 = top + row * cell_h_px
        cx = x0 + cell_w_px // 2
        cy = y0 + int(CELL_H_MM * PX_PER_MM * 0.55)
        draw.rectangle([(x0, y0), (x0 + cell_w_px - 1, y0 + cell_h_px - 1)], outline=(220, 220, 220))
        if name == "PWR_FLAG":
            draw_flag(draw, cx, cy, label_font)
        else:
            draw_port(draw, cx, cy, name, label_font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    print(out_path)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    render(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())