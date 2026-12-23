#!/usr/bin/env python3
"""Make SMT Nine's default.xbe draw and handle English text properly.

ASCII letters are drawn at half width, and code that only suits two-byte characters
learns to deal with them: control codes, line breaks, the message log, and entering,
loading and printing the hero's name. The letters need the fonts that font_patch.py
writes. See docs/HALFWIDTH_SYSTEM.md.
"""

import argparse
import struct
import sys
import zlib
from pathlib import Path


def machine_code(listing: str) -> bytes:
    """Collect the bytes from the first column of an assembly listing."""
    return bytes.fromhex(''.join(line.split()[0] for line in listing.splitlines()))


def push(address: int) -> bytes:
    return b'\x68' + struct.pack('<I', address)


# The keys of the name entry screen, 12 in a row: a page of capitals, then one of small letters.
KEYS = '1234567890+-' 'ABCDEFGHIJ()' 'KLMNOPQRST/=' 'UVWXYZ.,\'"!?' '*#$&@_~^;:| '
KEY_TABLE = ''.join(key + '\0' for key in KEYS + KEYS.lower()).encode('ascii')
KEY_TABLE_ADDRESS = 0x52D8E0
FULL_NAME = KEY_TABLE_ADDRESS + len(KEY_TABLE)  # '%s %s'

# Where the code pushes the hero's given name, surname and '%s%s' to print the full name.
SURNAME, GIVEN_NAME = 0x587654, 0x58765E
FULL_NAME_USES = [
    0x10D4D8, 0x111FCF, 0x11A178, 0x11B15A, 0x11F263, 0x11FBA2, 0x128586,
    0x12B9F5, 0x12C358, 0x12CA3E, 0x12CE03, 0x12CF0D, 0x130C02,
]

# (file offset, new bytes). The addresses in the listings are 0x10000 higher.
PATCHES = [
    # ---- Half width ----

    # Measuring: the branch for ASCII characters.
    (0x141343, machine_code("""\
        8d4ae0            lea  ecx, [edx-0x20]
        80f95e            cmp  cl, 0x5e
        7710              ja   0x15135b             ; not 0x20-0x7e: full width
        b6f0              mov  dh, 0xf0
        6689943dacf5ffff  mov  [ebp+edi-0xa54], dx  ; character code = 0xf000 | c
        d80d0c6b3400      fmul dword [0x346b0c]     ; advance * 0.5
        d84578            fadd dword [ebp+0x78]     ; add to the line width
        d95d78            fstp dword [ebp+0x78]
        eb07              jmp  0x15136a""")),
    # Drawing: the search of the engine's own halfwidth table.
    (0x141533, machine_code("""\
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
    # The fonts that font_patch.py writes. New names keep the game from using an
    # original font it has cached on the console's hard disk.
    (0x327028, b'sys_h24.xpr'),
    (0x327034, b'sys_h18.xpr'),
    (0x327484, b'syshalf.tbl'),

    # ---- Code that took every character for two bytes ----

    # Dialogue: control codes such as {name} were ignored at odd offsets.
    (0x13E351, machine_code("""\
        57                push edi
        8a06              mov  al, [esi]
        46                inc  esi
        84c0              test al, al
        7464              je   0x14e3bd
        3cff              cmp  al, 0xff
        7405              je   0x14e362
        8803              mov  [ebx], al
        43                inc  ebx
        ebf0              jmp  0x14e352
        0fbe06            movsx eax, byte [esi]
        46                inc  esi
        89750c            mov  [ebp+0xc], esi
        8db5fcfeffff      lea  esi, [ebp-0x104]
        56                push esi
        50                push eax
        8b4dfc            mov  ecx, [ebp-4]
        e88be5ffff        call 0x14c904           ; write the code's value to the buffer
        56                push esi
        e8d1a70e00        call 0x238b50           ; strlen
        59                pop  ecx
        8bc8              mov  ecx, eax
        8bfb              mov  edi, ebx
        f3a4              rep movsb
        8bdf              mov  ebx, edi
        8b750c            mov  esi, [ebp+0xc]
        ebc5              jmp  0x14e352""")),
    # Dialogue: after a line with an odd number of bytes, the search for its line break
    # ran past the text and crashed the game.
    (0x13E41E, machine_code('838610140000ff        add  dword [esi+0x1410], -1  ; was -2')),
    (0x142427, machine_code("""\
        83be1014000000    cmp  dword [esi+0x1410], 0
        0f8ffd030000      jg   0x152831             ; was jne: -1 is finished too""")),
    # Message log: a line with an odd number of bytes hid the rest of its message.
    (0x14204D, machine_code("""\
        8b4df8            mov   ecx, [ebp-8]
        0fb79439d8a06700  movzx edx, word [ecx+edi+0x67a0d8]
        6681fa0d0a        cmp   dx, 0xa0d
        7418              je    0x152077
        83fe18            cmp   esi, 0x18          ; 26 bytes fill the width of the window
        7f15              jg    0x152079
        885435c8          mov   [ebp+esi-0x38], dl
        46                inc   esi
        47                inc   edi
        80fa81            cmp   dl, 0x81
        7242              jb    0x1520b1           ; one byte per letter, two per kanji
        887435c8          mov   [ebp+esi-0x38], dh
        46                inc   esi
        47                inc   edi
        eb3a              jmp   0x1520b1
        47                inc   edi                ; skip the line break
        47                inc   edi
        31f6              xor   esi, esi           ; draw the line
        3b45fc            cmp   eax, [ebp-4]
        7f26              jg    0x1520a6
        8d4dc8            lea   ecx, [ebp-0x38]
        51                push  ecx
        8b4dfc            mov   ecx, [ebp-4]
        29c1              sub   ecx, eax
        8d0449            lea   eax, [ecx+ecx*2]
        8b4df4            mov   ecx, [ebp-0xc]
        8d04c1            lea   eax, [ecx+eax*8]
        50                push  eax
        ff75f0            push  dword [ebp-0x10]
        ff75ec            push  dword [ebp-0x14]
        e861fcffff        call  0x151cff
        a1e0e26700        mov   eax, [0x67e2e0]
        83c410            add   esp, 0x10
        ff45fc            inc   dword [ebp-4]      ; next line
        8d480c            lea   ecx, [eax+0xc]
        394dfc            cmp   [ebp-4], ecx
        7f25              jg    0x1520d6
        885c35c8          mov   [ebp+esi-0x38], bl
        3b7de8            cmp   edi, [ebp-0x18]
        7c93              jl    0x15204d
        eb0d              jmp   0x1520c9""")),

    # ---- The hero's name: one byte per letter, given name first ----

    # Replaces the function that added a character and its voicing mark.
    (0x201B00, machine_code("""\
        89ca              mov   edx, ecx           ; add_letter: the name is at edx+0x116da
        31c0              xor   eax, eax
        80bc02da16010000  cmp   byte [edx+eax+0x116da], 0
        7407              je    0x211b15
        40                inc   eax
        83f808            cmp   eax, 8
        72f0              jb    0x211b04
        c3                ret
        6b4a6c05          imul  ecx, dword [edx+0x6c], 5 ; key = page * 60 + row * 12 + column
        038a84000000      add   ecx, [edx+0x84]
        6bc90c            imul  ecx, ecx, 0xc
        038a80000000      add   ecx, [edx+0x80]
        0fb60c4dded85200  movzx ecx, byte [ecx*2+0x52d8de]
        80f920            cmp   cl, 0x20
        7504              jne   0x211b39
        85c0              test  eax, eax
        7413              je    0x211b4c
        66898c02da160100  mov   [edx+eax+0x116da], cx ; letter and terminator
        40                inc   eax
        89425c            mov   [edx+0x5c], eax
        89d1              mov   ecx, edx
        e9d4f0ffff        jmp   0x210c20           ; play the sound and redraw, as before
        c3                ret
        31c0              xor   eax, eax           ; delete_letter
        80bc01da16010000  cmp   byte [ecx+eax+0x116da], 0
        7403              je    0x211b5c
        40                inc   eax
        ebf3              jmp   0x211b4f
        48                dec   eax
        780b              js    0x211b6a
        c68401da16010000  mov   byte [ecx+eax+0x116da], 0
        89415c            mov   [ecx+0x5c], eax
        c3                ret
        bf54765800        mov   edi, 0x587654      ; convert_loaded: both names of a save
        e82c000000        call  0x211ba1
        bf5e765800        mov   edi, 0x58765e
        e822000000        call  0x211ba1
        8bb394100000      mov   esi, [ebx+0x1094]  ; the instruction replaced by the call
        c3                ret
        57                push  edi                ; convert_listed: a name in the list of saves
        8dbe99090000      lea   edi, [esi+0x999]
        e80f000000        call  0x211ba1
        c686a909000000    mov   byte [esi+0x9a9], 0 ; the field holds 16 letters
        5f                pop   edi
        807f1a00          cmp   byte [edi+0x1a], 0 ; the instruction replaced by the call
        c21000            ret   0x10               ; also drops the arguments of sprintf
        56                push  esi                ; convert: the text at edi to one byte per letter
        89fe              mov   esi, edi
        ac                lodsb
        3c81              cmp   al, 0x81
        721c              jb    0x211bc5
        8a26              mov   ah, [esi]
        46                inc   esi
        31c9              xor   ecx, ecx
        663b044db0863300  cmp   ax, [ecx*2+0x3386b0] ; the engine's ASCII to full-width table
        740a              je    0x211bc2
        41                inc   ecx
        83f95f            cmp   ecx, 0x5f
        72f0              jb    0x211bae
        66ab              stosw
        ebe2              jmp   0x211ba4
        8d4120            lea   eax, [ecx+0x20]
        aa                stosb
        84c0              test  al, al
        75da              jne   0x211ba4
        5e                pop   esi
        c3                ret""")),
    (0x200B30, machine_code('e918100000        jmp   0x211b4d        ; delete_letter')),
    (0x146D6C, machine_code('e8faad0b0090      call  0x211b6b        ; convert_loaded')),
    (0x145B1E, machine_code('e863c00b009090    call  0x211b86        ; convert_listed')),
    (0x145B05, machine_code("""\
        8d4708            lea   eax, [edi+8]       ; surname and given name swapped
        50                push  eax
        8d4711            lea   eax, [edi+0x11]
        50                push  eax""")),
    (0x145B13, push(FULL_NAME)),
    *((use, push(SURNAME) + push(GIVEN_NAME) + push(FULL_NAME)) for use in FULL_NAME_USES),
    (0x14844F, push(SURNAME) + push(GIVEN_NAME)),   # the last use has code in between
    (0x148462, push(FULL_NAME)),

    # The name entry screen: two pages of letters instead of five of kana and symbols.
    (0x51CA40, KEY_TABLE + b'%s %s\0'),
    (0x2016C9, machine_code('8d0c55e0d85200    lea   ecx, [edx*2+0x52d8e0]  ; capitals')),
    (0x2016D5, machine_code('8d0c5558d95200    lea   ecx, [edx*2+0x52d958]  ; small letters')),
    (0x2016AC, machine_code('d80578d03100      fadd  dword [0x31d078]  ; keys 4 px to the right')),
    (0x2015D9, machine_code('8b04b5ccd85200    mov   eax, [esi*4+0x52d8cc]  ; tabs 4 and 5 of 5')),
    (0x20160C, machine_code('83fe02            cmp   esi, 2          ; tabs')),
    (0x201F15, machine_code('83f801            cmp   eax, 1          ; last tab')),
    (0x202652, machine_code('c7466c01000000    mov   dword [esi+0x6c], 1  ; last page')),
    (0x2026A3, machine_code('83f801            cmp   eax, 1          ; last page')),
    (0x201FB7, machine_code("""\
        83766c01          xor   dword [esi+0x6c], 1  ; X changes case, not kana
        ebf4              jmp   0x211fb1""")),
    (0x2029A4, machine_code("""\
        83766c01          xor   dword [esi+0x6c], 1  ; and so does its button
        eb4a              jmp   0x2129f4""")),
    (0x202019, machine_code("""\
        53                push  ebx                ; no voicing marks
        e9a5010000        jmp   0x2121c4""")),
    (0x200DA9, machine_code('9090              nop                   ; was shr edx, 1')),
    (0x201052, machine_code('d80d7ca73100      fmul  dword [0x31a77c]  ; cursor: 9 px, was 18')),
    (0x202A8B, machine_code('d80d7ca73100      fmul  dword [0x31a77c]')),
    (0x51D0E4, struct.pack('<I', 9)),               # width of the cursor

    # ---- Centred and right-aligned text ----

    # The widest line decides where the text starts. The original does not look
    # at the last line.
    (0x14140F, machine_code("""\
        d8457c            fadd  dword [ebp+0x7c]   ; height
        d95d7c            fstp  dword [ebp+0x7c]
        ddd8              fstp  st0
        d94548            fld   dword [ebp+0x48]   ; widest line so far
        d85d78            fcomp dword [ebp+0x78]   ; width of the last line
        dfe0              fnstsw ax
        f6c405            test  ah, 5
        7a06              jp    0x15142a
        d94578            fld   dword [ebp+0x78]
        d95d48            fstp  dword [ebp+0x48]
        909090""")),

    # ---- Layout: 9 px more for labels ----

    (0x11B2A8, machine_code('8d83b3000000      lea   eax, [ebx+0xb3] ; building speeds')),
    (0x11D765, machine_code('05cf000000        add   eax, 0xcf       ; values of gear')),
    (0x11D77A, machine_code('81c1cf000000      add   ecx, 0xcf')),
    (0x11D7D0, machine_code('05cf000000        add   eax, 0xcf')),
    (0x11D7FC, machine_code('05cf000000        add   eax, 0xcf')),
    (0x11DA01, machine_code('81c3cf000000      add   ebx, 0xcf')),
    (0x11DA29, machine_code('81c3cf000000      add   ebx, 0xcf')),
    (0x11D80E, machine_code('83c043            add   eax, 0x43       ; icons of gear, 13 px')),
    (0x11DA8F, machine_code('83c343            add   ebx, 0x43')),
    (0x104DB6, machine_code('681e010000        push  0x11e           ; fused gear: effect')),
    (0x104DCF, machine_code('685d010000        push  0x15d')),
    (0x104DF5, machine_code('688a010000        push  0x18a')),
    (0x104E1B, machine_code('688a010000        push  0x18a')),
    (0x104E7F, machine_code('68fc010000        push  0x1fc')),
    (0x108AE2, machine_code('6818010000        push  0x118           ; gear to fuse: effect')),
    (0x108AFD, machine_code('685a010000        push  0x15a')),
    (0x108B21, machine_code('6887010000        push  0x187')),
    (0x108B4D, machine_code('6887010000        push  0x187')),
    (0x108C0F, machine_code('68f3000000        push  0xf3            ; values of fused gear')),
    (0x108C91, machine_code('68f3000000        push  0xf3')),
    (0x108D13, machine_code('68f3000000        push  0xf3')),
    (0x114D3B, machine_code('81c1bd000000      add   ecx, 0xbd       ; gear on sale: skill')),
    (0x114D73, machine_code('81c2f3000000      add   edx, 0xf3')),
    (0x114DB6, machine_code('81c1f3000000      add   ecx, 0xf3')),
    (0x115338, machine_code('83c148            add   ecx, 0x48       ; armor on sale: spells')),
    (0x1153A6, machine_code('83c248            add   edx, 0x48')),
    (0x1446D8, machine_code('68f4000000        push  0xf4            ; Yes / No in save boxes')),
    (0x1446ED, machine_code('683b010000        push  0x13b')),
    (0x144702, machine_code('6875010000        push  0x175')),
    (0x144794, machine_code('68f4000000        push  0xf4')),
    (0x1447A9, machine_code('683b010000        push  0x13b')),
    (0x1447BE, machine_code('6875010000        push  0x175')),

    # DRIVE parts: ' +300' instead of '+ 300', which would touch the label.
    (0x3256B8, b'%+5d'),
    (0x3256C0, b'%+3d'),
    # A stray + in the shops' status window, which showed '6++ 4'.
    (0x3AB630, b'%2d\0'),
]
# Of all the bytes that PATCHES replaces, one after the other.
ORIGINAL_CRC = 0xCFF0CB70


def apply_patches(xbe: bytes) -> bytes:
    """Return a copy of `xbe` with every patch applied."""
    if zlib.crc32(b''.join(xbe[at:at + len(new)] for at, new in PATCHES)) != ORIGINAL_CRC:
        raise ValueError('the code to patch is not that of the original XBE; '
                         'start from one without a halfwidth patch')
    patched = bytearray(xbe)
    for offset, new in PATCHES:
        patched[offset:offset + len(new)] = new
    return bytes(patched)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('xbe', type=Path)
    parser.add_argument('output', type=Path, metavar='out.xbe')
    args = parser.parse_args()
    try:
        if args.output.exists() and args.output.samefile(args.xbe):
            raise ValueError('the output must not be the original XBE')
        patched = apply_patches(args.xbe.read_bytes())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(patched)
    except (OSError, ValueError) as e:
        sys.exit(f'error: {e}')
    print(f'Wrote {args.output}')


if __name__ == '__main__':
    main()
