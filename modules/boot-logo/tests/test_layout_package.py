from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import layout, package


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


class LayoutTests(unittest.TestCase):
    def test_installed_files_and_aliases_by_major(self) -> None:
        common = ("OVMF_CODE_4M.fd", "OVMF_CODE_4M.secboot.fd")
        legacy = {"OVMF_CODE.fd": "legacy/OVMF_CODE.fd", "OVMF_CODE.secboot.fd": "legacy/OVMF_CODE.secboot.fd"}
        cvm = {
            "OVMF_CVM_CODE_4M.fd": "OVMF_SEV_CODE_4M.fd",
            "OVMF_CVM_4M.fd": "OVMF_SEV_4M.fd",
            "OVMF_CVM_VARS_4M.fd": "OVMF_SEV_VARS_4M.fd",
        }
        for major, count, files, aliases in (
            (7, 4, (*common, *legacy), {}),
            (8, 6, (*common, "OVMF_CVM_CODE_4M.fd", "OVMF_CVM_4M.fd", *legacy.values()), legacy),
            (9, 7, (*common, "OVMF_SEV_CODE_4M.fd", "OVMF_SEV_4M.fd", "OVMF_TDX_4M.ms.fd",
                    *legacy.values()), {**legacy, **cvm}),
        ):
            with self.subTest(major=major):
                profile = layout.get_profile(major)
                self.assertEqual((profile.major, len(profile.firmware)), (major, count))
                self.assertEqual(profile.firmware, files)
                self.assertEqual(profile.symlinks, aliases)
        with self.assertRaises(layout.LayoutError):
            layout.get_profile(6)

    def test_posix_host_paths(self) -> None:
        self.assertEqual(layout.edk2_target_path("legacy/OVMF_CODE.fd"),
                         "/usr/share/pve-edk2-firmware/legacy/OVMF_CODE.fd")
        self.assertEqual(layout.SPLASH_TARGET, "/usr/share/qemu-server/bootsplash.jpg")
        for path in ("../other", "/other", "legacy/../other"):
            with self.subTest(path=path), self.assertRaises(layout.LayoutError):
                layout.edk2_target_path(path)

    def test_discovery_preserves_installed_names_in_both_layouts(self) -> None:
        profile = layout.get_profile(8)
        with TemporaryDirectory() as temp:
            for mode in ("flat", "installed"):
                root = Path(temp) / mode
                expected = []
                for rel in profile.firmware:
                    path = root / (rel.split("/")[-1] if mode == "flat" else rel)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
                    expected.append((rel, path))
                self.assertEqual(layout.discover_stock_firmware(profile, root, mode), expected)
            with self.assertRaises(layout.LayoutError) as error:
                layout.discover_stock_firmware(profile, Path(temp) / "flat")
            for name in ("OVMF_CODE.fd", "OVMF_CODE.secboot.fd"):
                self.assertIn(name, str(error.exception))
            with self.assertRaises(layout.LayoutError):
                layout.discover_stock_firmware(profile, root, "automatic")

    def test_detection_uses_first_version_line_or_falls_back(self) -> None:
        version = subprocess.CompletedProcess([], 0, "pve-manager/8.4.1/build\nother\n")
        invalid = subprocess.CompletedProcess([], 0, "unknown\npve-manager/7.2\n")
        dpkg = subprocess.CompletedProcess([], 0, "9.2.1-1")
        for replies, expected in (([version, dpkg], 8), ([invalid, dpkg], 9),
                                  ([FileNotFoundError(), dpkg], 9), ([OSError(), OSError()], None)):
            with self.subTest(replies=replies), patch.object(subprocess, "run", side_effect=replies):
                self.assertEqual(layout.detect_pve_major(), expected)


class PackageTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.image = self.root / "local-input.png"
        Image.new("RGB", (100, 50), (27, 143, 206)).save(self.image)
        self.out = self.root / "package with spaces"

    def test_refuse_conflicting_or_unknown_host_version(self) -> None:
        with patch.object(package, "detect_pve_major", return_value=8), \
                self.assertRaisesRegex(package.PackageError, "conflicts"):
            package.build_package(self.image, self.out, pve_major=9)
        with patch.object(package, "detect_pve_major", return_value=None), \
                self.assertRaisesRegex(package.PackageError, "--pve"):
            package.build_package(self.image, self.out)

    def test_nonempty_output_is_preserved(self) -> None:
        self.out.mkdir()
        marker = self.out / "keep"
        marker.write_bytes(b"original")
        with patch.object(package, "detect_pve_major", return_value=7), \
                self.assertRaisesRegex(package.PackageError, "empty"):
            package.build_package(self.image, self.out, firmware_dir=self.root, ovmf_only=True)
        self.assertEqual(marker.read_bytes(), b"original")

    def test_invalid_stock_does_not_publish_partial_package(self) -> None:
        for name in layout.get_profile(7).firmware:
            (self.root / name).write_bytes(b"invalid")
        self.out.mkdir()
        with patch.object(package, "detect_pve_major", return_value=7), \
                self.assertRaisesRegex(package.PackageError, "stock.*FAIL"):
            package.build_package(self.image, self.out, firmware_dir=self.root, ovmf_only=True)
        self.assertEqual(list(self.out.iterdir()), [])

    def _check_package(self, major: int, ovmf_only: bool = False) -> None:
        variable = f"BOOT_LOGO_FIXTURE_PVE{major}"
        stock = os.environ.get(variable)
        splash = os.environ.get("BOOT_LOGO_FIXTURE_SPLASH")
        if not stock or (not splash and not ovmf_only):
            self.skipTest(f"Set {variable} to a flat FD directory and BOOT_LOGO_FIXTURE_SPLASH to a stock JPEG")
        profile = layout.get_profile(major)
        with patch.object(package, "detect_pve_major", return_value=None):
            result = package.build_package(
                self.image, self.out, pve_major=major, firmware_dir=stock, layout="flat",
                stock_splash=splash, ovmf_only=ovmf_only, colors=16, quiet=True,
            )
        self.assertEqual((result.output_dir, result.pve_major), (self.out, major))
        expected = {
            "apply.sh", "manifest.json", "verify-report.txt", "images/logo.bmp", "images/preview-ovmf.png",
            "payload/fw_pixels.bin", "payload/fw_palette.bin",
        }
        firmware = [f"pve{major}-firmware/{rel}" for rel in profile.firmware]
        expected.update(firmware)
        if not ovmf_only:
            expected.update(("images/bootsplash.jpg", "images/preview-splash.png"))
        actual = {p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(actual, expected | {"MANIFEST.sha256"})
        checksums = (self.out / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
        self.assertEqual(checksums, [f"{digest(self.out / rel)}  {rel}" for rel in sorted(expected)])

        raw = result.manifest.read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertEqual((data["schema"], data["tool"], data["tool_version"]), (1, "pve-customizer/boot-logo", "1.0.0"))
        self.assertEqual(datetime.fromisoformat(data["generated_at"]).utcoffset(), timedelta(0))
        self.assertEqual((data["pve_major"], data["aliases"]), (major, profile.symlinks))
        self.assertIs(data["splash_included"], not ovmf_only)
        self.assertEqual(data["settings"]["colors"], 16)
        targets = [{
            "kind": "firmware", "target": layout.edk2_target_path(rel), "source": src,
            "backup_rel": f"edk2/{rel}", "base_sha256": digest(Path(stock) / Path(rel).name),
            "new_sha256": digest(self.out / src),
        } for rel, src in zip(profile.firmware, firmware)]
        if not ovmf_only and splash:
            targets.append({
                "kind": "splash", "target": layout.SPLASH_TARGET, "source": "images/bootsplash.jpg",
                "backup_rel": "qemu-server/bootsplash.jpg", "base_sha256": digest(Path(splash)),
                "new_sha256": digest(self.out / "images/bootsplash.jpg"),
            })
        self.assertEqual(data["targets"], targets)
        report = result.verify_report.read_text(encoding="utf-8")
        self.assertTrue(report.endswith("OVERALL: PASS\n"))
        for rel in profile.firmware:
            for mode in ("stock", "patched"):
                self.assertIn(f"{Path(rel).name} ({mode})", report)
        script = result.apply_script.read_text(encoding="utf-8")
        self.assertIn(f"EXPECTED_MAJOR={major}\n", script)
        for text in (raw, report, script):
            self.assertNotIn(self.root.name, text)
            self.assertNotIn(self.image.name, text)
            self.assertNotIn(Path(stock).resolve().name, text)
            self.assertNotRegex(text, r"[A-Za-z]:[\\/]")
        self.assertNotRegex(raw, r'"/(?!usr/share/(?:pve-edk2-firmware|qemu-server)/)')
        self.assertNotIn(b"\r", result.apply_script.read_bytes())
        bash = shutil.which("bash")
        if bash:
            subprocess.run([bash, "-n", "apply.sh"], cwd=self.out, check=True, timeout=15)

    def test_pve7(self) -> None:
        self._check_package(7)

    def test_pve8(self) -> None:
        self._check_package(8)

    def test_pve9(self) -> None:
        self._check_package(9)

    def test_ovmf_only_excludes_splash_images_and_target(self) -> None:
        self._check_package(7, ovmf_only=True)

    def test_package_accepts_already_matching_firmware(self) -> None:
        stock = os.environ.get("BOOT_LOGO_FIXTURE_PVE7")
        if not stock:
            self.skipTest("Set BOOT_LOGO_FIXTURE_PVE7 to a flat FD directory")
        from tools import assets
        from tools.firmware_patch import patch_firmware

        assets_dir = self.root / "matching-assets"
        assets.build_assets(self.image, assets_dir, no_esc=True, colors=16, quiet=True)
        mixed = self.root / "mixed-stock"
        shutil.copytree(stock, mixed)
        patch_firmware(Path(stock) / "OVMF_CODE_4M.fd", mixed / "OVMF_CODE_4M.fd", assets_dir, quiet=True)
        out = self.root / "mixed-package"
        with patch.object(package, "detect_pve_major", return_value=None):
            result = package.build_package(
                self.image, out, pve_major=7, firmware_dir=mixed, layout="flat",
                ovmf_only=True, colors=16, quiet=True,
            )
        data = json.loads(result.manifest.read_text(encoding="utf-8"))
        target = next(t for t in data["targets"] if t["target"].endswith("/OVMF_CODE_4M.fd"))
        self.assertEqual(target["base_sha256"], target["new_sha256"])
        self.assertIn(
            "OVMF_CODE_4M.fd: already matches requested logo",
            result.verify_report.read_text(encoding="utf-8"),
        )
