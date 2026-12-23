"""Tests for font_patch, on a synthetic font filled with one repeated block."""
import struct
import zlib

import pytest

pytest.importorskip('PIL')

from tools import font_patch
from tools.font_patch import F18, F24, FILE_SIZE, HEADER_SIZE, LATIN, PAGE_SIZE

KANJI = struct.pack('<HHI', 0xC5FA, 0x1082, 0x12345678)


@pytest.fixture
def xpr():
    return bytearray(b'XPR0'.ljust(HEADER_SIZE, b'\0') + KANJI * ((FILE_SIZE - HEADER_SIZE) // 8))


@pytest.fixture(params=[F24, F18], ids=['f24', 'f18'])
def sheet(request):
    try:
        font_patch.load_font(12)
    except FileNotFoundError:
        pytest.skip('DejaVu Sans Mono Bold is not installed')
    return request.param


def test_empty_block_is_transparent():
    color0, color1, indices = struct.unpack('<HHI', font_patch.encode_block([(0, 0, 0, 0)] * 16))
    assert color0 <= color1     # otherwise index 3 is an opaque colour
    assert indices == 0xFFFFFFFF


def test_patch_replaces_exactly_the_latin_tiles(xpr, sheet):
    # First and last tile as (page, row, column), from sysfont.tbl.
    page, *first, last_row, last_col = {F24: (7, 0, 15, 3, 13), F18: (8, 22, 20, 24, 25)}[sheet]
    per_row = 512 // sheet.pitch
    tiles = range(first[0] * per_row + first[1], last_row * per_row + last_col + 1)
    assert len(tiles) == len(LATIN)

    original = bytes(xpr)
    font_patch.patch(xpr, sheet)
    decoded = font_patch.decode_page(xpr, page)
    font = font_patch.load_font(sheet.font_size)
    covered = set()
    for tile, char in zip(tiles, LATIN):
        y, x = (n * sheet.pitch for n in divmod(tile, per_row))
        box = x, y, x + sheet.pitch, y + sheet.pitch
        glyph = font_patch.render_glyph(char, font, sheet)
        assert decoded.crop(box).getchannel('A').tobytes() == glyph.getchannel('A').tobytes()
        covered |= {(px // 4, py // 4) for px in range(x, box[2]) for py in range(y, box[3])}

    start = HEADER_SIZE + page * PAGE_SIZE
    changed = {i for i in range(0, FILE_SIZE, 8) if xpr[i:i + 8] != original[i:i + 8]}
    assert changed == {start + (by * 128 + bx) * 8 for bx, by in covered}


def test_patching_twice_changes_nothing_more(xpr, sheet):
    font_patch.patch(xpr, sheet)
    once = bytes(xpr)
    font_patch.patch(xpr, sheet)
    assert xpr == once


def test_letters_share_a_baseline_and_fit_the_cell(sheet):
    font = font_patch.load_font(sheet.font_size)
    boxes = {c: font_patch.render_glyph(c, font, sheet).getchannel('A').getbbox() for c in LATIN}
    assert len({boxes[c][3] for c in 'AEHMfhiklmnrxz'}) == 1
    assert all(0 < left and right <= sheet.cell for left, _, right, _ in boxes.values())


def test_font_is_recognised_by_its_first_page(tmp_path, monkeypatch, xpr):
    path = tmp_path / 'font.xpr'
    path.write_bytes(xpr)
    with pytest.raises(ValueError, match='not sys_f24.xpr or sys_f18.xpr'):
        font_patch.load_xpr(path)
    crc = zlib.crc32(xpr[HEADER_SIZE:HEADER_SIZE + PAGE_SIZE])
    monkeypatch.setattr(font_patch, 'F18', F18._replace(first_page_crc=crc))
    assert font_patch.load_xpr(path) == (xpr, font_patch.F18)
