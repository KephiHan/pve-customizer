# 让 Windows 克隆机使用 PVE 中的虚拟机名称

如果 Windows 已经读到 Cloud-Init 配置盘，网络也能初始化，但重启后仍沿用旧计算机名，先检查 `openstack/latest/meta_data.json`。本模块为 PVE 的 Windows `configdrive2` 生成器补上顶层 `hostname`，让已有模板中的 `SetHostNamePlugin` 能直接取得短主机名。无需为此启用客户机脚本执行，也不改变密码、网络或 Linux 元数据的生成方式。

在下表核验过的原版中，名称在 `user_data` 的 `hostname:` 里，而 `SetHostNamePlugin` 只查元数据顶层。模板若自定义插件列表且没有 `UserDataPlugin`，就不会解析那段用户数据。若当前模板已能通过用户数据正确改名，通常不必修改宿主机。

**“无媒体”要单独判断。** 安装盘移除后留下的空光驱和初始化结束后主动弹盘的本地脚本，都能让 Windows 显示“无媒体”。先看串口日志是否已发现 `config-2`，再判断是否真的缺盘。

## 验证范围

| PVE（pve-manager） | qemu-server | 已有证据 |
| --- | --- | --- |
| 9.2.20 | 9.2.8 | Windows Server 2019 端到端通过：配置盘、插件执行、重启后的活动名称一致 |
| 9.3.1 | 9.2.26 | 2026-12-26 升级复测：qemu-server 9.2.8→9.2.26 升级覆盖后，`apply.sh --check`/应用成功，语法与 `pvedaemon` 检查通过；未做 Windows 端到端 |
| 9.3.1 | 9.2.24 | 代码级验证：原版模拟输出缺字段；应用后语法、服务和模拟输出通过，未做 Windows 端到端验证 |
| 8.4.21 | 8.4.10 | Windows Server 2025 端到端通过，并观察到长名称截断 |
| 8 系列，自原生支持引入起 | 8.2.4 起 | 原生支持 Windows 明文密码元数据，不等于提供顶层主机名；不是全系列适配承诺 |
| 7 / 6 | 旧版 | 历史方案使用另行维护的 GECO 补丁，本模块不适用，也不附带这些补丁 |

版本号不能替代预检。其他包版本、第三方修改版及自定义 `meta` 的环境需要另行核对。集群中每个可能生成配置盘的节点都要单独检查。

## 快速开始

在维护窗口内，将本目录复制到目标节点，进入该目录。先备份环境，在测试克隆机上验证。命令中的尖括号表示待替换的值。

1. 运行 `bash apply.sh --check`。三处匹配必须各为一次，且 `perl -c` 成功。预检只用临时副本。
2. 以 root 运行 `bash apply.sh`，记下输出的 `/root/Cloudinit.pm.bak-<时间戳>`，再执行 `systemctl restart pvedaemon`。不要再叠加应用 `.patch`。
3. 为已关机的测试机执行 `qm cloudinit update <VMID>`，按[宿主机指南](docs/01-PVE-HOST.md)只读挂载配置盘，确认顶层 `hostname` 等于 `<VM_NAME>` 的短名。**不要公开整份元数据**，其中可能有明文密码。
4. 首次启动并完成必要的重启后，在 Windows 运行 `hostname`，或通过 `qm guest exec <VMID> -- cmd /c hostname` 验收。
5. 若需回滚，按宿主机指南用同版本备份还原 `Cloudinit.pm`，运行 `perl -c`，重启 `pvedaemon` 并更新配置盘。回滚不会自动改回 Windows 已生效的名称。

`bash apply.sh --help` 查看用法。脚本遇到重复应用、匹配缺失或重复时会拒绝安装。离线回归测试：在此目录执行 `bash tests/test_cloudbase.sh`（Bash、Perl、GNU patch 和常用 GNU 工具；支持 Git Bash）。

## 部署前需要知道

- 短名建议不超过 **15 个字符**。启用 NetBIOS 兼容时会截断，长名称可能因此重名。
- `allow_reboot=false` 时，若 OOBE 没有在改名后重启，需要再重启一次。存量实例还可能需要先清除本实例的 `SetHostNamePlugin` 完成状态，不能只换盘。
- `qemu-server` 升级可能覆盖修改。升级后重新预检并核对实际输出；若上游已经补齐字段，停止打补丁。（2026-12-26 已在 PVE 9.3.1 / qemu-server 9.2.26 上升级覆盖后重新预检并应用成功。）

## 文档和相关工作

- [宿主机：安装、挂载验收、升级与回滚](docs/01-PVE-HOST.md)
- [Windows：制作模板、克隆与故障定位](docs/02-WINDOWS-GUEST.md)
- [技术分析：元数据路径、实例状态与两种修复选择](docs/TECHNICAL-ANALYSIS.md)

相关社区实践：[GECO-IT/Geco-Cloudbase-Init](https://git.geco-it.net/public/Geco-Cloudbase-Init)、[shiharuharu/Geco-Cloudbase-Init](https://github.com/shiharuharu/Geco-Cloudbase-Init)、[Pinous-Heberg/proxmox-win-cloudinit](https://github.com/Pinous-Heberg/proxmox-win-cloudinit)、[davidhood2/cloudbase-init](https://github.com/davidhood2/cloudbase-init)、[oneclickvirt/pve](https://github.com/oneclickvirt/pve)。

这里聚焦已有原生 Windows 分支的主机，只补一个顶层字段。除 PVE 9.2.x 的实机结果外，还记录了 9.3.x 指定版本的代码复检，以及从备份恢复后重新打补丁、对照两种应用方式输出的结果。安装脚本把 `--check`、语法检查和自动备份放在同一流程中。仓库不分发上述项目的配置、脚本或安装包，来源与授权见[项目声明](../../NOTICE.md)。
