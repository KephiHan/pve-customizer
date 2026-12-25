from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import assets


class AssetTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "assets"
        self.source = self.root / "input.png"
        image = Image.new("RGBA", (24, 120), (255, 0, 0, 0))
        image.paste((210, 120, 50, 128), (0, 40, 24, 80))
        image.paste((24, 170, 82, 255), (0, 80, 24, 120))
        image.save(self.source)

    def test_rgba_composites_over_background_and_centers_on_both_canvases(self) -> None:
        assets.build_assets(self.source, self.out, no_esc=True, background="#123456")

        with Image.open(self.out / "logo.bmp") as bmp:
            rgb = bmp.convert("RGB")
            for point in ((200, 20), (187, 100), (212, 100)):
                self.assertEqual(rgb.getpixel(point), (18, 52, 86))
            self.assertEqual(rgb.getpixel((200, 60)), (114, 86, 68))
            for x in (188, 211):
                self.assertEqual(rgb.getpixel((x, 100)), (24, 170, 82))
        with Image.open(self.out / "bootsplash.jpg") as splash:
            for point, expected in (
                ((320, 80), (18, 52, 86)), ((320, 240), (114, 86, 68)),
                ((264, 400), (18, 52, 86)), ((376, 400), (18, 52, 86)),
                ((280, 400), (24, 170, 82)), ((360, 400), (24, 170, 82)),
            ):
                with self.subTest(point=point):
                    self.assert_rgb_near(splash.crop((*point, point[0] + 1, point[1] + 1)), expected)

    def assert_rgb_near(self, image: Image.Image, expected: tuple[int, int, int]) -> None:
        for channel, value in zip(image.getextrema(), expected):
            low, high = channel
            self.assertAlmostEqual(low, value, delta=5)
            self.assertAlmostEqual(high, value, delta=5)

    def test_wide_and_single_row_images_are_contained_without_cropping(self) -> None:
        source = self.root / "wide.bmp"
        for size, bounds in (((900, 90), (0, 40, 400, 80)), ((4000, 1), (0, 59, 400, 60))):
            with self.subTest(size=size):
                Image.new("L", size, 220).save(source)
                assets.build_assets(source, self.out, no_esc=True)
                with Image.open(self.out / "preview-ovmf.png") as preview:
                    self.assertEqual(preview.getbbox(), bounds)

    def test_jpeg_exif_rotation_precedes_fitting(self) -> None:
        source = self.root / "rotated.jpg"
        image = Image.new("RGB", (120, 24))
        image.paste((240, 240, 240), (0, 0, 56, 24))
        exif = Image.Exif()
        exif[274] = 6
        image.save(source, exif=exif)

        assets.build_assets(source, self.out, no_esc=True)

        with Image.open(self.out / "preview-ovmf.png") as preview:
            self.assertEqual(preview.getbbox(), (188, 0, 212, 56))

    def test_animation_uses_first_frame_and_warns_unless_quiet(self) -> None:
        source = self.root / "sequence.gif"
        first = Image.new("RGB", (32, 32), (200, 50, 40))
        second = Image.new("RGB", first.size, (60, 100, 180))
        first.save(source, save_all=True, append_images=[second], duration=100)

        with self.assertWarnsRegex(UserWarning, "first frame"):
            assets.build_assets(source, self.out, no_esc=True)
        with Image.open(self.out / "preview-ovmf.png") as preview:
            self.assertEqual(preview.getpixel((200, 60)), (200, 50, 40))
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            assets.build_assets(source, self.out, no_esc=True, quiet=True)

    def test_animated_png_uses_first_animation_frame_not_the_poster(self) -> None:
        poster = Image.new("RGB", (20, 20), (50, 180, 50))
        first = Image.new("RGB", poster.size, (220, 70, 60))
        second = Image.new("RGB", poster.size, (50, 120, 230))
        poster.save(self.source, save_all=True, default_image=True, append_images=[first, second])

        assets.build_assets(self.source, self.out, no_esc=True, quiet=True)

        with Image.open(self.out / "preview-ovmf.png") as preview:
            self.assertEqual(preview.getpixel((200, 60)), (220, 70, 60))

    def test_bmp_header_bottom_up_rows_and_firmware_bgr_palette(self) -> None:
        result = assets.build_assets(self.source, self.out, no_esc=True, colors=3)

        bmp = (self.out / "logo.bmp").read_bytes()
        pixels = (self.out / "fw_pixels.bin").read_bytes()
        palette = (self.out / "fw_palette.bin").read_bytes()
        self.assertEqual((len(bmp), len(pixels), len(palette)), (49078, 48000, 768))
        self.assertEqual(struct.unpack("<2sIHHI", bmp[:14]), (b"BM", 49078, 0, 0, 1078))
        self.assertEqual(
            struct.unpack("<IiiHHIIiiII", bmp[14:54]),
            (40, 400, 120, 1, 8, 0, 48000, 2835, 2835, 256, 0),
        )
        rows = [row for (row,) in struct.iter_unpack("400s", bmp[1078:])]
        self.assertEqual(pixels, b"".join(rows[::-1]))
        self.assertEqual(palette, b"".join(bgr for (bgr,) in struct.iter_unpack("3sx", bmp[54:1078])))
        self.assertEqual(bmp[57:1078:4], bytes(256))
        self.assertEqual(palette[9:], bytes(768 - 9))
        offset = 3 * pixels[100 * 400 + 200]
        self.assertEqual(palette[offset : offset + 3], bytes((82, 170, 24)))
        self.assertEqual(result["colors"], 3)

    def test_high_bit_depth_grayscale_is_scaled_not_clipped(self) -> None:
        bands = (0, 12000, 30000, 48000, 65535)
        source = self.root / "gray16.png"
        image = Image.new("I;16", (400, 120))
        image.putdata([value for value in bands for _ in range(80)] * 120)
        image.save(source)

        assets.build_assets(source, self.out, no_esc=True)

        with Image.open(self.out / "preview-ovmf.png") as preview:
            rgb = preview.convert("RGB")
            samples = [rgb.getpixel((x, 60)) for x in (40, 120, 200, 280, 360)]
        grays = [channel[0] for channel in samples]
        self.assertTrue(all(r == g == b for r, g, b in samples))
        self.assertEqual(len(set(grays)), len(bands))
        self.assertEqual(grays, sorted(grays))
        self.assertLess(grays[0], 20)
        self.assertGreater(grays[-1], 235)

    def test_tiff_high_depth_and_float_modes_are_normalized(self) -> None:
        cases = (
            ("I;16B", [0, 12000, 30000, 48000, 65535]),
            ("F", [0.0, 2000.0, 10000.0, 40000.0, 65535.0]),
            ("I", [10, 80, 160, 240, 250]),
        )
        for mode, bands in cases:
            with self.subTest(mode=mode):
                source = self.root / f"bands-{mode.replace(';', '_')}.tiff"
                image = Image.new(mode, (500, 120))
                image.putdata([value for value in bands for _ in range(100)] * 120)
                image.save(source)

                assets.build_assets(source, self.out, no_esc=True)

                with Image.open(self.out / "preview-ovmf.png") as preview:
                    rgb = preview.convert("RGB")
                    samples = [rgb.getpixel((x, 60)) for x in (40, 120, 200, 280, 360)]
                grays = [channel[0] for channel in samples]
                self.assertTrue(all(r == g == b for r, g, b in samples))
                self.assertEqual(len(set(grays)), len(bands))
                self.assertEqual(grays, sorted(grays))
                self.assertLess(grays[0], 20)
                self.assertGreater(grays[-1], 235)

    def test_dither_diffuses_error_within_the_requested_palette(self) -> None:
        Image.linear_gradient("L").resize((400, 120)).save(self.source)
        for dither, expected_row_colors in ((False, 1), (True, 2)):
            with self.subTest(dither=dither):
                assets.build_assets(self.source, self.out, no_esc=True, colors=2, dither=dither)
                pixels = (self.out / "fw_pixels.bin").read_bytes()
                self.assertEqual(set(pixels), {0, 1})
                self.assertEqual(len(set(pixels[60 * 400 : 61 * 400])), expected_row_colors)

    def test_previews_match_decoded_files_after_lossy_encoding(self) -> None:
        Image.linear_gradient("L").convert("RGB").save(self.source)
        result = assets.build_assets(self.source, self.out, no_esc=True, colors=2, jpeg_quality=35)

        for original, preview in (("logo.bmp", "preview-ovmf.png"), ("bootsplash.jpg", "preview-splash.png")):
            with self.subTest(preview=preview), Image.open(self.out / original) as encoded:
                with Image.open(self.out / preview) as png:
                    self.assertEqual((png.format, png.mode, png.size), ("PNG", "RGB", encoded.size))
                    self.assertEqual(png.tobytes(), encoded.convert("RGB").tobytes())
        self.assertEqual(result["settings"]["jpeg_quality"], 35)
        self.assertEqual(set(result["paths"].values()), set(self.out.iterdir()))

    def test_splash_is_baseline_640x480_three_component_420_jpeg(self) -> None:
        assets.build_assets(self.source, self.out, no_esc=True)

        path = self.out / "bootsplash.jpg"
        data = path.read_bytes()
        self.assertEqual((data[:2], data[-2:]), (b"\xff\xd8", b"\xff\xd9"))
        sof = data.index(b"\xff\xc0")
        self.assertEqual(struct.unpack_from(">HBHHB", data, sof + 2), (17, 8, 480, 640, 3))
        self.assertEqual(data[sof + 11 : sof + 18 : 3], b"\x22\x11\x11")
        ok, messages = assets.check_jpeg(path)
        self.assertTrue(ok, messages)

    def test_check_jpeg_rejects_wrong_frame_or_malformed_markers(self) -> None:
        path = self.root / "other.jpg"
        for mode, size, sampling, progressive in (
            ("RGB", (640, 480), 2, True), ("RGB", (640, 480), 0, False),
            ("RGB", (480, 640), 2, False), ("L", (640, 480), 2, False),
        ):
            with self.subTest(mode=mode, size=size, sampling=sampling, progressive=progressive):
                Image.new(mode, size).save(path, subsampling=sampling, progressive=progressive)
                self.assertFalse(assets.check_jpeg(path)[0])
        Image.new("RGB", (640, 480)).save(path, subsampling=2)
        valid = path.read_bytes()
        for bad in (valid[2:], valid[:-2], b"\xff\xd8\xff\xc0\xff\xff\xff\xd9"):
            path.write_bytes(bad)
            ok, messages = assets.check_jpeg(path)
            self.assertFalse(ok)
            self.assertTrue(messages)

    def test_stock_hint_is_preserved_only_in_esc_box_unless_disabled(self) -> None:
        stock = self.root / "stock.png"
        target = (68, 154, 236)
        image = Image.new("RGB", (640, 480), (190, 120, 90))
        image.paste(target, (455, 443, 626, 470))
        image.save(stock)

        for skip in (False, True):
            with self.subTest(no_esc=skip):
                result = assets.build_assets(self.source, self.out, stock_splash=stock, no_esc=skip)
                self.assertEqual(result["esc_preserved"], not skip)
                with Image.open(self.out / "bootsplash.jpg") as splash:
                    corner = splash.crop((400, 400, 640, 480)).convert("L")
                    bounds = corner.point(lambda value: 255 if value > 70 else 0).getbbox()
                    self.assertEqual(bounds, None if skip else (55, 43, 226, 70))
                    interior = splash.crop((464, 450, 616, 462))
                    self.assert_rgb_near(interior, (0, 0, 0) if skip else target)

    def test_missing_stock_requires_explicit_opt_out(self) -> None:
        with self.assertRaisesRegex(assets.AssetError, "--stock-splash.*--no-esc"):
            assets.build_assets(self.source, self.out)

    def test_wrong_stock_size_is_rejected(self) -> None:
        with self.assertRaisesRegex(assets.AssetError, "640x480"):
            assets.build_assets(self.source, self.out, stock_splash=self.source)

    def test_malformed_input_is_an_asset_error(self) -> None:
        self.source.write_bytes(b"not an image")
        with self.assertRaises(assets.AssetError):
            assets.build_assets(self.source, self.out, no_esc=True)

    def test_background_requires_six_hex_digits(self) -> None:
        self.assertEqual(assets.parse_color("ab12EF"), (171, 18, 239))
        for invalid in ("#abc", "#00000000", "gg0000", "0x1234", "##112233"):
            with self.subTest(invalid=invalid), self.assertRaises(assets.AssetError):
                assets.parse_color(invalid)

    def test_invalid_palette_size_is_rejected(self) -> None:
        for colors in (1, 257):
            with self.subTest(colors=colors), self.assertRaises(assets.AssetError):
                assets.build_assets(self.source, self.out, no_esc=True, colors=colors)
