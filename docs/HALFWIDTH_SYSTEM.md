# Halfwidth rendering

SMT Nine's text renderer can tighten the spacing of Latin letters, digits, katakana and symbols. Many UI draws ask for it; the dialogue window does not. A 2-byte patch turns it on everywhere.

"Halfwidth" is the engine's idea, not a literal half: a matching character advances **4 px less** than a kanji.

| Text | Glyph size | Normal advance | Halfwidth advance |
|------|-----------|----------------|-------------------|
| Dialogue (`sys_f24.xpr`) | 24 px | 22 px | 18 px |
| Most UI (`sys_f18.xpr`) | 18 px | 18 px | 14 px |

The longest original dialogue lines are 23 full-width characters (506 px), which is room for about 28 halfwidth ones.

Addresses are for the Japanese retail `default.xbe` (SHA-256 `6c249401…4150deac`).

## The patch

```asm
151533  f6 45 74 10   test byte ptr [ebp+0x74], 0x10   ; halfwidth requested?
151537  74 47         je   0x151580                    ; no: skip the table lookup
```

Replace `74 47` at file offset `0x141537` with `90 90`, or run:

```bash
python3 tools/xbe_tool.py halfwidth default.xbe patched/default.xbe
```

The table is then consulted for every string. Kanji and hiragana are not in it and keep their spacing; Japanese katakana tightens along with the Latin text.

The original Latin glyphs fit this spacing. `font_patch.py` can swap in bolder ones: see [FONT_SYSTEM.md](FONT_SYSTEM.md).

**Known limit:** the pass that measures text for centring and right-alignment tests the same flag separately (`0x1512D6`, `0x151343`) and is not patched. Aligned text that did not already request halfwidth is measured at full width, so it can sit slightly off.

## How a string is drawn

The renderer is at `0x15118B`.

1. The text is expanded with `vsnprintf` into a 520-byte buffer. Dialogue is passed as the format string itself, so a plain `%` is read as a format code. Use the full-width `％`, which looks the same.
2. ASCII bytes are converted to full-width Shift-JIS through a lookup table (`A` → `Ａ`, `.` → `．`). All of 0x20–0x7E is covered, but `\` becomes `￥` and `~` becomes `￣`.
3. If the gate is open, the character is searched for in the halfwidth table. A match reduces the advance by 4.0.
4. The glyph is looked up in the font map as `0xFE0000 | code` (halfwidth) or `0xFF0000 | code` (full-width). If a halfwidth entry does not exist, the full-width glyph is used, drawn 4 px narrower.

The font follows the glyph size: `sys_f24` above 18 px, otherwise `sys_f18`.

### Halfwidth table

259 Shift-JIS codes at VA `0x3384A8`, NUL-terminated: 26 uppercase, 26 lowercase, 10 digits, 86 katakana and 111 symbols.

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

Section 1 contains a single `HN`, at entry 6886. The 170 entries after it are separate halfwidth glyphs for Latin letters, digits, katakana and some symbols. Section 2 has no markers, so dialogue always takes the fallback in step 4. `ZN` is supported but never used.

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
| `0x151533` | `0x141533` | Halfwidth gate |
| `0x151539` | `0x141539` | Halfwidth table search |
| `0x1515A8` | `0x1415A8` | Choose the `0xFE0000` or `0xFF0000` glyph key |
| `0x15197A` | `0x14197A` | Load and parse `sysfont.tbl` |
| `0x1522F2` | `0x1422F2` | Draw the dialogue window |

| VA | File offset | Data |
|----|-------------|------|
| `0x3384A8` | `0x327048` | Halfwidth table |
| `0x3386B0` | `0x327250` | ASCII and halfwidth katakana → full-width codes |
| `0x346BA8` | `0x335748` | 4.0, the halfwidth reduction (shared by unrelated code; do not edit in place) |
| `0x31E3E8` | `0x30CF88` | 18.0, `sys_f18` tile pitch |
| `0x32156C` | `0x31010C` | 24.0, `sys_f24` tile pitch |
| `0x3339D8` | `0x322578` | 28.0, `sys_f18` tiles per row |
| `0x3319B0` | `0x320550` | 21.0, `sys_f24` tiles per row |
