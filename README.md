<p align="center"><img src="docs/assets/banner.svg" alt="PVE Customizer — Proxmox VE host customization toolkit" width="100%"></p>

面向 Proxmox VE 宿主机的轻量定制工具集：从本机原版固件生成可核验、可恢复的启动画面包，并修复 Windows 原生 configdrive2 路径缺少主机名的问题。

Small, auditable host-side tools for Proxmox VE boot assets and Windows Cloudbase-Init hostname metadata.

![License](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue) ![PVE](https://img.shields.io/badge/PVE-7%20%7C%208%20%7C%209-informational) ![Python](https://img.shields.io/badge/Python-3.9%2B-informational) ![Cloudbase-Init](https://img.shields.io/badge/Cloudbase--Init-Windows%20hostname-informational)

<p align="center"><img src="docs/assets/banner.gif" alt="虚拟机启动实录：从 PVE Customizer 自定义启动画面进入 Windows 锁屏" width="640"></p>

## 目录

- [项目简介](#项目简介)
- [核心特性](#核心特性)
- [功能模块](#功能模块)
- [效果预览](#效果预览)
- [快速开始](#快速开始)
- [工作原理](#工作原理)
- [图片规格与限制](#图片规格与限制)
- [部署安全与恢复](#部署安全与恢复)
- [兼容性与验证](#兼容性与验证)
- [项目结构](#项目结构)
- [常见问题](#常见问题)
- [参考与致谢](#参考与致谢)
- [后续模块](#后续模块)
- [许可证](#许可证)

## 项目简介

PVE Customizer 把两类宿主机定制收进一个独立、可审查的工具集：`boot-logo` 为 OVMF 和 SeaBIOS 生成启动 Logo；`cloudbase-hostname` 为 PVE 原生 Windows configdrive2 元数据补上顶层 `hostname`。固件包在用户自己的 PVE 原版文件上本地构建，仓库不分发预制固件或原厂启动画面，避免把特定主机的固件哈希和第三方素材打包给所有人。Logo 可使用任意 Pillow 能解码的图片。中性项目名 `pve-customizer` 也为未来宿主机定制模块留出空间。

## 核心特性

- 任意 Pillow 可解码图片自动适配为 OVMF 与 SeaBIOS 资源。
- 覆盖 PVE 7、8、9 的已定义固件布局及 SEV、SNP、TDX 变体；具体证据见版本矩阵。
- 通过 LogoDxe HII 结构自动定位载荷，不依赖原版 `Logo.bmp`。
- 校验固件结构、载荷唯一性及差异范围，拒绝不符合预期的增长空间。
- 一条命令构建并验证独立安装包，生成报告和 SHA-256 清单。
- 独立 Bash `apply.sh` 支持 dry-run、前后状态哈希、自动备份、逐文件原子替换、失败回滚及 `RESTORE.sh`。
- 针对 PVE 8.4+ 与 9.x 原生 Windows Cloudbase-Init 路径的主机名修复，含 `--check`、Perl 语法检查和备份。

## 功能模块

| 模块 | 能力 | PVE 7 | PVE 8 | PVE 9 | 入口 |
| --- | --- | --- | --- | --- | --- |
| `modules/boot-logo` | OVMF + SeaBIOS Logo、结构验证、可恢复部署 | ✓ | ✓ | ✓ | [模块说明](modules/boot-logo/README.md) |
| `modules/cloudbase-hostname` | 原生 Windows configdrive2 顶层主机名 | —（PVE 7/6 的旧版 GECO 上游路径不包含在内） | 验证于 8.4.x（`qemu-server` 8.4.10 等） | 验证于 9.x（`qemu-server` 9.2.8 / 9.2.24） | [模块说明](modules/cloudbase-hostname/README.md) |

## 效果预览

| 原始演示图 | OVMF 输出，400 × 120 | SeaBIOS 输出，640 × 480 |
| --- | --- | --- |
| <img src="docs/assets/demo-input.png" alt="中性演示输入图" width="220"> | <img src="docs/assets/preview-ovmf.png" alt="工具生成的 OVMF 预览" width="220"> | <img src="docs/assets/preview-splash.png" alt="工具生成的 SeaBIOS 预览" width="220"> |

以上是工具使用中性演示图实际生成的输出，不是虚拟机启动截图。公开预览使用 `--no-esc`，所以有意省略原版“Press ESC”提示；实际宿主机包默认从该主机原版 splash 保留提示区域。

## 快速开始

### A. 自定义虚拟机启动 Logo

在 PVE 宿主机上运行。默认自动检测 PVE 主版本，并读取 `/usr/share/pve-edk2-firmware` 与 `/usr/share/qemu-server/bootsplash.jpg`：

```bash
cd modules/boot-logo
apt install python3-pil        # 或 pip install -r requirements.txt
python3 boot_logo.py package --image /path/to/logo.png --output /root/pve-boot-logo-pkg
bash /root/pve-boot-logo-pkg/apply.sh --dry-run
bash /root/pve-boot-logo-pkg/apply.sh
# 回滚: bash /root/pve-customizer-backup-<timestamp>-<pid>/RESTORE.sh
```

离线构建时，可显式指定主版本、平铺固件目录及原版 splash，例如 `--pve 9 --layout flat --firmware-dir /path/to/stock-fds --stock-splash /path/to/bootsplash.jpg`。完整说明见 [boot-logo 模块文档](modules/boot-logo/README.md)。

### B. 修复 Windows Cloudbase-Init 主机名

在目标 PVE 宿主机模块目录运行：

```bash
cd modules/cloudbase-hostname
bash apply.sh --check
sudo bash apply.sh
sudo systemctl restart pvedaemon
```

此模块的 Windows 端到端证据覆盖 PVE 9.2.20 / `qemu-server` 9.2.8、PVE 8.4.21 / 8.4.10；PVE 9.3.1 / 9.2.24 为代码级验证。PVE 7/6 不适用。见 [cloudbase-hostname 模块文档](modules/cloudbase-hostname/README.md)。

## 工作原理

```text
任意用户图片 ──> contain-fit、透明度合成、OVMF 调色板量化 ──> BMP + 像素/调色板载荷
                                                        └──> 640×480 JPEG ──> SeaBIOS splash
原版 FD ──> LogoDxe HII 定位 ──> 替换载荷并重压缩 ──> 结构/差异验证 ──> 本地包 ──> apply.sh

PVE Windows configdrive2 路径 ──> 传入 VMID ──> 原生名称解析函数 ──> 顶层 hostname
                                                               └──> --check / 备份 / 应用
```

OVMF 输出由索引 BMP 和固件载荷共同构成；SeaBIOS 使用独立 splash。打包器在发布目录前验证原版与补丁结果，安装器只接受包内预期的新哈希或宿主机原版基线哈希。

## 图片规格与限制

| 目标 | 输出规格 | 处理方式 |
| --- | --- | --- |
| OVMF | 400 × 120，8 bpp 索引 BMP，256 色，49,078 B；固件像素载荷 48,000 B，调色板载荷 768 B | 等比 contain-fit、居中；透明度合成到背景色，再量化 |
| SeaBIOS | 640 × 480 baseline JPEG，SOF0、4:2:0，默认质量 90 | 等比 contain-fit、居中；默认从原版 splash 保留 ESC 提示区域 `(455,443,626,470)`，也可用 `--no-esc` 省略 |

OVMF 的解压后固件大小固定，压缩流却可能变大。补丁器只允许写入原本擦除的空间；若新流增长会覆盖非擦除数据，工具会拒绝。不是任意图片都能装入每个固件变体，降低颜色数或调整图片后再试。

## 部署安全与恢复

安装器先检查 PVE 主版本、包内容哈希和目标当前状态。目标必须是普通文件而非符号链接，当前内容必须匹配包记录的原版或新版本哈希；陌生状态会拒绝。实际写入时使用锁目录，建立含 `MANIFEST-before.sha256` 与 `RESTORE.sh` 的备份，再以同目录临时文件逐个原子替换。任一替换或安装后核验失败都会尝试自动回滚；重复运行已成功安装的包是幂等操作。

集群节点需分别用各自原版固件构建包，因为基线哈希是主机固件特定的。修改后已运行的虚拟机需冷启动才能看到新 Logo。PVE 软件包升级可能覆盖固件或 splash，升级后从新原版重新构建和核验。2026-12-26 已在 PVE 9.3.1 / qemu-server 9.2.26 上升级复测：qemu-server 升级覆盖 splash 与 Cloudinit.pm 后，重建 logo 包（OVMF 目标 no-op、splash 重装）与重新应用 hostname 补丁均成功。

## 兼容性与验证

| 证据摘要 | 结果 | 边界 |
| --- | --- | --- |
| boot-logo 离线固件夹具 | 17/17；旧补丁输出复现 22/22 字节一致 | 新工具离线结果，不代表所有小版本实机 |
| boot-logo 安装器沙箱 | 59/59 通过（PVE 7：19，PVE 8/9：各 20） | 沙箱重定向生产路径，不写真实宿主机 |
| boot-logo Python 测试 | 51 项通过 | 需要 Pillow 与私有本地夹具才能执行全部夹具集成测试 |
| cloudbase-hostname | 12/12 离线测试通过 | 历史实机证据按版本分级，非本次上线测试 |
| 2026-12-26 节点升级复测 | PVE 9 升级到 9.3.1 / qemu-server 9.2.26 后，重建 logo 包（7 个 OVMF no-op + splash 重装）与重打 cloudbase-hostname 均成功；其余两节点升级未影响目标文件 | 测试节点实测；未新增 Windows 或启动画面 E2E |
| 历史 boot-logo 实机 | PVE 7.4-20、8.4.19、9.1.9、9.3.1 | 来自既有项目记录 |
| 历史 cloudbase-hostname | PVE 8.4.21、9.2.20、9.3.1 | 8.4.21/9.2.20 为 Windows E2E；9.3.1/9.2.24 为历史代码级，9.3.1/9.2.26 已做升级后主机侧重新应用实测 |

完整范围与证据等级见[版本矩阵](docs/VERSION-MATRIX.md)及[验证记录和复现命令](docs/VERIFICATION.md)。

## 项目结构

```text
README.md
LICENSE
NOTICE.md
docs/
  VERSION-MATRIX.md
  VERIFICATION.md
  assets/
modules/
  boot-logo/
  cloudbase-hostname/
```

敏感原始材料和固件夹具保存在公开目录之外，不提交到仓库。

## 常见问题

### 为什么不提供预制固件？

固件来自 PVE 软件包，且每台主机的原版基线哈希可能不同。工具在使用者自己的原版文件上构建并验证，既避免发布原版固件，也让安装器可以拒绝错主机或未知状态。

### 为什么不需要原版 `Logo.bmp`？为什么要提供原版 splash？

OVMF 内的 LogoDxe HII 载荷会从固件结构中自动定位，因此不依赖解包出来的 `Logo.bmp`。SeaBIOS 提示由原版 `bootsplash.jpg` 提供，默认需要它来保留 ESC 区域；若接受省略提示，可指定 `--no-esc`。

### 图片为什么可能无法打包？

每个 FD 的解压后布局固定，压缩后可用空间有限。颜色细节会影响压缩率；工具不会覆盖非擦除数据来强行塞入图片。可尝试缩小细节、降低 `--colors` 或调整背景，但不能保证任意图片都适配。

### 为什么安装器拒绝未知哈希或另一台主机生成的包？

这是防止覆盖第三方修改或不匹配原版固件的保护。回到目标节点，用该节点当前原版固件和对应主版本重新构建。集群每个节点分别处理。

### 修改会在升级后保留吗？

不保证。PVE 升级可能覆盖启动文件；升级后重新检查并基于新原版构建。正在运行的虚拟机需要冷启动才能加载新启动画面。

### 支持 Secure Boot 吗？

工具清单包含带 `.secboot` 名称的固件变体，并对补丁后的固件结构和差异做验证；这不是 Secure Boot 签名有效性或全组合启动认证的证明。请在目标 PVE 和虚拟机配置上自行验证。

### 为什么 cloudbase-hostname 不支持 PVE 7/6？

这两个版本使用不同的历史 GECO 代码路径。本模块只针对 PVE 8.4+ 与 9.x 的原生 Windows configdrive2 生成路径，不包含旧上游补丁。

### 如何回滚？

boot-logo 使用安装器输出备份目录中的 `RESTORE.sh`。Cloudbase 模块按[宿主机指南](modules/cloudbase-hostname/docs/01-PVE-HOST.md)用同版本 `Cloudinit.pm` 备份恢复，运行 `perl -c` 并重启 `pvedaemon`。宿主机回滚不会自动撤销 Windows 已生效的改名。

### 构建包需要运行中的 PVE 吗？

不需要。可离线使用对应 PVE 版本的原版 FD 构建；指定 `--pve`、`--firmware-dir`，并按目录形式选择 `--layout flat` 或默认 `installed`。部署仍要求目标主机主版本和原版文件哈希匹配。

### Windows 主机名超过 15 个字符会怎样？

启用 NetBIOS 兼容时，Windows 可能截断名称。建议使用不超过 15 个字符且截断后仍唯一的短名。

## 参考与致谢

相关先行工作和背景资料仅作参考，不在本仓库重新分发其代码或安装包：

- [LocalWareDev/LocalHost `tools/patch_ovmf_logo.py`](https://github.com/LocalWareDev/LocalHost)
- [shiharuharu/Geco-Cloudbase-Init](https://github.com/shiharuharu/Geco-Cloudbase-Init)、[GECO-IT/Geco-Cloudbase-Init](https://git.geco-it.net/public/Geco-Cloudbase-Init)
- [Pinous-Heberg/proxmox-win-cloudinit](https://github.com/Pinous-Heberg/proxmox-win-cloudinit)、[davidhood2/cloudbase-init](https://github.com/davidhood2/cloudbase-init)、[oneclickvirt/pve](https://github.com/oneclickvirt/pve)
- [Proxmox Bugzilla #4493](https://bugzilla.proxmox.com/show_bug.cgi?id=4493)、[cloudbase-init #155](https://github.com/cloudbase/cloudbase-init/issues/155)、[#181](https://github.com/cloudbase/cloudbase-init/issues/181)

来源、商标和许可说明见 [`NOTICE.md`](NOTICE.md)。

## 后续模块

中性的宿主机工具平台可继续容纳串口默认值、虚拟机默认配置模板、APT 镜像或 Web UI 主题等模块。这里只列出可能方向，不承诺具体版本或日期。

## 许可证

本项目采用 [AGPL-3.0-or-later](LICENSE)。许可、来源、商标和安全声明见 [`NOTICE.md`](NOTICE.md)。

独立社区项目，与 Proxmox / Cloudbase Solutions / Microsoft 无关联。
