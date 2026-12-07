# 伦敦音乐剧抢票助手

到点提醒你抢特价票（抽签、Rush、当日票、开票日），帮你盯网页上的余票和价格，用 ntfy 推送到手机。**付款永远由你自己点。**

特价规则和便宜票的调查结果见 [[特价票攻略]]，调研和程序工作流的总结见 [[调研与工作流报告]]，程序现在的完整流程图见 [[程序流程图]]。

## 它能做什么

| 功能 | 在哪设置 | 说明 |
|---|---|---|
| 到点提醒 | `config/reminders.toml` | 抽签开放、Rush 放票、当日票、开票日……到点前几分钟推送，点通知直接打开购票页 |
| 网页监控 | `config/watchers.toml` | 定时打开某个网页：出现某段文字、某段文字消失、最低价低于你设的价、页面有变化，就推送 |
| 价格记录 | 自动 | 监控抓到的价格记在 `data/price_history.csv`，可以用 Excel 打开 |

**不做的事**：不绕过排队页（Queue-it）、验证码和限购，也不自动付款。原因：

- 票务网站的条款都禁止机器人，被发现可能封号；
- 英国法律禁止用软件突破限购数量去抢票转卖；
- 英国网上刷卡通常要在银行 App 里确认（3-D Secure），程序也替你按不了。

所以程序负责“准时叫你、替你盯着”，抢的那一下由你自己来。

## 第一次使用

1. 手机装 **ntfy**（App Store / Google Play 搜 “ntfy”），打开后点「+」，Topic 填
   `config/settings.toml` 里 `topic` 那一行引号里的内容，服务器保持默认的 ntfy.sh，点订阅。
   这个 topic 相当于密码，知道的人都能看到你的通知，所以 `config/settings.toml` 不放进 GitHub（见下面「在新电脑上安装」）。
2. 在终端里进入本文件夹，运行：

   ```bash
   ./run.sh test-notify    # 手机应该收到一条测试通知
   ./run.sh upcoming       # 看接下来 7 天会提醒什么（--days 14 看两周）
   ./run.sh                # 在这个终端里运行，Ctrl+C 停止（关掉终端就停）
   ```
3. 想让它关掉终端也一直运行、登录 Mac 后自动启动，就装成后台服务（见下面的「后台服务」）。

其他命令：
- `./run.sh daily`：马上运行一次每天的检查（查网页、预约接下来两天的提醒、推送汇总），加 `--dry-run` 只试跑；
- `./run.sh check`：把所有网页监控立刻跑一遍（加 `--notify` 也推送）；
- `./run.sh validate`：检查配置有没有写错。

配置文件改完保存就行：
- 用每天定时运行的后台服务时，下一次运行才生效，想马上生效就运行 `./run.sh daily`。写错了，几分钟内会推送一条「配置文件有错」；改好之前每天的检查不运行，已经预约的提醒照常推送。
- 用一直运行的程序时，它会自动重新读取；写错了会推送「配置文件有错」，改好之前继续用旧配置。

## Mac 合上盖子还能跑吗？

程序本身不能：合上盖子 Mac 就睡眠，程序跟着暂停，不检查也不推送。醒来以后，开始不到 10 分钟的提醒会补发（会写明“已经开始几分钟了”），更早的就跳过；到了检查时间的网页监控会马上补查。

- 用每天定时运行的后台服务时，已经预约好的提醒由 ntfy 服务器按时推送，Mac 睡着、合着盖也能收到；只有每天那次检查要 Mac 醒着，错过了就在醒来后补跑。
- 开着盖子时屏幕自己熄灭没关系：`./run.sh` 和一直运行的后台服务运行期间，都会阻止 Mac 因为闲置而睡眠（用电池时会多耗一点电）。
- 例外：插着电、接着外接显示器（和键盘鼠标）时，合盖不会睡眠。

要 24 小时盯着，放到一直开着的 Windows 电脑上最合适（见下面「在新电脑上安装」）。2026-12-07 起就是这样运行的。

## 后台服务（关掉终端也能跑）

后台服务没有窗口，关掉终端、VS Code 都不影响，登录 Mac 后自动开始。有两个版本，只能装一个：

| | 每天定时运行（默认） | 一直运行 |
|---|---|---|
| 什么时候运行 | 每天 22:00（英国时间）一次 | 一直开着，出错退出一分钟后自动重开 |
| 提醒怎么发 | 把接下来两天的提醒预约到 ntfy，到点由 ntfy 推送，Mac 睡着、合着盖也能收到 | 程序到点推送，Mac 要醒着 |
| 网页多久查一次 | 每天一次 | 按 `interval_minutes`，几小时一次 |
| 改了配置 | 下一次运行才生效（运行 `./run.sh daily` 马上生效） | 马上生效 |
| Mac 睡眠 | 不影响 | 运行期间不让 Mac 闲置睡眠 |
| 每晚汇总 | 每次运行推送一条「抢票助手每日检查」 | 没有 |

```bash
./run.sh service install            # 安装每天定时运行的版本（装一次就行）
./run.sh service install --always   # 或者：安装一直运行的版本
./run.sh service status             # 看状态（每天定时的版本会显示上次、下次什么时候运行）
./run.sh service stop               # 暂停（下次登录 Mac，或者运行 start 时再开始）
./run.sh service start              # 开始
./run.sh service restart            # 重新启动（只对一直运行的版本有用）
./run.sh service uninstall          # 卸载：停止，撤销 ntfy 上还没推送的预约，再把配置文件移到废纸篓
./run.sh daily                      # 马上运行一次每天的检查
./run.sh daily --dry-run            # 试跑：看会预约哪些提醒，不推送、不预约、不改运行记录
```

- 2026-12-07 起程序改在 Windows 电脑上一直运行，这台 Mac 上的后台服务已经卸载。Mac 要接手时再装回来，但别和 Windows 同时开，不然每条提醒会推送两遍。
- 要从一个版本换成另一个：先 `./run.sh service uninstall`（撤销 ntfy 上还没推送的预约，配置文件移到废纸篓），再 `./run.sh service install` 或 `./run.sh service install --always`。
- 运行时间在 `config/settings.toml` 的 `daily_time` 里改（英国时间，比如 `"21:30"`）。后台服务每 5 分钟看一次时间到没到（没到的话 0.1 秒就退出），所以 Mac 换了时区也按英国时间；Mac 睡着错过了，醒来后几分钟内补跑；登录 Mac 时也会看一次。
- 某一步没成功（比如断网），一小时后会自动再试。
- 配置文件写错了，这次不运行，几分钟内推送「配置文件有错」；没改好的话，到了每天的运行时间再推一次。
- 唯一放在项目文件夹外面的文件是 `~/Library/LaunchAgents/local.ticketbot.plist`。
- 装了后台服务，就不用再在终端里运行 `./run.sh`；想马上检查一次，用 `./run.sh daily`。同时运行也不会重复推送：后开的那个会提示“正在运行”，然后退出（每天的检查会等终端里的那个关掉再补跑）。
- macOS 可能会提示「已添加后台项目」。在「系统设置 → 通用 → 登录项」里能看到它，名字可能显示成 python3.15。在那里把它关掉，登录后就不会自动运行。
- 运行日志照旧写在 `logs/`。后台服务启动出错时，报错写在 `logs/service-errors.log`。
- 移动或改名这个文件夹之前，先运行 `./run.sh service uninstall`；移好以后运行 `./setup.sh`，再运行 `./run.sh service install`。

## 怎么加提醒

`config/reminders.toml` 里已经写好了一批：
- **在用：** New Year Sale、TodayTix Rush、Hamilton 抽签。
- **先停用着：** 其他几部剧的抽签和定时放票，还有国家剧院 Friday Rush。想要哪条，就把那一段的 `enabled = false` 改成 `true`。

要加新的，在文件末尾照这个格式加一段：

```toml
[[reminder]]
id = "my-show-lottery"           # 英文代号，不能和别的重复
title = "某剧抽签开放"            # 推送的标题
days = ["fri"]                   # 每周哪几天：mon tue wed thu fri sat sun，或者写 "daily"
# dates = [2027-01-08]           # 或者写具体日期（days 和 dates 二选一）
times = ["11:00"]                # 几点开始（伦敦时间，24 小时制）
lead_minutes = [5]               # 提前几分钟提醒，可以写多个，比如 [1440, 60, 5]
url = "https://..."              # 点通知打开的网页
message = "£25，每人最多 2 张"    # 推送的正文
enabled = true                   # 暂时不要了就改成 false
```

可选：
- `start` / `end`：只在这段日期内提醒；
- `exclude_dates`：跳过这些日期；
- `priority`：`low` / `default` / `high` / `urgent`；
- `deadline = true`：`times` 写的是截止时间（比如抽签报名截止）。推送会写“截止”，过了截止时间不补发。

## 怎么加网页监控

`config/watchers.toml` 里已经有 4 个在用，每个盯一件事，一发生就推送：
- New Year Sale 公布详情；
- LOVEtheatre 冬季特价开始；
- London Theatre Week 公布；
- 国家剧院 *Glorious Madness* 公布开票消息。

要加新的，在文件末尾加：

```toml
[[watcher]]
id = "my-show-dec20"
name = "某剧 12 月 20 日余票"
url = "https://..."
interval_minutes = 10            # 多久查一次，最少 5 分钟
contains = "某剧剧名"            # 页面上出现这段文字……
not_contains = "Sold out"        # ……而且这段文字消失了，就提醒
# max_price = 25                 # 页面上最低价 ≤ £25 时提醒
# css = ".price"                 # 只看页面上的这一块（可选）
# notify_on_change = true        # 页面内容一有变化就提醒
enabled = true
```

- 写了好几个条件时，要全部满足才提醒；只在情况“变了”的时候推送一次，不会一直刷屏。
- 用 `not_contains` 时最好同时写一个 `contains`（比如剧名），防止网站返回错误页时误报。
- 很多票务网站的座位图是网页打开以后再加载的，普通网页监控看不到。选定具体剧目以后，再针对那个网站做专门的监控。
- 连续 3 次打不开页面会推送一次「监控出错」，之后放慢检查频率（最长 6 小时一次），不会去绕过网站的拦截。

## 文件夹里有什么

| 位置 | 内容 |
|---|---|
| `特价票攻略.md` | 特价规则和便宜票的调查结果（2026-12-03 查的） |
| `调研与工作流报告.md` | 调研结果和程序工作流的总结报告 |
| `程序流程图.md` | 程序现在的流程图和每一步的说明 |
| `config/` | 三个配置文件：`settings.toml`（ntfy 等，只在本机，不放进 GitHub）、`reminders.toml`（提醒）、`watchers.toml`（网页监控）；`settings.example.toml` 是 `settings.toml` 的模板 |
| `ticketbot/` | 程序代码 |
| `tests/` | 自动测试（`.venv/bin/python -m pytest`） |
| `data/` | 程序自己的记录：`state.json`（发过哪些提醒、监控上次的结果，会不断更新）、`price_history.csv`（价格记录，只追加） |
| `logs/` | 运行日志，每月一个文件，只追加；后台服务启动出错的报错在 `service-errors.log` |
| `setup.sh` / `run.sh` | 安装 / 启动（Mac） |
| `.gitignore` | 列出不放进 GitHub 的文件 |
| `.tools/`、`.venv/` | 隐藏文件夹：uv、Python 3.15 和用到的库，约 150 MB |

所有软件都装在这个文件夹里，系统里没有装任何东西；唯一放在外面的是后台服务的配置文件（见上面「后台服务」）。程序本身不会删除任何文件，旧日志不要了可以自己移到废纸篓。移动或改名这个文件夹以后，要重新运行一次 `./setup.sh`；装了后台服务的话，移动之前先卸载，移好再重新安装。

## 在新电脑上安装（从 GitHub 下载）

仓库地址：https://github.com/Ethan-Khalil-Shen/london-theatre-ticket-alerts

GitHub 上没有 `config/settings.toml`，因为它存着 ntfy 的 topic，相当于密码。`data/`（运行记录）、`logs/`（日志）、`.tools/` 和 `.venv/`（每台电脑自己装）也不在仓库里，程序运行时会自己建。

**每台新电脑都要先建 `config/settings.toml`**：把 `config/settings.example.toml` 复制一份，改名为 `settings.toml`，在 `topic = ""` 的引号里填上 topic。要填手机上订阅的那个 topic，找仓库主人私下要，不要发在公开的地方。没建或者没填，程序会提示你怎么做，不会运行。

### Mac

```bash
git clone https://github.com/Ethan-Khalil-Shen/london-theatre-ticket-alerts.git
cd london-theatre-ticket-alerts
# 先照上面建好 config/settings.toml
./setup.sh
./run.sh test-notify
```

然后照上面的「后台服务」装成后台服务。

### Windows（一直开着的电脑）

程序是用 Python 写的，Windows 上也能跑，用一直运行的版本最合适：网页可以按 `interval_minutes` 勤快地查。Windows 版的一键安装脚本还没写，下面是手动步骤，在 PowerShell 里运行。2026-12-07 已经在一台 Windows 11 电脑上照这些步骤装好并验证过：测试全部通过，程序崩溃后开机任务会自动把它重开。

1. 装 git 和 uv（uv 用来装 Python 和程序要用的库；已经装了就跳过），装完关掉 PowerShell 再开一个：
   ```powershell
   winget install --id Git.Git -e
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
2. 下载程序到用户文件夹（不要放在 OneDrive 同步的「文档」「桌面」里）：
   ```powershell
   cd $env:USERPROFILE
   git clone https://github.com/Ethan-Khalil-Shen/london-theatre-ticket-alerts.git
   cd london-theatre-ticket-alerts
   ```
3. 建 `config\settings.toml`，在 `topic = ""` 的引号里填上 topic，保存：
   ```powershell
   Copy-Item config\settings.example.toml config\settings.toml
   notepad config\settings.toml
   ```
4. 安装和检查：`validate` 显示“配置没问题”、测试全部通过、手机收到测试通知，就是装好了。
   ```powershell
   uv sync
   uv run python -m ticketbot validate
   uv run python -m pytest
   uv run python -m ticketbot test-notify
   ```
5. 开机自动运行：用「以管理员身份运行」的 PowerShell，在程序文件夹里运行下面这段，注册计划任务 `LondonTicketAlerts` 并启动。手机收到「抢票助手已启动」，就是在运行了。
   ```powershell
   $repo = (Get-Location).Path
   $py = Join-Path $repo '.venv\Scripts\python.exe'
   $action = New-ScheduledTaskAction -Execute ('"' + $py + '"') -Argument '-m ticketbot run' -WorkingDirectory $repo
   $triggers = @(
     New-ScheduledTaskTrigger -AtStartup
     New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
   )
   $principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$env:USERNAME" -LogonType S4U -RunLevel Limited
   $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
   Register-ScheduledTask -TaskName LondonTicketAlerts -Action $action -Trigger $triggers -Principal $principal -Settings $settings
   Start-ScheduledTask -TaskName LondonTicketAlerts
   ```
   - 直接运行 `.venv` 里的 Python，开机时不依赖 uv，也不用等网络。
   - 登录方式 S4U：不管有没有人登录 Windows 都运行，也不用存密码。
   - 每 5 分钟触发一次，加上「已经在运行就不开新的」：程序崩溃退出后，最多 5 分钟就会自动重开。任务计划程序自带的「失败后重新启动」只管启动失败，管不了运行中途退出，所以要靠这个触发器。
   - 不限运行时长；用电池时也照常运行。
6. 电源设置改成插电时从不睡眠、从不休眠：
   ```powershell
   powercfg /change standby-timeout-ac 0
   powercfg /change hibernate-timeout-ac 0
   ```

日常使用（都在 PowerShell 里）：
- 看它在不在运行：`Get-ScheduledTask LondonTicketAlerts` 的 State 是 Running。日志在程序文件夹的 `logs\ticketbot-年-月.log`。
- 暂时停一下：`Stop-ScheduledTask LondonTicketAlerts`，程序会一起结束；但 5 分钟内触发器又会把它开起来。要一直停着，用 `Disable-ScheduledTask LondonTicketAlerts`，恢复用 `Enable-ScheduledTask LondonTicketAlerts`。
- 更新程序：在程序文件夹里运行 `git pull`；如果 `pyproject.toml` 或 `uv.lock` 变了，再运行 `uv sync`；然后 `Stop-ScheduledTask LondonTicketAlerts`、`Start-ScheduledTask LondonTicketAlerts` 重启一次。

从 Mac 远程操作：两台电脑装上 Tailscale，Windows 打开自带的 OpenSSH 服务器（防火墙只放行 Tailscale 网络里的设备），Mac 上用 `ssh` 就能连过去运行上面这些命令。有两点要注意：
- 在 SSH 里直接启动的程序，断开连接时会被 Windows 一起结束，所以别在 SSH 里直接运行 `ticketbot run`，交给上面的计划任务。
- 中文版 Windows 默认用 GBK 编码输出中文，在 Mac 上会显示成乱码。看日志可以用 `type`，它会原样输出文件里的 UTF-8：`ssh <电脑> "type london-theatre-ticket-alerts\logs\ticketbot-2026-12.log" | tail -n 20`。

Windows 上开始运行以后，在 Mac 上运行 `./run.sh service uninstall` 卸掉 Mac 的后台服务，不然两台电脑会各推送一遍。卸载时会顺便撤销 Mac 已经预约在 ntfy 上、还没推送的提醒。
