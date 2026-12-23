#!/usr/bin/env python3
"""Add half-width Latin letters to SMT Nine's system fonts.

They only appear in an XBE patched with `xbe_tool.py halfwidth`. See
docs/HALFWIDTH_SYSTEM.md for how the two fit together.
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

TABLE = 'sysfont.tbl'
PATCHED_TABLE = 'syshalf.tbl'
TABLE_CRC = 0x75733854
ASCII = range(0x20, 0x7F)
HALFWIDTH = 0xF000  # the patched XBE looks up ASCII character c as code 0xF000 | c
EMPTY = b'..'
# sys_f18 has only 4 usable empty tiles, so it also gives up letters that no text in the game uses.
UNUSED = ('АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя'
          'ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩω')

GLYPH_COLOR = (197, 198, 222)  # brightness of the original dialogue glyphs


class Font(NamedTuple):
    name: str
    patched_name: str  # the file that the patched XBE loads
    first_page_crc: int  # identifies the file; the patch never touches page 0
    pitch: int  # tile size in pixels
    cell: int  # width of a half-width character
    size: int  # of the typeface
    baseline: int


# In the order of their sections in sysfont.tbl.
FONTS = (Font('sys_f18.xpr', 'sys_h18.xpr', 0xC4B1636A, pitch=18, cell=9, size=14, baseline=14),
         Font('sys_f24.xpr', 'sys_h24.xpr', 0x70E35587, pitch=24, cell=11, size=17, baseline=19))


def read_table(path):
    table = path.read_bytes()
    if zlib.crc32(table) != TABLE_CRC:
        raise ValueError(f'{path}: not the original {TABLE}')
    return table


def read_font(path):
    """Read a font file, original or patched. Returns its bytes and its Font."""
    xpr = path.read_bytes()
    crc = zlib.crc32(xpr[HEADER_SIZE:HEADER_SIZE + PAGE_SIZE])
    for font in FONTS:
        if len(xpr) == FILE_SIZE and crc == font.first_page_crc:
            return xpr, font
    raise ValueError(f'{path}: not {" or ".join(font.name for font in FONTS)}')


def split_table(table):
    """Split sysfont.tbl into one list of 2-byte codes per font."""
    sections = []
    while table:
        end = 4 + struct.unpack_from('<I', table)[0]
        sections.append([table[i:i + 2] for i in range(4, end, 2)])
        table = table[end:]
    return sections


def join_table(sections):
    return b''.join(struct.pack('<I', 2 * len(codes)) + b''.join(codes) for codes in sections)


def assign_tiles(codes):
    """Give each ASCII character an unused tile.

    Returns the updated codes and the tile number of each character.
    """
    unused = [char.encode('cp932') for char in UNUSED]
    free, tile, usable = [], 0, True
    for i, code in enumerate(codes):
        if code in (b'HN', b'ZN'):  # not tiles: these start and end the halfwidth section,
            usable = code == b'ZN'  # where the renderer doesn't look for our codes
            continue
        if usable and (code == EMPTY or code in unused):
            free.append((code != EMPTY, i, tile))
        tile += 1

    codes, tiles = list(codes), {}
    for char, (_, i, tile) in zip(ASCII, sorted(free)):
        codes[i] = struct.pack('>H', HALFWIDTH | char)
        tiles[chr(char)] = tile
    return codes, tiles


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


def render_glyph(char, ttf, font):
    """Draw one tile: light glyph, 1px black outline, transparent background."""
    size = (font.pitch, font.pitch)
    origin = (font.cell / 2, font.baseline)
    fill, shape = Image.new('L', size), Image.new('L', size)
    ImageDraw.Draw(fill).text(origin, char, 255, ttf, anchor='ms')
    ImageDraw.Draw(shape).text(origin, char, 255, ttf, anchor='ms', stroke_width=1)
    tile = Image.composite(Image.new('RGB', size, GLYPH_COLOR), Image.new('RGB', size), fill)
    tile.putalpha(shape.point(lambda v: 255 if v >= 128 else 0))
    return tile


def draw_tiles(xpr, font, tiles):
    """Return a copy of the font file with a glyph drawn on each character's tile."""
    xpr = bytearray(xpr)
    ttf = load_font(font.size)
    per_row = PAGE_PIXELS // font.pitch
    blocks = {}
    for char, tile in tiles.items():
        page, tile = divmod(tile, per_row ** 2)
        row, col = divmod(tile, per_row)
        x, y = col * font.pitch, row * font.pitch
        image, touched = blocks.setdefault(page, (decode_page(xpr, page), set()))
        image.paste(render_glyph(char, ttf, font), (x, y))
        touched |= {(bx, by)
                    for by in range(y // 4, (y + font.pitch + 3) // 4)
                    for bx in range(x // 4, (x + font.pitch + 3) // 4)}

    for page, (image, touched) in blocks.items():
        for bx, by in touched:
            pixels = [image.getpixel((bx * 4 + i % 4, by * 4 + i // 4)) for i in range(16)]
            offset = HEADER_SIZE + page * PAGE_SIZE + (by * PAGE_BLOCKS + bx) * 8
            xpr[offset:offset + 8] = encode_block(pixels)
    return bytes(xpr)


def cmd_patch(args):
    sections = split_table(read_table(args.input / TABLE))
    outputs = {}
    for i, expected in enumerate(FONTS):
        xpr, font = read_font(args.input / expected.name)
        if font != expected:
            raise ValueError(f'{args.input / expected.name}: this is {font.name}')
        sections[i], tiles = assign_tiles(sections[i])
        outputs[font.patched_name] = draw_tiles(xpr, font, tiles)
    outputs[PATCHED_TABLE] = join_table(sections)

    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in outputs.items():
        (args.output / name).write_bytes(data)
    print(f'Wrote {", ".join(outputs)} to {args.output}')


def cmd_decode_page(args):
    xpr, font = read_font(args.input)
    page = decode_page(xpr, args.page)
    draw = ImageDraw.Draw(page)
    for i in range(0, PAGE_PIXELS, font.pitch):
        draw.line([(i, 0), (i, PAGE_PIXELS)], 'red')
        draw.line([(0, i), (PAGE_PIXELS, i)], 'red')
    page.save(args.output)
    print(f'Wrote {args.output}')


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True, metavar='command')

    p = commands.add_parser('patch', help='write both fonts and their table with half-width letters')
    p.add_argument('input', type=Path, metavar='SysFont', help='the original Media/SysFont')
    p.add_argument('output', type=Path, metavar='out_dir')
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
