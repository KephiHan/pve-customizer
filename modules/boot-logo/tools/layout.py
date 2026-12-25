"""PVE firmware deployment paths, independent of the build machine's OS."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

EDK2_ROOT: Final = "/usr/share/pve-edk2-firmware"
QEMU_SERVER_ROOT: Final = "/usr/share/qemu-server"
SPLASH_TARGET: Final = f"{QEMU_SERVER_ROOT}/bootsplash.jpg"


class LayoutError(Exception):
    """The requested PVE layout is unsupported or incomplete."""


@dataclass(frozen=True)
class PveProfile:
    major: int
    firmware: tuple[str, ...]
    symlinks: dict[str, str]


_CODE_4M: Final = ("OVMF_CODE_4M.fd", "OVMF_CODE_4M.secboot.fd")
_CODE: Final = ("OVMF_CODE.fd", "OVMF_CODE.secboot.fd")
_LEGACY: Final = {name: f"legacy/{name}" for name in _CODE}
_FIRMWARE: Final = {
    7: (*_CODE_4M, *_CODE),
    8: (*_CODE_4M, "OVMF_CVM_CODE_4M.fd", "OVMF_CVM_4M.fd", *_LEGACY.values()),
    9: (*_CODE_4M, "OVMF_SEV_CODE_4M.fd", "OVMF_SEV_4M.fd", "OVMF_TDX_4M.ms.fd", *_LEGACY.values()),
}


def get_profile(major: int) -> PveProfile:
    """Return real files in deployment order, with aliases kept separate."""
    if major not in _FIRMWARE:
        raise LayoutError(f"Unsupported PVE major: {major} (expected 7, 8 or 9)")
    aliases = _LEGACY.copy() if major >= 8 else {}
    if major == 9:
        aliases.update({
            "OVMF_CVM_CODE_4M.fd": "OVMF_SEV_CODE_4M.fd",
            "OVMF_CVM_4M.fd": "OVMF_SEV_4M.fd",
            "OVMF_CVM_VARS_4M.fd": "OVMF_SEV_VARS_4M.fd",
        })
    return PveProfile(major, _FIRMWARE[major], aliases)


def detect_pve_major() -> int | None:
    """Prefer the running manager version; tolerate an offline build host."""
    for command, prefix in (
        (["pveversion"], r"pve-manager/"),
        (["dpkg-query", "-W", "-f=${Version}", "pve-manager"], r"(?:[0-9]+:)?"),
    ):
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, errors="replace", timeout=10, check=True,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        match = re.match(prefix + r"([0-9]+)(?:[./-]|$)", result.stdout.partition("\n")[0])
        if match:
            return int(match[1])
    return None


def edk2_target_path(relpath: str) -> str:
    """Produce a POSIX host target even when building on Windows."""
    if "\\" in relpath or any(part in ("", ".", "..") for part in relpath.split("/")):
        raise LayoutError(f"Invalid firmware path: {relpath!r}")
    return f"{EDK2_ROOT}/{relpath}"


def discover_stock_firmware(
    profile: PveProfile, firmware_dir: str | Path, layout: str = "installed",
) -> list[tuple[str, Path]]:
    """Pair installed relative paths with the stock files used as references."""
    if layout not in ("installed", "flat"):
        raise LayoutError(f"Unknown firmware layout: {layout!r}")
    root = Path(firmware_dir)
    files = [
        (rel, root / (Path(rel).name if layout == "flat" else rel))
        for rel in profile.firmware
    ]
    missing = [str(path) for _, path in files if not path.is_file()]
    if missing:
        raise LayoutError("Missing stock firmware: " + ", ".join(missing))
    return files
