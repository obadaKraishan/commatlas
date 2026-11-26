"""The Kaggle page's cover image, drawn by code (standard library only).

Exactly 560 by 280 pixels: Kaggle crops a 560 by 280 header from the top left corner (and a
280 by 280 thumbnail at x = 140), so what matters sits in the top left. The name is drawn
there from a small built-in pixel font, with a short rule under it; below, a grid of tiles in
a few shades stands for an atlas of topics over the years. No real figure is drawn.

``python -m commatlas.cover OUT.png`` writes it.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

WIDTH, HEIGHT = 560, 280
PAPER = (246, 244, 239)
INK = (30, 41, 59)
RULE = (180, 83, 9)
#: The tiles' shades, light to dark (a blue scale).
SHADES = ((219, 234, 254), (147, 197, 253), (59, 130, 246), (29, 78, 216), (30, 58, 138))

#: 5 by 7 glyphs for the letters of the name.
GLYPHS = {
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "o": ("00000", "00000", "01110", "10001", "10001", "10001", "01110"),
    "m": ("00000", "00000", "11010", "10101", "10101", "10101", "10101"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "t": ("01000", "01000", "11100", "01000", "01000", "01001", "00110"),
    "l": ("01100", "00100", "00100", "00100", "00100", "00100", "01110"),
    "a": ("00000", "00000", "01110", "00001", "01111", "10001", "01111"),
    "s": ("00000", "00000", "01111", "10000", "01110", "00001", "11110"),
}
NAME = "CommAtlas"
SCALE = 6
LEFT, TOP = 28, 26
TILE_W, TILE_H, GAP = 34, 22, 6
COLUMNS, ROWS = 12, 4


def _canvas() -> list[bytearray]:
    return [bytearray(bytes(PAPER) * WIDTH) for _ in range(HEIGHT)]


def _rect(img: list[bytearray], x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, ...]) -> None:
    """Fill the pixels x0 <= x < x1, y0 <= y < y1 (clipped to the canvas)."""
    x0, x1 = max(0, x0), min(WIDTH, x1)
    for y in range(max(0, y0), min(HEIGHT, y1)):
        img[y][3 * x0 : 3 * x1] = bytes(rgb) * (x1 - x0)


def _name(img: list[bytearray], left: int, top: int) -> tuple[int, int]:
    """Draw the name from (left, top); return its right edge and the y below it."""
    x = left
    for k, ch in enumerate(NAME):
        for r, row in enumerate(GLYPHS[ch]):
            for c, bit in enumerate(row):
                if bit == "1":
                    px, py = x + c * SCALE, top + r * SCALE
                    _rect(img, px, py, px + SCALE, py + SCALE, INK)
        x += 5 * SCALE + (SCALE if k < len(NAME) - 1 else 0)
    return x, top + 7 * SCALE


def shade(row: int, column: int) -> tuple[int, int, int]:
    """A tile's shade: a fixed pattern that darkens to the right, so the grid reads as change
    over time (no data)."""
    return SHADES[(column // 3 + (row * 7 + column * 3) % 3) % len(SHADES)]


def draw() -> list[bytearray]:
    """The cover's pixels, row by row (RGB)."""
    img = _canvas()
    _, below = _name(img, LEFT, TOP)
    _rect(img, LEFT, below + 12, LEFT + 84, below + 16, RULE)
    y0 = below + 34
    for r in range(ROWS):
        for c in range(COLUMNS):
            x = LEFT + c * (TILE_W + GAP)
            y = y0 + r * (TILE_H + GAP)
            _rect(img, x, y, x + TILE_W, y + TILE_H, shade(r, c))
    return img


def png(img: list[bytearray]) -> bytes:
    """An 8-bit RGB PNG of the rows, no filter, zlib level 9."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"".join(b"\x00" + bytes(row) for row in img)
    header = struct.pack(">IIBBBBB", len(img[0]) // 3, len(img), 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def png_size(data: bytes) -> tuple[int, int] | None:
    """The width and height a PNG's header gives, or None when ``data`` is not a PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    out = Path(args[0]) if args else Path("dataset-cover-image.png")
    out.write_bytes(png(draw()))
    print(f"Wrote {out} ({WIDTH} x {HEIGHT})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
