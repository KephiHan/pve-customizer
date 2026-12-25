from __future__ import annotations

import shlex
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Final, TypedDict

from .layout import EDK2_ROOT, QEMU_SERVER_ROOT, LayoutError

_TEMPLATE: Final = Path(__file__).resolve().parents[1] / "templates" / "apply.sh.in"


class InstallTarget(TypedDict):
    target: str
    source: str
    base_sha256: str
    new_sha256: str
    backup_rel: str


def _host_path(target: str) -> str:
    for root, variable in ((EDK2_ROOT, "EDK2"), (QEMU_SERVER_ROOT, "QSRV")):
        if target.startswith(root + "/"):
            rel = target[len(root) + 1:]
            if all(part not in ("", ".", "..") for part in rel.split("/")):
                return f'"${variable}/"{shlex.quote(rel)}'
    raise LayoutError(f"Invalid deployment target: {target!r}")


def render_apply_script(
    targets: Sequence[InstallTarget], alias_pairs: Iterable[tuple[str, str]], pve_major: int,
) -> str:
    """Embed shell-quoted data, never build paths or a runtime dependency on the manifest."""
    paths = " ".join(_host_path(item["target"]) for item in targets)
    arrays = {
        "SOURCES": [item["source"] for item in targets],
        "BASE_HASHES": [item["base_sha256"] for item in targets],
        "NEW_HASHES": [item["new_sha256"] for item in targets],
        "BACKUP_RELS": [item["backup_rel"] for item in targets],
        "ALIAS_PAIRS": [f"{name}:{dest}" for name, dest in alias_pairs],
    }
    data = [f"EXPECTED_MAJOR={pve_major:d}", f"TARGETS=({paths})"]
    data.extend(f"{name}=({shlex.join(values)})" for name, values in arrays.items())
    return _TEMPLATE.read_text(encoding="utf-8").replace("@PACKAGE_DATA@", "\n".join(data))
