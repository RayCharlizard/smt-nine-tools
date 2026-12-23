# Script format (.mgs / .mgp)

Dialogue lives in `Media/Script/` (male route) and `Media/Scriptf/` (female route), 43 files each. Everything here was checked against all 1,780 sub-scripts in the 86 files. All integers are little-endian.

## Files

An `.mgs` file is a single sub-script. An `.mgp` file is a container of named sub-scripts:

```
0    7E 00
2    uint16              entry count
4    uint32 × count      file offset of each entry
```

An unused entry holds its own position (`4 + index * 4`). Every other entry is:

```
uint8     name length, including the terminator
bytes     ASCII name, NUL-terminated
...       sub-script, up to the next entry or the end of the file
```

## Sub-scripts

```
0    7E 00
2    uint32 × 4          offsets of sections 1–4
18   code
     section 1           labels
     section 2           text
     section 3           jump targets: sub-script names
     section 4           jump targets: labels
```

Section offsets are relative to the sub-script's own `7E 00`, not to the file.

### String tables

Sections 2, 3 and 4 share one layout:

```
uint16           string count
uint8 × count    length of each string, including the terminator
uint16           total length of all the strings, modulo 65536
...              NUL-terminated strings, back to back
```

- **Section 2** holds all the dialogue, as Shift-JIS (code page 932).
- **Sections 3 and 4** always have the same count. Entry *n* of each forms a pair: a sub-script, and a label inside it.

Section 1 adds the labels' code offsets:

```
uint16           label count
uint16           size of the offset array (count * 4)
uint32 × count   code offset, relative to the sub-script
uint8 × count    length of each name, including the terminator
uint16           total length of all the names
...              NUL-terminated names
```

### Changing text

The engine finds each string by adding up the lengths before it; it never scans for terminators. Replacing a string therefore means updating its length byte, the offsets of sections 3 and 4, and the offsets of all later entries in an `.mgp`. The engine skips the total, but `mgs_tool.py` keeps it correct. It already wraps in the 16 numbered `aku` files of each route, which hold 67–93 KB of text.

Limits, read from the loader (`0x14C064`) and the control-code expander (`0x14E32F`):

- **126 bytes per string.** The length is a signed byte that includes the terminator. The longest original string is 46 bytes.
- **Control codes must start at an even byte offset.** The expander reads two bytes at a time, so `Hi {name}` (offset 3) fails and `Hey {name}` (offset 4) works. This never comes up in Japanese, where every character is two bytes. The [halfwidth patch](HALFWIDTH_SYSTEM.md) removes this limit, but `mgs_tool.py` can't know whether you use it.
- **No plain `%`.** Dialogue is used as a `printf` format string. Write the full-width `％`.
- **63 bytes for some strings.** Two script opcodes (`0x42`, `0x4E`) expand text into 64-byte slots. These are probably dialogue choices. `mgs_tool.py` cannot tell which strings they use, so it does not check this.

It enforces the first three.

There is no line-break code: each line on screen is its own string. With the halfwidth patch, a line has room for this many ASCII characters:

| Text | Letters |
|---|---:|
| Dialogue window (`RL`) | 46, or 44 in the third line, beside the arrow |
| Speech bubbles (`EVE`, passers-by) | 25 |
| Choices beside a picture (`RL`) | 12 |

## Control codes

| Placeholder | Bytes | Uses (male route) | Meaning |
|---|---|---:|---|
| `{surname}` | `FF 01` | 324 | Player surname |
| `{name}` | `FF 02` | 784 | Player given name |
| `{demon}` | `FF 04` | 15,998 | Demon name |
| `{price}` | `FF 07` | 268 | Price |
| `{race}` | `FF 09` | 24 | Demon race |
| `{item}` | `FF 0A` | 268 | Item name |
| `{count}` | `FF 0B` | 135 | Item quantity |

`mgs_tool.py` writes any byte it can't show as text as `{xHH}`. The original scripts contain none.

## Contents

The male route has 235,741 strings and the female route 235,451. They share 78,050 distinct strings; the male route has 87,599 distinct strings and the female route 88,129.

| Files | Contents | Strings (male route) |
|---|---|---:|
| `EVE`, `RL` | Story events, real-world scenes | 15,647 |
| `M??` area files | Residents and shops | 18,365 |
| `M??` area files, `NAVI_COM_*` sub-scripts | Navigator commentary | 97,820 |
| `aku_00`–`aku_15`, `aku_teki`, `aku_yuko` | Demon negotiation | 103,614 |
| `ride_on`, `ride_off`, `ride_exit` | Transport | 291 |

Area codes: `MAK` Akihabara, `MGA` Gaia, `MHA` Harajuku, `MIK` Ikebukuro, `MKJ` Kichijoji, `MMA` Makai (demon world), `MRP` Roppongi, `MSB` Shibuya, `MSJ` Shinjuku, `MSN` Shinagawa, `MUE` Ueno, `MWM` world map. `MTK` has no text. The seven `*RE.mgp` files hold four strings between them.
