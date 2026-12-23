# Fonts

The font textures, the tiles inside them, and what `font_patch.py` changes. For how the engine uses them, see [HALFWIDTH_SYSTEM.md](HALFWIDTH_SYSTEM.md).

## Files

Paths are relative to `Media/`.

| File | Format | Textures | Contents |
|------|--------|----------|----------|
| `SysFont/sys_f24.xpr` | DXT1 | 9 × 512×512 | 24px font, used for dialogue |
| `SysFont/sys_f18.xpr` | DXT1 | 9 × 512×512 | 18px font, used for smaller text |
| `SysFont/sysfont.tbl` | | | Character order of both fonts |
| `SysFont/systext.xpr` | DXT5 | 512×128 | Labels drawn as pictures |
| `SysFont/orgtext.xpr` | DXT5 | 4 × 512×512 | Labels drawn as pictures |
| `SysFont/memtext.xpr` | DXT5, DXT1 | 6 × 512×512 | Labels drawn as pictures |
| `font.xpr`, `font2.xpr` | A4R4G4B4, swizzled | 128×256 | Battle fonts |

## XPR0 container

```
0x00  "XPR0"
0x04  uint32  file size
0x08  uint32  header size; texture data starts here (0x800 for the SysFont files)
0x0C  20-byte resource headers, ended by FF FF FF FF in the SysFont files
```

A texture's resource header is five uint32 values. The second is its byte offset within the texture data and the fourth is the Direct3D format word:

| Bits | Field |
|------|-------|
| 8–15 | Format: `0x04` A4R4G4B4, `0x0C` DXT1, `0x0F` DXT5 |
| 20–23 | log2(width) |
| 24–27 | log2(height) |

A 512×512 DXT1 page is 131,072 bytes of ordinary row-major DXT1 blocks.

## Tiles

Tiles fill each page left to right, top to bottom, in `sysfont.tbl` order.

| Font | Tile | Tiles per page | `0`–`9` | `A`–`Z` | `a`–`z` | Page |
|------|------|----------------|---------|---------|---------|------|
| `sys_f24` | 24px | 21 × 21 | 3102–3111 | 3112–3137 | 3138–3163 | 7 |
| `sys_f18`, full-width | 18px | 28 × 28 | 6493–6502 | 6503–6528 | 6529–6554 | 8 |
| `sys_f18`, engine's halfwidth | 18px | 28 × 28 | 6908–6917 | 6918–6943 | 6944–6969 | 8 |

`sys_f18` has a separate set of glyphs for the engine's own 4 px "halfwidth", starting at tile 6886. `sys_f24` does not.

## Glyphs

The original glyphs are light on a transparent background. Those in `sys_f24` are grey-blue, around RGB(197, 198, 222), with a dark 1px outline; those in `sys_f18` have a drop shadow at the lower right instead. Transparency depends on how each DXT1 block is encoded: index 3 is transparent only when `color0 <= color1`. With the colours the other way round, the same index is an opaque colour and the background shows as a black box.

## What the font patch adds

`font_patch.py patch` draws the 95 printable ASCII characters as real half-width glyphs, in DejaVu Sans Mono Bold with the colour and outline of `sys_f24`. They are 11px wide in `sys_f24` and 9px in `sys_f18`, at the left of the tile. In the table each tile gets the code `0xF000 | c` for ASCII character *c*, which only the patched XBE asks for.

The results are saved as `sys_h24.xpr`, `sys_h18.xpr` and `syshalf.tbl`, the names the patched XBE loads. The originals are not modified.

| Font | Tiles used |
|------|-----------|
| `sys_f24` | 95 of the 276 empty tiles at the end |
| `sys_f18` | 4 empty tiles, the 66 Cyrillic letters, the 24 Greek capitals and ω |

No script line or XBE string uses those letters, so `sys_f24` loses its copies too: every free tile without a new glyph is emptied. Every other glyph keeps its tile and its code, including the original Latin letters, so full-width `Ａ` still works.

When the game draws a tile, some pixels just above and to the left of it show as well. The common letters therefore get the tiles with the cleanest edges, and rare characters such as `~` and `Z` the ones beside Japanese glyphs.

Only the blocks under the new glyphs are re-encoded. In `sys_f18` the 18px tiles don't line up with the 4px blocks, so 109 edge pixels of neighbouring tiles change slightly in shade.
