"""Tests for mgs_tool, using small synthetic script files."""
import json
import struct

import pytest

from tools import mgs_tool as mgs


def table(strings):
    lengths = bytes(len(s) + 1 for s in strings)
    return (struct.pack('<H', len(strings)) + lengths
            + struct.pack('<H', sum(lengths) % 65536) + b''.join(s + b'\0' for s in strings))


def script(strings, code=b'\x0f' * 4, labels=(('START', 18),)):
    names = table([name.encode() for name, _ in labels])
    labels = struct.pack(f'<HH{len(labels)}I', len(labels), 4 * len(labels),
                         *(offset for _, offset in labels)) + names[2:]
    text, targets, target_labels = table(strings), table([b'OTHER']), table([b'START'])
    offsets, pos = [], 18 + len(code)
    for part in (labels, text, targets):
        offsets.append(pos)
        pos += len(part)
    header = b'\x7e\0' + struct.pack('<4I', *offsets, pos)
    return header + code + labels + text + targets + target_labels


def container(entries):
    """Build an .mgp from (name, script) pairs, with None for an unused entry."""
    head, body = b'\x7e\0' + struct.pack('<H', len(entries)), b''
    for i, entry in enumerate(entries):
        if entry is None:
            head += struct.pack('<I', 4 + 4 * i)
            continue
        name, data = entry
        head += struct.pack('<I', 4 + 4 * len(entries) + len(body))
        body += bytes([len(name) + 1]) + name + b'\0' + data
    return head + body


def translate(path, filename, subscript, source, translations):
    """Write a JSON file translating {index: text} of the strings in `source`."""
    path.write_text(json.dumps({'files': {filename: [{'subscript': subscript, 'entries': [
        {'index': i, 'raw_hex': source[i].hex(), 'translation': text}
        for i, text in translations.items()]}]}}), encoding='utf-8')
    return path


@pytest.fixture
def src(tmp_path):
    path = tmp_path / 'src'
    path.mkdir()
    return path


@pytest.mark.parametrize('raw, text', [
    (b'\xff\x02\x82\xb3\x82\xf1\xff\x0a', '{name}さん{item}'),
    (b'\x81\x40A', '\u3000A'),
    (b'\x87\x93', '\u222e'),            # a cp932 character that plain Shift-JIS lacks
    (b'\xb1', '\uff71'),
    (b'\xff\x03\x01\x81', '{xff}{x03}{x01}{x81}'),
    (b'{name}', '{x7b}name}'),
    (b'\x87\x90', '{x87}{x90}'),        # decodes, but encodes to other bytes
])
def test_text_round_trip(raw, text):
    assert mgs.decode_text(raw) == text
    assert mgs.encode_text(text) == raw


@pytest.mark.parametrize('text, message', [
    ('hi {naem}', r"'\{naem\}' at position 3 is not a placeholder"),
    ('hi { name}', 'not a placeholder'),
    ('hi {name', 'not a placeholder'),
    ('héllo', "'é' at position 1"),
    ('a\nb', 'control character'),
])
def test_encode_text_rejects(text, message):
    with pytest.raises(ValueError, match=message):
        mgs.encode_text(text)


@pytest.mark.parametrize('code, name', [
    (1, 'surname'), (2, 'name'), (4, 'demon'), (7, 'price'), (9, 'race'), (10, 'item'),
    (11, 'count')])
def test_placeholders(code, name):
    assert mgs.decode_text(bytes([0xff, code])) == '{%s}' % name
    assert mgs.encode_text('{%s}' % name) == bytes([0xff, code])


def test_insert_changes_only_the_target_string(src, tmp_path):
    source = [b'one', b'two', b'three', b'four']
    (src / 'a.mgs').write_bytes(script(source))
    grow = translate(tmp_path / 't.json', 'a.mgs', 'a.mgs', source, {0: 'much longer', 2: '3'})
    mgs.insert([grow], src, tmp_path / 'out')
    assert (tmp_path / 'out/a.mgs').read_bytes() == script([b'much longer', b'two', b'3', b'four'])


def test_insert_into_container_moves_later_entries(src, tmp_path):
    first, last = [b'one', b'two'], [b'three']
    (src / 'a.mgp').write_bytes(
        container([None, (b'A', script(first)), None, (b'B', script(last))]))
    path = translate(tmp_path / 't.json', 'a.mgp', 'A', first, {1: 'a longer line'})
    mgs.insert([path], src, tmp_path / 'out')
    assert (tmp_path / 'out/a.mgp').read_bytes() == container(
        [None, (b'A', script([b'one', b'a longer line'])), None, (b'B', script(last))])


def test_total_wraps_at_16_bits(src, tmp_path):
    source = [b'x' * 100] * 800
    (src / 'a.mgs').write_bytes(script(source))
    mgs.roundtrip(src)
    path = translate(tmp_path / 't.json', 'a.mgs', 'a.mgs', source, {799: 'end'})
    mgs.insert([path], src, tmp_path / 'out')
    assert (tmp_path / 'out/a.mgs').read_bytes() == script(source[:-1] + [b'end'])


def test_batches_merge_and_later_ones_win(src, tmp_path):
    source = [b'one', b'two', b'three']
    (src / 'a.mgs').write_bytes(script(source))
    batches = [translate(tmp_path / '1.json', 'a.mgs', 'a.mgs', source, {0: 'uno', 1: 'dos'}),
               translate(tmp_path / '2.json', 'a.mgs', 'a.mgs', source, {0: '', 1: 'deux'})]
    mgs.insert(batches, src, tmp_path / 'out')
    assert (tmp_path / 'out/a.mgs').read_bytes() == script([b'uno', b'deux', b'three'])


def test_insert_writes_every_script_and_nothing_else(src, tmp_path):
    (src / 'a.mgs').write_bytes(script([b'one']))
    (src / 'b.mgp').write_bytes(container([(b'B', script([b'two']))]))
    (src / 'notes.txt').write_text('not a script')
    path = translate(tmp_path / 't.json', 'a.mgs', 'a.mgs', [b'one'], {0: 'uno'})
    mgs.insert([path], src, tmp_path / 'out')
    assert sorted(p.name for p in (tmp_path / 'out').iterdir()) == ['a.mgs', 'b.mgp']


@pytest.mark.parametrize('filename, subscript, raw, index, text, message', [
    ('b.mgs', 'b.mgs', b'one', 0, 'x', 'no such sub-script'),
    ('a.mgs', 'nope', b'one', 0, 'x', 'no such sub-script'),
    ('a.mgs', 'a.mgs', b'one', 5, 'x', 'no such string'),
    ('a.mgs', 'a.mgs', b'old', 0, 'x', 'raw_hex does not match'),
    ('a.mgs', 'a.mgs', b'one', 0, '{naem}', 'not a placeholder'),
    ('a.mgs', 'a.mgs', b'one', 0, 'a{x00}b', 'NUL'),
    ('a.mgs', 'a.mgs', b'one', 0, 'x' * 127, '127 bytes'),
    ('a.mgs', 'a.mgs', b'one', 0, '50% off', 'printf'),
    ('a.mgs', 'a.mgs', b'one', 0, 'A{xff}', 'inside a control code'),
])
def test_a_problem_stops_the_whole_insert(src, tmp_path, filename, subscript, raw, index, text,
                                          message):
    (src / 'a.mgs').write_bytes(script([b'one', b'two']))
    good = translate(tmp_path / 'good.json', 'a.mgs', 'a.mgs', [b'one', b'two'], {1: 'dos'})
    bad = translate(tmp_path / 'bad.json', filename, subscript, [raw] * 6, {index: text})
    with pytest.raises(ValueError, match=message):
        mgs.insert([good, bad], src, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_longest_string_is_126_bytes(src, tmp_path):
    (src / 'a.mgs').write_bytes(script([b'one']))
    path = translate(tmp_path / 't.json', 'a.mgs', 'a.mgs', [b'one'], {0: 'x' * 126})
    mgs.insert([path], src, tmp_path / 'out')
    assert (tmp_path / 'out/a.mgs').read_bytes() == script([b'x' * 126])


def test_damaged_length_table_is_refused(src):
    data = bytearray(script([b'one', b'two']))
    text = struct.unpack_from('<I', data, 6)[0]
    data[text + 2] += 1
    data[text + 3] -= 1
    (src / 'a.mgs').write_bytes(data)
    with pytest.raises(ValueError, match='terminator'):
        mgs.load_dir(src)


def test_damaged_total_is_refused(src):
    data = bytearray(script([b'one']))
    data[struct.unpack_from('<I', data, 6)[0] + 3] += 1
    (src / 'a.mgs').write_bytes(data)
    with pytest.raises(ValueError, match='total'):
        mgs.load_dir(src)


def test_originals_and_translations_are_never_overwritten(src, tmp_path):
    (src / 'a.mgs').write_bytes(script([b'one']))
    path = translate(tmp_path / 't.json', 'a.mgs', 'a.mgs', [b'one'], {0: 'uno'})
    with pytest.raises(ValueError, match='must not be'):
        mgs.insert([path], src, src)
    with pytest.raises(FileExistsError):
        mgs.extract(src, path)


def test_roundtrip_reports_changed_files(src, monkeypatch):
    (src / 'a.mgs').write_bytes(script([b'one']))
    monkeypatch.setattr(mgs, 'encode_text', lambda text: b'two')
    with pytest.raises(ValueError, match='a.mgs'):
        mgs.roundtrip(src)


@pytest.mark.parametrize('content', ['[]', '{"strings": []}', '{"files": {"a.mgs": [{}]}}'])
def test_foreign_json_is_refused(tmp_path, content):
    path = tmp_path / 't.json'
    path.write_text(content)
    with pytest.raises(ValueError, match='not in the format'):
        mgs.read_translations([path])


CHOICE = b'\x1a\0\0\0\0'


@pytest.mark.parametrize('text, size', [
    ('y' * 62, None),
    ('y' * 63, 63),
    ('y' * 46 + '{name}', None),
    ('y' * 47 + '{name}', 63),          # a placeholder grows when the game fills it in
])
def test_choices_must_fit_their_slot(src, tmp_path, text, size):
    (src / 'a.mgs').write_bytes(script([b'choice', b'line'], CHOICE + b'\x02\1\0'))
    path = translate(tmp_path / 't.json', 'a.mgs', 'a.mgs', [b'choice', b'line'],
                     {0: text, 1: 'x' * 126})
    if size:
        with pytest.raises(ValueError, match=f'is {size} bytes, .* the limit for a choice is 62'):
            mgs.insert([path], src, tmp_path / 'out')
    else:
        mgs.insert([path], src, tmp_path / 'out')


def test_insert_warns_when_it_cannot_find_the_choices(src, tmp_path, capsys):
    (src / 'a.mgs').write_bytes(script([b'choice'], CHOICE + b'\x80'))
    path = translate(tmp_path / 't.json', 'a.mgs', 'a.mgs', [b'choice'], {0: 'y' * 100})
    mgs.insert([path], src, tmp_path / 'out')
    assert 'unknown opcode 80 at 0x17; choice lengths not checked' in capsys.readouterr().err


def test_read_shows_the_conversation(src, capsys):
    strings = [b'\xff\x04', b'Hello.', b'Got money?', b'No', b'\xff\x07', b'Bye.']
    start = (b'\x01\xff\xff\0\0\0\0' b'\x02\1\0' b'\x04\0\0\x80\xbf' b'\x02\2\0'
             b'\x15\x3a\0\0\0' b'\x03\x09\0\1\0' b'\5' b'\1\0\0\x40\x43' b'\1'
             b'\x1a\3\0\1\0' b'\x16'
             b'\x18\x49\0\0\0' b'\x58\0\0\xc8\x42\4\0\2\0')
    no = b'\x1d\0\0\1\0' b'\x1d\2\0\3\0' b'\x1c'
    bye = b'\x02\5\0' b'\x13\0\0\0\0'
    labels = ('START', 18), ('NO', 18 + len(start)), ('BYE', 18 + len(start + no))
    (src / 'a.mgs').write_bytes(script(strings, start + no + bye, labels))
    mgs.read(src / 'a.mgs', [])
    assert capsys.readouterr().out == '''
=== a.mgs ===

[START]
     0  {demon}:
     1    Hello.
          ---
     2    Got money?
        if var9.1 >= 192
     3      > No -> NO
        else
     4      > {price} (100) -> BYE

[NO]
        random: START 31%, BYE 69%

[BYE]
     5    Bye.
        go to OTHER / START
'''


def test_random_labels_favour_the_first():
    assert mgs._odds([1, 1]) == pytest.approx([2 / 3, 1 / 3])
    assert mgs._odds([0, 5]) == [0, 1]


def test_conditions_read_from_left_to_right():
    def condition(*joins):
        return b''.join(b'\3\1\0\2\0' b'\1' b'\0' + bytes([join]) for join in joins)
    test = 'var1.2 =='
    assert mgs._parse_condition(condition(3, 2, 1), 0)[0] == f'({test} or {test}) and {test}'
    assert mgs._parse_condition(condition(2, 3, 1), 0)[0] == f'{test} and {test} or {test}'


@pytest.mark.parametrize('code, message', [
    (b'\x80', 'unknown opcode 80 at 0x12'),
    (b'\x02\0', 'code ends inside opcode 02 at 0x12'),
    (b'\x15', 'code ends inside opcode 15 at 0x12'),
    (b'\x02\xff\xff', 'is damaged'),
    (b'\x1d\0\0\0\0\x1c', 'is damaged'),
])
def test_read_refuses_damaged_code(src, code, message):
    (src / 'a.mgs').write_bytes(script([b'one'], code))
    with pytest.raises(ValueError, match=message):
        mgs.read(src / 'a.mgs', [])


def test_read_refuses_a_damaged_container(src):
    (src / 'a.mgp').write_bytes(b'\x7e\0\xff\xff')
    with pytest.raises(ValueError, match='is damaged'):
        mgs.read(src / 'a.mgp', [])


def test_read_refuses_unknown_names(src):
    (src / 'a.mgs').write_bytes(script([b'one']))
    with pytest.raises(ValueError, match='no sub-script nope'):
        mgs.read(src / 'a.mgs', ['nope'])
