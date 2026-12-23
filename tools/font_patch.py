#!/usr/bin/env python3
"""Replace the Latin glyphs in SMT Nine's system fonts with DejaVu Sans Mono Bold.

See docs/FONT_SYSTEM.md for the texture layout and how the engine draws it.
"""

import argparse
import struct
import sys
import zlib
from pathlib import Path
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFont

HEADER_SIZE = 0x800
PAGE_PIXELS = 512
PAGE_BLOCKS = PAGE_PIXELS // 4
PAGE_SIZE = PAGE_BLOCKS * PAGE_BLOCKS * 8  # DXT1: 8 bytes per 4x4 block
PAGE_COUNT = 9
FILE_SIZE = HEADER_SIZE + PAGE_COUNT * PAGE_SIZE

LATIN = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
GLYPH_COLOR = (197, 198, 222)  # brightness of the original dialogue glyphs


class FontSheet(NamedTuple):
    first_page_crc: int  # identifies the file; the patch never touches page 0
    pitch: int  # tile size in pixels
    page: int
    first_tile: int  # index of '0' within the page; the rest follow in LATIN order
    font_size: int
    cell: int  # width in tile pixels that is visible before the next character
    baseline: int


F24 = FontSheet(0x70E35587, pitch=24, page=7, first_tile=15, font_size=21, cell=22, baseline=19)
F18 = FontSheet(0xC4B1636A, pitch=18, page=8, first_tile=636, font_size=15, cell=14, baseline=15)


def load_xpr(path):
    """Read a font file. Returns its bytes and its FontSheet."""
    xpr = bytearray(path.read_bytes())
    crc = zlib.crc32(xpr[HEADER_SIZE:HEADER_SIZE + PAGE_SIZE])
    for sheet in F24, F18:
        if len(xpr) == FILE_SIZE and crc == sheet.first_page_crc:
            return xpr, sheet
    raise ValueError(f'{path}: not sys_f24.xpr or sys_f18.xpr')


def decode_page(xpr, page):
    start = HEADER_SIZE + page * PAGE_SIZE
    data = bytes(xpr[start:start + PAGE_SIZE])
    return Image.frombytes('RGBA', (PAGE_PIXELS, PAGE_PIXELS), data, 'bcn', 1)


def encode_block(pixels):
    """Encode 16 RGBA pixels as DXT1 with black, half and full glyph colour.

    color0 <= color1 selects the mode in which index 3 is transparent.
    """
    r, g, b = GLYPH_COLOR
    color = (r >> 3) << 11 | (g >> 2) << 5 | b >> 3
    indices = 0
    for i, (_, green, _, alpha) in enumerate(pixels):
        level = min(2, round(2 * green / g))
        index = (0, 2, 1)[level] if alpha >= 128 else 3
        indices |= index << 2 * i
    return struct.pack('<HHI', 0, color, indices)


def load_font(size):
    try:
        return ImageFont.truetype('DejaVuSansMono-Bold.ttf', size)
    except OSError:
        raise FileNotFoundError('DejaVuSansMono-Bold.ttf not found; install the DejaVu fonts '
                                'or put the file in the current directory') from None


def render_glyph(char, font, sheet):
    """Draw one tile: light glyph, 1px black outline, transparent background."""
    size = (sheet.pitch, sheet.pitch)
    origin = (sheet.cell / 2, sheet.baseline)
    fill, shape = Image.new('L', size), Image.new('L', size)
    ImageDraw.Draw(fill).text(origin, char, 255, font, anchor='ms')
    ImageDraw.Draw(shape).text(origin, char, 255, font, anchor='ms', stroke_width=1)
    tile = Image.composite(Image.new('RGB', size, GLYPH_COLOR), Image.new('RGB', size), fill)
    tile.putalpha(shape.point(lambda v: 255 if v >= 128 else 0))
    return tile


def patch(xpr, sheet):
    """Replace the Latin tiles in place, re-encoding only the blocks they cover."""
    page = decode_page(xpr, sheet.page)
    font = load_font(sheet.font_size)
    blocks = set()
    for tile, char in enumerate(LATIN, sheet.first_tile):
        row, col = divmod(tile, PAGE_PIXELS // sheet.pitch)
        x, y = col * sheet.pitch, row * sheet.pitch
        page.paste(render_glyph(char, font, sheet), (x, y))
        blocks |= {(bx, by)
                   for by in range(y // 4, (y + sheet.pitch + 3) // 4)
                   for bx in range(x // 4, (x + sheet.pitch + 3) // 4)}

    for bx, by in blocks:
        pixels = [page.getpixel((bx * 4 + i % 4, by * 4 + i // 4)) for i in range(16)]
        offset = HEADER_SIZE + sheet.page * PAGE_SIZE + (by * PAGE_BLOCKS + bx) * 8
        xpr[offset:offset + 8] = encode_block(pixels)


def cmd_patch(args):
    xpr, sheet = load_xpr(args.input)
    patch(xpr, sheet)
    if args.output.exists() and args.output.samefile(args.input):
        raise ValueError('the output must not be the original font')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(xpr)
    print(f'Wrote {args.output}')


def cmd_decode_page(args):
    xpr, sheet = load_xpr(args.input)
    page = decode_page(xpr, args.page)
    draw = ImageDraw.Draw(page)
    for i in range(0, PAGE_PIXELS, sheet.pitch):
        draw.line([(i, 0), (i, PAGE_PIXELS)], 'red')
        draw.line([(0, i), (PAGE_PIXELS, i)], 'red')
    page.save(args.output)
    print(f'Wrote {args.output}')


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True, metavar='command')

    p = commands.add_parser('patch', help='write a font with bolder Latin letters')
    p.add_argument('input', type=Path, help='sys_f24.xpr or sys_f18.xpr')
    p.add_argument('output', type=Path, metavar='out.xpr')
    p.set_defaults(run=cmd_patch)

    p = commands.add_parser('decode-page', help='save one page as a PNG with a tile grid')
    p.add_argument('input', type=Path, help='sys_f24.xpr or sys_f18.xpr')
    p.add_argument('page', type=int, choices=range(PAGE_COUNT))
    p.add_argument('output', type=Path, metavar='out.png')
    p.set_defaults(run=cmd_decode_page)

    args = parser.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()
