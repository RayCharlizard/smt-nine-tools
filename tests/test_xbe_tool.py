"""xbe_tool tests on a small synthetic XBE."""
import json
import struct
import sys
import zlib

import pytest

from tools import xbe_tool
from tools.xbe_tool import HALFWIDTH_PATCHES, enable_halfwidth, extract, insert

RDATA, DATA = 0x400, 0x500


@pytest.fixture
def xbe():
    base = 0x10000
    image = bytearray(0x600)
    image[:4] = b'XBEH'
    struct.pack_into('<I', image, 0x104, base)
    struct.pack_into('<II', image, 0x11C, 2, base + 0x200)
    for i, (name, offset) in enumerate([(b'.rdata', RDATA), (b'.data', DATA)]):
        image[0x300 + i * 16:0x300 + i * 16 + len(name)] = name
        struct.pack_into('<III', image, 0x200 + i * 0x38 + 12, offset, 0x100, base + 0x300 + i * 16)

    def put(offset, data):
        image[offset:offset + len(data)] = data

    put(RDATA + 2, b'\x92C' + '未編成'.encode('cp932'))    # float bytes, then a literal
    put(RDATA + 0x10, '魔法'.encode('cp932'))
    put(RDATA + 0x20, b'plain ascii')
    put(RDATA + 0x30, struct.pack('<3f', 19.2, 19.2, 19.2))  # valid Shift-JIS, but not text
    put(RDATA + 0x44, '第%d章'.encode('cp932'))
    put(RDATA + 0x50, '力'.encode('cp932') * 2 + b'\0\7')     # not padded: not a literal
    put(RDATA + 0x60, '%sから%d'.encode('cp932'))
    put(DATA + 2, b'\x1c\x01' + 'ショット'.encode('cp932') + b'\0\x07')  # id, name, next field
    return bytes(image)


def translate(xbe, **translations):
    return [{**e, 'translation': translations[e['text']]}
            for e in extract(xbe) if e['text'] in translations]


def test_extract_finds_only_whole_strings(xbe):
    assert [(e['text'], e['file_offset'], e['byte_length']) for e in extract(xbe)] == [
        ('未編成', RDATA + 4, 8),
        ('魔法', RDATA + 0x10, 8),     # 5 bytes, padded to 8
        ('第%d章', RDATA + 0x44, 8),
        ('%sから%d', RDATA + 0x60, 12),
        ('ショット', DATA + 4, 9),      # no padding claimed inside a struct
    ]


def test_insert_fills_only_the_slot(xbe):
    patched = insert(xbe, translate(xbe, 魔法='Spells!', ショット='Shot'))
    assert patched[RDATA + 0x10:RDATA + 0x18] == b'Spells!\0'
    assert patched[DATA + 2:DATA + 14] == b'\x1c\x01Shot\0\0\0\0\0\x07'
    assert sum(a != b for a, b in zip(patched, xbe)) <= 8 + 9


def test_original_text_round_trips(xbe):
    assert insert(xbe, [{**e, 'translation': e['text']} for e in extract(xbe)]) == xbe


def test_later_translation_wins(xbe):
    entries = translate(xbe, 魔法='Old') + translate(xbe, 魔法='New') + extract(xbe)
    assert insert(xbe, entries)[RDATA + 0x10:].startswith(b'New\0')


@pytest.mark.parametrize('translation, reason', [
    ('Too long', 'needs 9 bytes, 8 available'),
    ('Café', "'é' is not in Shift-JIS"),
    ('a\0b', 'null character'),
    ('Magic%s', 'printf codes'),
])
def test_insert_rejects_bad_translations(xbe, translation, reason):
    with pytest.raises(ValueError, match=reason):
        insert(xbe, translate(xbe, 魔法=translation))


def test_printf_codes_keep_their_order(xbe):
    insert(xbe, translate(xbe, **{'%sから%d': '%s to %d'}))
    with pytest.raises(ValueError, match='printf codes'):
        insert(xbe, translate(xbe, **{'%sから%d': '%d to %s'}))
    with pytest.raises(ValueError, match='printf codes'):
        insert(xbe, translate(xbe, 魔法='50%'))


def test_line_breaks_must_be_crlf(xbe):
    insert(xbe, translate(xbe, 魔法='a\r\nb'))
    with pytest.raises(ValueError, match='must break lines with'):
        insert(xbe, translate(xbe, 魔法='a\nb'))


def test_insert_reports_every_problem(xbe):
    with pytest.raises(ValueError, match='(?s)^2 problem.*at 0x404 .*at 0x410 '):
        insert(xbe, translate(xbe, 未編成='Much too long', 魔法='Too long'))


def test_insert_rejects_a_patched_xbe(xbe):
    entries = translate(xbe, 魔法='Magic')
    with pytest.raises(ValueError, match='original string is not at this offset'):
        insert(insert(xbe, entries), entries)


def test_insert_rejects_slots_from_old_extractions(xbe):
    # Versions before 0.3 included a struct's id bytes in the string.
    old = {'id': 0, 'file_offset': DATA + 2, 'byte_length': 11,
           'raw_hex': xbe[DATA + 2:DATA + 12].hex(), 'translation': 'Shot'}
    with pytest.raises(ValueError, match='not text; extract again'):
        insert(xbe, [old])
    with pytest.raises(ValueError, match='overlaps'):
        insert(xbe, [old, *translate(xbe, ショット='Shot')])


def test_halfwidth_patch():
    xbe = bytearray(0x328000)
    for offset, original, _ in HALFWIDTH_PATCHES:
        xbe[offset:offset + len(original)] = original
    patched = enable_halfwidth(bytes(xbe))

    # Exactly the code that was run against the game's own renderer.
    assert zlib.crc32(patched[0x141343:0x14136A]) == 0xEFB1B939
    assert zlib.crc32(patched[0x141533:0x141569]) == 0xED760237
    assert patched[0x13E41E:0x13E425].hex() == '838610140000ff'
    assert patched[0x142427:0x142434].hex() == '83be10140000000f8ffd030000'
    assert patched[0x327028:0x327040] == b'sys_h24.xpr\0sys_h18.xpr\0'
    assert patched[0x327484:0x327490] == b'syshalf.tbl\0'
    for start, end in ((0x13E41E, 0x13E425), (0x141343, 0x14136A), (0x141533, 0x141569),
                       (0x142427, 0x142434), (0x327028, 0x327490)):
        patched = patched[:start] + xbe[start:end] + patched[end:]
    assert patched == xbe       # nothing else changed

    with pytest.raises(ValueError, match='does not hold the original code'):
        enable_halfwidth(enable_halfwidth(bytes(xbe)))
    xbe[0x141537:0x141539] = b'\x90\x90'      # the patch of earlier versions
    with pytest.raises(ValueError, match='^0x141533 does not'):
        enable_halfwidth(bytes(xbe))


@pytest.fixture
def run(monkeypatch):
    def run(*args):
        monkeypatch.setattr(sys, 'argv', ['xbe_tool.py', *map(str, args)])
        xbe_tool.main()
    return run


def test_command_line(xbe, tmp_path, run):
    source, strings, output = tmp_path / 'in.xbe', tmp_path / 's.json', tmp_path / 'new/out.xbe'
    source.write_bytes(xbe)
    run('extract', source, strings)
    with pytest.raises(SystemExit, match='exists'):     # it may hold translations by now
        run('extract', source, strings)

    strings.write_text(json.dumps({'strings': translate(xbe, 魔法='Too long')}), encoding='utf-8')
    with pytest.raises(SystemExit, match='needs 9 bytes'):
        run('insert', strings, source, output)
    assert not output.exists()

    strings.write_text(json.dumps({'strings': translate(xbe, 魔法='Magic')}), encoding='utf-8')
    with pytest.raises(SystemExit, match='must not be the original'):
        run('insert', strings, source, source)
    with pytest.raises(SystemExit, match='not an XBE'):  # output forgotten
        run('insert', strings, strings, source)
    assert source.read_bytes() == xbe
    run('insert', strings, source, output)
    assert output.read_bytes() == insert(xbe, translate(xbe, 魔法='Magic'))
