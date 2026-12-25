# Windows 读到了配置盘，为什么仍然没有改名？

判断故障发生在哪一层，最有用的是比较三个值：配置盘上提供的短名、Windows 已写入的待生效名称，以及当前活动名称。第一项缺失要查生成端，第二项缺失要查插件输入与状态，只有第三项不符时先检查是否重启。资源管理器中的光驱图标不能替代这些证据。

## 1. 从现象追到字段

| 观察点 | 可复核的现象 | 能得出的结论 |
| --- | --- | --- |
| 发现阶段 | 串口记录显示已经选中 `ConfigDriveService`，并取得了实例标识 | 该轮初始化至少成功读到了元数据，不能简单归因于无光盘 |
| 真实介质 | 只读检查 `config-2`，`openstack/latest/user_data` 有名称，`openstack/latest/meta_data.json` 顶层却没有 `hostname` | 生成端知道名称，但两个消费者拿到的输入不同 |
| 插件阶段 | `SetHostNamePlugin` 找不到名称，实际插件清单中也没有 `UserDataPlugin` | 既没有可用的元数据字段，也没有第二条用户数据处理路径 |
| 修复对照 | 更新配置盘后顶层字段出现；让插件重新执行，先观察到待生效名变化，重启后活动名与命令行结果一致 | 补齐字段解决了输入问题，Windows 的生效时机仍受重启影响 |

在核验过的实现中，`qm cloudinit dump <VMID> meta` 的展示逻辑可能走通用生成函数，而非 Windows 写盘分支。对照实验必须检查实际生成的卷。只提取所需字段，避免输出完整 JSON、用户数据或日志。

## 2. PVE 如何生成 Windows 配置盘

`Cloudinit.pm` 按系统类型选择格式。Windows 使用 `configdrive2` 时，`generate_configdrive2` 先准备用户数据与网络数据。在调用方没有单独提供元数据的情况下，它再生成实例标识并调用 `cloudbase_configdrive2_metadata`。

原生路径有两份不同用途的输入：

- `cloudinit_userdata` 把 `hostname:` 写进 `#cloud-config` 文本。这是供用户数据处理器解释的内容，不是 JSON 的自动补充字段。
- `cloudbase_configdrive2_metadata` 构造顶层 `uuid`、指向 `openstack/content/0000` 的网络配置引用，以及按需提供的 `admin_pass` 和公钥。检查到的原版没有在这里给出 `hostname`。

补丁在调用点传入 `$vmid`，在被调用函数中接收这个参数，再调用原有 `get_hostname_fqdn($conf, $vmid)`。只把返回的短名写到顶层 `hostname`，不把完整域名当成 Windows 计算机名。这样沿用 PVE 的名称拆分和缺省逻辑，也不需要重写网络或密码处理。若管理员通过 `cicustom` 提供完整 `meta`，这条自动生成路径可能被跳过。

## 3. 为什么重生成配置盘后插件仍会跳过

在被检查的 Windows 分支，`cloudbase_gen_instance_id` 根据用户数据与网络数据拼接后的摘要产生实例标识，写在元数据的 `uuid` 字段。将同一份盘的输入所对应的标识、元数据字段和客户机所见实例标识比对，可以把一次插件执行关联到实际介质。这里的标识用于区分实例状态，不是凭据或来源认证。

Cloudbase-Init 的主阶段插件可按实例保存执行结果。`SetHostNamePlugin` 调用元数据服务的 `get_host_name()`；所用 OpenStack 服务直接查顶层 `hostname`，缺失时也可能结束并记录完成。单独补元数据没有改变上述两项摘要输入，所以既有实例可能沿用原来的完成记录。

对新克隆机应在首次启动之前准备好配置盘。对存量机器，先确定当前实例和待生效名称，只有确认被跳过时才按[客户机指南](02-WINDOWS-GUEST.md)清除对应的单个插件值。`allow_reboot=false` 只禁止插件主动重启，不取消 Windows 改名所需的重启。开启 NetBIOS 兼容时，超过 15 字符的短名会截断，规划名称时需要保证截断后仍唯一。

## 4. 原生格式与历史方案不能混用

| 比较项 | PVE 7 的历史 GECO 方案 | 已检查的 PVE 8.4 与 9.2.8 原生路径 |
| --- | --- | --- |
| 主机名 | 旧补丁提供顶层 `hostname` | 默认由用户数据携带，补丁前 JSON 顶层缺失 |
| 账户数据 | 部分字段位于 `meta` 包装对象 | 可直接提供顶层 `admin_pass`，不保证有旧包装对象 |
| 网络 | 旧脚本可读取额外的 `dhcp` 数组 | 使用网络文件引用，不保证提供该数组 |

从 `qemu-server` 8.2.4 引入的 Windows 明文密码元数据支持，不能推导出名称字段也已实现。迁移旧模板后，依赖 `meta` 或 `dhcp` 的本地脚本可能因字段不存在而报错。应分别核对账户和网卡结果，不能把这类错误一概归因于主机名，也不能假定补一个字段就恢复整套旧结构。

## 5. 选择修复位置

**修改客户机模板**适合能统一维护镜像、且允许处理可信用户数据的环境。保留 `UserDataPlugin` 并启用相应的 cloud-config 处理器后，`hostname:` 可以由这条路径消费。显式配置 `plugins` 时遗漏该插件，默认清单不会自动补回它。启用前还要审查其他用户数据指令及脚本的来源；它处理的不只是名称。

**修改宿主机**适合已有大量启用 `SetHostNamePlugin`、但有意不处理用户数据的模板。它避免改变客户机执行策略，代价是每个生成节点都要维护软件包内的改动，升级后重新检查。两条路径若同时启用，应确保输入一致，不让不同配置源争用同一个名称。

## 6. “无媒体”发生在什么时候？

安装 ISO 移除后，`ide2: none,media=cdrom` 仍表示一个光驱设备，但没有介质。真正的 Cloud-Init 卷可能在另一个槽位，Windows 的盘符顺序也不能说明用途。

另一个可复现的机制发生在读取之后：`99EjectDrive` 一类本地任务按卷标定位配置盘并打开托盘。客户机此时显示无媒体，而虚拟化层仍挂有该卷。关闭托盘或完整关机再启动可使其重新可读；仅在客户机内重启不一定复位虚拟托盘。将插件执行顺序与设备、托盘状态对照，才能区分“读完弹出”和“从未发现”。弹盘也不等于清除宿主机上的敏感数据。

## 7. 验证边界

- **PVE 9.2.20 / qemu-server 9.2.8**：Windows Server 2019 端到端验证通过。另一次演练先恢复原版，再用 GNU patch 预演并重新应用，结果与精确替换方式逐字节一致。
- **PVE 8.4.21 / qemu-server 8.4.10**：Windows Server 2025 端到端验证通过，包含存量插件状态处理和 15 字符截断观察。
- **PVE 9.3.1 / qemu-server 9.2.24**：核对函数、执行补丁、语法检查和服务重启，模拟输出由缺少字段变为包含字段。没有据此推断 Windows 实机结果。

以上是特定版本的验证记录，不代表后续版本仍需同样的修改。参阅 [PVE Windows 初始化支持背景](https://bugzilla.proxmox.com/show_bug.cgi?id=4493)、[Cloudbase-Init 插件说明](https://cloudbase-init.readthedocs.io/en/latest/plugins.html)、[用户数据与主机名讨论](https://github.com/cloudbase/cloudbase-init/issues/155)和 [Proxmox 支持讨论](https://github.com/cloudbase/cloudbase-init/issues/181)。
