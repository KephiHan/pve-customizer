# 版本兼容矩阵

本表分别记录 boot-logo 的原版固件结构与可部署变体，以及 cloudbase-hostname 对 Windows 原生 configdrive2 生成路径的证据。具体版本组合不是对同一主版本所有小版本的承诺。

## 证据等级

| 等级 | 含义 |
| --- | --- |
| A | 本次离线验证（2026-12-25）与测试节点升级复测（2026-12-26）。使用新工具、离线固件夹具、测试或历史输出对照，或在测试 PVE 节点执行真实升级后复测。 |
| B | 历史实机验证。来自原项目记录，本次发布未重跑。 |
| C | 代码级或结构级验证；不等同于真实 Windows 客户机端到端验证。 |
| D | 未验证或不适用；不得从相邻版本推定支持。 |

## `boot-logo`

新工具按 PVE 主版本选择固件清单：PVE 7 有 4 个 FD，PVE 8 有 6 个，PVE 9 有 7 个。PVE 9 的 `OVMF_CVM_*` 名称是指向 SEV 固件的别名，不是额外需要修改的 FD。SeaBIOS splash 是独立目标。

| PVE / 固件包 | 固件变体 | A：本次离线验证 | B：历史实机证据 |
| --- | --- | --- | --- |
| 7.4-20 / `pve-edk2-firmware 3.20230228` | `OVMF_CODE_4M.fd`、`OVMF_CODE_4M.secboot.fd`、`OVMF_CODE.fd`、`OVMF_CODE.secboot.fd`，共 4 个 | 4/4 夹具集成；该代 4 个旧输出均纳入字节级复现 | 结构检查；OVMF 3 个变体及 SeaBIOS 有实际渲染记录。legacy 2M Secure Boot 变体只有结构检查，不计入渲染证据。 |
| 8.4.19 / `pve-edk2-firmware 4.2025.05` | 4M 普通及 Secure Boot、`OVMF_CVM_CODE_4M.fd`、`OVMF_CVM_4M.fd`、legacy 2M 普通及 Secure Boot，共 6 个 | 6/6 夹具集成及旧输出复现 | 6/6 结构检查；OVMF 5 个变体及 SeaBIOS 实际渲染，包含 SEV/SNP 路径。 |
| 9.1.9 / `pve-edk2-firmware 4.2025.05-2` | 4M 普通及 Secure Boot、SEV CODE / SEV、TDX，以及 legacy 2M 普通及 Secure Boot，共 7 个 | 旧一代 PVE 9 固件 5 个变体完成旧输出字节级复现：4M、4M Secure Boot、SEV CODE、SEV、TDX；legacy 2M 与 PVE 8 对应文件同哈希。新一代 `4.2026.08-1` 的 7/7 夹具测试另列于下行。 | 7/7 结构检查；OVMF 6 个变体及 SeaBIOS 实际渲染。 |
| PVE 9 新一代固件夹具 / `pve-edk2-firmware 4.2026.08-1` | 4M 普通及 Secure Boot、SEV CODE / SEV、TDX，以及 legacy 2M 普通及 Secure Boot，共 7 个 | 7/7 夹具集成及旧输出复现 | 历史记录：PVE 9.3.1 主机所用 4.2026.08-1 固件的 7 个变体已部署并通过结构/哈希校验；启动画面渲染实测覆盖 OVMF 4M、4M Secure Boot 与 SeaBIOS（SEV/TDX 仅结构校验，需专用平台渲染）。该历史主机记录与本次夹具标签分开理解。 |

A 级结果合计 17/17 新工具固件夹具通过；22/22 历史补丁输出在私有 QA 对照中逐字节复现。历史补丁输出和原版固件不随公开仓库分发。PVE 6 不在新工具支持范围。PVE 7/8/9 的其他小版本未由本次工具逐一测试。

**升级复核（2026-12-26）**：PVE 9 测试节点执行 `apt update && apt upgrade -y`，pve-manager 9.2.20 / qemu-server 9.2.8 升级为 **9.3.1 / qemu-server 9.2.26**（pve-qemu-kvm 11.1.3-7，pve-edk2-firmware 维持 4.2026.08-1）。qemu-server 升级将 `/usr/share/qemu-server/bootsplash.jpg` 恢复为原厂 `d0a5f63f…`，OVMF 固件文件未被覆盖。基于升级后文件用 `boot_logo.py package` 重建 PVE 9 包时，7 个 OVMF 目标识别为已匹配（no-op），仅 splash 列入 TODO；`apply.sh` 替换 splash 后 8/8 目标恢复为项目 Logo（splash 新哈希 `7a03b21d…`），幂等重跑通过。PVE 8.4.21 测试节点仅升级 64 个 Debian 基础安全包，PVE/qemu-server/edk2 文件未变；PVE 7.4-20 测试节点 0 个升级。三节点升级后 `apt list --upgradable` 均为 0。

## `cloudbase-hostname`

该模块只修改 PVE 为 Windows `configdrive2` 生成元数据的原生路径，让短主机名出现在 `openstack/latest/meta_data.json` 顶层。部署前必须对目标节点执行 `bash apply.sh --check`。

| PVE / `qemu-server` | 等级 | 证据与边界 |
| --- | --- | --- |
| 9.2.20 / 9.2.8 | A + B | 历史 Windows Server 2019 端到端验证通过，检查配置盘、插件执行及重启后的活动名称；本次离线补丁和安装器测试 12/12 通过。另有 `qemu-server 9.1-1` 的 GNU patch 离线 dry-run 记录，偏移 -18、无 fuzz，属于补充源代码兼容证据，不是 E2E。 |
| 9.3.1 / 9.2.24 | C | 历史代码级验证：模拟元数据输出补上顶层 `hostname`，Perl 语法及服务检查通过；未做 Windows E2E。 |
| 9.3.1 / 9.2.26 | A（升级复测） | 2026-12-26 节点从 9.2.20/9.2.8 升级后：qemu-server 升级覆盖 `Cloudinit.pm`；GNU patch dry-run rc=0，`apply.sh --check` 通过（3/3 替换、syntax OK），重新 apply 成功（自动备份），插入行 277/352/360，新文件 SHA-256 `de316084…`，`perl -c` OK、`pvedaemon` active。仅宿主机应用验证，未做新的 Windows E2E。 |
| 8.4.21 / 8.4.10 | B | 历史 Windows Server 2025 端到端验证通过，并观察到超过 15 字符的名称截断。 |
| PVE 8 系列，自 `qemu-server 8.2.4` 起 | C，定性 | 原生 Windows 明文密码元数据存在，但不能推出顶层主机名也存在；不是逐版本兼容保证。 |
| PVE 7 / 6 | D，不适用 | 历史上使用另行维护的 GECO 补丁路径。本模块不包含，也不适用于该路径。 |

## 验证边界与不做承诺

- 没有逐一测试每个 PVE 小版本、第三方构建或管理员自定义元数据路径。版本号不能替代目标节点上的 `--check`。
- 集群中每个可能生成 Windows 配置盘的节点都需单独检查；不要把一个节点的代码或包状态当作全群结论。
- 上游可能在未来版本修复缺失字段；如果预检不再匹配，不应强行应用旧补丁。
- boot-logo 的成功离线结构验证不等于对所有虚拟机配置、启动介质或 Secure Boot 组合的认证。

复现命令和本次结果见[验证记录](VERIFICATION.md)。模块细节见 [boot-logo](../modules/boot-logo/README.md) 与 [cloudbase-hostname](../modules/cloudbase-hostname/README.md)。
