#!/usr/bin/env python3
"""Extract and insert the text in SMT Nine's .mgs/.mgp script files.

Text is Shift-JIS (cp932). Control codes appear as {placeholders}, and any byte
with no character of its own as {xHH}. See docs/SCRIPT_FORMAT.md.
"""

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import NamedTuple

MAGIC = b'\x7e\x00'
HEADER_SIZE = 18            # magic + four uint32 section offsets
MAX_STRING = 126            # the length is a signed byte and counts the terminator

PLACEHOLDERS = {
    'surname': b'\xff\x01',
    'name': b'\xff\x02',
    'demon': b'\xff\x04',
    'price': b'\xff\x07',
    'race': b'\xff\x09',
    'item': b'\xff\x0a',
    'count': b'\xff\x0b',
}
CODES = {code: '{%s}' % name for name, code in PLACEHOLDERS.items()}


# --- Text ---------------------------------------------------------------------

def _decode_char(chunk):
    """Return the one character `chunk` encodes, or None if it isn't reversible."""
    try:
        char = chunk.decode('cp932')
        if len(char) != 1 or char == '{' or char.encode('cp932') != chunk:
            return None
    except UnicodeError:
        return None
    return char if len(chunk) == 2 or char.isprintable() else None


def decode_text(raw):
    """Decode a string's bytes. encode_text() always restores them exactly."""
    out, pos = [], 0
    while pos < len(raw):
        for chunk in (raw[pos:pos + 2], raw[pos:pos + 1]):
            token = CODES.get(chunk) or _decode_char(chunk)
            if token:
                break
        else:
            token = '{x%02x}' % chunk[0]
        out.append(token)
        pos += len(chunk)
    return ''.join(out)


def encode_text(text):
    """Encode text and {placeholders}. Raises ValueError on anything unusable."""
    out = bytearray()
    for match in re.finditer(r'\{\w*\}|.', text, re.DOTALL):
        token = match.group()
        where = f'{token!r} at position {match.start()}'
        if token[1:-1] in PLACEHOLDERS:
            if len(out) % 2:
                raise ValueError(f'{where} starts at an odd byte, where the game ignores it; '
                                 'add or remove one ASCII character before it')
            out += PLACEHOLDERS[token[1:-1]]
        elif re.fullmatch(r'\{x[0-9a-fA-F]{2}\}', token):
            out.append(int(token[2:4], 16))
        elif token[0] == '{':
            raise ValueError(f'{where} is not a placeholder; use one of '
                             f'{" ".join(CODES.values())}, or {{x7b}} for a brace')
        elif token < ' ':
            raise ValueError(f'control character {where}')
        else:
            try:
                out += token.encode('cp932')
            except UnicodeEncodeError:
                raise ValueError(f'{where} is not in Shift-JIS') from None
    return bytes(out)


# --- Binary format ------------------------------------------------------------

class Script(NamedTuple):
    name: str
    start: int
    end: int
    slot: int               # file position of the .mgp offset, or 0 in a .mgs


def find_scripts(data, filename):
    """List the sub-scripts in a file, in file order."""
    if data[:2] != MAGIC:
        raise ValueError('not a script file')
    if filename.lower().endswith('.mgs'):
        return [Script(filename, 0, len(data), 0)]

    count, = struct.unpack_from('<H', data, 2)
    offsets = struct.unpack_from(f'<{count}I', data, 4)
    # An unused entry points at itself.
    entries = sorted((offset, slot) for slot, offset in
                     zip(range(4, 4 + count * 4, 4), offsets) if offset != slot)
    ends = [offset for offset, _ in entries[1:]] + [len(data)]
    scripts = []
    for (offset, slot), end in zip(entries, ends):
        start = offset + 1 + data[offset]
        name = data[offset + 1:start].rstrip(b'\0').decode('ascii')
        scripts.append(Script(name, start, end, slot))
    return scripts


def read_strings(data, pos):
    """Read a string table. Returns (strings, end position)."""
    count, = struct.unpack_from('<H', data, pos)
    lengths = data[pos + 2:pos + 2 + count]
    total, = struct.unpack_from('<H', data, pos + 2 + count)
    pos += 4 + count
    if sum(lengths) & 0xFFFF != total:
        raise ValueError('string lengths do not add up to the table total')
    strings = []
    for length in lengths:
        string = data[pos:pos + length]
        if not string or string.find(b'\0') != length - 1:
            raise ValueError(f'string length does not match its terminator at 0x{pos:X}')
        strings.append(string[:-1])
        pos += length
    return strings, pos


def write_strings(strings):
    """Build a string table. The total wraps at 16 bits, as in the original files."""
    lengths = bytes(len(s) + 1 for s in strings)
    return (struct.pack('<H', len(strings)) + lengths
            + struct.pack('<H', sum(lengths) & 0xFFFF)
            + b''.join(s + b'\0' for s in strings))


def _section_offsets(data, script):
    if data[script.start:script.start + 2] != MAGIC:
        raise ValueError(f'{script.name}: bad sub-script header')
    return struct.unpack_from('<4I', data, script.start + 2)


def read_text(data, script):
    """Return the strings in a sub-script's text section."""
    _, text, targets, _ = _section_offsets(data, script)
    strings, end = read_strings(data[:script.end], script.start + text)
    if end != script.start + targets:
        raise ValueError(f'{script.name}: text section has the wrong size')
    return strings


def rebuild(data, filename, texts):
    """Return the file with the text of each sub-script in `texts` replaced."""
    out, copied = bytearray(), 0
    slots = {}
    for script in find_scripts(data, filename):
        if script.slot:
            slots[script.slot] = len(out) - copied  # how far this entry has moved
        if script.name not in texts:
            continue
        labels, text, targets, target_labels = _section_offsets(data, script)
        table = write_strings(texts[script.name])
        growth = len(table) - (targets - text)
        out += data[copied:script.start]
        out += MAGIC + struct.pack('<4I', labels, text, targets + growth, target_labels + growth)
        out += data[script.start + HEADER_SIZE:script.start + text] + table
        copied = script.start + targets
    out += data[copied:]

    for slot, shift in slots.items():
        offset, = struct.unpack_from('<I', data, slot)
        struct.pack_into('<I', out, slot, offset + shift)
    return bytes(out)


# --- Commands -----------------------------------------------------------------

def load_dir(script_dir):
    """Read a script directory. Returns {filename: (data, {sub-script: strings})}."""
    files = {}
    for path in sorted(Path(script_dir).iterdir()):
        if path.is_file() and path.suffix.lower() in ('.mgs', '.mgp'):
            data = path.read_bytes()
            try:
                texts = {s.name: read_text(data, s) for s in find_scripts(data, path.name)}
            except (ValueError, IndexError, struct.error) as e:
                raise ValueError(f'{path}: {e}') from None
            files[path.name] = data, texts
    if not files:
        raise ValueError(f'no .mgs or .mgp files in {script_dir}')
    return files


def extract(script_dir, json_path):
    files, count = {}, 0
    for filename, (_, texts) in load_dir(script_dir).items():
        files[filename] = [
            {'subscript': name,
             'entries': [{'index': i, 'raw_hex': raw.hex(), 'text': decode_text(raw)}
                         for i, raw in enumerate(strings)]}
            for name, strings in texts.items() if strings]
        count += sum(map(len, texts.values()))
    with open(json_path, 'x', encoding='utf-8') as f:   # never overwrite translations
        json.dump({'files': files}, f, ensure_ascii=False, indent=2)
    print(f'Extracted {count} strings to {json_path}')


def read_translations(json_paths):
    """Merge translated entries as {(file, sub-script, index): (entry, json path)}."""
    merged = {}
    for json_path in json_paths:
        with open(json_path, encoding='utf-8-sig') as f:
            data = json.load(f)
        try:
            for filename, subscripts in data['files'].items():
                for sub in subscripts:
                    for entry in sub['entries']:
                        if entry.get('translation'):
                            merged[filename, sub['subscript'], entry['index']] = entry, json_path
        except (AttributeError, KeyError, TypeError):
            raise ValueError(f'{json_path}: not in the format that extract writes') from None
    return merged


def encode_translation(entry, strings):
    """Encode a translation for its slot in `strings`, or raise ValueError."""
    if strings is None:
        raise ValueError('no such sub-script')
    if entry['index'] not in range(len(strings)):
        raise ValueError('no such string')
    if entry.get('raw_hex') != strings[entry['index']].hex():
        raise ValueError('raw_hex does not match the script; extract it again')
    encoded = encode_text(str(entry['translation']))
    if b'\0' in encoded:
        raise ValueError('translation contains a NUL byte')
    if b'%' in encoded:
        raise ValueError('the game treats % as a printf code; use the full-width ％')
    if len(encoded) > MAX_STRING:
        raise ValueError(f'translation is {len(encoded)} bytes; the limit is {MAX_STRING}')
    return encoded


def insert(json_paths, script_dir, out_dir):
    if Path(script_dir).resolve() == Path(out_dir).resolve():
        raise ValueError('the output directory must not be the script directory')
    files = load_dir(script_dir)
    translations = read_translations(json_paths)

    changed, problems = {}, []
    for (filename, name, index), (entry, json_path) in translations.items():
        texts = files.get(filename, (b'', {}))[1]
        try:
            encoded = encode_translation(entry, texts.get(name))
        except ValueError as e:
            problems.append(f'{json_path}: {filename} / {name} / {index}: {e}')
            continue
        changed.setdefault(filename, {}).setdefault(name, list(texts[name]))[index] = encoded
    if problems:
        raise ValueError('\n  '.join([f'{len(problems)} problem(s), nothing written:', *problems]))

    output = {filename: rebuild(data, filename, changed.get(filename, {}))
              for filename, (data, _) in files.items()}
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for filename, data in output.items():
        (Path(out_dir) / filename).write_bytes(data)
    print(f'Inserted {len(translations)} translations into {len(changed)} of '
          f'{len(files)} files in {out_dir}')


def roundtrip(script_dir):
    """Decode, encode and rebuild every file, and compare it with the original."""
    files = load_dir(script_dir)
    failed = [filename for filename, (data, texts) in files.items()
              if data != rebuild(data, filename, {
                  name: [encode_text(decode_text(raw)) for raw in strings]
                  for name, strings in texts.items()})]
    if failed:
        raise ValueError(f'{len(failed)} of {len(files)} files changed: {", ".join(failed)}')
    print(f'All {len(files)} files are identical after a round trip')


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True, metavar='command')

    p = commands.add_parser('extract', help='write all text to a JSON file')
    p.add_argument('script_dir')
    p.add_argument('json_path', metavar='out.json')
    p.set_defaults(run=lambda a: extract(a.script_dir, a.json_path))

    p = commands.add_parser(
        'insert', help='write a script directory with translations applied',
        description='Apply every entry that has a "translation". With several JSON files, '
                    'later ones win. If anything is wrong, nothing is written.')
    p.add_argument('json_paths', metavar='json', nargs='+')
    p.add_argument('script_dir', help='original scripts')
    p.add_argument('out_dir')
    p.set_defaults(run=lambda a: insert(a.json_paths, a.script_dir, a.out_dir))

    p = commands.add_parser('roundtrip', help='check that every file survives a rebuild')
    p.add_argument('script_dir')
    p.set_defaults(run=lambda a: roundtrip(a.script_dir))

    args = parser.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()
