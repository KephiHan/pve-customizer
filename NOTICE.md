# NOTICE / 声明

PVE Customizer 是一个独立的社区项目，与 Proxmox Server Solutions GmbH、Cloudbase Solutions、Microsoft 或任何硬件/软件厂商均无隶属或背书关系。

## 许可证

Copyright (C) 2026 KephiHan and contributors.

本仓库以 **GNU Affero General Public License v3.0 or later（AGPL-3.0-or-later）** 授权，详见 [`LICENSE`](LICENSE)。

采用 AGPL-3.0-or-later 的原因：`modules/cloudbase-hostname/` 修改/衍生自 Proxmox VE `qemu-server` 的 `PVE::QemuServer::Cloudinit`（AGPL-3.0-or-later）。为保持单仓库简单一致，全仓库使用同一许可证。

## 模块与来源

- **`modules/boot-logo/`** — 原创的 Python / Bash 工具，用于对用户本机已有的 OVMF 固件与 SeaBIOS 启动画面做二进制定制。仓库**不包含**预编译固件、原厂固件镜像、原厂启动画面或第三方品牌素材；固件产物由用户在自己的 PVE 主机上用本工具生成。OVMF / edk2、SeaBIOS 是各自独立的开源项目；Proxmox VE 是 Proxmox Server Solutions GmbH 的商标。同路线先行工作致谢：`LocalWareDev/LocalHost` 中的 `tools/patch_ovmf_logo.py`（同样采用 OVMF HII / LZMA 原位替换思路）。
- **`modules/cloudbase-hostname/`** — 面向 Proxmox VE 8.4+ / 9.x 的 Windows cloud-init 主机端最小补丁与可回滚应用脚本。相关社区先行工作与参考：GECO-Cloudbase-Init（GECO-IT 及 shiharuharu 等分支）、Pinous-Heberg/proxmox-win-cloudinit、davidhood2/cloudbase-init、oneclickvirt/pve。本仓库**不包含**上述项目的代码、补丁快照、配置或二进制文件。Cloudbase-Init 是 Cloudbase Solutions 的独立开源项目（Apache-2.0），本仓库不包含其 MSI 安装包，请从官方渠道获取。
  上游归属：`cloudbase-hostname.patch` 与 `apply.sh` 修改 Proxmox VE `qemu-server` 的 `PVE::QemuServer::Cloudinit`。上游 `qemu-server` 的 `debian/copyright` 记载版权为 Copyright 2011 - 2026 Proxmox Server Solutions GmbH <support@proxmox.com>，许可证为 AGPL-3.0-or-later；本项目的修改日期为 2026 年，仅新增顶层 `hostname` 字段传递与三处精确替换，修改后的补丁同样按 AGPL-3.0-or-later 分发。
- **`docs/assets/` 与演示素材** — 项目横幅和静态预览图由本项目绘制或使用本工具生成；`banner.gif` 为自定义启动画面的虚拟机启动实录，经静音和标识信息遮挡处理，仅用于文档展示。录像中出现的 Windows 界面及相关标识归其各自权利人所有。
- **`modules/cloudbase-hostname/docs/`** — 操作说明为独立撰写，未随附 GECO 的配置/脚本文件；文中提到的插件名、配置项属于兼容性事实描述。

## 商标

Proxmox、Proxmox VE、OVMF、edk2、SeaBIOS、Windows、Cloudbase-Init 等名称与标识为其各自权利人的商标或注册商标。本项目中仅用于说明、兼容性描述与引用，不表示任何关联或认可。

## 安全与免责

- 本项目涉及修改 PVE 宿主机系统文件（固件、启动画面、Perl 模块），存在导致虚拟机启动异常或系统不可用的风险。请务必先阅读文档、使用 `--dry-run` / `--check`，并在操作前做好备份与恢复演练。
- `boot-logo` 生成的部署脚本会先在目标主机上校验当前文件哈希与包内哈希，遇到未知状态会拒绝执行；`cloudbase-hostname` 的 `apply.sh` 要求三处精确替换各匹配一次、通过 `perl -c` 并核对备份前后一致性，重复应用或匹配异常会被拒绝。请勿绕过这些安全检查。
- 本项目按“现状”提供，不附带任何明示或暗示的担保；使用风险由使用者自行承担。详见 `LICENSE`。
- 公开仓库不包含任何凭据、内网地址、客户资料或生产环境数据；请勿在 Issue / PR 中提交此类信息。
