"""Tests for font_patch, on synthetic fonts filled with one repeated block."""
import struct
import sys
import zlib

import pytest

pytest.importorskip('PIL')

from tools import font_patch
from tools.font_patch import (EMPTY, FILE_SIZE, FONTS, HEADER_SIZE, PAGE_SIZE, assign_tiles,
                              count_bleed, decode_page, draw_tiles, find_free_tiles, join_table,
                              split_table)

F18, F24 = FONTS
KANJI = struct.pack('<HHI', 0xC5FA, 0x1082, 0x12345678)
CHARS = [chr(c) for c in range(0x20, 0x7F)]


def codes(text):
    return [char.encode('cp932') for char in text]


@pytest.fixture
def xpr():
    return b'XPR0'.ljust(HEADER_SIZE, b'\0') + KANJI * ((FILE_SIZE - HEADER_SIZE) // 8)


@pytest.fixture(params=FONTS, ids=lambda font: font.name)
def font(request):
    try:
        font_patch.load_font(12)
    except FileNotFoundError:
        pytest.skip('DejaVu Sans Mono Bold is not installed')
    return request.param


def test_table_is_split_per_font():
    table = struct.pack('<I', 6) + '亜HN唖'.encode('cp932')[:6] + struct.pack('<I', 2) + b'..'
    assert split_table(table) == [['亜'.encode('cp932'), b'HN', '唖'.encode('cp932')], [b'..']]
    assert join_table(split_table(table)) == table


def test_empty_tiles_and_unused_letters_are_free():
    table = codes('亜А') + [EMPTY, b'HN', EMPTY, b'ZN'] + codes('αΩ') + [EMPTY]
    # HN and ZN have no tile. The renderer can't find our codes between them.
    assert find_free_tiles(table) == {1: 1, 2: 2, 5: 7, 6: 8}


def test_common_characters_get_the_cleanest_tiles():
    before = codes('亜АБ') + [EMPTY] * 93
    free = {tile: tile for tile in range(1, 96)}
    after, tiles = assign_tiles(before, free, dict.fromkeys(free, 0) | {50: 7, 60: 9})
    assert (tiles[' '], tiles['!']) == (3, 4)   # an empty tile rather than an unused letter
    assert (tiles['~'], tiles['\\']) == (50, 60)
    assert sorted(tiles) == CHARS and sorted(tiles.values()) == sorted(free)
    assert after[0] == before[0]
    assert all(after[tile] == bytes((0xF0, ord(char))) for char, tile in tiles.items())


def test_only_letters_of_the_game_bleed(xpr, font):
    per_row = 512 // font.pitch
    free = [0, 1, per_row, per_row + 1, per_row + 2]
    xpr = xpr.replace(KANJI, struct.pack('<HHI', 1, 0, 0))    # opaque
    pitch = font.pitch
    assert count_bleed(xpr, font, free) == {
        0: 0, 1: 0, per_row: 0, per_row + 1: 0, per_row + 2: pitch}


def test_empty_block_is_transparent():
    color0, color1, indices = struct.unpack('<HHI', font_patch.encode_block([(0, 0, 0, 0)] * 16))
    assert color0 <= color1     # otherwise index 3 is an opaque colour
    assert indices == 0xFFFFFFFF


def test_only_free_tiles_change(xpr, font):
    per_row = 512 // font.pitch
    tiles = {'A': 0, 'g': per_row + 2, '#': per_row ** 2 * 8 + 5}   # pages 0, 0 and 8
    patched = draw_tiles(xpr, font, [*tiles.values(), 40], tiles)
    ttf = font_patch.load_font(font.size)
    covered = set()
    places = {'A': (0, 0, 0), 'g': (0, 1, 2), '#': (8, 0, 5), ' ': (0, *divmod(40, per_row))}
    for char, (page, row, col) in places.items():
        x, y = col * font.pitch, row * font.pitch
        box = x, y, x + font.pitch, y + font.pitch
        glyph = font_patch.render_glyph(char, ttf, font).getchannel('A')
        assert decode_page(patched, page).crop(box).getchannel('A').tobytes() == glyph.tobytes()
        covered |= {HEADER_SIZE + page * PAGE_SIZE + (py // 4 * 128 + px // 4) * 8
                    for px in range(x, box[2]) for py in range(y, box[3])}
    assert covered == {i for i in range(0, FILE_SIZE, 8) if patched[i:i + 8] != xpr[i:i + 8]}


def test_glyphs_fit_half_a_character_and_share_a_baseline(font):
    ttf = font_patch.load_font(font.size)
    glyphs = {c: font_patch.render_glyph(c, ttf, font) for c in CHARS}
    assert glyphs.pop(' ').getbbox() is None
    for glyph in glyphs.values():
        left, _, right, _ = glyph.convert('L').point(lambda v: v > 90 and 255).getbbox()
        assert 0 < left and right <= font.cell      # leaves room for the outline
    assert len({glyphs[c].getchannel('A').getbbox()[3] for c in 'AEHMfhiklmnrxz'}) == 1


def test_command_line(tmp_path, monkeypatch, xpr, font):
    def run(*args):
        monkeypatch.setattr(sys, 'argv', ['font_patch.py', *map(str, args)])
        font_patch.main()

    source, out = tmp_path / 'SysFont', tmp_path / 'new/SysFont'
    source.mkdir()
    table = join_table([[EMPTY] * 95, [EMPTY] * 95])
    (source / 'sysfont.tbl').write_bytes(table)
    f18, f24 = xpr, xpr[:HEADER_SIZE] + bytes(FILE_SIZE - HEADER_SIZE)
    (source / 'sys_f18.xpr').write_bytes(f18)
    (source / 'sys_f24.xpr').write_bytes(f24)
    with pytest.raises(SystemExit, match='not the original sysfont.tbl'):
        run('patch', source, out)

    monkeypatch.setattr(font_patch, 'TABLE_CRC', zlib.crc32(table))
    with pytest.raises(SystemExit, match='not sys_f18.xpr or sys_f24.xpr'):
        run('patch', source, out)

    first_page = slice(HEADER_SIZE, HEADER_SIZE + PAGE_SIZE)
    monkeypatch.setattr(font_patch, 'FONTS', (
        F18._replace(first_page_crc=zlib.crc32(f18[first_page])),
        F24._replace(first_page_crc=zlib.crc32(f24[first_page]))))
    assert not out.exists()

    run('patch', source, out)
    ascii_codes = {bytes((0xF0, ord(c))) for c in CHARS}
    assert [set(s) for s in split_table((out / 'syshalf.tbl').read_bytes())] == [ascii_codes] * 2
    assert all((out / name).stat().st_size == FILE_SIZE for name in ('sys_h18.xpr', 'sys_h24.xpr'))
    assert (source / 'sysfont.tbl').read_bytes() == table

    (source / 'sys_f18.xpr').write_bytes(f24)
    with pytest.raises(SystemExit, match='this is sys_f24.xpr'):
        run('patch', source, out)
