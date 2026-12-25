"""Build and verify the indexed OVMF logo and baseline SeaBIOS splash."""

from __future__ import annotations

import re
import struct
import warnings
from pathlib import Path
from typing import Final, TypedDict

from PIL import Image, ImageOps

OVMF_SIZE: Final = (400, 120)
SPLASH_SIZE: Final = (640, 480)
ESC_BOX: Final = (455, 443, 626, 470)
PIXELS: Final = OVMF_SIZE[0] * OVMF_SIZE[1]
PALETTE: Final = 256 * 3
_PIXOFF: Final = 14 + 40 + 256 * 4
_BMP_HEADER: Final = struct.pack("<2sIHHI", b"BM", _PIXOFF + PIXELS, 0, 0, _PIXOFF) + struct.pack(
    "<IiiHHIIiiII", 40, *OVMF_SIZE, 1, 8, 0, PIXELS, 2835, 2835, 256, 0
)
RGB = tuple[int, int, int]


class AssetError(Exception):
    """An input or generated asset does not meet the boot image requirements."""


class AssetResult(TypedDict):
    paths: dict[str, Path]
    settings: dict[str, str | int | bool]
    colors: int
    esc_preserved: bool
    checks: dict[str, bool]


def parse_color(s: str) -> RGB:
    """Parse exactly six hexadecimal RGB digits with an optional leading #."""
    if not isinstance(s, str) or not re.fullmatch(r"#?[0-9a-fA-F]{6}", s):
        raise AssetError("Background must be #RRGGBB or RRGGBB")
    r, g, b = bytes.fromhex(s.removeprefix("#"))
    return r, g, b


def _normalize_mode(image: Image.Image) -> Image.Image:
    """Scale high-bit-depth grayscale modes into 8-bit instead of clipping them."""
    if image.mode in ("I", "I;16", "I;16L", "I;16B", "I;16N"):
        if image.mode == "I;16N":
            image = Image.frombytes("I;16", image.size, image.tobytes())
        integers = image.convert("I")
        low, high = integers.getextrema()
        if 0 <= low and high <= 255:
            return integers.convert("L")
        if 0 <= low and high <= 65535:
            scale, offset = 255.0 / 65535.0, 0.0
        elif high == low:
            return Image.new("L", integers.size, 0 if high <= 0 else 255)
        else:
            scale = 255.0 / (high - low)
            offset = -low * scale
        return integers.point(lambda value: value * scale + offset).convert("L")
    if image.mode == "F":
        low, high = image.getextrema()
        if high - low <= 1e-12:
            return Image.new("L", image.size, 0 if high <= 0 else min(255, max(0, round(high))))
        scale = 255.0 / (high - low)
        offset = -low * scale
        return image.point(lambda value: value * scale + offset).convert("L")
    return image


def _decode(path: str | Path, quiet: bool, mode: str = "RGB") -> Image.Image:
    """Decode the first frame while the source file is still open."""
    try:
        with Image.open(path) as image:
            if getattr(image, "is_animated", False):
                if image.info.get("default_image"):
                    image.seek(1)
                if not quiet:
                    warnings.warn("Animated image: using only the first frame", stacklevel=3)
            return _normalize_mode(ImageOps.exif_transpose(image)).convert(mode)
    except (OSError, ValueError, SyntaxError, EOFError, struct.error, Image.DecompressionBombError) as exc:
        raise AssetError(f"Cannot decode {Path(path).name}: {exc}") from exc


def _contain(image: Image.Image, size: tuple[int, int], background: RGB) -> Image.Image:
    """Center the entire image, retaining at least one pixel on the shorter axis."""
    width, height = size
    scale = min(width / image.width, height / image.height)
    w = max(1, round(image.width * scale))
    h = max(1, round(image.height * scale))
    canvas = Image.new("RGB", size, background)
    canvas.paste(image.resize((w, h), Image.LANCZOS), ((width - w) // 2, (height - h) // 2))
    return canvas


def _quantize(image: Image.Image, colors: int, dither: bool) -> Image.Image:
    indexed = image.quantize(colors=colors, method=Image.MEDIANCUT, dither=Image.NONE)
    if dither:
        # Pillow applies error diffusion only when mapping to a supplied palette.
        indexed = image.quantize(palette=indexed, dither=Image.FLOYDSTEINBERG)
    if max(indexed.tobytes()) >= colors:
        raise AssetError("Quantization exceeded the requested palette size")
    return indexed


def _write_ovmf(indexed: Image.Image, paths: dict[str, Path]) -> None:
    """Store top-down indices and BGR triplets in firmware, bottom-up rows and BGR0 in BMP."""
    pixels = indexed.tobytes()
    rgb = indexed.getpalette()
    if not rgb or len(rgb) % 3 or len(rgb) > PALETTE:
        raise AssetError("Invalid indexed image palette")
    # Pillow 8.1 only exposes RGB order via getpalette(); convert explicitly for BGR payloads.
    bgr = [value for i in range(0, len(rgb), 3) for value in (rgb[i + 2], rgb[i + 1], rgb[i])]
    palette = bytes(bgr).ljust(PALETTE, b"\0")
    bmp_palette = b"".join(palette[i : i + 3] + b"\0" for i in range(0, PALETTE, 3))
    width, height = OVMF_SIZE  # 400 bytes per row already meets BMP's four-byte alignment.
    rows = b"".join(pixels[y * width : (y + 1) * width] for y in reversed(range(height)))
    paths["logo"].write_bytes(_BMP_HEADER + bmp_palette + rows)
    paths["pixels"].write_bytes(pixels)
    paths["palette"].write_bytes(palette)


def _check_ovmf(paths: dict[str, Path]) -> dict[str, bool]:
    """Compare the saved firmware payloads with the actual bitmap records."""
    bmp = paths["logo"].read_bytes()
    pixels = paths["pixels"].read_bytes()
    palette = paths["palette"].read_bytes()
    width = OVMF_SIZE[0]
    rows = [bmp[i : i + width] for i in range(_PIXOFF, len(bmp), width)]
    triplets = b"".join(bmp[i : i + 3] for i in range(54, _PIXOFF, 4))
    return {
        "bmp": len(bmp) == 49078 and bmp[:54] == _BMP_HEADER and not any(bmp[57:_PIXOFF:4]),
        "pixels": len(pixels) == PIXELS and pixels == b"".join(reversed(rows)),
        "palette": len(palette) == PALETTE and palette == triplets,
    }


def check_jpeg(path: str | Path) -> tuple[bool, list[str]]:
    """Check SeaBIOS JPEG markers, skipping metadata by length up to the first scan."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        return False, [str(exc)]
    if not data.startswith(b"\xff\xd8"):
        return False, ["Missing JPEG SOI"]
    if not data.endswith(b"\xff\xd9"):
        return False, ["Missing JPEG EOI"]

    pos = 2
    frame = b""
    while pos + 4 <= len(data) - 2:
        if data[pos] != 0xFF:
            return False, ["Invalid JPEG marker"]
        if data[pos + 1] == 0xFF:  # marker fill byte
            pos += 1
            continue
        marker, length = struct.unpack_from(">BH", data, pos + 1)
        end = pos + 2 + length
        if length < 2 or end > len(data) - 2:
            return False, ["Invalid JPEG segment length"]
        if marker == 0xDA:
            break
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if marker != 0xC0 or frame:
                return False, ["Expected a single baseline JPEG SOF0"]
            frame = data[pos + 4 : end]
        pos = end
    else:
        return False, ["Missing JPEG scan"]

    if len(frame) != 15 or frame[0] != 8 or frame[5] != 3:
        return False, ["Expected 8-bit SOF0 with three components"]
    height, width = struct.unpack_from(">HH", frame, 1)
    if (width, height) != SPLASH_SIZE:
        return False, [f"JPEG size {width}x{height}, expected 640x480"]
    if frame[7::3] != b"\x22\x11\x11":
        return False, ["Expected JPEG 4:2:0 sampling (22, 11, 11)"]
    return True, [f"SOF0 640x480, 3 components, 4:2:0, {len(data)} bytes"]


def build_assets(
    image_path: str | Path,
    output_dir: str | Path,
    *,
    stock_splash: str | Path | None = None,
    no_esc: bool = False,
    background: str = "#000000",
    dither: bool = False,
    colors: int = 256,
    jpeg_quality: int = 90,
    quiet: bool = False,
) -> AssetResult:
    """Generate both boot images, payloads and decoded previews; report actual color use."""
    if not no_esc and not stock_splash:
        raise AssetError("Stock splash required: pass --stock-splash or use --no-esc")
    if type(colors) is not int or not 2 <= colors <= 256:
        raise AssetError("Colors must be an integer from 2 to 256")
    if type(jpeg_quality) is not int or not 0 <= jpeg_quality <= 100:
        raise AssetError("JPEG quality must be an integer from 0 to 100")
    bg = parse_color(background)
    rgba = _decode(image_path, quiet, "RGBA")
    image = Image.new("RGB", rgba.size, bg)
    image.paste(rgba, mask=rgba)
    indexed = _quantize(_contain(image, OVMF_SIZE, bg), colors, dither)
    splash = _contain(image, SPLASH_SIZE, bg)
    if not no_esc and stock_splash:
        stock = _decode(stock_splash, quiet)
        if stock.size != SPLASH_SIZE:
            raise AssetError("Stock splash must be 640x480")
        splash.paste(stock.crop(ESC_BOX), ESC_BOX)

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "logo": out / "logo.bmp",
        "pixels": out / "fw_pixels.bin",
        "palette": out / "fw_palette.bin",
        "splash": out / "bootsplash.jpg",
        "preview_ovmf": out / "preview-ovmf.png",
        "preview_splash": out / "preview-splash.png",
    }
    _write_ovmf(indexed, paths)
    splash.save(
        paths["splash"], format="JPEG", quality=jpeg_quality, subsampling=2,
        progressive=False, optimize=False,
    )
    checks = _check_ovmf(paths)
    checks["jpeg"], messages = check_jpeg(paths["splash"])
    if not checks["jpeg"]:
        raise AssetError("; ".join(messages))
    if not all(checks.values()):
        raise AssetError("OVMF checks failed: " + ", ".join(k for k, ok in checks.items() if not ok))
    logo = _decode(paths["logo"], quiet)
    if logo.tobytes() != indexed.convert("RGB").tobytes():
        raise AssetError("Decoded BMP differs from the quantized image")
    logo.save(paths["preview_ovmf"])
    _decode(paths["splash"], quiet).save(paths["preview_splash"])
    return {
        "paths": paths,
        "settings": {
            "background": background,
            "dither": dither,
            "colors": colors,
            "jpeg_quality": jpeg_quality,
            "no_esc": no_esc,
        },
        "colors": len(set(indexed.tobytes())),
        "esc_preserved": not no_esc,
        "checks": checks,
    }
