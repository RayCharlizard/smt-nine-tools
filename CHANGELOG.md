# Changelog

## Unreleased

- New `mgs_tool.py read` prints a script as conversations: speakers, pages, choices and where they lead, conditions, and the odds of random replies.
- `insert` now refuses choices over 62 bytes, which would overflow the engine's buffer.
- `insert` refuses a translation that ends in half a control code, such as `{xff}`.
- SCRIPT_FORMAT.md describes the script code.
- Corrected: `insert` does not check for control codes at odd offsets, as the 0.3 notes said. They need the half-width patch.

## 0.3 — 2026-12-23

**If you inserted dialogue with an earlier version, run `insert` again from the original scripts.** Earlier versions damaged any script in which a string changed length.

### Half-width English

- **Text is now really half-width:** 46 letters per dialogue line instead of 23. The earlier 2-byte patch only took 4 px off each letter, for about 28 per line.
- New `halfwidth_patch.py` applies the code patch. Start from an XBE without the 2-byte patch.
- It also fixes what broke with one byte per letter: a crash after lines of odd length, control codes at odd offsets, text missing from the message log, and centring by the wrong line.
- The hero's name is entered on an English keyboard, stored at half width and shown given name first. Names in old saves are converted when loaded.
- Some columns and boxes have more room for English labels.
- `font_patch.py patch` now adds a half-width glyph for every ASCII character, including punctuation, and is **required** with the code patch. It replaces `patch-f24` and `patch-f18`, and writes new files beside the original fonts.
- The original glyphs and all Japanese text stay as they are. Centred and right-aligned English is now measured correctly.

### mgs_tool.py

- **Fixed: `insert` corrupted scripts.** The parser was two bytes off, so each new length was written to the wrong string. The engine finds strings by these lengths. `roundtrip` missed it because it never changed a string.
- **Renamed placeholders** to what the engine does with them. `{br}` was never a line break; it is the item name.

  | Old | New |
  |---|---|
  | `{var}` | `{demon}` |
  | `{var7}` | `{price}` |
  | `{var9}` | `{race}` |
  | `{br}` | `{item}` |
  | `{varb}` | `{count}` |

- `insert` accepts several JSON files, so a translation can be split into batches.
- `insert` writes nothing if any translation has a problem, instead of skipping it. It now also catches stale JSON, strings over 126 bytes, plain `%` and stray `{`.
- Translations can contain Japanese and full-width characters.

### xbe_tool.py

- `insert` accepts several JSON files and is all-or-nothing. It also checks that `%s`-style codes are kept and that line breaks are `\r\n`, and refuses an XBE that doesn't hold the original strings.
- **Longer translations:** `insert` moves a string that no longer fits to free space, if it can find everything that refers to it.
- One-character labels such as 力 are extracted.
- Extraction drops about 90 strings of noise, no longer includes stray bytes from neighbouring data, and counts the padding after a string as usable space.
- Removed `stats` and the category, quality and coherence fields.

### font_patch.py

- `decode-page` no longer needs a tile size.
- Glyphs share a baseline and have the dark outline of the original dialogue font, instead of black boxes.
- Removed `preview`.

### Documentation

- Corrected throughout against the game files and the disassembled engine.

`extract` no longer overwrites an existing file. JSON from earlier versions still works, apart from the renamed placeholders and about 110 XBE entries, mostly skill names, that included stray bytes. `insert` reports both.

## 0.2 — 2026-04-19

Regression test suite plus two small fixes surfaced while re-validating 0.1. No format or CLI changes — existing JSON extracts and patched binaries remain compatible.

### Tests

- New `tests/` directory with a pytest regression suite covering the non-obvious invariants from 0.1 (Shift-JIS lead-byte range, strict encode, `{placeholder}` tokens, `parse_subscript` bounds, leftover-copy filter, XBE section-layout validation, raw_hex mismatch detection). Runs in under 0.1s with no external assets. ([#24](https://github.com/RayCharlizard/smt-nine-tools/pull/24))

### mgs_tool.py

- `encode_translation` re-raises `UnicodeEncodeError` with the correct position in the caller's text. Previously, because the function encoded one character at a time, the exception's `start` always pointed at index 0 of the one-char substring Python was encoding, so the per-entry diagnostic in `insert_translations` always mis-identified the offending character. ([#24](https://github.com/RayCharlizard/smt-nine-tools/pull/24))

### xbe_tool.py

- Extracted the JSON `raw_hex` comparison in `cmd_insert` into a standalone `_check_raw_hex_match` helper. Behaviour-preserving — the mismatch warning fires on the same inputs as in 0.1. ([#24](https://github.com/RayCharlizard/smt-nine-tools/pull/24))

### Housekeeping

- Added `.gitignore` for Python cache directories (`__pycache__/`, `*.pyc`, `.pytest_cache/`). ([#25](https://github.com/RayCharlizard/smt-nine-tools/pull/25))

## 0.1 — 2026-04-19

Bug fixes and hardening across all three tools. No format or CLI changes — existing JSON extracts and patched binaries remain compatible.

### mgs_tool.py

- Fix Shift-JIS decoder lead-byte range ([#12](https://github.com/RayCharlizard/smt-nine-tools/pull/12))
- Make `encode_translation` strict: raise `UnicodeEncodeError` on non-ASCII input instead of silently corrupting output, and surface per-string errors during `insert` ([#14](https://github.com/RayCharlizard/smt-nine-tools/pull/14))
- Raise `ValueError` on unrecognised `{placeholder}` tokens so typos fail loudly ([#20](https://github.com/RayCharlizard/smt-nine-tools/pull/20))
- Wire `end_limit` into `parse_subscript` bounds checks ([#18](https://github.com/RayCharlizard/smt-nine-tools/pull/18))
- `roundtrip` now actually exercises the insert path end-to-end ([#16](https://github.com/RayCharlizard/smt-nine-tools/pull/16))
- `insert` only copies `.mgs` / `.mgp` files from the source tree, skipping unrelated leftovers ([#19](https://github.com/RayCharlizard/smt-nine-tools/pull/19))

### xbe_tool.py

- `insert` warns when JSON entries reference XBE offsets or byte lengths that no longer match the target file ([#15](https://github.com/RayCharlizard/smt-nine-tools/pull/15))
- Validate XBE section layout against hardcoded SMT Nine offsets on load, so the tool refuses to run on an unexpected executable ([#22](https://github.com/RayCharlizard/smt-nine-tools/pull/22))

### font_patch.py

- Load DejaVu Sans Mono Bold lazily instead of at import time, so `decode-page` works without the font installed ([#13](https://github.com/RayCharlizard/smt-nine-tools/pull/13))
- `preview` actually 4× upscales the preview row ([#17](https://github.com/RayCharlizard/smt-nine-tools/pull/17))
- Patch only DXT1 blocks that intersect Latin tiles, leaving neighbouring kanji blocks untouched ([#21](https://github.com/RayCharlizard/smt-nine-tools/pull/21))

## Initial release

- Discovery of SMT Nine's built-in halfwidth Latin rendering system and the 2-byte XBE patch that enables it globally
- `mgs_tool.py`: MGS/MGP script extraction, translation insertion, and byte-for-byte roundtrip
- `xbe_tool.py`: in-place XBE string extraction and insertion with null-padding
- `font_patch.py`: halfwidth Latin glyph rendering and DXT1 encoding for `sys_f24.xpr` / `sys_f18.xpr`
- Technical documentation: [HALFWIDTH_SYSTEM.md](docs/HALFWIDTH_SYSTEM.md), [SCRIPT_FORMAT.md](docs/SCRIPT_FORMAT.md), [FONT_SYSTEM.md](docs/FONT_SYSTEM.md)
