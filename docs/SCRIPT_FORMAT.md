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
- **62 bytes for a choice**, or the title above a list of choices. The engine copies them into 64-byte slots and ends odd lengths with two NULs. Control codes are filled in first, with up to 16 bytes each. The longest original is 34 bytes.

`mgs_tool.py` enforces all four. It counts each control code in a choice as 16 bytes.

There is no line-break code: each line on screen is its own string. With the halfwidth patch, a line has room for this many ASCII characters:

| Text | Letters |
|---|---:|
| Dialogue window (`RL`) | 46, or 44 in the third line, beside the arrow |
| Speech bubbles (`EVE`, passers-by) | 25 |
| Choices beside a picture (`RL`) | 12 |

## Code

Code is a list of instructions: an opcode byte, then its operands. The engine's table of 116 handlers is at `0x3C2B50`, and `mgs_tool.py` has the operand size of each. With them, all 1,780 sub-scripts decode from end to end, every label falls on an instruction, and every string is used exactly once, in order.

These are the instructions that shape a conversation. A *label* is an index into section 1, a *string* an index into section 2.

| Opcode | Operands | Meaning |
|---|---|---|
| `01` | uint16, string, uint16 | Open a speech bubble; the string is the speaker |
| `02` | string | Line of text |
| `03` | uint16 | Close the bubble |
| `04` | float | Pause; if negative, wait for a button |
| `11` | label | Go to |
| `12` | label | Call |
| `13` | uint16, uint16 | Go to a label in another sub-script (indexes into sections 3 and 4) |
| `15` | uint32, condition | If the condition is false, skip to this offset |
| `16` | | End of an if block. An `else` (`18`) or `else if` (`15`) may follow |
| `18` | uint32 | Else; the offset is the end of its block |
| `1A` | string, label | Choice, and where it leads |
| `1C` | | Go to one of the labels listed with `1D`. It tries them in order, each with a chance of weight / total, and starts over if all fail, so two equal weights give 67% and 33% |
| `1D` | label, uint16 | Possible label and its weight |
| `21`, `2F`, `55`, `72` | string | Text in other places, such as the real-world scenes and place names |
| `26` | string | Title above a list of choices |
| `58` | float, string, label | Choice with a price |

Offsets are relative to the sub-script. A condition is `value, comparison, value, join`, repeated until the join is 1:

- **Value:** a type byte, then nothing (0), a float (1), or two uint16 (2–4). Type 3 is a game variable.
- **Comparison:** 1 `==`, 2 `!=`, 3 `>`, 4 `<`, 5 `>=`, 6 `<=`. 7–12 are special tests with only a right-hand value.
- **Join:** 1 end, 2 and, 3 or. The engine works from left to right: `a or b and c` means `(a or b) and c`.

`14`, `31` and `32` change a variable. Their operands are two values.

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
