"""Parse the OVMF FV image and its fixed-size LogoDxe HII image package."""

from __future__ import annotations

import lzma
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Final

LZMA_GUID: Final = bytes.fromhex("98584eee143959429d6edc7bd79403cf")
LOGO_GUID: Final = bytes.fromhex("ee204df7e737fc4897f79b1047749c69")
PAYLOAD_PIXELS: Final = 48000
PAYLOAD_PALETTE: Final = 768
MID_BYTES: Final = b"\x00\x01\x00\x00\x03"  # END, one palette, 768 bytes
PAYLOAD_COMBO_LEN: Final = PAYLOAD_PIXELS + len(MID_BYTES) + PAYLOAD_PALETTE

_DICT_SIZE: Final = 0x01000000
_LZMA_PROPS: Final = struct.pack("<BI", 0x5D, _DICT_SIZE)
_FFS_HEADER: Final = 24
_SECTION_HEADER: Final = 24
# Package-list length, image package (type 6 and 24-bit length), image and
# palette offsets, then the 8-bit image block (palette 1, 400 by 120).
_HII_HEADER: Final = (
    LOGO_GUID
    + struct.pack("<IIII", 0xBEAF, (6 << 24) | 0xBE97, 12, 0xBB93)
    + bytes.fromhex("14 01 90 01 78 00")
)


class FirmwareError(Exception):
    """An unreadable, unsupported or unsafe firmware image or payload."""


@dataclass(frozen=True)
class LzmaSection:
    sec_pos: int
    sec_size: int
    sec_type: int
    data_off: int
    attrs: int
    ffs_pos: int
    ffs_size: int
    ffs_type: int
    stream_start: int
    stream_end: int


@dataclass(frozen=True)
class LogoPayload:
    offset: int
    combo: bytes
    pixels: bytes
    palette: bytes


@dataclass(frozen=True)
class FirmwareImage:
    data: bytes
    section: LzmaSection
    fv_start: int
    fv_len: int
    fvmain: bytes
    logo: LogoPayload


def ffs_header_checksum(data: bytes | bytearray, pos: int) -> int:
    """Compute the 8-bit complement, excluding IntegrityCheck and State."""
    if pos < 0 or pos + _FFS_HEADER > len(data):
        raise FirmwareError("Truncated FFS header")
    return -(sum(data[pos:pos + 16]) + sum(data[pos + 18:pos + 23])) & 0xFF


def ffs_checksum_valid(data: bytes | bytearray, pos: int) -> bool:
    return ffs_header_checksum(data, pos) == data[pos + 16]


def declared_size(stream: bytes) -> int:
    """Read an EDK2-compatible LZMA-alone header, never an unknown size."""
    if len(stream) < 13:
        raise FirmwareError("Truncated LZMA header")
    if stream[:5] != _LZMA_PROPS:
        raise FirmwareError("Expected LZMA properties 0x5D and a 16 MiB dictionary")
    size = int.from_bytes(stream[5:13], "little")
    if not 0 < size <= 0xFFFFFFFF:
        raise FirmwareError(f"Invalid declared LZMA size: {size}")
    return size


def _section_guid(data: bytes) -> int:
    # OVMF also stores the decoder GUID as data in a separate FV. A zero
    # size/type word cannot introduce a section; reject other extra GUIDs.
    hits = [m.start() for m in re.finditer(re.escape(LZMA_GUID), data)]
    if len(hits) == 1:
        return hits[0]
    sections = [pos for pos in hits if pos >= 4 and data[pos - 1] == 0x02]
    if len(sections) != 1:
        raise FirmwareError("Expected exactly one LZMA section GUID")
    guid = sections[0]
    start, length = find_enclosing_fv(data, guid - 4)
    for pos in hits:
        if pos == guid:
            continue
        if pos < 4 or data[pos - 4:pos] != bytes(4):
            raise FirmwareError("Unexpected additional LZMA GUID")
        other, size = find_enclosing_fv(data, pos)
        if pos + len(LZMA_GUID) > other + size or (other < start + length and start < other + size):
            raise FirmwareError("Ambiguous LZMA GUID within a firmware volume")
    return guid


def find_lzma_section(data: bytes) -> LzmaSection:
    """Require one GUID-defined section occupying one normal FV_IMAGE file."""
    guid = _section_guid(data)
    sec = guid - 4
    ffs = sec - _FFS_HEADER
    if ffs < 0 or sec + _SECTION_HEADER > len(data):
        raise FirmwareError("Truncated LZMA section or FFS header")
    sec_size = int.from_bytes(data[sec:sec + 3], "little")
    ffs_size = int.from_bytes(data[ffs + 20:ffs + 23], "little")
    data_off, attrs = struct.unpack_from("<HH", data, guid + 16)
    if data[sec + 3] != 0x02 or data_off != _SECTION_HEADER or attrs != 1:
        raise FirmwareError("Invalid LZMA section type, data offset or attributes")
    if data[ffs + 18] != 0x0B:
        raise FirmwareError("Expected FFS type FV_IMAGE (0x0B)")
    if data[ffs + 19] & 1:
        raise FirmwareError("Extended (large-file) FFS header is unsupported")
    if ffs_size != _FFS_HEADER + sec_size:
        raise FirmwareError("FFS and section sizes disagree")
    if not ffs_checksum_valid(data, ffs):
        raise FirmwareError("Invalid FFS header checksum")
    start, end = sec + data_off, sec + sec_size
    if end > len(data) or start + 13 >= end:
        raise FirmwareError("LZMA stream is empty, truncated or out of bounds")
    declared_size(data[start:start + 13])
    return LzmaSection(
        sec, sec_size, data[sec + 3], data_off, attrs,
        ffs, ffs_size, data[ffs + 18], start, end,
    )


def _fv_length(data: bytes, start: int) -> int | None:
    """Ignore signature lookalikes unless the entire FV header is valid."""
    if start < 0 or start + 56 > len(data) or data[start + 40:start + 44] != b"_FVH":
        return None
    length = int.from_bytes(data[start + 32:start + 40], "little")
    header = int.from_bytes(data[start + 48:start + 50], "little")
    if not 56 <= header <= min(0x1000, length) or header % 2 or start + length > len(data):
        return None
    if sum(struct.unpack_from(f"<{header // 2}H", data, start)) & 0xFFFF:
        return None
    return length


def find_enclosing_fv(data: bytes, offset: int) -> tuple[int, int]:
    """Select the unique smallest valid volume containing this file offset."""
    candidates: list[tuple[int, int]] = []
    for signature in re.finditer(b"_FVH", data):
        start = signature.start() - 40
        length = _fv_length(data, start)
        if length is not None and start <= offset < start + length:
            candidates.append((start, length))
    if not candidates:
        raise FirmwareError(f"No valid enclosing FV at offset {offset:#x}")
    candidates.sort(key=lambda fv: fv[1])
    if len(candidates) > 1 and candidates[0][1] == candidates[1][1]:
        raise FirmwareError(f"Ambiguous enclosing FV at offset {offset:#x}")
    return candidates[0]


def decompress_stream(stream: bytes) -> tuple[bytes, str]:
    """Decode size-terminated or end-marked LZMA, enforcing the original size."""
    size = declared_size(stream)
    for method in ("direct", "forced-unknown-size"):
        # Some decoders reject an end marker combined with EDK2's real size.
        if method == "forced-unknown-size":
            stream = stream[:5] + b"\xff" * 8 + stream[13:]
        try:
            decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
            out = decoder.decompress(stream, max_length=size + 1)
        except lzma.LZMAError as exc:
            if method == "direct":
                continue
            raise FirmwareError(f"Invalid LZMA stream: {exc}") from exc
        if len(out) == size and decoder.eof and not decoder.unused_data:
            return out, method
    raise FirmwareError(f"LZMA stream incomplete or inconsistent with declared size {size}")


def compress_stream(data: bytes) -> bytes:
    """Compress FVMAIN and replace liblzma's unknown size with the real size."""
    if not 0 < len(data) <= 0xFFFFFFFF:
        raise FirmwareError(f"Invalid FVMAIN size: {len(data)}")
    filters = [{
        "id": lzma.FILTER_LZMA1, "dict_size": _DICT_SIZE, "lc": 3, "lp": 0, "pb": 2,
        "mode": lzma.MODE_NORMAL, "nice_len": 273, "mf": lzma.MF_BT4, "depth": 0,
    }]
    try:
        stream = lzma.compress(data, format=lzma.FORMAT_ALONE, filters=filters)
    except lzma.LZMAError as exc:
        raise FirmwareError(f"LZMA compression failed: {exc}") from exc
    return stream[:5] + struct.pack("<Q", len(data)) + stream[13:]


def make_combo(pixels: bytes, palette: bytes) -> bytes:
    if len(pixels) != PAYLOAD_PIXELS or len(palette) != PAYLOAD_PALETTE:
        raise FirmwareError(
            f"Expected {PAYLOAD_PIXELS} pixel and {PAYLOAD_PALETTE} palette bytes, "
            f"got {len(pixels)} and {len(palette)}"
        )
    return pixels + MID_BYTES + palette


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except (OSError, ValueError) as exc:
        raise FirmwareError(f"Cannot read {path.name}: {exc}") from exc


def load_combo(assets_dir: str | Path) -> bytes:
    assets = Path(assets_dir)
    return make_combo(_read(assets / "fw_pixels.bin"), _read(assets / "fw_palette.bin"))


def find_logo_payload(fvmain: bytes) -> LogoPayload:
    """Match the full 38-byte HII prefix, not other uses of the file GUID."""
    hit = None
    pos = fvmain.find(_HII_HEADER)
    while pos >= 0:
        offset = pos + len(_HII_HEADER)
        mid = offset + PAYLOAD_PIXELS
        end = offset + PAYLOAD_COMBO_LEN
        if end <= len(fvmain) and fvmain.startswith(MID_BYTES, mid):
            if hit is not None:
                raise FirmwareError("Multiple LogoDxe HII image payloads")
            combo = bytes(fvmain[offset:end])
            hit = LogoPayload(offset, combo, combo[:PAYLOAD_PIXELS], combo[-PAYLOAD_PALETTE:])
        pos = fvmain.find(_HII_HEADER, pos + 1)
    if hit is None:
        raise FirmwareError("No complete LogoDxe HII image payload found")
    return hit


def load_firmware(path: str | Path) -> FirmwareImage:
    """Validate the flash layout before decoding the single FVMAIN stream."""
    data = _read(Path(path))
    section = find_lzma_section(data)
    if _fv_length(data, 0) is None:
        raise FirmwareError("Invalid FV#0 signature, length or header checksum")
    start, length = find_enclosing_fv(data, section.sec_pos)
    header = int.from_bytes(data[start + 48:start + 50], "little")
    if section.ffs_pos < start + header or section.stream_end > start + length:
        raise FirmwareError("FFS file extends outside the enclosing FV data area")
    if (section.ffs_pos - start) % 8:
        raise FirmwareError("Misaligned FFS file offset")
    fvmain, _ = decompress_stream(data[section.stream_start:section.stream_end])
    return FirmwareImage(data, section, start, length, fvmain, find_logo_payload(fvmain))
