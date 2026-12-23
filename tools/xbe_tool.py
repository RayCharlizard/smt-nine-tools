#!/usr/bin/env python3
"""Extract and insert the text embedded in SMT Nine's default.xbe.

A translation is written in place if it fits the `byte_length` of its entry,
terminator included. A longer one moves to unused space in .rdata if the string
is a literal, that is, if the XBE only refers to it by its address.
"""

import argparse
import json
import re
import struct
import sys
from pathlib import Path

CHAR = re.compile(rb'[\t\n\r\x20-\x7e]|[\x81-\x9f\xe0-\xef][\x40-\x7e\x80-\xfc]')
TEXT = re.compile(rb'(?:%s)+' % CHAR.pattern)
TERMINATED_TEXT = re.compile(rb'%s(?=\0)' % TEXT.pattern)

FORMAT_CODE = re.compile(rb'%(?:[\d.]*[a-zA-Z]|\d|%)?')     # %s, %03d, a lone %, ...

# Instructions that pass a literal on, up to its address: push, or mov [register+offset].
PASS_ADDRESS = re.compile(rb'.{5}\x68|\xc7[\x80-\x83\x85-\x87].{4}', re.DOTALL)

BARE_BREAK = re.compile(rb'(?<!\r)\n')

# Two adjacent full-width characters, at least one of them a letter, digit or ？,
# or a letter, digit or punctuation mark beside a printf code.
JAPANESE = re.compile('{0}{1}|{1}{0}|[{2}！-～]{3}|{3}[{2}！-～]'.format(
    '[ぁ-ヶー一-龠々Ａ-ｚ０-９？]', '[^\0-\x7f]', 'ぁ-ヶー一-龠々', r'%[\d.]*[sd]'))
# The one-character labels in literals and table fields. Any others are symbols,
# placeholders or keys of an on-screen keyboard.
LABELS = set('力運剣銃技率毒石魔瀕死吸反男女人姓名圏ＢＤＦＧＬＮＲ＋／')
# What floats such as 0.3 (9A 99 99 3E) decode to. The game's text uses neither.
FLOAT_NOISE = re.compile('[囮劔]')

# Text fields in the game's tables, as (first record, record size, number of records,
# offset in the record, field size). The sizes are those of the longest original text,
# which is known to fit wherever the game copies or shows it.
FIELDS = [
    (0x327530, 0x20, 19, 0, 23),        # areas
    (0x3BC528, 0x52, 477, 0, 17),       # demons and people
    (0x4086F4, 0xC8, 52, 0, 17),        # items
    (0x4086F4, 0xC8, 52, 0x1D, 43),
    (0x40AF94, 0xE0, 160, 0, 17),       # weapons
    (0x40AF94, 0xE0, 160, 0x5C, 79),
    (0x413C74, 0xFC, 134, 0, 17),       # armor
    (0x413C74, 0xFC, 134, 0x76, 29),
    (0x41C15C, 0x1F0, 185, 0, 17),      # accessories
    (0x41C15C, 0x1F0, 185, 0x6A, 43),
    (0x41C15C, 0x1F0, 185, 0xEA, 25),
    (0x41C15C, 0x1F0, 185, 0x16A, 43),
    (0x4329BC, 0x24, 265, 0, 19),       # plug-ins
    (0x43508A, 0x70, 209, 0, 21),       # skills
]


def read_sections(xbe: bytes) -> dict:
    """Map each section name to its (offset, size, address)."""
    if xbe[:4] != b'XBEH':
        raise ValueError('not an XBE file')
    base, = struct.unpack_from('<I', xbe, 0x104)
    count, table = struct.unpack_from('<II', xbe, 0x11C)
    sections = {}
    for header in range(table - base, table - base + count * 0x38, 0x38):
        address, _, offset, size, name = struct.unpack_from('<5I', xbe, header + 4)
        name = xbe[name - base:xbe.index(b'\0', name - base)].decode('ascii')
        sections[name] = offset, size, address
    return sections


def find_strings(xbe: bytes, start: int, end: int, align: int):
    """Yield (offset, slot size, raw bytes) for each Japanese string in xbe[start:end].

    Strings start on an `align` boundary and own the padding up to the next one.
    """
    for match in TERMINATED_TEXT.finditer(xbe, start, end):
        offset, stop = match.span()
        while offset < stop and offset % align:  # skip stray bytes before the string
            offset = CHAR.match(xbe, offset).end()
        slot_end = (stop // align + 1) * align
        raw = xbe[offset:stop]
        try:
            text = raw.decode('cp932')
        except UnicodeDecodeError:
            continue
        known = JAPANESE.search(text) or text in LABELS and (
            align > 1 or field_size(offset) or find_references(xbe, offset))
        if known and not FLOAT_NOISE.search(text) and not any(xbe[stop:slot_end]):
            yield offset, slot_end - offset, raw


def field_size(offset):
    """Return the size of the table field at `offset`, or None if there isn't one."""
    for first, stride, count, field, size in FIELDS:
        record, position = divmod(offset - first, stride)
        if position == field and record in range(count):
            return size


def extract(xbe: bytes) -> list:
    """List the Japanese strings in the data sections as JSON-ready entries."""
    sections = read_sections(xbe)
    entries = []
    # .rdata holds 4-aligned literals. In .data, strings also sit inside
    # structs, where the bytes after the terminator may be another field.
    for section, align in ('.rdata', 4), ('.data', 1):
        start, size, _ = sections[section]
        for offset, slot, raw in find_strings(xbe, start, start + size, align):
            slot = field_size(offset) or slot
            entries.append({
                'id': len(entries),
                'file_offset': offset,
                'section': section,
                'byte_length': slot,
                'raw_hex': raw.hex(),
                'text': raw.decode('cp932'),
            })
    return entries


def find_references(xbe: bytes, offset: int) -> list:
    """List the places in the code and data that point to the literal at `offset`.

    In .data, where strings also sit inside structs, only those whose address
    the code passes on directly count as literals.
    """
    sections = read_sections(xbe)
    section, address = next((name, offset - start + address)
                            for name, (start, size, address) in sections.items()
                            if start <= offset < start + size)
    pointer = struct.pack('<I', address)
    found = []
    for name, align in ('.text', 1), ('.rdata', 4), ('.data', 4):
        start, size, _ = sections.get(name, (0, 0, 0))
        position = xbe.find(pointer, start, start + size)
        while position >= 0:
            if position % align == 0:
                found.append(position)
            position = xbe.find(pointer, position + 1, start + size)
    if section == '.data' and not all(PASS_ADDRESS.fullmatch(xbe, position - 6, position)
                                      for position in found):
        return []
    return found


def move_literals(xbe: bytes, patched: bytearray, literals: dict, long: dict) -> list:
    """Write each {offset: text} in `long` to unused space and redirect its references.

    `literals` maps the offset of every .rdata literal to its slot size. Returns
    the offsets of texts that are not literals or for which there is no room.
    """
    start, _, address = read_sections(xbe)['.rdata']
    # The text that stays in each slot, and the free space as (size, offset).
    texts = {offset: patched[offset:patched.index(b'\0', offset) + 1]
             for offset in literals if offset not in long}
    gaps = [(slot - len(texts.get(offset, b'')), offset + len(texts.get(offset, b'')))
            for offset, slot in literals.items()]

    def move(offset, text):
        size, target = min(gap for gap in gaps if gap[0] >= len(text))
        gaps.remove((size, target))
        gaps.append((size - len(text), target + len(text)))
        patched[target:target + len(text)] = text
        for reference in find_references(xbe, offset):
            struct.pack_into('<I', patched, reference, target - start + address)

    def make_room(size):
        """Move a shorter text out of a slot of at least `size` bytes."""
        for slot, offset in sorted((slot, offset) for offset, slot in literals.items()):
            text = texts.get(offset, b'')
            rest = slot - len(text), offset + len(text)
            if (slot >= size and text and rest in gaps and find_references(xbe, offset)
                    and any(gap[0] >= len(text) for gap in gaps if gap != rest)):
                gaps.remove(rest)
                move(offset, texts.pop(offset))
                patched[offset:offset + slot] = bytes(slot)
                gaps.append((slot, offset))
                return

    failed = []
    for offset, text in sorted(long.items(), key=lambda item: -len(item[1])):
        if len(text) >= max(gaps)[0]:
            make_room(len(text) + 1)
        if len(text) < max(gaps)[0] and find_references(xbe, offset):
            move(offset, text + b'\0')
        else:
            failed.append(offset)
    return failed


def insert(xbe: bytes, entries: list) -> bytes:
    """Return a copy of `xbe` with every translation in `entries` applied.

    When entries share an offset, the last translation wins. Raises ValueError
    listing every translation that cannot be applied.
    """
    patched = bytearray(xbe)
    strings = {e['file_offset']: e for e in extract(xbe)}
    literals = {offset: e['byte_length'] for offset, e in strings.items()
                if e['section'] == '.rdata' and not field_size(offset)}
    long = {}
    problems = []

    def report(offset, reason):
        entry = translated[offset]
        problems.append(f'id {entry["id"]} at 0x{offset:X} {str(entry["translation"])!r}: {reason}')

    translated = {e['file_offset']: e for e in entries if e.get('translation')}
    for offset, entry in sorted(translated.items()):
        string = strings.get(offset)
        if not string or string['raw_hex'] != entry['raw_hex']:
            report(offset, 'the original string is not at this offset; extract again')
            continue
        slot, original = string['byte_length'], bytes.fromhex(entry['raw_hex'])
        text = str(entry['translation'])
        encoded = b''
        try:
            encoded = text.encode('cp932')
        except UnicodeEncodeError as e:
            report(offset, f'{text[e.start]!r} is not in Shift-JIS')
        if b'\0' in encoded:
            report(offset, 'contains a null character')
        codes = FORMAT_CODE.findall(original)
        if [c for c in FORMAT_CODE.findall(encoded) if not codes or c != b'%%'] != codes:
            report(offset, 'must keep the printf codes of the original (%s, %d, ...) in order')
        if BARE_BREAK.search(encoded) and not BARE_BREAK.search(original):
            report(offset, r'must break lines with \r\n; the game drops a letter before a lone \n')
        if len(encoded) < slot:
            patched[offset:offset + slot] = encoded.ljust(slot, b'\0')
        elif field_size(offset):
            report(offset, f'needs {len(encoded) + 1} bytes, {slot} available')
        else:
            patched[offset:offset + slot] = bytes(slot)
            long[offset] = encoded
    if not problems:
        for offset in move_literals(xbe, patched, literals, long):
            report(offset, f'needs {len(long[offset]) + 1} bytes, '
                           f'{strings[offset]["byte_length"]} available, '
                           'and cannot be moved')
    if problems:
        raise ValueError('\n  '.join([f'{len(problems)} problem(s), nothing written:', *problems]))
    return bytes(patched)


def read_translations(json_paths) -> list:
    """Load the translated entries from several JSON files."""
    fields = 'id', 'file_offset', 'byte_length', 'raw_hex', 'translation'
    entries = []
    for path in json_paths:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        try:
            entries += [{field: entry[field] for field in fields}
                        for entry in data['strings'] if entry.get('translation')]
        except (AttributeError, KeyError, TypeError):
            raise ValueError(f'{path}: not in the format that extract writes') from None
    return entries


def cmd_extract(args):
    strings = extract(args.xbe.read_bytes())
    with args.output.open('x', encoding='utf-8') as f:   # never overwrite translations
        json.dump({'strings': strings}, f, ensure_ascii=False, indent=2)
    print(f'Extracted {len(strings)} strings to {args.output}')


def write_patched(args, xbe):
    if args.output.exists() and args.output.samefile(args.xbe):
        raise ValueError('the output must not be the original XBE')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(xbe)


def cmd_insert(args):
    entries = read_translations(args.json)
    write_patched(args, insert(args.xbe.read_bytes(), entries))
    print(f'Inserted {len({e["file_offset"] for e in entries})} translations into {args.output}')


def cmd_roundtrip(args):
    xbe = args.xbe.read_bytes()
    strings = extract(xbe)
    if insert(xbe, [{**s, 'translation': s['text']} for s in strings]) != xbe:
        raise ValueError('reinserting the original strings changed the XBE')
    print(f'{len(strings)} strings reinserted, XBE unchanged')


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True, metavar='command')

    p = commands.add_parser('extract', help='write the Japanese strings to a JSON file')
    p.add_argument('xbe', type=Path)
    p.add_argument('output', type=Path, metavar='out.json')
    p.set_defaults(run=cmd_extract)

    p = commands.add_parser(
        'insert', help='write an XBE with translations applied',
        description='Apply every entry that has a "translation". With several JSON files, '
                    'later ones win. If anything is wrong, nothing is written.')
    p.add_argument('json', type=Path, nargs='+')
    p.add_argument('xbe', type=Path, help='XBE with the original strings')
    p.add_argument('output', type=Path, metavar='out.xbe')
    p.set_defaults(run=cmd_insert)

    p = commands.add_parser('roundtrip', help='check that reinserting every string changes nothing')
    p.add_argument('xbe', type=Path)
    p.set_defaults(run=cmd_roundtrip)

    args = parser.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()
