# SpaceKnife

**SpaceKnife（C 盘哨兵）**是一款 Windows 磁盘空间监测工具。当 C 盘突然少了几 GB，它可以帮你查到哪些文件或文件夹在什么时间段增大了、占用了多少空间。

它会在后台定期记录磁盘空间和文件变化。你可以在托盘面板查看增长排行和近 7 天趋势，也可以生成 HTML 日报。工具以只读方式监测文件，采集记录和报告保存在本机。

适用环境为 **64 位 Windows 10 / 11**，监控目标为 **NTFS 卷**，默认是 `C:`。

## GUI｜用托盘查看 C 盘变化

1. 下载 [Windows 安装包](CDriveSentinel/dist/CDriveSentinel-0.3.5-Setup.exe)，在文件资源管理器中打开。如果使用 [GitHub Releases](https://github.com/Arthur-Hypp/SpaceKnife/releases) 的 Windows ZIP，先完整解压，再双击 `setup.cmd`。
2. 按提示授权安装。在首次设置中选择监控整盘或仅监控自己的用户文件夹，并选择历史记录占用档位。
3. 从任务栏右下角打开 **C 盘哨兵**。也可以从安装目录打开 `SentinelTray.exe`。面板会显示剩余空间、今日增长、文件变化、近 7 天趋势和告警。

首次扫描建立基线，后续扫描才会显示文件增减。「立即扫描」会通知后台采集进程执行一次扫描，「打开日报」会在浏览器中打开报告。

### 安装遇到问题

- **SmartScreen 显示「发布者未知」**。仓库中的 0.3.5 安装包未做数字签名。运行前请确认文件来自本项目，并优先选择有有效签名的发行包。[Microsoft SmartScreen 说明](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation)
- **创建 `Temp\is-*.tmp` 失败（Error 5）**。这是安装器启动时解包到 Windows 临时目录失败。可改用 Windows ZIP，完整解压后从文件资源管理器双击 `setup.cmd`。已安装的用户可直接打开安装目录中的 `SentinelTray.exe`。

## CLI｜用 PowerShell 扫描和生成报告

安装后，在 PowerShell 中进入安装目录。以下使用默认路径。自定义了安装位置或使用解压包时，请进入 `CDriveSentinel.exe` 所在的目录。

```powershell
Set-Location "$env:ProgramFiles\CDriveSentinel"
.\CDriveSentinel.exe status
.\CDriveSentinel.exe paths
.\CDriveSentinel.exe scan-now
.\CDriveSentinel.exe report --top 20
```

`status` 查看采集状态，`paths` 查看配置、数据库和报告的位置，`scan-now` 向正在运行的后台采集进程发送扫描请求。等扫描完成后，`report --top 20` 生成今天的文本和 HTML 报告，也可加 `--day YYYY-MM-DD` 查询留存的历史日期。

如果只想手动对比两次扫描，可以用 `snapshot` 先建立基线，等文件发生变化后再运行一次 `snapshot`，最后运行 `report`。已有后台采集进程时，使用 `scan-now` 即可。

| 命令 | 用途 |
| --- | --- |
| `snapshot` | 在当前终端执行一次扫描，有可比基线时计算差分 |
| `daemon` | 在前台持续采集，按 `Ctrl+C` 停止 |
| `pause` / `resume` | 暂停或恢复后台扫描调度 |
| `--help` | 查看全部命令和参数 |

安装包自带 Python 运行时。注册开机采集任务和读取 NTFS 的 USN 更改日志需要管理员权限，托盘面板可用普通权限运行。

## 从源码运行

推荐使用 **64 位 Python 3.13**，与 GitHub Actions 的构建环境一致。进入仓库根目录后，CLI 只需 Python 标准库。

```powershell
cd CDriveSentinel
python src\main.py setup --no-start
python src\main.py snapshot
python src\main.py status
```

运行源码 GUI 时，从同一目录安装界面依赖，然后启动托盘。可另开一个 PowerShell 窗口，在同一目录运行 `python src\main.py daemon`，为面板持续提供数据。已经启动后台采集时，使用同一份数据目录即可。

```powershell
python -m pip install -r requirements-gui.txt
python gui\tray.py --window
```

首次设置会写入本机 `config.json`。用 `python src\main.py paths` 或 `CDriveSentinel.exe paths` 查看实际位置。源码运行时，其他 CLI 命令的参数与 `CDriveSentinel.exe` 相同。

## 开发与打包

从 `CDriveSentinel/` 目录运行下列命令，可以自检并生成 `dist/CDriveSentinel/`（含 `SentinelTray.exe`、`CDriveSentinel.exe` 和后台用的 `CDriveSentinelDaemon.exe`）。安装 Inno Setup 6 后，运行 `python make_installer.py` 生成 Windows 安装包。

```powershell
python src\main.py selftest
python -m pip install -r requirements-build.txt
python build.py
```

- `CDriveSentinel/src/` 存放采集、CLI 和报告逻辑。
- `CDriveSentinel/gui/` 存放托盘面板和首次设置向导。
- `CDriveSentinel/tools/` 存放诊断与性能测试脚本。
- `CDriveSentinel/docs/` 存放实现细节和历史开发记录。[技术设计](CDriveSentinel/docs/DESIGN.md)
- `.github/workflows/` 和 `signpath/` 存放构建发布与签名配置。[发布与签名说明](signpath/README.md)

项目采用 MIT 许可证。[LICENSE](LICENSE)
