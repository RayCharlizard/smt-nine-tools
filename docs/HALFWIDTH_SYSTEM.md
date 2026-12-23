# Half-width text

SMT Nine converts ASCII to full-width characters, so each English letter takes as much room as a kanji. The halfwidth patch gives ASCII its own glyphs and half the advance:

| Text | Kanji | ASCII, original | ASCII, patched |
|------|-------|-----------------|----------------|
| Dialogue (`sys_f24.xpr`) | 22 px | 22 px | 11 px |
| Most UI (`sys_f18.xpr`) | 18 px | 18 or 14 px | 9 px |

A kanji is two bytes and an ASCII character one, so text now takes the same width per byte in either language. The longest original dialogue lines are 23 characters (506 px), which is room for 46 letters.

Addresses are for the Japanese retail `default.xbe` (SHA-256 `6c249401…4150deac`).

## How the engine draws a string

The renderer is at `0x15118B`.

1. The text is expanded with `vsnprintf` into a 520-byte buffer. Dialogue is passed as the format string itself, so a plain `%` is read as a format code. Use the full-width `％`.
2. **Measuring** (`0x151241`–`0x1513C8`): the text is split into characters and its width added up for centring and right-alignment. ASCII bytes are converted to full-width Shift-JIS through a lookup table (`A` → `Ａ`).
3. **Drawing** (`0x1514B2`–`0x151870`): each character is looked up in the font as `0xFF0000 | code`, drawn as a whole tile, and followed by the advance.

A line break is `\r\n`. With a lone `\n`, the engine drops an ASCII character in front of it.

The font follows the glyph size: `sys_f24` above 18 px, otherwise `sys_f18`.

### The engine's own "halfwidth"

If a draw call sets flag `0x10`, characters found in a table of 259 codes (Latin, digits, katakana, symbols) advance **4 px less** and use the glyph `0xFE0000 | code` if there is one. Many UI draws set the flag; dialogue does not.

Versions before 0.3 only turned this on everywhere, by replacing the jump at `0x151537` with NOPs. That made dialogue letters 18 px wide instead of 22, not half.

## The patch

[`halfwidth_patch.py`](../tools/halfwidth_patch.py) makes every change in place and holds the commented assembly. The half width itself takes two blocks of code and three file names:

| VA | File offset | Bytes | Change |
|----|-------------|-------|--------|
| `0x151343` | `0x141343` | 39 | Measuring: ASCII character *c* gets the code `0xF000 \| c` instead of its full-width code, and adds half the advance |
| `0x151533` | `0x141533` | 54 | Drawing: codes from `0xF000` up advance by half. The table search that was here still works as before, in fewer bytes |
| `0x338488`, `0x338494`, `0x3388E4` | `0x327028`, `0x327034`, `0x327484` | 1–4 | Load `sys_h24.xpr`, `sys_h18.xpr` and `syshalf.tbl` instead of `sys_f24.xpr`, `sys_f18.xpr` and `sysfont.tbl` |

No Shift-JIS character uses the codes `0xF020`–`0xF07E`, so Japanese text takes the same path as before. The fonts need glyphs for them, which [`font_patch.py`](FONT_SYSTEM.md) adds.

The new file names matter because the game copies some files, including `sys_f18.xpr`, to its hard disk cache (`Z:`) and prefers the copy. On a console that had run the original game, a patched `sys_f18.xpr` would be ignored.

Numbers that the game prints itself are ASCII too, so they also become half-width.

### One byte per letter

The rest of the patch corrects code that takes every character for two bytes:

| VA | Problem in the original | Now |
|----|-------------------------|-----|
| `0x14E351` | Control codes such as `{name}` are ignored at odd offsets | Found at any offset |
| `0x14E41E`, `0x152427` | A dialogue line with an odd number of bytes crashes the game, which runs past its line break | The end is found |
| `0x15204D` | The message log loses the rest of a message after such a line | Rewritten for both kinds of text |
| `0x15140F` | Centring ignores the width of the last line | All lines count |

### The hero's name

Surname (`0x587654`) and given name (`0x58765E`) hold up to 8 bytes and a terminator each: 4 kanji, or now 8 letters.

- **Entry:** the keyboard has a page of capitals and a page of small letters instead of five of kana and symbols. X switches between them.
- **Display:** the full name is printed as given name, space, surname.
- **Old saves:** full-width letters in the names are converted when a save is loaded or listed. Japanese names stay as they are.

### Layout

About 30 coordinates move columns, mostly by 9 px, where English labels need more room than one or two kanji: gear in shops and fusion, building speeds, and Yes / No when saving. The fusion screens have not been checked in the game yet. Two number formats lose a space, and the shops' status window a stray `+` that the original game shows as `6++ 4`.

## sysfont.tbl

`Media/SysFont/sysfont.tbl` (22,060 bytes) maps characters to font tiles. It has one section per font, each a `uint32` byte count followed by big-endian Shift-JIS codes in tile order.

| Section | Offset | Bytes | Entries | Font |
|---------|--------|-------|---------|------|
| 1 | `0x0000` | 14,114 | 7,057 | `sys_f18.xpr` |
| 2 | `0x3726` | 7,938 | 3,969 | `sys_f24.xpr` |

Three codes are special:

| Code | Effect | Uses a tile |
|------|--------|-------------|
| `HN` | Following entries are halfwidth (`0xFE0000`) | No |
| `ZN` | Following entries are full-width (`0xFF0000`), the default | No |
| `..` | Empty tile | Yes |

Section 1 contains a single `HN`, at entry 6886. The 170 entries after it are separate halfwidth glyphs for Latin letters, digits, katakana and some symbols. Section 2 has no markers, so a 4 px reduction there squeezes the full-width tile instead. `ZN` is supported but never used.

## Address reference

File offsets depend on the section:

| Section | VA | File | VA − file |
|---------|----|------|-----------|
| `.text` | `0x011000`–`0x25DA34` | `0x001000`–`0x24DA34` | `0x10000` |
| `.rdata` | `0x317460`–`0x37BE84` | `0x306000`–`0x36AA14` | `0x11460` |
| `.data` | `0x37BEA0`–`0x6E1620` | `0x36B000`–`0x5242E4` | `0x10EA0` |

| VA | File offset | Code |
|----|-------------|------|
| `0x150C68` | `0x140C68` | Load a font texture (0 = `sys_f18`, 1 = `sys_f24`) |
| `0x150F3C` | `0x140F3C` | Set glyph size and advance |
| `0x15118B` | `0x14118B` | Draw a string |
| `0x15130F` | `0x14130F` | Measure an ASCII character |
| `0x151533` | `0x141533` | Test flag `0x10` and search the halfwidth table |
| `0x1515A8` | `0x1415A8` | Choose the `0xFE0000` or `0xFF0000` glyph key |
| `0x15197A` | `0x14197A` | Load and parse `sysfont.tbl` |
| `0x1522F2` | `0x1422F2` | Draw the dialogue window |

| VA | File offset | Data |
|----|-------------|------|
| `0x3384A8` | `0x327048` | Halfwidth table |
| `0x3386B0` | `0x327250` | ASCII and halfwidth katakana → full-width codes |
| `0x346B0C` | `0x3356AC` | 0.5, used by the patch |
| `0x346BA8` | `0x335748` | 4.0, the engine's halfwidth reduction (shared by unrelated code; do not edit in place) |
| `0x31E3E8` | `0x30CF88` | 18.0, `sys_f18` tile pitch |
| `0x32156C` | `0x31010C` | 24.0, `sys_f24` tile pitch |
| `0x3339D8` | `0x322578` | 28.0, `sys_f18` tiles per row |
| `0x3319B0` | `0x320550` | 21.0, `sys_f24` tiles per row |
