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

BARE_BREAK = re.compile(rb'(?<!\r)\n')

# Two adjacent full-width characters, at least one of them a letter, digit or ？,
# or one beside a printf code.
JAPANESE = re.compile('{0}(?:{1}|%[sd])|(?:{1}|%[sd]){0}'.format(
    '[ぁ-ヶー一-龠々Ａ-ｚ０-９？]', '[^\0-\x7f]'))
# What floats such as 0.3 (9A 99 99 3E) decode to. The game's text uses neither.
FLOAT_NOISE = re.compile('[囮劔]')

NOP = b'\x90'


def machine_code(listing: str) -> bytes:
    """Collect the bytes from the first column of an assembly listing."""
    return bytes.fromhex(''.join(line.split()[0] for line in listing.splitlines()))


# What draws ASCII characters at half width, as (file offset, original, new).
# See docs/HALFWIDTH_SYSTEM.md.
HALFWIDTH_PATCHES = [
    (0x141343,  # measuring: the branch for ASCII characters
     bytes.fromhex('f6457410 d95d54 d94554 d84578 d95d78 7415'
                   'd94578 8b4558 d825a86b3400 c70001000000 d95d78'),
     machine_code("""\
        8d4ae0            lea  ecx, [edx-0x20]
        80f95e            cmp  cl, 0x5e
        7710              ja   0x15135b             ; not 0x20-0x7e: full width
        b6f0              mov  dh, 0xf0
        6689943dacf5ffff  mov  [ebp+edi-0xa54], dx  ; character code = 0xf000 | c
        d80d0c6b3400      fmul dword [0x346b0c]     ; advance * 0.5
        d84578            fadd dword [ebp+0x78]     ; add to the line width
        d95d78            fstp dword [ebp+0x78]""")),
    (0x141533,  # drawing: the search of the engine's own halfwidth table
     bytes.fromhex('f6457410 7447 b9a8843300 894d6c 894d70 0fb65101 0fb609 c1e108 03d1 3bc2 7415'
                   '8b4d70 41 41 ff456c 8b556c 803a00 894d70 75dd eb17'),
     machine_code("""\
        80fcf0            cmp  ah, 0xf0
        750e              jne  0x151546
        d94520            fld  dword [ebp+0x20]
        d80d0c6b3400      fmul dword [0x346b0c]     ; advance * 0.5
        d95d20            fstp dword [ebp+0x20]
        eb57              jmp  0x15159d
        f6457410          test byte [ebp+0x74], 0x10  ; from here on, the original
        7434              je   0x151580               ; search in fewer bytes
        b9a8843300        mov  ecx, 0x3384a8
        0fb711            movzx edx, word [ecx]
        86d6              xchg dh, dl
        3bc2              cmp  eax, edx
        740f              je   0x151569
        41                inc  ecx
        41                inc  ecx
        81f9b4883300      cmp  ecx, 0x3388b4
        72ed              jb   0x151551
        eb1a              jmp  0x151580""")),
    # Dialogue is revealed two bytes at a time, which only suits Japanese. A line with
    # an odd number of bytes made the search for its line break run past the text and crash.
    (0x13E41E, bytes.fromhex('838610140000fe'),
     machine_code('838610140000ff        add  dword [esi+0x1410], -1  ; was -2')),
    (0x142427, bytes.fromhex('83be1014000000 0f85fd030000'),
     machine_code("""\
        83be1014000000    cmp  dword [esi+0x1410], 0
        0f8ffd030000      jg   0x152831             ; was jne: -1 is finished too""")),
    # The fonts that font_patch.py writes. New names keep the game from using an
    # original font it has cached on the console's hard disk.
    (0x327028, b'sys_f24.xpr', b'sys_h24.xpr'),
    (0x327034, b'sys_f18.xpr', b'sys_h18.xpr'),
    (0x327484, b'sysfont.tbl', b'syshalf.tbl'),
]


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
        if BARE_BREAK.search(encoded) and not BARE_BREAK.search(original):
            found.append(r'must break lines with \r\n; the game drops a letter before a lone \n')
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
    """Return a copy of `xbe` that draws ASCII characters at half width."""
    patched = bytearray(xbe)
    for offset, original, new in HALFWIDTH_PATCHES:
        end = offset + len(original)
        if xbe[offset:end] != original:
            raise ValueError(f'0x{offset:X} does not hold the original code; '
                             'start from an XBE without a halfwidth patch')
        patched[offset:end] = new.ljust(len(original), NOP)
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


def cmd_halfwidth(args):
    write_patched(args, enable_halfwidth(args.xbe.read_bytes()))
    print(f'Wrote {args.output}')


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

    p = commands.add_parser('halfwidth', help='write an XBE that draws ASCII text at half width')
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
