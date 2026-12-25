# PVE 宿主机：从预检到回滚

目标是让节点为 Windows 生成带顶层 `hostname` 的 `config-2` 配置盘。这里改的是节点上的软件包文件，不是集群共享配置。先选一台可停机的克隆机做对照，避免与升级、迁移或其他管理员的修改同时进行。

## 1. 识别适用的代码路径

在 `<PVE_HOST>` 上查看两个版本号，不要把管理界面版本当成 `qemu-server` 包版本：

```bash
pveversion
dpkg-query -W pve-manager qemu-server
dpkg -V qemu-server
```

| PVE | qemu-server | 建议 |
| --- | --- | --- |
| 9.2.20 | 9.2.8 | 已验证 Windows 端到端；按下文操作 |
| 9.3.1 | 9.2.26 | 2026-12-26 升级后重新预检并应用成功（主机侧验证）；未做 Windows E2E |
| 9.3.1 | 9.2.24 | 已验证代码和模拟生成结果；仍需本地克隆验收 |
| 8.4.21 | 8.4.10 | 已验证 Windows 端到端；与上述 9 系列使用同一安装脚本 |
| 8 系列其他版本 | 自 8.2.4 起引入原生 Windows 明文密码元数据 | 这不是主机名支持的版本门槛；未列出的组合没有端到端结论 |
| 7 / 6 | 历史代码路径 | 不运行本脚本、不套用此补丁 |

旧系统应优先评估升级。维护旧版 GECO 方案时，按 [GECO 上游](https://git.geco-it.net/public/Geco-Cloudbase-Init) 的版本说明单独审查 `<GECO_PATCH_DIR>` 内的文件。本仓库不包含该方案。

以下命令在目标节点的模块目录运行，尖括号占位符先替换再执行。确认 `dpkg -V` 报出的既有改动都有记录。检查 VM 的 OS 类型是 Windows，使用 `configdrive2`，有实际的 Cloud-Init 卷，且没有用 `cicustom` 的 `meta=` 覆盖元数据。若已自定义 `meta`，应在自定义源中处理名称，自动生成函数可能根本不会运行。

```bash
qm config <VMID> | grep -E '^(name|ostype|citype|cicustom|ide[0-9]+|sata[0-9]+|scsi[0-9]+):'
```

将 `name` 设为目标短名 `<VM_NAME>`。需要设置 `<ADMIN_PASSWORD>` 时用受控管理界面，不在命令历史或工单里记录它。配置盘和临时转换件都按敏感数据处理。

## 2. 准备与预检

使用节点自带的 Bash、Perl、PVE Perl 依赖及 GNU 常用工具。以下安装的 `patch` 用于独立核对差异，`jq` 用于只读提取指定字段；`apply.sh` 本身不调用它们。

```bash
apt update
apt install patch jq
FILE=/usr/share/perl5/PVE/QemuServer/Cloudinit.pm
perl -c "$FILE"
bash apply.sh --check
```

预检不要求 root，但要能读取目标、加载 PVE 依赖并写入临时目录。预期三项计数均为 `1`，随后看到 `syntax OK` 和 `CHECK PASSED`。若文件缺失、是符号链接、已修改或语法检查失败，先定位原因，不要删掉安全检查。`perl -c` 会加载模块，务必先确认源码可信。

可选：在同一目录用 GNU patch 检查上下文，不会正式写入。若有偏移或模糊匹配，先审阅周边代码。不要把 dry-run 成功当作运行时验证。

```bash
patch --dry-run --batch --forward -p0 -d "$(dirname "$FILE")" < cloudbase-hostname.patch
```

## 3. 应用到 PVE 9 或 8.4 系列的匹配节点

预检通过且确认原版确实缺字段后，以 root 执行。逐步检查退出状态；任何一步失败都停止，不要继续重启或更新配置盘。

```bash
bash apply.sh && perl -c "$FILE" && systemctl restart pvedaemon
systemctl is-active pvedaemon
```

脚本在目标目录生成临时文件，先检查替换次数与语法，再设置 `0644`、`root:root`，核对备份内容，最后同目录重命名替换。记下输出的备份路径和对应包版本。若备份名冲突或属主设置失败，原文件不会被替换。服务应为 `active`。脚本不代为重启服务或虚拟机。

## 4. 从真实配置盘验收

在测试机关机时执行 `qm cloudinit update <VMID>`。从 `qm config` 的 Cloud-Init 设备行取逗号之前的完整卷标识，形式为 `<STORAGE_ID>:<VOLUME>`。不要按插槽号猜测，也不要把空的安装光驱当成配置盘。部分版本的 `qm cloudinit dump <VMID> meta` 与 Windows 实际生成路径不同，不用它作为验收依据。

下例适用于 `pvesm path` 能解析为本地 raw 文件或块设备的存储。若是 qcow2 文件，将 `format` 改为 `qcow2`；其他后端请按存储说明导出只读副本，勿在运行中的磁盘上转换。

```bash
(
    set -eu
    umask 077
    image=$(pvesm path '<STORAGE_ID>:<VOLUME>')
    format=raw
    work=$(mktemp -d)
    cleanup() {
        if mountpoint -q "$work/mnt"; then umount "$work/mnt" || return 1; fi
        rm -f "$work/drive.raw"
        rmdir "$work/mnt" "$work"
    }
    trap cleanup EXIT
    mkdir "$work/mnt"
    if [ "$format" = qcow2 ]; then
        qemu-img convert -f qcow2 -O raw "$image" "$work/drive.raw"
        image="$work/drive.raw"
    fi
    mount -o loop,ro,nosuid,nodev,noexec "$image" "$work/mnt"
    jq -er '.hostname | select(type == "string" and length > 0)' \
        "$work/mnt/openstack/latest/meta_data.json"
)
```

只应输出预期的短主机名。没有输出或退出码非零时，检查卷、生成节点、OS 类型和自定义元数据。卸载失败时先处理占用，再手动清理私有临时目录。启动测试机，按[客户机指南](02-WINDOWS-GUEST.md)核对插件执行、活动计算机名、网络及登录；必要时在重启后再验一次。

## 5. 升级与人工回滚

每次更新 `qemu-server` 后重查版本和 `bash apply.sh --check`。若预检通过，说明旧目标行仍匹配，先看真实配置盘是否还缺字段，再决定是否重新应用。若拒绝，区分补丁仍在、上游已修复、源码变化和依赖异常。不要强行重复应用，也不要拿旧版备份覆盖新版包。2026-12-26 在 PVE 9.3.1 / qemu-server 9.2.26 上实测：升级覆盖 `Cloudinit.pm` 后，重新执行 `apply.sh --check` 与应用成功，`perl -c` 通过、`pvedaemon` active。

回滚时确认备份属于**本节点当前软件包版本**。以 root 执行，替换下方时间戳占位符：

```bash
FILE=/usr/share/perl5/PVE/QemuServer/Cloudinit.pm
BACKUP='/root/Cloudinit.pm.bak-<时间戳>'
perl -c "$BACKUP" && cp -p -- "$BACKUP" "$FILE" && perl -c "$FILE" && systemctl restart pvedaemon
systemctl is-active pvedaemon
```

恢复成功后重新执行 `qm cloudinit update <VMID>`，只读核对配置盘是否回到原有结构。宿主机恢复不撤销 Windows 内已完成的改名或插件状态。若回滚是为了演练，再次应用前从第 2 节重新开始。
