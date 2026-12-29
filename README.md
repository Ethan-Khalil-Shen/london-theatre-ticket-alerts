# London Theatre Ticket Alerts

<p align="center"><em>Get reminded on time for London theatre discount tickets, and let a script watch ticket pages for you. Payment is always yours to make.</em></p>

<p align="center">
  <img alt="Language: Python" src="https://img.shields.io/badge/Python-3-blue">
  <img alt="Platforms: macOS and Windows" src="https://img.shields.io/badge/Runs%20on-macOS%20%7C%20Windows-lightgrey">
  <img alt="License: PolyForm Noncommercial 1.0.0" src="https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-orange">
</p>

> Screenshots coming soon — an example ntfy notification on a phone.

London Theatre Ticket Alerts reminds you when it is time to go for discount tickets (lotteries, Rush, day seats, on-sale days), watches web pages for availability and prices, and pushes notifications to your phone with [ntfy](https://ntfy.sh). **Payment is always done by you.**

Notes on discount rules and cheap tickets, the research and workflow summary, and the current program flow chart are in the Chinese documents [`特价票攻略.md`](特价票攻略.md), [`调研与工作流报告.md`](调研与工作流报告.md) and [`程序流程图.md`](程序流程图.md).

## What it does

| Feature | Where to configure | Description |
|---|---|---|
| Scheduled reminders | `config/reminders.toml` | Lottery openings, Rush releases, day seats, on-sale days… sends a notification a few minutes before the time; tapping it opens the ticket page. |
| Web-page monitoring | `config/watchers.toml` | Opens a web page on a schedule and notifies you when a piece of text appears, a piece of text disappears, the lowest price drops below your threshold, or the page changes. |
| Price history | Automatic | Prices picked up by monitoring are recorded in `data/price_history.csv`, which can be opened in Excel. |

**What it does not do:** it does not bypass queue pages (Queue-it), CAPTCHAs or purchase limits, and it never pays automatically. Reasons:

- Ticketing sites' terms prohibit bots, and being caught may get an account banned.
- UK law prohibits using software to exceed purchase limits in order to buy tickets for resale.
- Online card payments in the UK usually require confirmation in the bank's app (3-D Secure), which a program cannot do for you.

So the program is responsible for calling you on time and keeping watch; the actual purchase is up to you.

## First run

1. Install **ntfy** on your phone (search for "ntfy" on the App Store / Google Play), tap "+", enter the topic from the `topic` line in `config/settings.toml`, keep the default server ntfy.sh, and subscribe.
   The topic works like a password: anyone who knows it can see your notifications, so `config/settings.toml` is not committed to GitHub (see "Installing on a new computer" below).
2. In a terminal, go to this folder and run:

   ```bash
   ./run.sh test-notify    # your phone should receive a test notification
   ./run.sh upcoming       # list reminders for the next 7 days (--days 14 for two weeks)
   ./run.sh                # run in this terminal; Ctrl+C to stop (stops when the terminal closes)
   ```
3. To keep it running after the terminal is closed and start it automatically when you log in to the Mac, install it as a background service (see "Background service" below).

Other commands:
- `./run.sh daily`: run the daily check now (check web pages, schedule reminders for the next two days, push a summary); add `--dry-run` for a trial run.
- `./run.sh check`: run all web-page watchers immediately (add `--notify` to also push).
- `./run.sh validate`: check the configuration for errors.

Saving a changed configuration file is enough:
- With the daily background service, changes take effect at the next run; run `./run.sh daily` to apply them now. If the configuration has an error, a "configuration error" notification is pushed within a few minutes; until it is fixed, the daily check does not run, while already scheduled reminders are still delivered.
- With the always-running program, the configuration is reloaded automatically; if it has an error, a "configuration error" notification is pushed and the old configuration stays in use until it is fixed.

## Does it keep running when the Mac lid is closed?

Not by itself: closing the lid puts the Mac to sleep, and the program pauses with it, neither checking nor pushing. After waking, reminders that started less than 10 minutes ago are sent late (marked as having started a few minutes ago); older ones are skipped. Web-page watchers whose check time has passed are checked immediately.

- With the daily background service, scheduled reminders are delivered on time by the ntfy server, so they arrive even while the Mac is asleep or the lid is closed; only the daily check needs the Mac awake, and it runs after waking if missed.
- The display turning off while the lid is open is fine: while `./run.sh` or the always-running background service is running, the Mac is kept from idle sleep (which uses a little more battery).
- Exception: when plugged in and connected to an external display (and keyboard/mouse), closing the lid does not sleep the Mac.

For 24-hour monitoring, an always-on Windows PC is the best fit (see "Installing on a new computer" below). It has been run this way since 2026-12-07.

## Background service (keeps running after the terminal is closed)

The background service has no window; closing the terminal or VS Code does not affect it, and it starts automatically when you log in to the Mac. There are two variants; install only one:

| | Daily scheduled run (default) | Always running |
|---|---|---|
| When it runs | Once a day at 22:00 (UK time) | Always on; restarts one minute after an error exit |
| How reminders are sent | Schedules the next two days of reminders with ntfy, which delivers them on time even if the Mac is asleep or the lid is closed | The program pushes at the scheduled time; the Mac must be awake |
| How often web pages are checked | Once a day | According to `interval_minutes`, every few hours |
| Configuration changes | Take effect at the next run (run `./run.sh daily` to apply now) | Take effect immediately |
| Mac sleep | Not affected | Prevents idle sleep while running |
| Nightly summary | Pushes a daily-check summary on each run | None |

```bash
./run.sh service install            # install the daily scheduled variant (once)
./run.sh service install --always   # or: install the always-running variant
./run.sh service status             # show status (the daily variant shows the last and next run)
./run.sh service stop               # pause (starts again at next login or with start)
./run.sh service start              # start
./run.sh service restart            # restart (only useful for the always-running variant)
./run.sh service uninstall          # uninstall: stop, cancel reminders scheduled with ntfy but not yet delivered, move config to Trash
./run.sh daily                      # run the daily check now
./run.sh daily --dry-run            # trial run: show which reminders would be scheduled; no push, no scheduling, no state change
```

- Since 2026-12-07 the program runs continuously on a Windows PC, and the background service on the Mac has been uninstalled. Reinstall it if the Mac should take over, but do not run both at the same time, or every reminder will be pushed twice.
- To switch from one variant to the other: first `./run.sh service uninstall` (cancels reminders scheduled with ntfy but not yet delivered and moves the configuration file to the Trash), then `./run.sh service install` or `./run.sh service install --always`.
- The run time is set by `daily_time` in `config/settings.toml` (UK time, e.g. `"21:30"`). The background service checks every 5 minutes whether the time has come (and exits in 0.1 seconds if not), so it follows UK time even if the Mac changes time zone; if the Mac was asleep and missed it, it runs within a few minutes after waking; it also checks at login.
- If a step fails (for example, no network), it retries automatically one hour later.
- If the configuration has an error, the run is skipped and a "configuration error" notification is pushed within a few minutes; if still not fixed, it is pushed again at the next daily run time.
- The only file placed outside the project folder is `~/Library/LaunchAgents/local.ticketbot.plist`.
- With the background service installed, there is no need to run `./run.sh` in a terminal; use `./run.sh daily` to check immediately. Running both at once does not cause duplicate pushes: the later one reports that it is already running and exits (the daily check waits for the terminal one to close and then runs).
- macOS may show a "background item added" notice. It appears under System Settings → General → Login Items, possibly named python3.15. Turning it off there stops it from running automatically after login.
- Logs are written to `logs/` as usual. Errors while the background service starts are written to `logs/service-errors.log`.
- Before moving or renaming this folder, run `./run.sh service uninstall`; afterwards run `./setup.sh`, then `./run.sh service install`.

## Adding reminders

`config/reminders.toml` already contains a set of reminders:
- **Enabled:** New Year Sale, TodayTix Rush, Hamilton lottery.
- **Disabled for now:** lotteries and scheduled releases for several other shows, and the National Theatre Friday Rush. To enable one, change `enabled = false` to `true` in that block.

To add a new one, append a block at the end of the file in this format:

```toml
[[reminder]]
id = "my-show-lottery"           # identifier, must be unique
title = "Show lottery opens"     # notification title
days = ["fri"]                   # days of the week: mon tue wed thu fri sat sun, or "daily"
# dates = [2027-01-08]           # or specific dates (use either days or dates)
times = ["11:00"]                # start time (London time, 24-hour)
lead_minutes = [5]               # minutes in advance; several allowed, e.g. [1440, 60, 5]
url = "https://..."              # page opened when the notification is tapped
message = "£25, max 2 per person" # notification body
enabled = true                   # set to false to disable temporarily
```

Optional:
- `start` / `end`: only remind within this date range;
- `exclude_dates`: skip these dates;
- `priority`: `low` / `default` / `high` / `urgent`;
- `deadline = true`: `times` is a deadline (e.g. lottery entry deadline). The notification says "deadline", and nothing is sent late after the deadline.

## Adding web-page watchers

`config/watchers.toml` already has 4 enabled watchers, each watching one thing and pushing when it happens:
- New Year Sale details announced;
- LOVEtheatre winter sale started;
- London Theatre Week announced;
- National Theatre *Glorious Madness* on-sale announcement.

To add a new one, append at the end of the file:

```toml
[[watcher]]
id = "my-show-dec20"
name = "Show tickets on 20 December"
url = "https://..."
interval_minutes = 10            # check interval, minimum 5 minutes
contains = "Show name"           # this text appears on the page…
not_contains = "Sold out"        # …and this text has disappeared: notify
# max_price = 25                 # notify when the lowest price on the page is ≤ £25
# css = ".price"                 # only look at this part of the page (optional)
# notify_on_change = true        # notify whenever the page content changes
enabled = true
```

- When several conditions are set, all must be met; a notification is sent only once when the situation changes, so it does not spam.
- When using `not_contains`, it is best to also set a `contains` (such as the show name), to avoid false alarms when the site returns an error page.
- Many ticketing sites load the seat map after the page opens, which ordinary page monitoring cannot see. Once a specific show is chosen, dedicated monitoring can be built for that site.
- After 3 consecutive failures to open a page, one "watcher error" notification is pushed, and checks then slow down (to at most once every 6 hours); the program never tries to get around a site's blocking.

## What's in the folder

| Location | Contents |
|---|---|
| `特价票攻略.md` | Research on discount rules and cheap tickets (checked on 2026-12-03) |
| `调研与工作流报告.md` | Summary report of the research and the program workflow |
| `程序流程图.md` | Current program flow chart with step-by-step notes |
| `config/` | Three configuration files: `settings.toml` (ntfy etc., local only, not on GitHub), `reminders.toml` (reminders), `watchers.toml` (web-page watchers); `settings.example.toml` is the template for `settings.toml` |
| `ticketbot/` | Program code |
| `tests/` | Automated tests (`.venv/bin/python -m pytest`) |
| `data/` | Records kept by the program: `state.json` (reminders sent, last watcher results; updated continuously), `price_history.csv` (price history, append-only) |
| `logs/` | Run logs, one file per month, append-only; background-service startup errors go to `service-errors.log` |
| `setup.sh` / `run.sh` | Install / run (Mac) |
| `.gitignore` | Lists files not committed to GitHub |
| `.tools/`, `.venv/` | Hidden folders: uv, Python 3.15 and required libraries, about 150 MB |

All software is installed inside this folder; nothing is installed system-wide. The only file outside is the background-service configuration (see "Background service" above). The program itself never deletes any files; old logs can be moved to the Trash manually. After moving or renaming the folder, run `./setup.sh` again; if the background service is installed, uninstall it before moving and reinstall afterwards.

## Installing on a new computer (from GitHub)

Repository: https://github.com/Ethan-Khalil-Shen/london-theatre-ticket-alerts

`config/settings.toml` is not on GitHub because it stores the ntfy topic, which works like a password. `data/` (run records), `logs/` (logs), `.tools/` and `.venv/` (installed per computer) are not in the repository either; the program creates them when it runs.

**On every new computer, first create `config/settings.toml`**: copy `config/settings.example.toml`, rename the copy to `settings.toml`, and fill in the topic inside the quotes of `topic = ""`. Use the topic subscribed on your phone; choose a long, hard-to-guess topic and never post it publicly. If it is missing or empty, the program explains what to do and does not run.

### Mac

```bash
git clone https://github.com/Ethan-Khalil-Shen/london-theatre-ticket-alerts.git
cd london-theatre-ticket-alerts
# first create config/settings.toml as described above
./setup.sh
./run.sh test-notify
```

Then install it as a background service as described in "Background service".

### Windows (always-on computer)

The program is written in Python and also runs on Windows; the always-running mode suits it best, so web pages can be checked frequently according to `interval_minutes`. A one-click Windows installer has not been written yet; the manual steps below are run in PowerShell. On 2026-12-07 it was installed and verified this way on a Windows 11 computer: all tests passed, and the startup task restarts the program automatically after a crash.

1. Install git and uv (uv installs Python and the required libraries; skip if already installed), then close and reopen PowerShell:
   ```powershell
   winget install --id Git.Git -e
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
2. Download the program into your user folder (not into OneDrive-synced "Documents" or "Desktop"):
   ```powershell
   cd $env:USERPROFILE
   git clone https://github.com/Ethan-Khalil-Shen/london-theatre-ticket-alerts.git
   cd london-theatre-ticket-alerts
   ```
3. Create `config\settings.toml` and fill in the topic inside the quotes of `topic = ""`, then save:
   ```powershell
   Copy-Item config\settings.example.toml config\settings.toml
   notepad config\settings.toml
   ```
4. Install and check: if `validate` reports that the configuration is fine, all tests pass, and the phone receives the test notification, the installation is complete.
   ```powershell
   uv sync
   uv run python -m ticketbot validate
   uv run python -m pytest
   uv run python -m ticketbot test-notify
   ```
5. Start automatically at boot: in an **administrator** PowerShell, run the following in the program folder to register and start the scheduled task `LondonTicketAlerts`. When the phone receives the "started" notification, it is running.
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
   - It runs the Python inside `.venv` directly, so it does not depend on uv at boot and does not wait for the network.
   - S4U logon: it runs whether or not anyone is logged in to Windows, and no password is stored.
   - Triggered every 5 minutes, combined with "do not start a new instance if already running": after a crash, the program is restarted within 5 minutes at most. The Task Scheduler's built-in "restart on failure" only covers startup failures, not exits while running, hence this trigger.
   - No execution time limit; runs on battery too.
6. Set power options so the PC never sleeps or hibernates while plugged in:
   ```powershell
   powercfg /change standby-timeout-ac 0
   powercfg /change hibernate-timeout-ac 0
   ```

Daily use (all in PowerShell):
- Check whether it is running: the State of `Get-ScheduledTask LondonTicketAlerts` is Running. Logs are in `logs\ticketbot-YYYY-MM.log` in the program folder.
- Pause it: `Stop-ScheduledTask LondonTicketAlerts` stops the program, but the trigger starts it again within 5 minutes. To keep it stopped, use `Disable-ScheduledTask LondonTicketAlerts`; re-enable with `Enable-ScheduledTask LondonTicketAlerts`.
- Update: run `git pull` in the program folder; if `pyproject.toml` or `uv.lock` changed, also run `uv sync`; then restart with `Stop-ScheduledTask LondonTicketAlerts` and `Start-ScheduledTask LondonTicketAlerts`.

Remote operation from a Mac: install Tailscale on both computers, enable the built-in OpenSSH server on Windows (firewall allowing only devices on the Tailscale network), and connect from the Mac with `ssh` to run the commands above. Two notes:
- A program started directly inside an SSH session is terminated by Windows when the connection closes, so do not run `ticketbot run` directly over SSH; leave it to the scheduled task.
- Chinese Windows uses GBK encoding for Chinese output by default, which shows as garbled text on the Mac. To read logs, use `type`, which outputs the file's UTF-8 as is: `ssh <computer> "type london-theatre-ticket-alerts\logs\ticketbot-2026-12.log" | tail -n 20`.

Once it is running on Windows, run `./run.sh service uninstall` on the Mac to remove the Mac background service, otherwise both computers will push every reminder. Uninstalling also cancels reminders the Mac has scheduled with ntfy but not yet delivered.

## License & Commercial Use

This project is **source-available** under the [PolyForm Noncommercial License 1.0.0](LICENSE).

- **Noncommercial use is permitted**: you may view, download, run, study and modify the code for noncommercial purposes, including personal use and use by noncommercial organizations as defined in the license.
- **Commercial use is not permitted** under this license. Using the software for commercial purposes requires a separate commercial license from the copyright holder.
- The copyright holder, **Ethan Khalil Shen**, retains all commercial rights.

For commercial licensing enquiries, please get in touch via [LinkedIn](https://www.linkedin.com/in/ethan-shen-b1aa07395/) or [ethankshen.com](https://ethankshen.com).

Copyright (c) 2026 Ethan Khalil Shen.
