# 部署、备份与恢复

安装包由本地可读取的 stock firmware、你的 logo 图像和工具生成。项目不分发 firmware 二进制。推荐先在目标 PVE 主机上构建，这样包中的 stock 哈希会对应当前节点。

## 依赖

需要 Python 3.9+ 和 Pillow 8.1+（代码只使用 Pillow 8.1 已提供的 API；本次离线验证使用 Pillow 12.3）。可用 `apt install python3-pil` 安装 Debian/PVE 系统包，或在 Python 环境中执行：

```bash
python3 -m pip install -r requirements.txt
```

## 在 PVE 主机部署

```bash
cd modules/boot-logo
apt install python3-pil
python3 boot_logo.py package --image /path/logo.png --output /root/pve-boot-logo-pkg
bash /root/pve-boot-logo-pkg/apply.sh --dry-run
bash /root/pve-boot-logo-pkg/apply.sh
```

`package` 自动通过 `pveversion`，其次 `dpkg-query` 检测主版本。默认 stock firmware 目录是 `/usr/share/pve-edk2-firmware`，默认 stock splash 是 `/usr/share/qemu-server/bootsplash.jpg`。若显式传入 `--pve` 且与可检测的主版本冲突，则构建失败。输出目录必须是新目录或空目录。

部署脚本会显示回滚命令。其路径通常形如：

```bash
bash /root/pve-customizer-backup-<timestamp>-<pid>/RESTORE.sh
```

## 离线构建

先准备与目标 PVE 版本对应的 stock files。`installed` 布局保留 `/usr/share/pve-edk2-firmware` 相对树形结构，包括 `legacy/`；`flat` 布局把 profile 需要的 firmware basename 全部放在一个目录中。

```bash
cd modules/boot-logo
python3 boot_logo.py package --pve 9 --layout flat --firmware-dir ./stock-edk2 --stock-splash ./bootsplash.jpg --image ./logo.png --output ./pkg-pve9
```

包仍应在目标主机上先跑 `bash .../apply.sh --dry-run`。PVE 版本不匹配、别名错误或 target 哈希不符时，不要绕过拒绝；从该节点当前 stock 文件重新构建。

## 安装包结构

```text
apply.sh
manifest.json
MANIFEST.sha256
verify-report.txt
images/
  logo.bmp
  bootsplash.jpg
  preview-ovmf.png
  preview-splash.png
payload/
  fw_pixels.bin
  fw_palette.bin
pveN-firmware/
  ... firmware basenames and, for installed layout, legacy/ ...
```

`--ovmf-only` 会省略 SeaBIOS splash 和 `preview-splash.png`。若以 `--no-esc` 且无 stock splash 构建，SeaBIOS 图像和预览仍可在包中，但 splash 不会成为安装 target。

### Manifest 与 checksum

`manifest.json` 的 schema 为 1，顶层字段如下：

| 字段 | 含义 |
| --- | --- |
| `schema` | Manifest schema number。 |
| `tool`、`tool_version` | `pve-customizer/boot-logo`、`1.0.0`。 |
| `pve_major` | 目标 PVE 主版本。 |
| `generated_at` | UTC ISO 8601 生成时间。 |
| `targets` | `{kind,target,source,base_sha256,new_sha256,backup_rel}` 项目数组。 |
| `aliases` | 需检查的 alias 到预期相对 symlink 目标映射。 |
| `splash_included` | 是否包含 SeaBIOS splash 安装 target。 |
| `settings` | 生成图像时使用的设置。 |

Manifest 不记录本地输入路径。`MANIFEST.sha256` 覆盖包内所有其他文件，不包含自身。`apply.sh` 把部署所需的 source 路径及哈希嵌入脚本；运行时不读取 manifest，也不需要 Python，只需要 `bash` 和常见 coreutils，包括 `sha256sum`、`realpath`、`cp`、`mv`、`chmod`、`chown`、`mkdir`、`date`、`readlink` 与 `sed`（版本解析有 bash fallback）。

## `apply.sh` 安全检查

支持 `--dry-run` / `-n` 和 `--help` / `-h`。未知选项退出 2。应用前会检查 PVE 主版本、alias、包内 source 的相对安全性和新哈希，以及目标必须存在、是普通非 symlink 文件。目标哈希等于新哈希时标记 `DONE`；等于基础哈希时标记 `TODO`；其他值直接 `REFUSE`。缺失目标退出 1。

| 退出码 | 含义 |
| ---: | --- |
| 0 | 检查/部署成功，或已全部是新版本且无需更改。 |
| 1 | PVE 主版本未知或不匹配、目标缺失，或其他操作失败。 |
| 2 | 未知参数、拒绝不安全状态、alias 不符或无法获取部署锁。 |
| 3 | 部署提交阶段失败；脚本已尝试自动 rollback，需根据输出确认恢复结果。 |

### Dry-run

dry-run 会完成版本、别名、source 和 target 哈希检查，并列出 `DONE` / `TODO`。若存在待替换文件，会显示计划备份路径和要替换的文件数。它不会创建 lock、备份或写入 target。若没有 TODO，脚本直接以 0 退出，不创建备份。

### 实际部署与备份

实际部署使用 `/run/lock/pve-customizer.lock` 互斥。无法获取 lock 会拒绝部署。备份目录格式为：

```text
/root/pve-customizer-backup-<YYYYmmdd-HHMMSS>-<pid>/
  edk2/<固件相对路径>
  qemu-server/bootsplash.jpg
  MANIFEST-before.sha256
  RESTORE.sh
```

只有实际 deployment targets 写入备份清单。`RESTORE.sh` 权限为 `700`，恢复前会根据脚本固定记录的原始哈希验证备份文件，再用相邻临时文件和 `mv` 恢复目标。备份目录会保留。

安装时先在目标旁 staging，设置 mode `644`、owner `root:root` 并复核新哈希，然后对每个文件执行原子 `mv -f`。全部替换后再验证所有 target 哈希。失败时脚本尝试自动回滚，回滚不完整时退出 3 并提示使用备份中的 `RESTORE.sh`。

每个文件的替换是原子的，但多文件整体不是单一 filesystem transaction。若机器在多文件替换中断电或进程被中止，检查 `DONE`/`TODO` 后使用备份恢复。不要删除备份直到确认结果。

## Dry-run 示例

```bash
bash /root/pve-boot-logo-pkg/apply.sh --dry-run
```

预期输出会包含 PVE/target 检查结果、每个文件的 `DONE` 或 `TODO`，以及类似 `Dry run: would back up all targets ... and replace N file(s).` 的计划说明。具体 target 列表取决于 PVE profile 和是否包含 splash。此模式没有写入操作。

## 回滚

按实际部署成功时打印的命令运行 `RESTORE.sh`：

```bash
bash /root/pve-customizer-backup-<timestamp>-<pid>/RESTORE.sh
```

脚本需要取得同一 `/run/lock/pve-customizer.lock`，并先校验备份文件哈希，再检查每个目标当前哈希是否仍为部署后的新值或部署前的原值。备份损坏或目标已被其他操作改动（例如 apt 升级过）时，脚本会拒绝自动恢复，避免覆盖更新的版本；确认属于本包部署且需要应急恢复时，先核对备份与目标版本，再按手工步骤从备份复制并验证。恢复后会再次核对目标哈希。

## 升级、VM 与集群

`pve-edk2-firmware` 或 `qemu-server` 的 apt upgrade 可能覆盖对应文件。升级后从新安装的 stock firmware 和 splash 重新构建包，运行 dry-run 并部署新包。旧包的基础哈希不匹配时会安全拒绝。

2026-12-26 实测（PVE 9.3.1 / qemu-server 9.2.26）：`qemu-server` 升级只覆盖了 `/usr/share/qemu-server/bootsplash.jpg`，OVMF 固件文件未变；基于升级后文件重建包时，7 个 OVMF 目标被识别为已匹配（no-op），仅 splash 需要替换，`apply.sh --dry-run/apply` 与幂等重跑均通过。

已运行 VM 会继续使用其已加载的 firmware；冷启动 VM 后使用新文件，不需要重启 PVE 宿主机。集群的每个节点都应单独构建 package，因为 `base_sha256` 是按节点文件生成的。每节点部署前都应本地 dry-run。

## 常见问题

### 为什么没有预构建固件？

安装包从目标版本、目标节点的 stock files 生成。项目不分发 firmware binary；离线使用时由操作者提供 stock firmware 目录。

### 为什么构建要求 stock splash？

默认 SeaBIOS 输出需要复制 stock splash 的 ESC prompt 区域。提供 `--stock-splash`，或使用 `--no-esc` 跳过。若只部署 OVMF，则用 `--ovmf-only`。

### 图片导致 firmware 容量检查失败怎么办？

简化图像、关闭 `--dither` 或降低 `--colors` 后重新构建。压缩流可增长，但只能占用 enclosing FV 中已擦除的 `0xFF` 空间。没有通用的任意图片容量保证。

### 为什么目标哈希不匹配就拒绝？

目标文件已经不是 package 创建时的 stock 文件，也不是期望的新文件。常见原因是包来自另一节点、apt upgrade 已更新 firmware，或文件被其他工具修改。基于当前 stock 文件重新构建，不要绕过拒绝。

### Secure Boot 会被关闭吗？

模块只替换 OVMF_CODE 中的 logo payload，不改 VARS 或签名链。Secure Boot 行为仍依赖固件和平台已有配置；本工具不做签名链验证。

### `--no-esc` 会影响什么？

它移除新 SeaBIOS 图像中的 OS prompt artwork。无 stock splash 时，package 会把生成的 splash 留在包中，但不把它作为部署 target，并打印 warning。若使用默认 PVE stock splash，通常应省略 `--no-esc` 来保留 prompt。

### 如何验证包和部署？

检查 `verify-report.txt` 与 `MANIFEST.sha256`，再对安装包运行 `apply.sh --dry-run`。`stock` firmware verify 是结构检查，不证明 vendor provenance。

## 验证证据

以下为本地离线 QA 记录，日期 2026-12-25，不代表本次运行重新执行：51 个 unittest 通过（assets 18、firmware 21、layout/package 12）；17 份 stock FD（PVE 7×4、PVE 8×6、PVE 9×7）的 load、stock、patch、verify、re-patch、no-op 和 corruption 集成检查通过；历史 patched output golden reproduction 为 22/22 byte-identical；三个版本生成包的 `MANIFEST.sha256` 共 44/44 条目通过；安装沙箱 59/59 PASS（PVE 7：19，PVE 8/9：各 20），0 fail、0 skip。

另有原项目的历史 live verification 记录：PVE 7.4-20 / `pve-edk2-firmware` 3.20230228（4 variants）；PVE 8.4.19 / 4.2025.05（6 variants）；PVE 9.1.9 / 4.2025.05-2（7 variants）；PVE 9.3.1 / 4.2026.08-1（7 个新一代 variants 完成部署并通过结构/哈希校验；渲染实测仅覆盖 OVMF 4M、4M Secure Boot 与 SeaBIOS，SEV/TDX 需要专用平台，未做渲染）。这些是历史现场证据；2026-12-25 离线验证与 2026-12-26 节点升级复测见[验证记录](../../../docs/VERIFICATION.md)，升级复测也未做新的启动画面渲染测试。

## 相关文档

- [模块首页](../README.md)
- [图片与载荷规格](IMAGE-SPEC.md)
- [固件布局与 patch 机制](FIRMWARE-LAYOUT.md)
- [版本矩阵](../../../docs/VERSION-MATRIX.md)
- [验证记录](../../../docs/VERIFICATION.md)
- [NOTICE](../../../NOTICE.md) 与 [LICENSE](../../../LICENSE)
