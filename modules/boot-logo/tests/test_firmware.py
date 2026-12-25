from __future__ import annotations

import os
import random
import struct
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import firmware as fw
from tools.firmware_patch import patch_firmware
from tools.firmware_verify import verify_firmware

HII: Final = fw.LOGO_GUID + bytes.fromhex(
    "af be 00 00 97 be 00 06 0c 00 00 00 93 bb 00 00 14 01 90 01 78 00"
)
MID: Final = bytes.fromhex("00 01 00 00 03")
SOLID: Final = b"\x31" * 48000 + MID + bytes(range(256)) * 3
NOISE: Final = random.Random(1234).randbytes(48000) + MID + b"\x55" * 768
END: Final = bytes.fromhex("04 00 00 df")
FV_SIZE: Final = 65536
FFS: Final = 144


def _fv_header(size: int) -> bytes:
    header = bytearray(72)
    struct.pack_into("<Q4sIH", header, 32, size, b"_FVH", 0, 72)
    struct.pack_into("<H", header, 50, -sum(struct.unpack("<36H", header)) & 0xFFFF)
    return bytes(header)


def _fd(main: bytes, size: int = FV_SIZE) -> bytes:
    compressed = fw.compress_stream(main)
    section = struct.pack("<I16sHH", (2 << 24) | (24 + len(compressed)), fw.LZMA_GUID, 24, 1)
    header = bytearray(struct.pack("<16sHBBI", b"test", 0, 11, 0, 48 + len(compressed)))
    header[16] = -sum(header) & 0xFF
    header[17], header[23] = 0xAA, 0xF8
    code = _fv_header(size) + header + section + compressed
    return _fv_header(72) + code.ljust(size, b"\xff") + b"later volume"


def _assets(directory: Path, combo: bytes) -> Path:
    directory.mkdir()
    (directory / "fw_pixels.bin").write_bytes(combo[:48000])
    (directory / "fw_palette.bin").write_bytes(combo[-768:])
    return directory


class ParserTests(unittest.TestCase):
    def test_logo_ignores_unrelated_guid_and_extracts_exact_payload(self) -> None:
        logo = fw.find_logo_payload(fw.LOGO_GUID + HII + SOLID + END)
        self.assertEqual(logo, fw.LogoPayload(54, SOLID, SOLID[:48000], SOLID[-768:]))

    def test_reject_missing_duplicate_or_truncated_logo(self) -> None:
        main = HII + SOLID + END
        for invalid in (SOLID, main * 2, main[:-5], fw.LOGO_GUID):
            with self.subTest(length=len(invalid)), self.assertRaises(fw.FirmwareError):
                fw.find_logo_payload(invalid)

    def test_hii_header_end_and_palette_invariants(self) -> None:
        for i in (16, 20, 23, 24, 28, 32, 34, 36, 48038, 48039, 48042):
            data = bytearray(HII + SOLID + END)
            data[i] ^= 1
            with self.subTest(offset=i), self.assertRaises(fw.FirmwareError):
                fw.find_logo_payload(bytes(data))

    def test_asset_lengths_are_exact(self) -> None:
        for pixels, palette in ((47999, 768), (48001, 768), (48000, 767), (48000, 769)):
            with self.subTest(pixels=pixels, palette=palette), self.assertRaises(fw.FirmwareError):
                fw.make_combo(bytes(pixels), bytes(palette))

    def test_fv_must_be_unique_innermost_and_contain_offset(self) -> None:
        volumes = _fv_header(512) + _fv_header(256) + bytes(440)
        self.assertEqual(fw.find_enclosing_fv(volumes, 200), (72, 256))
        self.assertEqual(fw.find_enclosing_fv(volumes, 328), (0, 512))
        with self.assertRaises(fw.FirmwareError):
            fw.find_enclosing_fv(volumes, 512)
        with self.assertRaisesRegex(fw.FirmwareError, "Ambiguous"):
            fw.find_enclosing_fv(_fv_header(256) * 2 + bytes(256), 200)

    def test_invalid_fv_never_falls_back_to_offset_zero(self) -> None:
        for data in (bytes(128), _fv_header(128), _fv_header(48), _fv_header(72)[:51],
                     b"\x01" + _fv_header(72)[1:], _fv_header(72)[:48] + bytes(24)):
            with self.subTest(header=data[32:52]), self.assertRaises(fw.FirmwareError):
                fw.find_enclosing_fv(data, 40)

    def test_missing_duplicate_and_truncated_lzma(self) -> None:
        valid = _fd(SOLID)
        for data in (b"", bytes(512), fw.LZMA_GUID, valid + fw.LZMA_GUID, valid * 2,
                     valid[:1000] + bytes(4) + fw.LZMA_GUID + valid[1020:],
                     valid[:FFS + 46], valid[:FFS + 61]):
            with self.subTest(length=len(data)), self.assertRaises(fw.FirmwareError):
                fw.find_lzma_section(data)

    def test_non_section_guid_in_separate_volume_does_not_hide_the_section(self) -> None:
        other = _fv_header(112) + bytes(16) + fw.LZMA_GUID + bytes(8)
        valid = _fd(SOLID)
        self.assertEqual(fw.find_lzma_section(valid + other).ffs_pos, FFS)
        self.assertEqual(fw.find_lzma_section(other + valid).ffs_pos, len(other) + FFS)

    def test_corrupt_ffs_section_and_lzma_fields(self) -> None:
        valid = _fd(SOLID)
        for field in (16, 18, 19, 20, 24, 27, 44, 46, 48, 49, 57):
            data = bytearray(valid)
            data[FFS + field] ^= 1
            if field in (18, 19, 20):
                data[FFS + 16] = fw.ffs_header_checksum(data, FFS)
            with self.subTest(field=field), self.assertRaises(fw.FirmwareError):
                fw.find_lzma_section(bytes(data))

    def test_lzma_real_size_and_rejection_of_invalid_streams(self) -> None:
        stream = fw.compress_stream(SOLID)
        self.assertEqual(stream[:13], struct.pack("<BIQ", 0x5D, 0x01000000, 48773))
        self.assertEqual(fw.decompress_stream(stream)[0], SOLID)
        for invalid in (stream[:12], stream[:-8], stream + b"x", stream[:5] + bytes(8),
                        stream[:5] + b"\xff" * 8, stream[:5] + struct.pack("<Q", 40) + stream[13:]):
            with self.subTest(length=len(invalid)), self.assertRaises(fw.FirmwareError):
                fw.decompress_stream(invalid)


class FirmwareTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.fd"
        self.source.write_bytes(_fd(HII + SOLID + END))
        self.output = self.root / "out" / "patched.fd"
        self.assets = _assets(self.root / "assets", NOISE)

    def test_input_path_protected_even_for_no_op(self) -> None:
        before = self.source.read_bytes()
        with self.assertRaises(fw.FirmwareError):
            patch_firmware(self.source, self.source, _assets(self.root / "same", SOLID), quiet=True)
        self.assertEqual(self.source.read_bytes(), before)

    def test_unsafe_patch_leaves_destination_untouched(self) -> None:
        base = self.source.read_bytes()
        end = fw.find_lzma_section(base).stream_end
        bad_checksum = bytearray(base)
        bad_checksum[FFS + 16] ^= 1
        for reason, data in (
            ("checksum", bytes(bad_checksum)), ("missing FV", base[:112] + bytes(4) + base[116:]),
            ("bad first FV", b"x" + base[1:]),
            ("stream crosses FV end", base[:72] + _fv_header(end - 73) + base[144:]),
            ("occupied", base[:end] + b"\x00" + base[end + 1:]),
            ("overflow", _fd(HII + SOLID + END, 1024)),
            ("duplicate", _fd(HII + SOLID + END + NOISE)),
        ):
            with self.subTest(reason=reason):
                self.source.write_bytes(data)
                with self.assertRaises(fw.FirmwareError):
                    patch_firmware(self.source, self.output, self.assets, quiet=True)
                self.assertFalse(self.output.parent.exists())

    def test_invalid_assets_preserve_existing_output(self) -> None:
        self.output.parent.mkdir()
        self.output.write_bytes(b"previous FD")
        (self.assets / "fw_palette.bin").write_bytes(bytes(767))
        with self.assertRaises(fw.FirmwareError):
            patch_firmware(self.source, self.output, self.assets, quiet=True)
        self.assertEqual(self.output.read_bytes(), b"previous FD")

    def test_growth_and_shrink_restore_erased_tail(self) -> None:
        grown = patch_firmware(self.source, self.output, self.assets, quiet=True)
        self.assertGreater(grown.new_ffs_size, grown.old_ffs_size)
        self.assertEqual(fw.load_firmware(self.output).logo.combo, NOISE)
        restored = self.root / "restored.fd"
        shrunk = patch_firmware(self.output, restored, _assets(self.root / "solid", SOLID), quiet=True)
        self.assertLess(shrunk.new_ffs_size, shrunk.old_ffs_size)
        self.assertEqual(restored.read_bytes(), self.source.read_bytes())

    def test_verify_rejects_bad_invocations_and_reports_io_failures(self) -> None:
        for assets, ref in ((self.assets, None), (None, self.source)):
            with self.assertRaises(ValueError):
                verify_firmware(self.output, mode="patched", assets_dir=assets, reference=ref)
        with self.assertRaises(ValueError):
            verify_firmware(self.source, mode="invalid")
        self.assertFalse(verify_firmware(self.output, mode="stock", quiet=True).ok)

    def test_structurally_valid_but_unconfined_or_wrong_patches_fail(self) -> None:
        good = _fd(HII + NOISE + END)
        self.output.parent.mkdir()
        for reason, data in (
            ("wrong assets", _fd(HII + NOISE[:-1] + b"x" + END)),
            ("FVMAIN suffix", _fd(HII + NOISE + END[:-1] + b"x")),
            ("moved logo", _fd(b"x" + HII + NOISE + END[:-1])),
            ("FD length", good + b"x"), ("outside FV", good[:-1] + b"x"),
            ("FFS state", good[:FFS + 23] + b"x" + good[FFS + 24:]),
            ("dirty tail", good[:60000] + b"x" + good[60001:]),
        ):
            with self.subTest(reason=reason):
                self.output.write_bytes(data)
                self.assertTrue(verify_firmware(self.output, mode="stock", quiet=True).ok)
                result = verify_firmware(self.output, mode="patched", reference=self.source,
                                         assets_dir=self.assets, quiet=True)
                self.assertFalse(result.ok, result.lines)

    def test_identical_reference_is_not_a_verified_change(self) -> None:
        result = verify_firmware(self.source, mode="patched", assets_dir=_assets(self.root / "same", SOLID),
                                 reference=self.source, quiet=True)
        self.assertFalse(result.ok, result.lines)

    def test_verification_checks_erasure_inside_the_stream_envelope(self) -> None:
        self.output.parent.mkdir()
        self.output.write_bytes(_fd(HII + NOISE + END))
        small = self.source.read_bytes()
        end = fw.find_lzma_section(small).stream_end
        self.assertLess(end, fw.find_lzma_section(self.output.read_bytes()).stream_end)
        solid = _assets(self.root / "solid", SOLID)
        for ref, output, assets in ((self.source, self.output, self.assets), (self.output, self.source, solid)):
            with self.subTest(reference=ref.name):
                self.source.write_bytes(small)
                clean = verify_firmware(output, mode="patched", assets_dir=assets, reference=ref, quiet=True)
                self.assertTrue(clean.ok, clean.lines)
                self.source.write_bytes(small[:end] + b"x" + small[end + 1:])
                dirty = verify_firmware(output, mode="patched", assets_dir=assets, reference=ref, quiet=True)
                self.assertFalse(dirty.ok, dirty.lines)


class FixtureTests(unittest.TestCase):
    def _exercise(self, variable: str, expected: int) -> None:
        directory = os.environ.get(variable)
        if not directory:
            self.skipTest(f"Set {variable} to a flat stock FD directory")
        sources = sorted(Path(directory).glob("*.fd"))
        self.assertEqual(len(sources), expected, variable)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            assets_a = _assets(root / "a", NOISE[:4096] + bytes(43904) + MID + NOISE[-768:])
            assets_b = _assets(root / "b", SOLID)
            for source in sources:
                with self.subTest(fd=source.name):
                    image = fw.load_firmware(source)
                    stock = verify_firmware(source, mode="stock", quiet=True)
                    self.assertTrue(stock.ok, stock.lines)
                    first, second = root / "a.fd", root / "b.fd"
                    for original, output, assets in ((source, first, assets_a), (first, second, assets_b)):
                        patch = patch_firmware(original, output, assets, quiet=True)
                        self.assertTrue(patch.changed)
                        self.assertEqual(output.stat().st_size, len(image.data))
                        check = verify_firmware(output, mode="patched", assets_dir=assets,
                                                reference=original, quiet=True)
                        self.assertTrue(check.ok, check.lines)
                    copy = root / "copy.fd"
                    same = patch_firmware(second, copy, assets_b, quiet=True)
                    self.assertFalse(same.changed)
                    self.assertEqual(copy.read_bytes(), second.read_bytes())
                    corrupt = bytearray(copy.read_bytes())
                    corrupt[image.section.ffs_pos + 16] ^= 1
                    copy.write_bytes(corrupt)
                    failed = verify_firmware(copy, mode="patched", assets_dir=assets_b,
                                             reference=first, quiet=True)
                    self.assertFalse(failed.ok, failed.lines)
                    print(f"[PASS] {variable} {source.name}: load, stock, patch A, repatch B, no-op, corruption")

    def test_pve7(self) -> None:
        self._exercise("BOOT_LOGO_FIXTURE_PVE7", 4)

    def test_pve8(self) -> None:
        self._exercise("BOOT_LOGO_FIXTURE_PVE8", 6)

    def test_pve9(self) -> None:
        self._exercise("BOOT_LOGO_FIXTURE_PVE9", 7)
