# 图片与载荷规格

本文定义 `assets` 和 `package` 生成的 OVMF、SeaBIOS 文件格式。所有几何尺寸都是固定目标尺寸；源图会完整缩放到画布内，不会裁切。

## 输入图像处理

输入必须是 Pillow 可解码的 raster 图像，例如 PNG、JPEG、BMP 或 WebP。SVG 不是 raster 输入，请先转换成 PNG。EXIF orientation 会先应用。16/32-bit 灰度（含大小端 `I;16` 变体）与浮点灰度等高位深模式会先归一化到 8-bit 灰度再进入合成：8-bit 范围内的 `I` 值保持不变，16-bit 值按 65535 映射，浮点值和越界整数值按实际范围线性映射，不会因直接转换而截断为白色。动画输入只使用第一帧，并在非静默模式下发出 warning。透明通道会合成到 `--background` 指定的 RGB 颜色，默认 `#000000`。

处理后图像按比例 contain-fit 到目标画布并居中，较短方向留背景，不裁切。一个极端长宽比的图像仍会至少保留短边方向一个像素。

## OVMF 图像与固件载荷

### `logo.bmp`

画布为 400×120。BMP 是 8bpp indexed、BI_RGB、固定 256-entry palette；有效颜色数量可由 `--colors` 限制，未使用 palette entry 以零填充。

| 字段 | 值 |
| --- | --- |
| 文件偏移 | 0 |
| BMP file header | 14 bytes |
| `BITMAPINFOHEADER` | 40 bytes |
| 像素偏移 `bfOffBits` | 1078 (`14 + 40 + 256 × 4`) |
| 宽度 | 400 pixels |
| 高度 | 120 pixels，正值表示 bottom-up rows |
| planes | 1 |
| bits per pixel | 8 |
| compression | 0 (`BI_RGB`) |
| palette | 256 entries，每项 BGR0，共 1024 bytes |
| 像素区 | 48,000 bytes，bottom-up rows |
| 文件总长 | 49,078 bytes |

每行 400 bytes，已经满足 BMP 四字节行对齐。输出没有 alpha 通道。

### Firmware payload 文件

| 文件 | 内容 | 固定长度 |
| --- | --- | ---: |
| `fw_pixels.bin` | 400×120 个 palette index，top-down rows | 48,000 bytes |
| `fw_palette.bin` | 256 个 BGR triplet，不含 BMP 的第四个 padding byte | 768 bytes |

固件中的 HII 替换载荷是以下拼接，长度固定为 48,773 bytes：

```text
fw_pixels.bin + 00 01 00 00 03 + fw_palette.bin
48,000 bytes  + 5 bytes        + 768 bytes
```

中间 5 bytes 是 HII image block 的 END、palette 数量和 palette 长度字段。

### 颜色量化

`--colors` 接受 2 到 256，默认 256。调色板文件和 BMP 仍然固定包含 256 项；此选项限制量化图像实际可用的颜色数量。默认关闭抖动。传入 `--dither` 时使用 Floyd–Steinberg error diffusion。生成预览会从最终保存的 `logo.bmp` 解码，固件像素和预览因此对应最终文件。

## SeaBIOS splash

`bootsplash.jpg` 是 640×480、baseline JPEG，SOF0，8-bit、3 components，4:2:0 sampling，component sampling factors 为 `[0x22, 0x11, 0x11]`。默认质量为 90，`--jpeg-quality` 范围为 0 到 100。生成器明确关闭 progressive 和 optimize，因此不会生成 progressive JPEG。

### ESC prompt 区域

若提供 `--stock-splash`，源图必须恰为 640×480。生成图会从该图复制半开矩形 `(455, 443, 626, 470)`，覆盖新 splash 对应区域。正常 PVE 主机打包会尝试使用默认 stock splash。

`--no-esc` 跳过 prompt 区域复制，也会移除新 splash 中的 OS prompt artwork。若 `assets` 没有 `--stock-splash` 且没有 `--no-esc`，会报错。`package --no-esc` 且未找到默认 stock splash 时会生成图像，但 SeaBIOS splash 不会列入部署 targets；图像仍留在 package 中并打印 warning。

## 容量与边界

解压后的 FVMAIN 长度固定，替换的 HII payload 也固定为 48,773 bytes。压缩后的 FVMAIN LZMA stream 可能变大。patcher 只允许使用 enclosing firmware volume 中完全为 `0xFF` 的增长区域，并拒绝超过 FV 边界或覆盖非擦除字节的结果。因此不存在适用于所有固件和任意图像的容量保证。遇到容量错误时，可简化图像、关闭 `--dither` 或减少 `--colors`。

模块只替换唯一的 400×120、8-bit LogoDxe HII 图像。不会处理额外 logo、非该尺寸的 stock logo、alpha 输出或动画输出。

## 检查生成的 asset

生成后可直接检查 BMP 的长度和各字段；也可使用 `verify` 检查 firmware。`assets` 会读取最终写出的 BMP/JPEG 再验证格式，并从最终 BMP/JPEG 解码生成预览。单独 `assets` 的输出目录可复用为 patch 输入：

```bash
python3 boot_logo.py assets --image ./logo.png --stock-splash ./bootsplash.jpg --output ./assets
python3 boot_logo.py patch --input ./stock.fd --output ./patched.fd --assets ./assets
python3 boot_logo.py verify --input ./patched.fd --mode patched --assets-dir ./assets --reference ./stock.fd
```

`verify --mode stock` 只验证固件结构，不证明 vendor provenance。`verify --mode patched` 除 payload 精确匹配外，还会与 stock reference 比对解压和原始 FD 的允许差异范围。
