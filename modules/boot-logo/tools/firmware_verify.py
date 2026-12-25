"""Verify an OVMF image from disk without trusting any patcher metadata."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .firmware import PAYLOAD_COMBO_LEN, FirmwareError, FirmwareImage, load_combo, load_firmware


@dataclass(frozen=True)
class VerifyResult:
    path: Path
    mode: str
    ok: bool
    lines: list[str]


def _verify_diff(image: FirmwareImage, ref: FirmwareImage) -> Iterator[str]:
    start = ref.logo.offset
    end = start + PAYLOAD_COMBO_LEN
    if len(image.fvmain) != len(ref.fvmain) or image.logo.offset != start:
        raise FirmwareError("FVMAIN length or logo offset differs from the reference")
    if image.logo.combo == ref.logo.combo:
        raise FirmwareError("No logo change relative to the reference")
    if image.fvmain[:start] != ref.fvmain[:start] or image.fvmain[end:] != ref.fvmain[end:]:
        raise FirmwareError("FVMAIN changed outside the logo payload")
    yield f"[PASS] Non-empty FVMAIN diff confined to [{start:#x}, {end:#x})"

    old, new = ref.section, image.section
    before, after = ref.data, image.data
    if len(before) != len(after):
        raise FirmwareError("FD length differs from the reference")
    if (ref.fv_start, ref.fv_len, old.ffs_pos, old.stream_start) != (
        image.fv_start, image.fv_len, new.ffs_pos, new.stream_start,
    ):
        raise FirmwareError("Enclosing FV, FFS or stream moved relative to the reference")
    fv_start, fv_end = ref.fv_start, ref.fv_start + ref.fv_len
    if before[:fv_start] != after[:fv_start] or before[fv_end:] != after[fv_end:]:
        raise FirmwareError("FD changed outside the enclosing FV")
    yield "[PASS] FD length, layout and bytes outside the enclosing FV unchanged"

    # Compare each gap between allowed half-open ranges, anchored to the reference.
    cursor = fv_start
    for left, right in (
        (old.ffs_pos + 16, old.ffs_pos + 17),
        (old.ffs_pos + 20, old.ffs_pos + 23),
        (old.sec_pos, old.sec_pos + 3),
        (old.stream_start, max(old.stream_end, new.stream_end)),
    ):
        if before[cursor:left] != after[cursor:left]:
            raise FirmwareError(f"Unexpected raw FD change in [{cursor:#x}, {left:#x})")
        cursor = right
    if before[cursor:fv_end] != after[cursor:fv_end]:
        raise FirmwareError("Raw FD changed beyond the stream envelope")
    yield "[PASS] Raw FD diff confined to FFS checksum, sizes and stream envelope"

    growth = new.stream_end - old.stream_end
    if growth > 0 and before.count(b"\xff", old.stream_end, new.stream_end) != growth:
        raise FirmwareError("FFS growth overwrote non-erased reference bytes")
    if after.count(b"\xff", new.stream_end, fv_end) != fv_end - new.stream_end:
        raise FirmwareError("FV tail after the new FFS is not erased (0xFF)")
    yield "[PASS] Growth space, vacated bytes and remaining FV tail erased (0xFF)"


def verify_firmware(
    path: str | Path,
    *,
    mode: str,
    assets_dir: str | Path | None = None,
    reference: str | Path | None = None,
    quiet: bool = False,
) -> VerifyResult:
    """Stock checks structure, not provenance. Patched requires a real change from reference."""
    if mode not in ("stock", "patched"):
        raise ValueError(f"Invalid verification mode: {mode!r}")
    comparison = None
    if mode == "patched":
        if not assets_dir or not reference:
            raise ValueError("Patched verification requires assets_dir and reference")
        comparison = (assets_dir, reference)

    source = Path(path)
    lines = [f"[info] {source.name} ({mode})"]
    try:
        image = load_firmware(source)
        section = image.section
        lines.extend([
            f"[info] FD size: {len(image.data)} bytes",
            "[PASS] FV#0 signature, length and header checksum",
            f"[PASS] Enclosing FV at {image.fv_start:#x}, length {image.fv_len:#x}",
            f"[PASS] Standard FV_IMAGE FFS at {section.ffs_pos:#x}, size and header checksum",
            f"[PASS] GUID-defined section at {section.sec_pos:#x}, type {section.sec_type:#x}, "
            f"data offset {section.data_off:#x}, attributes {section.attrs:#x}",
            f"[PASS] LZMA 0x5D, 16 MiB dictionary, decoded to declared {len(image.fvmain)} bytes",
            f"[PASS] One valid 400x120 LogoDxe HII image and palette at {image.logo.offset:#x}",
        ])
        if comparison is not None:
            assets, original = comparison
            expected = load_combo(assets)
            if image.logo.combo != expected or image.fvmain.count(expected) != 1:
                raise FirmwareError("Expected logo missing, different or duplicated in FVMAIN")
            lines.append("[PASS] Located payload matches the supplied assets exactly once")
            lines.extend(_verify_diff(image, load_firmware(original)))
    except FirmwareError as exc:
        lines.append(f"[FAIL] {exc}")
        ok = False
    else:
        ok = True
    if not quiet:
        print("\n".join(lines))
    return VerifyResult(source, mode, ok, lines)
