from __future__ import annotations

import json
import shutil
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final, Literal

from . import assets
from .deploy import InstallTarget, render_apply_script
from .firmware import FirmwareError
from .firmware_patch import patch_firmware
from .firmware_verify import VerifyResult, verify_firmware
from .layout import (
    EDK2_ROOT, SPLASH_TARGET, LayoutError, detect_pve_major, discover_stock_firmware,
    edk2_target_path, get_profile,
)

TOOL_VERSION: Final = "1.0.0"


class PackageError(Exception):
    """There is no safe, verified package for the requested inputs."""


@dataclass(frozen=True)
class PackageResult:
    output_dir: Path
    pve_major: int
    manifest: Path
    verify_report: Path
    apply_script: Path


class PackageTarget(InstallTarget):
    kind: Literal["firmware", "splash"]


def _major(requested: int | None) -> int:
    detected = detect_pve_major()
    if requested is None:
        if detected is None:
            raise PackageError("Cannot detect PVE major; specify --pve")
        return detected
    if detected is not None and detected != requested:
        raise PackageError(f"Requested PVE {requested} conflicts with detected PVE {detected}")
    return requested


def _splash(stock: str | Path | None, no_esc: bool) -> Path | None:
    path = Path(stock) if stock is not None else Path(SPLASH_TARGET)
    if path.is_file():
        return path
    if stock is not None:
        raise PackageError(f"Stock splash not found: {path}")
    if no_esc:
        return None
    raise PackageError("Stock splash required: use --stock-splash, --no-esc or --ovmf-only")


def _verified(result: VerifyResult) -> list[str]:
    if not result.ok:
        raise PackageError(f"{result.path.name} ({result.mode}): {result.lines[-1]}")
    return result.lines


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _write_checksums(root: Path) -> None:
    files = sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    lines = (f"{_digest(root / rel)}  {rel}\n" for rel in files)
    (root / "MANIFEST.sha256").write_bytes("".join(lines).encode("utf-8"))


def build_package(
    image_path: str | Path,
    output_dir: str | Path,
    *,
    pve_major: int | None = None,
    firmware_dir: str | Path | None = None,
    layout: str = "installed",
    stock_splash: str | Path | None = None,
    ovmf_only: bool = False,
    no_esc: bool = False,
    background: str = "#000000",
    dither: bool = False,
    colors: int = 256,
    jpeg_quality: int = 90,
    quiet: bool = False,
) -> PackageResult:
    """Verify both sides of every patch before publishing a self-contained package."""
    major = _major(pve_major)
    firmware = Path(firmware_dir) if firmware_dir is not None else Path(EDK2_ROOT)
    if not firmware.is_dir():
        raise PackageError(f"Firmware directory not found: {firmware}")
    out = Path(output_dir)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise PackageError(f"Output must be a new or empty directory: {out}")
    splash = None if ovmf_only else _splash(stock_splash, no_esc)
    try:
        profile = get_profile(major)
        sources = discover_stock_firmware(profile, firmware, layout)
        out.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out) as temp:
            asset_dir = Path(temp) / "assets"
            built = assets.build_assets(
                image_path, asset_dir, stock_splash=splash, no_esc=no_esc or splash is None,
                background=background, dither=dither, colors=colors,
                jpeg_quality=jpeg_quality, quiet=quiet,
            )
            root = Path(temp) / "package"
            (root / "images").mkdir(parents=True)
            (root / "payload").mkdir()
            for key, path in built["paths"].items():
                if ovmf_only and key in ("splash", "preview_splash"):
                    continue
                folder = "payload" if key in ("pixels", "palette") else "images"
                shutil.copyfile(path, root / folder / path.name)

            targets: list[PackageTarget] = []
            report: list[str] = []
            for rel, stock in sources:
                source = f"pve{major}-firmware/{rel}"
                report.extend(_verified(verify_firmware(stock, mode="stock", quiet=True)))
                patch = patch_firmware(stock, root / source, asset_dir, quiet=quiet)
                if patch.changed:
                    report.extend(_verified(verify_firmware(
                        patch.output, mode="patched", assets_dir=asset_dir, reference=stock, quiet=True,
                    )))
                else:
                    if (root / source).read_bytes() != stock.read_bytes() or patch.old_sha256 != patch.new_sha256:
                        raise PackageError(f"{Path(rel).name}: no-op patch changed package bytes")
                    report.append(f"[PASS] {Path(rel).name}: already matches requested logo (unchanged copy)")
                targets.append({
                    "kind": "firmware", "target": edk2_target_path(rel), "source": source,
                    "base_sha256": patch.old_sha256, "new_sha256": patch.new_sha256,
                    "backup_rel": f"edk2/{rel}",
                })
            if splash is not None:
                source = "images/bootsplash.jpg"
                targets.append({
                    "kind": "splash", "target": SPLASH_TARGET, "source": source,
                    "base_sha256": _digest(splash), "new_sha256": _digest(root / source),
                    "backup_rel": "qemu-server/bootsplash.jpg",
                })
                report.append("[PASS] bootsplash.jpg: baseline JPEG 640x480, 4:2:0")
            elif not ovmf_only and not quiet:
                print("WARN: No stock splash hash; bootsplash.jpg is not an install target.")

            script = render_apply_script(targets, profile.symlinks.items(), major)
            (root / "apply.sh").write_bytes(script.encode("utf-8"))
            try:
                (root / "apply.sh").chmod(0o755)
            except OSError as exc:
                warnings.warn(f"Cannot set apply.sh executable: {exc}; use bash apply.sh", stacklevel=2)
            manifest = {
                "schema": 1, "tool": "pve-customizer/boot-logo", "tool_version": TOOL_VERSION,
                "pve_major": major, "generated_at": datetime.now(timezone.utc).isoformat(),
                "targets": targets, "aliases": profile.symlinks, "splash_included": splash is not None,
                "settings": built["settings"],
            }
            (root / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
            report.append("OVERALL: PASS")
            (root / "verify-report.txt").write_bytes(("\n".join(report) + "\n").encode("utf-8"))
            _write_checksums(root)
            for item in root.iterdir():
                item.rename(out / item.name)
    except (assets.AssetError, FirmwareError, LayoutError) as exc:
        raise PackageError(str(exc)) from exc
    return PackageResult(out, major, out / "manifest.json", out / "verify-report.txt", out / "apply.sh")
