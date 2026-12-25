# PVE 启动画面定制

本模块根据你提供的图片生成 OVMF 固件 LogoDxe 图像和 SeaBIOS 启动画面，并构建经过结构验证的独立安装包。安装脚本会在替换前检查 PVE 主版本、目标文件和 SHA-256；每个目标文件单独原子替换，并保留可执行的回滚脚本。

模块只处理受支持的启动图像载荷，不包含或分发固件二进制。固件文件必须来自目标 PVE 系统或你提供的离线 stock firmware 目录。

## 特性

- OVMF 使用固定的 400×120、8-bit indexed BMP 载荷。
- SeaBIOS 使用 640×480 baseline JPEG，可保留 stock ESC prompt 图案。
- 支持 PVE 7、8、9 对应的固件目标和 symlink alias 检查。
- 构建包时会验证 stock 固件、补丁结果和部署文件哈希。
- 安装支持 `--dry-run`，并在实际替换前创建备份及 `RESTORE.sh`。

## 快速开始

### 在 PVE 主机上构建并部署

需要 Python 3.9 或更新版本，以及 Pillow 8.1 或更新版本（Debian/PVE 的 `python3-pil` 即可满足；本次离线验证使用 Pillow 12.3）。Debian/PVE 可通过系统包安装 Pillow：

```bash
cd modules/boot-logo
apt install python3-pil
python3 boot_logo.py package --image /path/logo.png --output /root/pve-boot-logo-pkg
bash /root/pve-boot-logo-pkg/apply.sh --dry-run
bash /root/pve-boot-logo-pkg/apply.sh
```

也可以在虚拟环境中安装模块依赖：

```bash
python3 -m pip install -r requirements.txt
```

`package` 会通过 `pveversion` 或 `dpkg-query` 检测 PVE 主版本，默认从 `/usr/share/pve-edk2-firmware` 读取 stock firmware，并从 `/usr/share/qemu-server/bootsplash.jpg` 读取 stock splash。部署完成后，使用输出中给出的路径回滚，通常如下：

```bash
bash /root/pve-customizer-backup-<timestamp>-<pid>/RESTORE.sh
```

### 离线构建

将同一 PVE 版本的 stock firmware 和 stock splash 放到构建机可访问的位置。`flat` 布局要求 firmware 目录直接包含各固件 basename：

```bash
cd modules/boot-logo
python3 boot_logo.py package --pve 9 --layout flat --firmware-dir ./stock-edk2 --stock-splash ./bootsplash.jpg --image ./logo.png --output ./pkg-pve9
```

`installed` 是默认布局，会镜像 `/usr/share/pve-edk2-firmware` 下的相对目录，包括 `legacy/`。若指定的 `--pve` 与构建主机检测到的 PVE 主版本冲突，命令会报错。输出目录必须是新目录或空目录。

## 效果预览

以下示例预览来自仓库文档素材。SeaBIOS 示例由 `--no-esc` 生成，因此没有 stock ESC prompt；正常 PVE 主机打包会读取默认 stock splash 并保留 prompt 图案。

![OVMF logo preview](../../docs/assets/preview-ovmf.png)

![SeaBIOS splash preview](../../docs/assets/preview-splash.png)

## CLI 速查

查看完整选项：

```bash
python3 boot_logo.py --help
python3 boot_logo.py assets --help
python3 boot_logo.py patch --help
python3 boot_logo.py verify --help
python3 boot_logo.py package --help
```

四个子命令版本为 `1.0.0`：

| 子命令 | 用途 |
| --- | --- |
| `assets` | 生成 BMP、JPEG、预览图和固件载荷。 |
| `patch` | 将一份 stock FD 写成独立的 patched FD。 |
| `verify` | 验证一份或多份 stock 或 patched firmware。 |
| `package` | 为 PVE 7、8 或 9 构建自包含安装包。 |

常用命令形式如下。选项细节以各子命令的 `--help` 为准：

```bash
python3 boot_logo.py assets --image <img> --output <dir> [--stock-splash <file> | --no-esc] [--background '#000000'] [--dither] [--colors 256] [--jpeg-quality 90] [--quiet]
python3 boot_logo.py patch --input <stock.fd> --output <patched.fd> --assets <dir> [--quiet]
python3 boot_logo.py verify --input <fd>... --mode {stock,patched} [--assets-dir <dir>] [--reference <stock.fd> | --reference-dir <dir>] [--report <file>] [--quiet]
python3 boot_logo.py package --image <img> --output <dir> [--pve 7|8|9] [--firmware-dir <dir>] [--layout installed|flat] [--stock-splash <file>] [--ovmf-only] [--no-esc] [--background <color>] [--dither] [--colors <n>] [--jpeg-quality <n>] [--quiet]
```

`verify --mode stock` 做结构验证，不证明厂商来源。`patched` 模式必须同时提供 `--assets-dir` 和 `--reference` 或 `--reference-dir`。

## 文件与包结构

独立安装包包含 `apply.sh`、`manifest.json`、`MANIFEST.sha256`、`verify-report.txt`、`images/`、`payload/` 和 `pveN-firmware/`。其中 firmware 文件按目标版本的安装相对路径组织。完整字段和行为见[部署文档](docs/DEPLOYMENT.md)。

## 图片规格

输入图像可以是 Pillow 可解码的 raster 格式。OVMF 和 SeaBIOS 输出尺寸、BMP 字段、JPEG 编码及容量约束都很具体，详见[图片与载荷规格](docs/IMAGE-SPEC.md)。

## 安全与回滚

`apply.sh --dry-run` 只做检查和计划输出，不加锁、不备份、不写目标。实际部署前必须通过目标文件基础哈希或已部署哈希检查；未知文件状态会拒绝继续。执行时脚本在 `/root/pve-customizer-backup-<timestamp>-<pid>/` 保存目标原件、备份清单及权限为 `700` 的 `RESTORE.sh`。不要绕过哈希拒绝；若 stock 包升级覆盖了文件，请基于新 stock firmware 重新构建。

## 兼容性与验证摘要

支持的目标布局和固件变体见[版本矩阵](../../docs/VERSION-MATRIX.md)。验证范围、离线 QA 结果和历史现场证据见[验证记录](../../docs/VERIFICATION.md)。

本模块的离线 QA 记录日期为 2026-12-25：51 个 unittest 通过；17 份 stock FD 的加载、结构验证、patch、verify、重复 patch、no-op 和损坏输入集成检查通过；历史补丁 golden reproduction 为 22/22；PVE 7、8、9 包的 44/44 checksum 条目通过；安装沙箱 59/59 通过（PVE 7：19，PVE 8/9：各 20）。2026-12-26 另在测试 PVE 节点完成升级后复测：PVE 9.3.1 / qemu-server 9.2.26 升级覆盖 splash 后，重建包（OVMF no-op + splash 重装）与幂等重跑通过（见根目录验证记录）。历史 live evidence 仅代表记录中的 PVE 7.4、8.4、9.1、9.3 和对应固件版本，不构成对其他版本的兼容保证。

## 升级后重建

`pve-edk2-firmware` 或 `qemu-server` 软件包升级可能覆盖部署文件。重新获取升级后的 stock 文件，按对应 PVE 版本重新运行 `package`，先执行新包的 `--dry-run`，再部署。不要在哈希拒绝后强制覆盖。

2026-12-26 实测：PVE 9.3.1 / qemu-server 9.2.26 升级只覆盖 `bootsplash.jpg`（OVMF 固件未变）；基于升级后文件重建包，7 个 OVMF 目标被识别为已匹配（no-op），仅 splash 列入 TODO，`apply.sh` 替换后幂等重跑通过。

## 常见问题

- **提示需要 stock splash：** `assets` 默认需要 `--stock-splash`；可显式使用 `--no-esc` 跳过 prompt 图案，或仅构建 OVMF 目标时使用 `package --ovmf-only`。
- **补丁空间不足：** FVMAIN 解压长度固定，但 LZMA 压缩流可以变大。尝试简化图案、关闭 `--dither` 或降低 `--colors`。没有办法保证任意图片都能放入每个固件。
- **为什么拒绝安装：** 目标哈希既不是包记录的 stock 基础值，也不是目标新值，说明文件状态和构建包不匹配。请从当前 stock firmware 重新构建。
- **启动中的 VM 会立即使用新固件吗：** 已运行 VM 会继续使用旧 firmware，冷启动 VM 后生效，不要求重启宿主机。
- **SeaBIOS 没有 ESC prompt：** 使用了 `--no-esc`，或未提供 stock splash。若同时找不到 stock splash，bootsplash 不会成为部署目标，但生成图像仍保留在包内；若提供了 stock splash，则 splash 会以不含 ESC 提示的版本部署。PVE 主机默认 splash 存在时，常规包会保留 stock prompt 图案。
- **能否在集群节点间复制一个包：** 应在每个节点分别从本机 stock firmware 构建。包内基础哈希按主机文件生成。
- **Secure Boot 如何处理：** 只修改 OVMF_CODE 文件中的 LogoDxe 图像，不修改 VARS 或签名链。该变化不会替固件建立新的签名信任链。

## 文档索引

- [图片与载荷规格](docs/IMAGE-SPEC.md)
- [固件布局与 patch 机制](docs/FIRMWARE-LAYOUT.md)
- [部署、备份与恢复](docs/DEPLOYMENT.md)
- [版本矩阵](../../docs/VERSION-MATRIX.md)
- [验证记录](../../docs/VERIFICATION.md)

## 致谢与许可

请阅读[NOTICE](../../NOTICE.md)和[LICENSE](../../LICENSE)。
