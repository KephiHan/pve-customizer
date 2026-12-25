# 验证方法与记录

本文给出离线复现入口及 2026-12-25 本地结果。固件夹具和历史补丁输出不包含在公开仓库中，因此公开克隆可运行通用测试，但完整夹具集成结果需要自行提供匹配 PVE 的原版 FD。

## boot-logo Python 测试

安装 Python 3.9+ 与 Pillow，然后从仓库根目录运行：

```bash
python -m pip install -r modules/boot-logo/requirements.txt
python -m unittest discover -s modules/boot-logo/tests -p "test_*.py" -v
```

未设置夹具环境变量时，依赖原版固件的集成测试会跳过。提供三代 PVE 的原版固件目录和原版 splash 后，设置：

```bash
export BOOT_LOGO_FIXTURE_PVE7=/path/to/pve7-fds
export BOOT_LOGO_FIXTURE_PVE8=/path/to/pve8-fds
export BOOT_LOGO_FIXTURE_PVE9=/path/to/pve9-fds
export BOOT_LOGO_FIXTURE_SPLASH=/path/to/bootsplash.jpg
python -m unittest discover -s modules/boot-logo/tests -p "test_*.py" -v
```

从对应 PVE 安装中复制 `/usr/share/pve-edk2-firmware` 下列出的原版 `.fd` 文件；平铺目录只需保留文件 basename，测试按 PVE 清单匹配。PVE 8/9 的 legacy 2M 文件也以 basename 放在该平铺目录。原版 `bootsplash.jpg` 来自 `/usr/share/qemu-server/bootsplash.jpg`。公开仓库不携带固件夹具。

## CLI 自检与包内验证

查看实际入口与选项：

```bash
python modules/boot-logo/boot_logo.py --help
```

针对原版 FD 执行结构检查：

```bash
python modules/boot-logo/boot_logo.py verify --mode stock --input /path/to/stock.fd
```

针对包内已补丁 FD 与它对应的原版文件复核载荷及差异：

```bash
python modules/boot-logo/boot_logo.py verify --mode patched --input /path/to/package/pve9-firmware/OVMF_CODE_4M.fd --assets-dir /path/to/package/payload --reference /path/to/stock/OVMF_CODE_4M.fd
```

上例的输入路径是包目录内产物示例，按实际 PVE 主版本和文件名替换。多文件时可使用 `--input` 后接多个文件，并用 `--reference-dir` 指向同名原版 FD 的平铺目录。

## 安装器沙箱

先按模块构建包，再提供同版本原版 FD 平铺目录和原版 splash：

```bash
bash modules/boot-logo/tests/test_apply_sandbox.sh --package /path/to/built-pkg --pve 9 --stock-dir /path/to/flat-stock-dir --stock-splash /path/to/bootsplash.jpg
```

`--pve` 可替换为 `7` 或 `8`。沙箱将包复制到临时目录，把安装器中的生产目标重定向到沙箱，并通过 PATH shim 模拟版本命令和故障；不会触碰真实 `/usr/share` 或 `/root`。测试覆盖 dry-run、哈希拒绝、锁、备份、重复应用、恢复和替换失败回滚。

## cloudbase-hostname

从仓库根目录运行离线测试：

```bash
cd modules/cloudbase-hostname && bash tests/test_cloudbase.sh
```

可单独用 GNU patch 核对补丁上下文。该命令只做 dry-run，不修改文件：

```bash
FILE=/usr/share/perl5/PVE/QemuServer/Cloudinit.pm
patch --dry-run --batch --forward -p0 -d "$(dirname "$FILE")" < cloudbase-hostname.patch
```

在目标 PVE 节点实际预检时，从 `modules/cloudbase-hostname` 目录运行：

```bash
bash apply.sh --check
```

预检要求三处源码替换各匹配一次，并通过 `perl -c`；它使用临时副本，不备份、不安装。GNU patch dry-run 是独立上下文检查，不代替脚本预检或 Windows E2E。

## 本次离线结果

本地环境：Python 3.14.4、Pillow 12.3.0、Git Bash 5.3.9。日期：2026-12-25。

| 检查 | 结果 |
| --- | --- |
| `unittest` | 51 tests，OK：18 assets、21 firmware、12 layout/package；含 17 个 FD 夹具集成、三个 PVE 主版本打包，以及 16-bit/大小端/浮点灰度归一化、已匹配固件 no-op 打包测试。 |
| 历史输出对照，私有 QA | 22/22 字节完全一致：PVE 7 旧代 4 个、PVE 8 6 个、PVE 9 旧代 5 个、PVE 9 `4.2026.08-1` 7 个。历史补丁输出不公开分发。 |
| 安装器沙箱 | PVE 7：19 PASS；PVE 8：20 PASS；PVE 9：20 PASS。合计 59 PASS、0 FAIL、0 SKIP。含目标被改动时 RESTORE.sh 拒绝、替换后收到信号自动回滚、以及 RESTORE.sh 保留被占用的非自有临时路径（哨兵）用例。 |
| Cloudbase 离线测试 | 12 PASS、0 FAIL；补丁输出与原始补丁逐字节一致，SHA-256 `FD689FF4A6F70FB83F9AE612CF63ED36D7FC6F23A0954089F10BC05CA9EB4A63`。 |
| GNU patch 补充检查 | `qemu-server 9.1-1` dry-run 偏移 -18、无 fuzz；三处替换计数 `n1=n2=n3=1`。 |
| 三种包构建 | PVE 7：14 files / 11,439,482 B；PVE 8：16 files / 19,291,522 B；PVE 9：17 files / 23,488,001 B；44/44 `MANIFEST.sha256` 条目通过。 |
| 依赖兼容性 | 代码只使用 Pillow 8.1 已提供的 API（`getpalette()` 无参形式与基础常量）；实际离线运行环境为 Pillow 12.3.0，PVE 7 的 `python3-pil`（8.1.x）不在本次运行环境内。 |

本次没有修改或测试真实 PVE 宿主机、Windows 客户机。历史实机证据按[版本矩阵](VERSION-MATRIX.md)标为 B，不应与上述本次离线结果混为一谈。

## 可选实机验证流程

只在可丢弃的测试节点和测试虚拟机上执行，并先确认备份与控制台访问可用。

boot-logo：在目标主机对包运行 `bash apply.sh --dry-run`，确认目标和基线后再应用。冷启动测试虚拟机，分别测试 UEFI 与 SeaBIOS 配置；确认画面后用包备份目录中的 `RESTORE.sh` 演练恢复。

cloudbase-hostname：运行 `bash apply.sh --check`，确认匹配后应用并保留脚本输出的备份；运行 `perl -c /usr/share/perl5/PVE/QemuServer/Cloudinit.pm`，重启 `pvedaemon`，对关机测试 VM 执行 `qm cloudinit update <VMID>`。只读挂载实际配置盘，只提取 `openstack/latest/meta_data.json` 顶层 `hostname`，不要输出整份元数据；再按 Windows 模块指南验收克隆机名称。

## 敏感数据

配置盘、元数据和 Cloudbase-Init 日志可能含明文密码、主机名或其他实例信息。提交问题时不要附上未经脱敏的元数据、日志、固件或安装包报告。
