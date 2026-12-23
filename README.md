# SMT Nine translation tools

Tools and format documentation for translating **Shin Megami Tensei: Nine** (Xbox, 2002). They extract the game's text to JSON, put translations back, and tighten the engine's spacing for Latin letters.

| Original | English test line |
|:---:|:---:|
| ![Japanese dialogue](docs/images/before_japanese.png) | ![English dialogue](docs/images/after_english.png) |

*Taken with an early build of the font patch. The black boxes and uneven letters are fixed in 0.3.*

## Setup

You need Python 3.9 or later and the game's files, extracted from your own disc image with [extract-xiso](https://github.com/XboxDev/extract-xiso). `font_patch.py` also needs [Pillow](https://pillow.readthedocs.io/) and the DejaVu Sans Mono Bold font.

Every tool reads the original files and writes its output elsewhere, so keep the originals. Run any of them with `--help` for details.

## Dialogue

`mgs_tool.py` handles the 471,192 strings in `Media/Script/` (male route) and `Media/Scriptf/` (female route).

```bash
python3 tools/mgs_tool.py extract Media/Script script.json
python3 tools/mgs_tool.py insert script.json Media/Script patched/Script
```

To translate a string, add a `"translation"` to its JSON entry; anything without one stays as it is:

```json
{"index": 1, "raw_hex": "…", "text": "母「やっと起きたのね。", "translation": "Mom: Finally awake."}
```

You don't have to translate everything at once, or keep it all in one file. List as many JSON files as you like, always against the original scripts, and later ones win:

```bash
python3 tools/mgs_tool.py insert story.json demons.json fixes.json Media/Script patched/Script
```

A translation can be up to 126 bytes, whatever the length of the original. Placeholders such as `{name}` and `{item}` stand for values the game fills in. [SCRIPT_FORMAT.md](docs/SCRIPT_FORMAT.md) lists them, along with the engine's limits.

## Menus, names and system text

`xbe_tool.py` handles the roughly 3,650 strings inside `default.xbe`: demons, skills, items, places and menus. It uses the same JSON workflow.

```bash
python3 tools/xbe_tool.py extract default.xbe strings.json
python3 tools/xbe_tool.py insert strings.json default.xbe translated.xbe
python3 tools/xbe_tool.py halfwidth translated.xbe patched/default.xbe
```

These strings are replaced in place, so each translation must fit in its entry's `byte_length`, including one byte for the terminator. One-character labels such as 力 are not extracted.

`halfwidth` applies a 2-byte patch that turns on the engine's own tighter spacing for Latin text everywhere, including dialogue. A line then holds about 28 letters instead of 23. [HALFWIDTH_SYSTEM.md](docs/HALFWIDTH_SYSTEM.md) explains how it works.

## Fonts (optional)

`font_patch.py` replaces the thin original Latin letters with bolder ones.

```bash
python3 tools/font_patch.py patch Media/SysFont/sys_f24.xpr patched/SysFont/sys_f24.xpr   # dialogue
python3 tools/font_patch.py patch Media/SysFont/sys_f18.xpr patched/SysFont/sys_f18.xpr   # smaller text
```

`decode-page` saves a font page as a PNG. See [FONT_SYSTEM.md](docs/FONT_SYSTEM.md).

## Checking

`insert` checks every translation first. If any has a problem, it lists them all and writes nothing.

`roundtrip` puts the original text back through the full pipeline and confirms that nothing changes. It works on a script directory or an XBE. The unit tests need no game files: `python3 -m pytest`.

The halfwidth patch has been run in [xemu](https://xemu.app/) 0.8.134. The 0.3 tools are checked against the retail game files and the disassembled loader, but their output has not yet been tested in-game.

## Credits

- **[MrRichard999](https://www.zophar.net/translations/XBox/english/shin-megami-tensei-nine.html)** made the first English proof of concept and showed that the XBE strings can be replaced in place.
- **[Alexander Hollins (ggnosis)](https://gamefaqs.gamespot.com/xbox/919650-shin-megami-tensei-nine/faqs/76498)** wrote a complete English script of the Neutral route.
- **[Mikan22](https://tcrf.net/Shin_Megami_Tensei_NINE)** researched the game for TCRF and wrote extraction tools.
- **[tge-was-taken](https://github.com/tge-was-taken/nineTools)** wrote nineTools, for models and textures.
- **[aqiu384](https://github.com/aqiu384/megaten-fusion-tool)** extracted the demon data used to match Japanese and English names.

The reverse engineering, code and documentation were written by [Claude](https://claude.ai/), directed and tested by [@RayCharlizard](https://github.com/RayCharlizard).

**Translations:** [Random Projects Factory](https://github.com/randomprojectsfactory/shin-megami-tensei-nine-english) and [negative-entrophy](https://github.com/negative-entrophy/smt-nine-english-patch) have both released English patches that credit these tools.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md)
