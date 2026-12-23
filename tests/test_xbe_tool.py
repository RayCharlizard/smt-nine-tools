"""xbe_tool tests on a small synthetic XBE."""
import json
import struct
import sys

import pytest

from tools import xbe_tool
from tools.xbe_tool import extract, insert

RDATA, DATA = 0x400, 0x500
ADDRESS = 0x20000       # of file offset 0 in memory


@pytest.fixture
def xbe():
    base = 0x10000
    image = bytearray(0x600)
    image[:4] = b'XBEH'
    struct.pack_into('<I', image, 0x104, base)
    struct.pack_into('<II', image, 0x11C, 2, base + 0x200)
    for i, (name, offset) in enumerate([(b'.rdata', RDATA), (b'.data', DATA)]):
        image[0x300 + i * 16:0x300 + i * 16 + len(name)] = name
        struct.pack_into('<5I', image, 0x200 + i * 0x38 + 4,
                         ADDRESS + offset, 0x100, offset, 0x100, base + 0x300 + i * 16)

    def put(offset, data):
        image[offset:offset + len(data)] = data

    put(RDATA + 2, b'\x92C' + '未編成'.encode('cp932'))    # float bytes, then a literal
    put(RDATA + 0x10, '魔法'.encode('cp932'))
    put(RDATA + 0x20, b'plain ascii')
    put(RDATA + 0x30, struct.pack('<3f', 19.2, 19.2, 19.2))  # valid Shift-JIS, but not text
    put(RDATA + 0x44, '第%d章'.encode('cp932'))
    put(RDATA + 0x50, '力'.encode('cp932') * 2 + b'\0\7')     # not padded: not a literal
    put(RDATA + 0x60, '%sから%d'.encode('cp932'))
    put(RDATA + 0x70, '男'.encode('cp932'))                   # one of the known labels
    put(RDATA + 0x78, '々'.encode('cp932'))                   # any other single character
    put(RDATA + 0x80, 'メニュー表示'.encode('cp932'))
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
        ('男', RDATA + 0x70, 4),
        ('メニュー表示', RDATA + 0x80, 16),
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
    ('Too long', 'needs 9 bytes, 8 available, and cannot be moved'),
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


def test_percent_signs_are_escaped_only_beside_printf_codes(xbe):
    insert(xbe, translate(xbe, **{'第%d章': '%d%%'}))
    with pytest.raises(ValueError, match='printf codes'):
        insert(xbe, translate(xbe, 魔法='50%%'))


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


def test_long_literals_move_with_their_references(xbe):
    xbe = bytearray(xbe)
    references = DATA + 0x20, DATA + 0x40
    for reference in references:
        struct.pack_into('<I', xbe, reference, ADDRESS + RDATA + 4)
    xbe = bytes(xbe)
    with pytest.raises(ValueError, match='cannot be moved'):    # no room
        insert(xbe, translate(xbe, 未編成='No party'))

    patched = insert(xbe, translate(xbe, 未編成='No party', メニュー表示='Menu'))
    assert patched[RDATA + 0x80:RDATA + 0x90] == b'Menu\0No party\0\0\0'
    assert patched[RDATA + 4:RDATA + 12] == bytes(8)
    for reference in references:
        assert patched[reference:reference + 4] == struct.pack('<I', ADDRESS + RDATA + 0x85)


def test_short_texts_make_room_for_longer_ones(xbe):
    xbe = bytearray(xbe)
    struct.pack_into('<2I', xbe, DATA + 0x20, ADDRESS + RDATA + 4, ADDRESS + RDATA + 0x80)
    patched = insert(bytes(xbe), translate(
        xbe, 未編成='Fourteen chars', メニュー表示='Menu', 魔法='A'))
    assert patched[RDATA + 0x80:RDATA + 0x90] == b'Fourteen chars\0\0'
    assert patched[RDATA + 0x10:RDATA + 0x18] == b'A\0Menu\0\0'
    assert struct.unpack_from('<2I', patched, DATA + 0x20) == (
        ADDRESS + RDATA + 0x80, ADDRESS + RDATA + 0x12)


def refer(xbe, instruction, offset):
    """Put an instruction, up to the address of `offset` that ends it, before DATA + 0x24."""
    code = instruction + struct.pack('<I', ADDRESS + offset)
    return xbe[:DATA + 0x24 - len(code)] + code + xbe[DATA + 0x24:]


@pytest.mark.parametrize('instruction', [
    b'\x68',                    # push
    b'\xc7\x80\x10\0\0\0',     # mov [eax+0x10]
])
def test_data_literals_that_the_code_passes_can_move(xbe, instruction):
    xbe = refer(xbe, instruction, DATA + 4)
    patched = insert(xbe, translate(xbe, ショット='Long shot', メニュー表示='Menu'))
    target = patched.index(b'Long shot\0')
    assert RDATA < target < DATA
    assert patched[DATA + 0x20:DATA + 0x24] == struct.pack('<I', ADDRESS + target)


def test_other_data_strings_stay(xbe):
    xbe = refer(xbe, b'\0', DATA + 4)       # might be a pointer to the struct
    with pytest.raises(ValueError, match='needs 10 bytes, 9 available, and cannot'):
        insert(xbe, translate(xbe, ショット='Long shot', メニュー表示='Menu'))


def test_labels_in_data_need_a_reference(xbe):
    label = '\0力\0'.encode('cp932')
    xbe = xbe[:DATA + 0x40] + label + xbe[DATA + 0x40 + len(label):]
    assert '力' not in [e['text'] for e in extract(xbe)]
    assert '力' in [e['text'] for e in extract(refer(xbe, b'\x68', DATA + 0x41))]


def test_table_fields_use_their_whole_size(xbe, monkeypatch):
    monkeypatch.setattr(xbe_tool, 'FIELDS', [(DATA + 2, 0x20, 1, 2, 17)])
    assert extract(xbe)[-1]['byte_length'] == 17
    patched = insert(xbe.replace(b'\0\7', b'\0\0'), translate(xbe, ショット='Sixteen letters!'))
    assert patched[DATA + 2:DATA + 22] == b'\x1c\x01Sixteen letters!\0\0'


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
