#!/usr/bin/env python3
"""Extract and insert the text embedded in SMT Nine's default.xbe.

Strings are replaced in place, so a translation and its terminator must fit in
the `byte_length` of its entry.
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

# Two adjacent full-width characters, at least one of them a letter, digit or ？,
# or one beside a printf code.
JAPANESE = re.compile('{0}(?:{1}|%[sd])|(?:{1}|%[sd]){0}'.format(
    '[ぁ-ヶー一-龠々Ａ-ｚ０-９？]', '[^\0-\x7f]'))
# What floats such as 0.3 (9A 99 99 3E) decode to. The game's text uses neither.
FLOAT_NOISE = re.compile('[囮劔]')

# The jump that skips the halfwidth table lookup. See docs/HALFWIDTH_SYSTEM.md.
HALFWIDTH_OFFSET = 0x141537
HALFWIDTH_JUMP = b'\x74\x47'
NOPS = b'\x90\x90'


def read_sections(xbe: bytes) -> dict:
    """Map each section name to its (offset, size) in the file."""
    if xbe[:4] != b'XBEH':
        raise ValueError('not an XBE file')
    base, = struct.unpack_from('<I', xbe, 0x104)
    count, table = struct.unpack_from('<II', xbe, 0x11C)
    sections = {}
    for header in range(table - base, table - base + count * 0x38, 0x38):
        offset, size, name = struct.unpack_from('<III', xbe, header + 12)
        name = xbe[name - base:xbe.index(b'\0', name - base)].decode('ascii')
        sections[name] = offset, size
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
        if JAPANESE.search(text) and not FLOAT_NOISE.search(text) and not any(xbe[stop:slot_end]):
            yield offset, slot_end - offset, raw


def extract(xbe: bytes) -> list:
    """List the Japanese strings in the data sections as JSON-ready entries."""
    sections = read_sections(xbe)
    entries = []
    # .rdata holds 4-aligned literals. In .data, strings also sit inside
    # structs, where the bytes after the terminator may be another field.
    for section, align in ('.rdata', 4), ('.data', 1):
        start, size = sections[section]
        for offset, slot, raw in find_strings(xbe, start, start + size, align):
            entries.append({
                'id': len(entries),
                'file_offset': offset,
                'section': section,
                'byte_length': slot,
                'raw_hex': raw.hex(),
                'text': raw.decode('cp932'),
            })
    return entries


def insert(xbe: bytes, entries: list) -> bytes:
    """Return a copy of `xbe` with every translation in `entries` applied.

    When entries share an offset, the last translation wins. Raises ValueError
    listing every translation that cannot be applied.
    """
    read_sections(xbe)  # refuses anything that isn't an XBE
    patched = bytearray(xbe)
    problems = []
    translated = {e['file_offset']: e for e in entries if e.get('translation')}
    previous_end = 0
    for offset, entry in sorted(translated.items()):
        slot, original = entry['byte_length'], bytes.fromhex(entry['raw_hex'])
        text = str(entry['translation'])
        encoded = b''
        found = []
        try:
            encoded = text.encode('cp932')
        except UnicodeEncodeError as e:
            found.append(f'{text[e.start]!r} is not in Shift-JIS')
        if b'\0' in encoded:
            found.append('contains a null character')
        if FORMAT_CODE.findall(encoded) != FORMAT_CODE.findall(original):
            found.append('must keep the printf codes of the original (%s, %d, ...) in order')
        if len(encoded) >= slot:
            found.append(f'needs {len(encoded) + 1} bytes, {slot} available')
        if not TEXT.fullmatch(original):
            found.append('raw_hex includes bytes that are not text; extract again')
        elif xbe[offset:offset + slot] != original.ljust(slot, b'\0'):
            found.append('the original string is not at this offset')
        if offset < previous_end:
            found.append('overlaps the previous entry')
        problems += [f'id {entry["id"]} at 0x{offset:X} {text!r}: {reason}' for reason in found]
        patched[offset:offset + slot] = encoded.ljust(slot, b'\0')
        previous_end = offset + slot
    if problems:
        raise ValueError('\n  '.join([f'{len(problems)} problem(s), nothing written:', *problems]))
    return bytes(patched)


def enable_halfwidth(xbe: bytes) -> bytes:
    """Return a copy of `xbe` that looks up halfwidth characters in all text."""
    end = HALFWIDTH_OFFSET + len(NOPS)
    current = xbe[HALFWIDTH_OFFSET:end]
    if current == NOPS:
        raise ValueError('the halfwidth patch is already applied')
    if current != HALFWIDTH_JUMP:
        raise ValueError(f'expected 74 47 at 0x{HALFWIDTH_OFFSET:X}, '
                         f'found {current.hex(" ") or "end of file"}')
    return xbe[:HALFWIDTH_OFFSET] + NOPS + xbe[end:]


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


def cmd_halfwidth(args):
    write_patched(args, enable_halfwidth(args.xbe.read_bytes()))
    print(f'Enabled halfwidth text in {args.output}')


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

    p = commands.add_parser('halfwidth', help='write an XBE with tighter Latin text everywhere')
    p.add_argument('xbe', type=Path)
    p.add_argument('output', type=Path, metavar='out.xbe')
    p.set_defaults(run=cmd_halfwidth)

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
