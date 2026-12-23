import sys
import zlib

import pytest

from tools import halfwidth_patch
from tools.halfwidth_patch import KEYS, PATCHES, apply_patches


@pytest.fixture
def xbe(monkeypatch):
    """Zeros, in place of the original code."""
    size = max(offset + len(new) for offset, new in PATCHES)
    replaced = sum(len(new) for _, new in PATCHES)
    monkeypatch.setattr(halfwidth_patch, 'ORIGINAL_CRC', zlib.crc32(bytes(replaced)))
    return bytes(size + 16)


def test_patches_are_the_ones_tested_in_the_game():
    assert zlib.crc32(b''.join(new for _, new in sorted(PATCHES))) == 0x5AC09708


def test_patches_do_not_overlap():
    ranges = sorted((offset, offset + len(new)) for offset, new in PATCHES)
    assert all(end <= start for (_, end), (start, _) in zip(ranges, ranges[1:]))


def test_keyboard_has_five_rows_without_repeated_keys():
    assert len(KEYS) == len(set(KEYS)) == 60


def test_only_the_patches_change(xbe):
    patched = bytearray(apply_patches(xbe))
    for offset, new in PATCHES:
        assert patched[offset:offset + len(new)] == new
        patched[offset:offset + len(new)] = bytes(len(new))
    assert patched == xbe


def test_a_patched_xbe_is_refused(xbe):
    with pytest.raises(ValueError, match='not that of the original'):
        apply_patches(apply_patches(xbe))


def test_command_line(xbe, tmp_path, monkeypatch):
    def run(*args):
        monkeypatch.setattr(sys, 'argv', ['halfwidth_patch.py', *map(str, args)])
        halfwidth_patch.main()

    source, output = tmp_path / 'in.xbe', tmp_path / 'new/out.xbe'
    source.write_bytes(xbe)
    with pytest.raises(SystemExit, match='must not be the original'):
        run(source, source)
    run(source, output)
    assert output.read_bytes() == apply_patches(xbe)
