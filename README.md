# SMT Nine translation tools

Tools and format documentation for translating **Shin Megami Tensei: Nine** (Xbox, 2002). They extract the game's text to JSON, put translations back, and make the engine draw English at half width, so that two letters take the space of one Japanese character.

![A menu and a line of dialogue, in Japanese on the left and in half-width English on the right](docs/images/in-game.jpg)

*The original game and a translation made with these tools, in Cxbx-Reloaded.*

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

To see a string in context, print its script as conversations. You get the speakers, the pages, the choices and where each one leads, and the numbers are the `index` values in the JSON:

```console
$ python3 tools/mgs_tool.py read Media/Script/EVE.mgp EV1_09
[CHECK]
     0  バラキ:
     1    そういえば
     2    {name}
          ---
     3    エミに頼まれた整理番号
     4    もらわなくていいのか
          ---
     5    どうするんだ？
     6  > もらってくる -> STOPEVENT
     7  > もらわない　 -> CONTENUE
```

It works on translated scripts too, unless the patch rearranged their code.

A translation can be up to 126 bytes, or 62 for a choice, whatever the length of the original. Placeholders such as `{name}` and `{item}` stand for values the game fills in. Without the half-width patch below, they only work after an even number of bytes. [SCRIPT_FORMAT.md](docs/SCRIPT_FORMAT.md) lists them, along with the engine's limits.

## Menus, names and system text

`xbe_tool.py` handles the 3,700 strings inside `default.xbe`: demons, skills, items, places and menus. It uses the same JSON workflow.

```bash
python3 tools/xbe_tool.py extract default.xbe strings.json
python3 tools/xbe_tool.py insert strings.json default.xbe translated.xbe
```

A translation should fit in its entry's `byte_length`, including one byte for the terminator. Many longer ones work too: `insert` moves them to free space and updates the code that uses them. If it can't, it tells you.

## Half-width English

The engine draws every ASCII character as wide as a kanji, so an English line holds only 23 letters. Two commands change that to 46. The first also fixes the places where the engine expects two bytes per character, such as the message log, and gives the name entry screen an English keyboard. **You need both:** the patched XBE loads the font files that the second command writes.

```bash
python3 tools/halfwidth_patch.py translated.xbe patched/default.xbe
python3 tools/font_patch.py patch Media/SysFont patched/SysFont
```

Replace the game's `default.xbe`, `Media/Script` and `Media/Scriptf` with your versions, and add the three new `SysFont` files (`sys_h24.xpr`, `sys_h18.xpr`, `syshalf.tbl`) next to the originals. Japanese text doesn't change, so a partial translation still looks right.

[HALFWIDTH_SYSTEM.md](docs/HALFWIDTH_SYSTEM.md) explains the code and [FONT_SYSTEM.md](docs/FONT_SYSTEM.md) the fonts. `decode-page` saves a font page as a PNG.

## Checking

`insert` checks every translation first. If any has a problem, it lists them all and writes nothing.

`roundtrip` puts the original text back through the full pipeline and confirms that nothing changes. It works on a script directory or an XBE. The unit tests need no game files: `python3 -m pytest`.

The halfwidth patch was tested in [Cxbx-Reloaded](https://github.com/Cxbx-Reloaded/Cxbx-Reloaded) with a translation of the menus and the first two chapters: name entry, saving and loading, dialogue, menus, shops and battles, but not demon fusion. **It has not been tested on a real Xbox yet.**

## Credits

- **[MrRichard999](https://www.zophar.net/translations/XBox/english/shin-megami-tensei-nine.html)** made the first English proof of concept and showed that the XBE strings can be replaced in place.
- **[Alexander Hollins (ggnosis)](https://gamefaqs.gamespot.com/xbox/919650-shin-megami-tensei-nine/faqs/76498)** wrote a complete English script of the Neutral route.
- **[Mikan22](https://tcrf.net/Shin_Megami_Tensei_NINE)** researched the game for TCRF and wrote extraction tools.
- **[tge-was-taken](https://github.com/tge-was-taken/nineTools)** wrote nineTools, for models and textures.
- **[aqiu384](https://github.com/aqiu384/megaten-fusion-tool)** extracted the demon data used to match Japanese and English names.

The reverse engineering, code and documentation were written by [Claude](https://claude.ai/), directed and tested by [@RayCharlizard](https://github.com/RayCharlizard).

**Translations:** [Random Projects Factory](https://github.com/randomprojectsfactory/shin-megami-tensei-nine-english) and [negative-entrophy](https://github.com/negative-entrophy/smt-nine-english-patch) have both released English patches that credit these tools.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md)
