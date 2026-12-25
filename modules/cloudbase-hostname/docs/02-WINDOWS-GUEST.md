# Windows 客户机：制作模板、克隆与验收

本流程让每个克隆实例从自己的配置盘取得名称。先在 `<PVE_HOST>` 按[宿主机指南](01-PVE-HOST.md)确认生成器能提供顶层 `hostname`。如果已有模板能正常初始化，先克隆一份验证，不要直接修改母盘。

## 1. 准备模板机

1. 在 PVE 创建虚拟机，操作系统类型选与客户机匹配的 **Windows**。先安装 Windows、VirtIO 存储和网络等驱动，完成系统更新及业务软件安装。暂不接入带实例数据的 Cloud-Init 驱动器。
2. 添加 `serial0`（socket），在 Windows 确认 COM1 可用，便于从首次启动开始观察初始化。启用 PVE 的 QEMU Guest Agent 选项，在客户机安装对应的串行驱动和 Guest Agent 服务。Agent 只用于远程检查，不负责改名。
3. 从 [Cloudbase Solutions 官方页面](https://cloudbase.it/cloudbase-init/) 获取适合系统架构的 Cloudbase-Init 安装包，核验发布者后以管理员身份安装。Cloudbase-Init 采用 Apache-2.0 许可，本仓库不提供安装包。按本机语言核对目标用户和管理员组，选择串口日志输出，向导结束时先不要运行 Sysprep。

## 2. 确认两个阶段的配置

在 Cloudbase-Init 安装目录的 `conf` 下区分 `cloudbase-init-unattend.conf`（Windows 安装阶段）和 `cloudbase-init.conf`（服务阶段）。检查 `Unattend.xml` 的 `specialize` 步骤指向本机安装路径和正确的无人值守配置。不要把一套插件列表盲目覆盖到两个阶段。

| 目的 | 配置时要确认的事项 |
| --- | --- |
| 找到盘 | 将 `ConfigDriveService` 置于 `metadata_services` 的优先位置，允许扫描光驱及所用文件系统。按卷标 `config-2` 识别，不绑定盘符。 |
| 读取主机名 | 在负责改名的阶段保留 `cloudbaseinit.plugins.common.sethostname.SetHostNamePlugin`。显式指定 `plugins` 会替换默认列表，应核对实际生效的项目。 |
| 用户与网络 | 按需启用 `CreateUserPlugin`、`NetworkConfigPlugin`、`SetUserPasswordPlugin`，先保证目标用户存在。要接收下发密码，检查 `inject_user_password`、目标用户名、组和首次登录策略。 |
| 其他任务 | 需要扩容时选 `ExtendVolumesPlugin`；仅在有可信输入时启用 `UserDataPlugin` 或 `LocalScriptsPlugin`。本补丁不需要两者来改名。 |
| 控制重启 | 模板流程建议在相关阶段使用 `allow_reboot=false`，避免插件在 OOBE 中途主动重启。由部署流程安排改名后的重启。 |

具体选项以所装版本的[配置说明](https://cloudbase-init.readthedocs.io/en/latest/config.html)和[插件文档](https://cloudbase-init.readthedocs.io/en/latest/plugins.html)为准。需要维护旧模板时可查阅 [GECO 上游](https://git.geco-it.net/public/Geco-Cloudbase-Init)，尤其要审查依赖旧元数据格式和自动弹盘的脚本。本流程不要求安装这些脚本。

## 3. 封装与克隆

确认 `cloudbase-init` 服务可自动启动、没有待完成的系统更新。保留封装前快照，清理安装介质及临时凭据。用管理员命令提示符进入实际包含 `Unattend.xml` 的目录，例如：

```bat
cd /d "%ProgramFiles%\Cloudbase Solutions\Cloudbase-Init\conf"
"%SystemRoot%\System32\Sysprep\sysprep.exe" /generalize /oobe /unattend:Unattend.xml /shutdown
```

等 Sysprep 成功并完全关机。不要再启动已封装的母机。在 PVE 硬件页添加 **Cloud-Init 驱动器**，选择 `<STORAGE_ID>` 和空闲插槽，确保系统盘优先启动。将关机的虚拟机转换为模板，再用界面克隆，或执行：

```bash
qm clone <TEMPLATE_VMID> <VMID> --full 1 --name '<VM_NAME>'
```

**在第一次开机前**完成以下设置：

- 确认克隆机有自己的配置盘，OS 类型仍为 Windows，Cloud-Init 类型为 `configdrive2`。设定唯一短名，避免点号，长度不超过 15 个字符。
- 通过受控界面设置目标用户、每实例独立的 `<ADMIN_PASSWORD>` 和网络参数（DHCP 或静态地址、网关、DNS）。先选对 OS 类型再设置密码，避免把不适用于 Windows 的密码散列交给客户机。
- 执行 `qm cloudinit update <VMID>`。按[宿主机指南第 4 节](01-PVE-HOST.md)只读挂载实际卷，仅提取 `openstack/latest/meta_data.json` 的顶层 `hostname`。确认名称后卸载，再启动克隆机。

## 4. 首次启动与验收

在 PVE 打开串口控制台或运行 `qm terminal <VMID>`。依次确认发现配置盘、选择 `ConfigDriveService`、执行 `SetHostNamePlugin`、提交新名称。也可在客户机安装目录的 `log` 下查阅当前启动轮次的日志。不要把未脱敏的日志或配置盘内容发到公开渠道。

等待安装及初始化完成。若改名发生在最后一次 OOBE 重启之后，安排一次正常重启。用管理员 PowerShell 对比待生效与当前名称：

```powershell
hostname
$key = 'HKLM:\SYSTEM\CurrentControlSet\Control\ComputerName'
Get-ItemPropertyValue "$key\ComputerName" -Name ComputerName
Get-ItemPropertyValue "$key\ActiveComputerName" -Name ComputerName
Get-Service cloudbase-init, qemu-ga
Get-CimInstance Win32_CDROMDrive | Select-Object Drive, MediaLoaded, VolumeName
```

两处注册表名称与 `hostname` 应在重启后相符（忽略大小写）。另外验证目标用户可登录、网卡和 DNS 符合预期。Agent 可用时在节点交叉检查：

```bash
qm guest cmd <VMID> ping
qm guest exec <VMID> -- cmd /c hostname
```

## 5. 常见问题

| 现象 | 排查顺序 |
| --- | --- |
| 找不到主机名 | 先核对真实配置盘顶层字段，再核对模板插件清单和本次实际加载的服务。`user_data` 中有同名项不代表 `SetHostNamePlugin` 能看到它。 |
| 已提交名称但仍是旧名 | 比对两个注册表值；只有待生效名改变时，完成一次重启。长名在 NetBIOS 兼容模式下只保留前 15 个字符，检查是否重名。 |
| 密码不可用 | 核对 Windows OS 类型、密码注入开关、目标本地账户与密码复杂度策略。必要时通过受控界面重设并重新生成配置盘，不打印密码。 |
| 光驱“无媒体” | 对照设备列表：`ide2: none,media=cdrom` 是空槽；`99EjectDrive` 一类本地脚本则可能在读取后弹出真正的配置盘。核对卷标和执行顺序，按需关闭托盘或完整关机再启动。若从未发现盘，检查设备、驱动和服务发现配置。 |
| 无日志或远程查询失败 | 确认 `serial0`、COM1 和日志输出设置。查看 `cloudbase-init` 服务启动类型、事件及日志，区分执行完退出与启动失败。单独检查 `qemu-ga` 及 VirtIO 串行通道；Agent 离线时仍可用 Windows 控制台核对名称。 |

### 存量实例跳过改名

单独修改元数据通常不会改变实例标识。若盘已正确、没有待生效的新名称，且日志显示插件因已完成而跳过，先备份注册表，并从本机日志确认当前 `<INSTANCE_ID>`。只在维护窗口中针对该实例操作：

```powershell
$plugins = 'HKLM:\SOFTWARE\Cloudbase Solutions\Cloudbase-Init\<INSTANCE_ID>\Plugins'
Get-ItemPropertyValue -Path $plugins -Name SetHostNamePlugin
```

确认路径、完成状态及备份无误后，在管理员 PowerShell 执行 `Remove-ItemProperty -Path $plugins -Name SetHostNamePlugin -Confirm`。不要删除整个 `Plugins` 键，否则可能重复执行账户、网络或其他初始化任务。确保配置盘已装入，完整关机再启动，观察改名是否提交；若禁止自动重启，再正常重启一次并复查活动名称。
