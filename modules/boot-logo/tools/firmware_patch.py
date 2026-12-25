"""Replace one OVMF HII logo without moving the surrounding firmware volumes."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from .firmware import (
    PAYLOAD_COMBO_LEN,
    FirmwareError,
    FirmwareImage,
    compress_stream,
    declared_size,
    ffs_header_checksum,
    find_logo_payload,
    load_combo,
    load_firmware,
)


@dataclass(frozen=True)
class PatchResult:
    input: Path
    output: Path
    changed: bool
    old_stream_size: int
    new_stream_size: int
    old_ffs_size: int
    new_ffs_size: int
    fv_len: int
    new_end: int
    old_sha256: str
    new_sha256: str


def _rebuild(image: FirmwareImage, combo: bytes) -> tuple[bytes, int]:
    section = image.section
    offset = image.logo.offset
    patched = image.fvmain[:offset] + combo + image.fvmain[offset + PAYLOAD_COMBO_LEN:]
    if len(patched) != len(image.fvmain) or find_logo_payload(patched).offset != offset:
        raise FirmwareError("Replacement changed the FVMAIN layout")
    if patched.count(combo) != 1:
        raise FirmwareError("Replacement would create duplicate logo payloads")

    stream = compress_stream(patched)
    start, old_end = section.stream_start, section.stream_end
    if declared_size(stream) != len(patched) or stream[:5] != image.data[start:start + 5]:
        raise FirmwareError("Recompressed LZMA header does not match the input")
    new_end = start + len(stream)
    sec_size = new_end - section.sec_pos
    ffs_size = new_end - section.ffs_pos
    if max(sec_size, ffs_size) > 0xFFFFFF:
        raise FirmwareError("Section or FFS size exceeds 24 bits")
    fv_end = image.fv_start + image.fv_len
    if new_end > fv_end:
        raise FirmwareError(f"Patched FFS end {new_end:#x} exceeds enclosing FV end {fv_end:#x}")
    if image.data.count(b"\xff", old_end, fv_end) != fv_end - old_end:
        raise FirmwareError("FFS growth region or remaining FV tail is not erased (0xFF)")

    data = bytearray(image.data)
    data[start:new_end] = stream
    if new_end < old_end:
        data[new_end:old_end] = b"\xff" * (old_end - new_end)
    ffs, sec = section.ffs_pos, section.sec_pos
    data[sec:sec + 3] = sec_size.to_bytes(3, "little")
    data[ffs + 20:ffs + 23] = ffs_size.to_bytes(3, "little")
    data[ffs + 16] = ffs_header_checksum(data, ffs)
    return bytes(data), new_end


def patch_firmware(
    input_path: str | Path,
    output_path: str | Path,
    assets_dir: str | Path,
    *,
    quiet: bool = False,
) -> PatchResult:
    """Patch a separate FD. An identical logo copies the FD verbatim with changed=False."""
    source, output = Path(input_path), Path(output_path)
    try:
        if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
            raise FirmwareError("Input and output must be different files")
    except (OSError, RuntimeError, ValueError) as exc:
        raise FirmwareError(f"Cannot resolve firmware paths: {exc}") from exc

    image = load_firmware(source)
    section = image.section
    combo = load_combo(assets_dir)
    offset = image.logo.offset
    if image.fvmain.find(combo) not in (-1, offset) or image.fvmain.find(combo, offset + 1) >= 0:
        raise FirmwareError("New logo payload already occurs elsewhere in FVMAIN")
    changed = combo != image.logo.combo
    data, end = _rebuild(image, combo) if changed else (image.data, section.stream_end)
    result = PatchResult(
        input=source, output=output, changed=changed,
        old_stream_size=section.stream_end - section.stream_start,
        new_stream_size=end - section.stream_start,
        old_ffs_size=section.ffs_size, new_ffs_size=end - section.ffs_pos,
        fv_len=image.fv_len, new_end=end,
        old_sha256=sha256(image.data).hexdigest(), new_sha256=sha256(data).hexdigest(),
    )
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent) as staging:
            staged = Path(staging) / "firmware.fd"
            staged.write_bytes(data)
            staged.replace(output)
    except (OSError, ValueError) as exc:
        raise FirmwareError(f"Cannot write {output.name}: {exc}") from exc
    if not quiet:
        print(f"{source.name} -> {output.name}: {'patched' if changed else 'unchanged'}")
        print(f"  LZMA {result.old_stream_size} -> {result.new_stream_size} bytes; "
              f"FFS {result.old_ffs_size} -> {result.new_ffs_size} bytes; "
              f"FV space remaining {image.fv_start + image.fv_len - end} bytes")
        print(f"  SHA-256: {result.new_sha256}")
    return result
