# 固件布局与 patch 机制

本模块按 PVE 主版本为真实 firmware 文件建立部署目标。`pveN-firmware/` 只保存供用户构建的 stock 派生结果，不代表本项目提供或分发原始固件。

## PVE firmware target 矩阵

表内路径相对于 `/usr/share/pve-edk2-firmware`。SeaBIOS splash 目标为 `/usr/share/qemu-server/bootsplash.jpg`。

| PVE | OVMF 固件文件 targets | OVMF 数量 | 含 splash 的总 targets |
| --- | --- | ---: | ---: |
| 7 | `OVMF_CODE_4M.fd`、`OVMF_CODE_4M.secboot.fd`、`OVMF_CODE.fd`、`OVMF_CODE.secboot.fd` | 4 | 5 |
| 8 | `OVMF_CODE_4M.fd`、`OVMF_CODE_4M.secboot.fd`、`OVMF_CVM_CODE_4M.fd`、`OVMF_CVM_4M.fd`、`legacy/OVMF_CODE.fd`、`legacy/OVMF_CODE.secboot.fd` | 6 | 7 |
| 9 | `OVMF_CODE_4M.fd`、`OVMF_CODE_4M.secboot.fd`、`OVMF_SEV_CODE_4M.fd`、`OVMF_SEV_4M.fd`、`OVMF_TDX_4M.ms.fd`、`legacy/OVMF_CODE.fd`、`legacy/OVMF_CODE.secboot.fd` | 7 | 8 |

使用 `--ovmf-only` 时包中只有 OVMF firmware targets。若因没有 stock splash 而使用 `--no-esc`，SeaBIOS 图像会保留在 package 的 `images/`，但不会作为部署 target。

## Alias 与 stock 目录布局

PVE 8 和 9 的安装目录中，以下路径应为指向 `legacy/` 的 symlink：

| PVE | Alias | 预期目标 |
| --- | --- | --- |
| 8、9 | `OVMF_CODE.fd` | `legacy/OVMF_CODE.fd` |
| 8、9 | `OVMF_CODE.secboot.fd` | `legacy/OVMF_CODE.secboot.fd` |
| 9 | `OVMF_CVM_CODE_4M.fd` | `OVMF_SEV_CODE_4M.fd` |
| 9 | `OVMF_CVM_4M.fd` | `OVMF_SEV_4M.fd` |
| 9 | `OVMF_CVM_VARS_4M.fd` | `OVMF_SEV_VARS_4M.fd` |

PVE 7 没有 alias validation。PVE 8/9 的 `OVMF_CODE.fd` 和 `OVMF_CODE.secboot.fd` 在 EDK2 安装目录中是 `legacy/...` 的 symlink。包内只 patch 真实固件文件，不替换 symlink。安装时 alias 若为 symlink，目标不符就拒绝；若缺失或不是 symlink，则 warning 后继续。PVE 9 的 CVM alias 同样按 manifest 目标检查。

`package --layout installed` 是默认值，firmware 输入目录镜像已安装树并包含 `legacy/`。`--layout flat` 则把所有真实固件文件按 basename 直接放在输入目录中；这在离线准备固件时更方便。两种布局都必须提供该 PVE profile 所需的全部 stock files。

## 包内 firmware 文件

包路径以 `pveN-firmware/` 开始，并保留目标相对路径。例如 PVE 8 的 legacy CODE 文件处于 `pve8-firmware/legacy/OVMF_CODE.fd`。安装 targets 指向 PVE 系统目录；包内文件是对应 target 的新内容。Manifest 为每个文件保存 stock `base_sha256`、patched `new_sha256` 和备份相对路径。

## Patch 算法与结构约束

工具首先要求有效的 FV#0 header 和校验和，并寻找包含目标 section 的唯一最内层有效 firmware volume。不会在无法识别 FV 时退回 offset 0。固件中必须恰有一个目标 GUID-defined LZMA section，GUID 为 `98584eee-1439-5942-9d6e-dc7bd79403cf`。stock PVE 固件可能在另一个独立 FV 中包含第二个非 section GUID 引用；只有其前方 size/type word 为零且该 GUID 位于独立有效 FV 时才会容忍。

LZMA-alone stream 声明的解压长度按固件变化，不能假设一个跨型号常量：

| 固件系列 | FVMAIN 解压长度 |
| --- | ---: |
| PVE 7，2M/4M | 14,549,136 bytes |
| PVE 8，4M/CVM | 16,122,000 bytes |
| PVE 9，4.2026.08-1，4M | 16,056,464 bytes |
| PVE 9，TDX | 12,582,944 bytes |

解压后只接受一个完整 LogoDxe HII 图像 payload。识别依据包括 package list GUID `ee204df7-e737-fc48-97f7-9b1047749c69`、package list 长度 `0xBEAF`、type 6 package 长度 `0xBE97`、image info offset `12`、palette offset `0xBB93`、8-bit 400×120 image block、END byte 和 palette header。payload 从匹配 header 后 `GUIDpos + 38` 开始，替换长度固定为 48,773 bytes。

压缩使用 LZMA1、16 MiB dictionary、`lc=3`、`lp=0`、`pb=2`、normal mode、`nice_len=273`、BT4，并写回真实 8-byte uncompressed size。然后更新 3-byte section size、3-byte FFS size 和 FFS header checksum。若新 stream 较短，原有 stream 尾部清为 `0xFF`。

patcher 拒绝 FFS checksum 错误、extended FFS header、重复 LogoDxe payload、24-bit size overflow、超出 enclosing FV 或增长区域中存在非 `0xFF` 数据的情况。不会依赖 stock `Logo.bmp` 文件。对已支持且已定制过的固件可以再次 patch；若 payload 完全相同，则复制原 FD 为 byte-identical no-op，结果 `changed=False`。

## Verify 模式

`verify --mode stock` 检查 FV、FFS、LZMA 和 LogoDxe 结构，不证明 vendor provenance。`verify --mode patched` 需要 `--assets-dir` 与 `--reference` 或 `--reference-dir`，并检查：

- 目标 payload 与 assets 完全相同，且在 FVMAIN 中仅出现一次。
- 解压后的非空差异只落在 `[payload offset, payload offset + 48773)`。
- 原始 FD 差异只在 FFS checksum、size 字段和压缩 stream envelope。
- enclosing FV 外字节不变，新增空间和 FV 尾部均为 `0xFF`。

## Secure Boot 边界

工具只改 OVMF_CODE 中的 LogoDxe 图像，不改 VARS，也不修改签名链。`OVMF_CODE_4M.secboot.fd` 作为 code image 被处理；本模块不对签名状态或 Secure Boot 启动成功作额外承诺。
