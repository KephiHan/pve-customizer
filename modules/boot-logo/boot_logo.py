#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["Pillow>=8.1"]
# ///
# How to run with Pillow installed: python boot_logo.py --help
from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tools import assets, package
from tools.firmware import FirmwareError
from tools.firmware_patch import patch_firmware
from tools.firmware_verify import verify_firmware
from tools.layout import LayoutError


def _image_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--image", type=Path, required=True, help="Input logo image")
    parser.add_argument("--output", type=Path, required=True, help="Output directory")
    parser.add_argument("--stock-splash", type=Path, help="Stock 640x480 bootsplash.jpg")
    parser.add_argument("--no-esc", action="store_true", help="Do not copy the stock ESC prompt")
    parser.add_argument("--background", default="#000000", help="RGB hex color (default: #000000)")
    parser.add_argument("--dither", action="store_true", help="Dither the indexed OVMF image")
    parser.add_argument("--colors", type=int, default=256, help="Palette size, 2-256 (default: 256)")
    parser.add_argument("--jpeg-quality", type=int, default=90, help="Splash quality, 0-100 (default: 90)")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build and verify PVE boot-logo customizations.")
    parser.add_argument("--version", action="version", version=package.TOOL_VERSION)
    commands = parser.add_subparsers(required=True)

    images = commands.add_parser("assets", help="Build images, previews and firmware payloads")
    _image_args(images)
    images.set_defaults(run=_assets)

    patch = commands.add_parser("patch", help="Patch one firmware image into a separate file")
    patch.add_argument("--input", type=Path, required=True, help="Original FD")
    patch.add_argument("--output", type=Path, required=True, help="Destination FD")
    patch.add_argument("--assets", type=Path, required=True, help="Directory containing the two payloads")
    patch.set_defaults(run=_patch)

    verify = commands.add_parser("verify", help="Check one or more stock or patched firmware files")
    verify.add_argument("--input", nargs="+", type=Path, required=True, metavar="FD")
    verify.add_argument("--mode", choices=("stock", "patched"), required=True)
    verify.add_argument("--assets-dir", type=Path, help="Payload directory (required for patched)")
    refs = verify.add_mutually_exclusive_group()
    refs.add_argument("--reference", type=Path, help="Stock FD for a single input")
    refs.add_argument("--reference-dir", type=Path, help="Flat directory of stock FDs matched by name")
    verify.add_argument("--report", type=Path, help="Write the complete verification report")
    verify.set_defaults(run=_verify)

    bundle = commands.add_parser("package", help="Build a verified, standalone PVE installer")
    _image_args(bundle)
    bundle.add_argument("--pve", type=int, choices=(7, 8, 9), help="PVE major (default: auto-detect)")
    bundle.add_argument("--firmware-dir", type=Path, help="Stock firmware directory")
    bundle.add_argument("--layout", choices=("installed", "flat"), default="installed")
    bundle.add_argument("--ovmf-only", action="store_true", help="Exclude SeaBIOS images and target")
    bundle.set_defaults(run=_package)

    for command in (images, patch, verify, bundle):
        command.add_argument("--quiet", action="store_true", help="Suppress normal console output")
    return parser


def _assets(args: argparse.Namespace) -> int:
    result = assets.build_assets(
        args.image, args.output, stock_splash=args.stock_splash, no_esc=args.no_esc,
        background=args.background, dither=args.dither, colors=args.colors,
        jpeg_quality=args.jpeg_quality, quiet=args.quiet,
    )
    if not args.quiet:
        print(f"Assets: {args.output} ({result['colors']} colors, ESC preserved: {result['esc_preserved']})")
    return 0


def _patch(args: argparse.Namespace) -> int:
    patch_firmware(args.input, args.output, args.assets, quiet=args.quiet)
    return 0


def _verify(args: argparse.Namespace) -> int:
    if args.reference and len(args.input) != 1:
        raise FirmwareError("--reference requires a single input; use --reference-dir for multiple FDs")
    if args.mode == "patched" and not (args.assets_dir and (args.reference or args.reference_dir)):
        raise FirmwareError("Patched mode requires --assets-dir and --reference or --reference-dir")

    lines: list[str] = []
    ok = True
    for path in args.input:
        reference = args.reference_dir / path.name if args.reference_dir else args.reference
        result = verify_firmware(
            path, mode=args.mode, assets_dir=args.assets_dir, reference=reference, quiet=True,
        )
        lines.extend(result.lines)
        ok = ok and result.ok
    lines.append("OVERALL: PASS" if ok else "OVERALL: FAIL")
    text = "\n".join(lines) + "\n"
    if not args.quiet:
        print(text, end="")
    if args.report:
        args.report.write_bytes(text.encode("utf-8"))
    return 0 if ok else 3


def _package(args: argparse.Namespace) -> int:
    result = package.build_package(
        args.image, args.output, pve_major=args.pve, firmware_dir=args.firmware_dir,
        layout=args.layout, stock_splash=args.stock_splash, ovmf_only=args.ovmf_only,
        no_esc=args.no_esc, background=args.background, dither=args.dither,
        colors=args.colors, jpeg_quality=args.jpeg_quality, quiet=args.quiet,
    )
    if not args.quiet:
        print(f"Verified PVE {result.pve_major} package: {result.output_dir}")
        print(f"Next: bash {shlex.quote(result.apply_script.as_posix())} --dry-run")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except (assets.AssetError, FirmwareError, LayoutError, package.PackageError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
