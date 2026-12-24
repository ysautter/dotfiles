# Quickshell desktop

Hyprland shell built with [Quickshell](https://quickshell.org): bar, panels,
notifications, launcher, lock screen, OSD, overview, screenshot tool and a
quick-question chat with the pi agent. Colours follow the wallpaper
(wallust → `~/.config/waybar/colors.css` + `dominant.css`, watched live).

Started by `hl.exec_cmd("qs -n -d")` (hyprland.start) in `hypr/hyprland.lua` (`-n`: never a second
instance; with two running, `qs ipc call` blocks). It reloads itself on every
file change. Restart: `pkill -x qs; qs -n -d`. Logs: `qs log -f`. All
features: `qs ipc show`.

## Keybinds (`~/.config/hypr/quickshell.lua`)

| Keys | Action |
|---|---|
| `SUPER+D` | launcher (apps · `=` calc · `:` emoji · `>` run · `@` clipboard) |
| `SUPER+V` / `SUPER+.` | clipboard history / emoji |
| `SUPER+A` | Ask pi (Ctrl+P model, Ctrl+T thinking, Ctrl+N new, Esc close) |
| `SUPER+Tab` | workspace overview (click, drag windows, arrows, 1-9) |
| `SUPER+SHIFT+I` | agent session switcher: pi sessions in tmux with goal, state, live preview; vi-style: j/k move, l/Enter show in the hub, 1-9 jump, `/` search (Esc back), q close; Ctrl+N new (folder + optional first prompt), Ctrl+X kill, Ctrl+R rename, Ctrl+A all sessions, Ctrl+O pi session history (resume one in a new tmux session; data: `~/.local/bin/pi-sessions`) |
| `SUPER+CTRL+I` | jump to the agent session that has waited longest |
| `SUPER+S` | screenshot (drag/click window, Enter copy, S save, E satty) |
| `SUPER+P` | power menu |
| `SUPER+SHIFT+N` | notification centre · `SUPER+CTRL+SHIFT+N` do-not-disturb |
| `SUPER+CTRL+W` | wallpaper picker |
| `SUPER+CTRL+M` | displays menu (layouts, presentation mode, wdisplays) |
| `SUPER+CTRL+P` | presentation mode (DND + no idle lock) |
| `SUPER+ALT+CTRL+L` | lock (falls back to hyprlock) |
| `SUPER+B` | keyboard navigation of the bar (vi keys, see below) |
| `SUPER+T` / `SUPER+SHIFT+T` | translate / translate the selection (Ctrl+L target, Ctrl+B backend, Ctrl+S swap, Ctrl+Enter copy) |

## Bar ("calm bar")

```
[ workspaces · title ]      [ Tue │ 23:32 │ 20.10.26 │ ☀ 11° ]      [ attention │ glance │ 󰤨 🔊 🔋 │ 🔔 ]
```

- **Clock** (weekday · time · date · weather) → dashboard with tabs:
  **Today** (month with event dots + today's/tomorrow's events, weather,
  CalDAV tasks), **Calendar** (2/4/6 weeks of CalDAV events, Monday first,
  all-day/multi-day events as bars, non-workdays shaded; wheel or ‹ › move a
  week, clicking a day in the month opens its week), **News** (RSS/Atom),
  **Markets** (portfolio + watchlist), **Work** (GitLab milestone: what is
  in my hands vs. the others), **Mail** (Stalwart mail flow: in/out/rejected
  messages, 7-day chart, click a message for its recipients, checks and full
  event trace), **System** (CPU/memory, disks,
  Claude, updates). See "Dashboard data" below.
- **Glance** (always, compact): Claude, CPU, memory with a level bar; yellow/red
  past `Theme.attnClaude/attnCpu/attnMem`. Choose them in `Theme.glance`.
  Claude shows the session usage of every subscription saved by the pi
  `anthropic-accounts` extension (active one first, colour follows it); the
  Claude panel has session + weekly per account (`scripts/claude-accounts.py`).
- **Status group** (network · bluetooth · mic-muted · volume · battery) →
  quick settings panel with one tab per area. Scroll = volume, right click on
  the speaker = mute, middle click = pavucontrol.
- **Attention area**: only appears when something needs you – updates,
  the next calendar event (`calendar.remindMinutes` before it starts),
  tasks due today/overdue, GitLab MRs waiting for my review (`Theme.attnReviews`), deferred/bounced mail on the
  Stalwart server (`Theme.attnMail`) and disks ≥ 85 % full (`Theme.attnUpdates`,
  `Theme.attnTasks`, `Theme.attnDisk`).
- **Agents** (attention area): pi sessions in tmux – number waiting for you
  (yellow = open question), ◐n working; click = switcher, right click = hub.
  When a session finishes while you aren't looking at it, the island shows it;
  click the island to open it in the hub. Data: `services/Agents.qml` (tmux
  options from `~/.pi/agent/extensions/agents-hub.ts`).
- Optional glance item `"wealth"` (portfolio day change) in `Theme.glance`.
- No tray and no media display (by choice; see tag `qs-9-calm-bar`).
- **Primary monitor only**: attention, glance, bell. Other monitors show
  workspaces, clock and the status group. Primary = first connected output listed for
  this host in `Theme.primaryOutputs` (YST: HDMI-A-1, DP-1), else the widest
  landscape monitor.
- `qs ipc call bar-<output> panel <name>`: `dashboard[:<tab>]` (`today`,
  `calendar`, `news`, `markets`, `work`, `mail`, `system`), `quick:<tab>` (`network`, `bluetooth`,
  `audio`, `battery`), `system`, `claude`, `updates`.
  `qs ipc call calendar week <YYYY-MM-DD>|next|prev|today` moves the Calendar tab.
  Events can be created, edited and deleted there (see "Keyboard navigation").
- **UI scale**: everything (fonts, bar, panels, overlays) scales with
  `Theme.uiScale`: `$QS_SCALE`, else this host in `Theme.uiScales`
  (yss3l: 1.2), else `Theme.uiScaleDefault` (1.0). Sizes in QML are written
  at scale 1 as `Theme.s(px)`.

## Dashboard data

`config/dashboard.json` (in git) is deep-merged with
`~/.local/share/quickshell/private.json` (not in git, `chmod 600`; template:
`config/private.example.json`). Both are watched. Scripts in `scripts/` use
only the Python standard library (`/usr/bin/python3`).

| Area | Source | Config |
|---|---|---|
| Weather | Open-Meteo (no key) via curl | `weather.latitude/longitude/name` |
| News | RSS/Atom, `scripts/news.py`; Hacker News view: stories with the most points of the last 1/3/7 days (`news.py hn`, Algolia HN API), click = article, comment button = discussion | `news.feeds[] {name, url, limit?}`, `news.hackernews {days[], limit}` |
| Weather location | `"location": "auto"`: IP geolocation (ipinfo.io / ipwho.is), hourly + on network change, cached | `weather.*` (fixed coordinates = fallback) |
| Markets | Yahoo Finance chart API, `scripts/markets.py`. `symbol` = Yahoo ticker (`VWCE.DE`, `^GDAXI`, `BTC-EUR`, `EURUSD=X`), ISIN or WKN (resolved via OpenFIGI, Xetra preferred, cached in `~/.cache/quickshell/symbols.json`; check with `markets.py resolve A2PKXG`) | `markets.watchlist`, private: `markets.holdings[] {symbol, quantity, cost?}`, `markets.cash[] {name, amount}` or `{name, actual: "<account>"}` |
| Crypto from Kraken | Private `Balance` API (key with only *Query Funds*), cached 15 min; coins (incl. staked/earn, e.g. `DOT.S`, `ETH.F`) become holdings priced via Kraken's public OHLC API, fiat becomes cash, dust below `minValue` (1 €) hidden; check with `markets.py kraken` | private: `kraken.apiKey` + `apiSecret` or `apiSecretCommand`, optional `cost {COIN: amount}`, `names`, `ignore[]`, `minValue`, `refreshMinutes` |
| Cash from Actual Budget | `scripts/actual.mjs` (`@actual-app/api` in `~/.local/share/quickshell/actual`, `npm install @actual-app/api@<server version>`); balances as of the server's last bank sync, cached 30 min; list accounts with `markets.py actual` | `actual.url/budget`, private: `actual.password` (+ `encryptionPassword`) |
| Portfolio Performance export | `scripts/pp-sync.py`, hourly via `pp-sync.timer` (laptop only: `systemctl --user enable --now pp-sync.timer`): holdings, Kraken, cash and watchlist as a binary `.portfolio` file on Nextcloud, opened in the mobile app via WebDAV. One-way. Balance changes become transactions in the local ledger `~/.local/share/quickshell/pp-ledger.json` (first run = opening bookings; back it up, deleting it starts over); incomplete market data skips the run. Test with `pp-sync.py build /tmp/x.portfolio` | private: `nextcloud.url/username` + `password` or `passwordCommand`, optional `file` (`Markets.portfolio`), `filePassword` (AES-256) |
| Tasks | CalDAV VTODO, `scripts/caldav-tasks.py` (list, complete, undo, add) | `tasks.url/calendar`, private: `tasks.username` + `password` or `passwordCommand` |
| Calendar | CalDAV VEVENT of all calendars except the task list, `scripts/caldav-events.py` (server expands recurrences); loads the shown weeks ± margin, cached discovery (`~/.cache/quickshell/caldav-calendars.json`); test with `caldav-events.py list 2026-11-02 28`; writes via `create` / `update` / `delete` / `restore` (updates keep the event's TZID, recurring series are refused) | `calendar.weeks/workdays/calendars/exclude/colors/defaultCalendar/remindMinutes/refreshMinutes`; server + credentials from `tasks` (or `calendar.url`) |
| Work calendar + tasks | Groupware via EWS (`scripts/ews.py`, groupios/Kopano), merged by `caldav-events.py` / `caldav-tasks.py` (hrefs `ews:…`, writes routed there; if one source fails the other still shows, error as warning). Calendars named `Work`, `Work · <folder>`; server expands recurrences; meetings and recurring events are read-only (no invitations/cancellations are ever sent); 0-minute events at UTC midnight (broken series) are skipped. Open tasks get a briefcase; quick-add `+work` creates a work task. Folder ids cached 1 h (`~/.cache/quickshell/ews-folders.json`) | `work.url/label/color/colors/calendars/exclude/addTag`, private: `work.username` + `password` or `passwordCommand` |
| Work (GitLab) | `scripts/gitlab-milestone.py` via `glab api` (its login) or `token`/`tokenCommand`; open issues + MRs (milestone or target `rc/<milestone>`) per person: issues → assignees, draft MRs and MRs without reviewer → assignee, ready MRs → reviewers who have not reviewed yet, reviewed → assignee ("merge"). Milestone picked in the tab is kept in the state dir; test with `gitlab-milestone.py list 1.1.0` | `gitlab.host/group/milestone/refreshMinutes`, optional `user` |
| Mail (Stalwart) | `mailflow` CLI (`~/Projects/stalwart/mailflow`, own README): reads the Stalwart event log on mx.sautter.dev over ssh (agent key, BatchMode). `mailflow summary` for the tab, `mailflow trace <queueId> --json` when a message is clicked; test with `mailflow summary \| jq .today` | `mail.command/days/refreshMinutes`, `enabled: false` to switch off |
| Translate | `scripts/translate.py`: MyMemory (no key), pi (LLM), LibreTranslate (self-hosted), DeepL (key) | `translate.*` |

Quick-add syntax for tasks: `Steuer @fri !` (`@today @tomorrow @mon..@sun
@+3 @2026-11-03`, `!` = high priority). Completing a recurring task moves its
due date (simple `FREQ`/`INTERVAL` rules only). Test a script by hand, e.g.
`/usr/bin/python3 scripts/caldav-tasks.py calendars`.

## Keyboard navigation (`SUPER+B`)

| Bar | Panel |
|---|---|
| `h`/`l` previous/next module, `0`/`$` first/last | `h j k l` move (spatially), `gg`/`G` first/last |
| `Enter`/`Space`/`o` open, `j` into the panel | `h`/`l` on a slider: change it |
| `r`/`m` right-click action (refresh, mute, DND) | `H`/`L` previous/next tab |
| `1`–`9` workspace | `k` at the top / `Esc`: back to the bar |

Jumps: `n` network, `b` bluetooth, `a` audio, `p` power, `d`/`c` dashboard,
`u` updates, `s` system, `C` Claude, `N` notifications, `t` today,
`e` calendar, `i` news, `M` markets, `w` work, `E` mail (`H`/`L` switch dashboard tabs). `q` quits. Text fields
(Wi-Fi password, forms): just type, `Enter` confirms, `Esc` cancels, `Tab`/`Shift+Tab`
next/previous field, `←`/`→` move the cursor. Targets are any
visible item with `navigable: true` (`components/BarNavigator.qml`); panels can
add `navMove` / `navKey` / `navEscape` / `navFallback` hooks (see its header).

Calendar tab (`e`): `h j k l` walk days and their events (`j` past the last
week scrolls on), `J`/`K` next/previous week, `Enter` on a day = new event,
on an event = edit, `a` new event on that day, `x` delete (Undo button above
the grid). In the form: `Tab` through the fields, `Enter` saves, `Esc` cancels.
With the mouse: click an event to edit, double-click a day or "New" to add.
Recurring events open read-only.

## Idle lock and Hyprland theming

- **Idle lock**: hypridle (`hypr/hypridle.conf`) runs `qs ipc call lock lock`
  after 15 min. Video in the browser, games (D-Bus screensaver inhibit), any
  Wayland inhibitor and fullscreen windows block it.
- **Login screen**: the same look as the greetd greeter, with autologin +
  immediate lock on LUKS machines - see `greeter/README.md`.
- **Group tab bar**: `services/HyprTheme.qml` gives Hyprland's groupbar the
  bar's colours and font via `hyprctl eval 'hl.config(...)'`, again after wallpaper changes
  and config reloads.

## Layout

```
shell.qml        root: bars + overlays
Bar.qml          the bar and its panels
config/          Theme (sizes, timings, idle lock), Colors (wallpaper palette),
                 dashboard.json (dashboard data sources)
services/        singletons: data + logic (Net, SysMon, Notifs, Pi, Clip, ...)
modules/         bar modules
panels/          panels that slide out of the bar
overlays/        launcher, power menu, lock, OSD, overview, screenshot, ...
components/      shared widgets
greeter/         greetd login screen (own shell.qml, installed to /etc/greetd)
data/emoji.tsv   emoji names (generated from Unicode emoji-data)
scripts/         wall-thumbs.sh, dashboard data (news, markets, CalDAV tasks, translate)
```

## Going back

Every step is a tag in the dotfiles repo (`config tag -l 'qs-*'`):

| Tag | State |
|---|---|
| `pre-quickshell` | waybar + dunst + rofi |
| `qs-1-bar` | quickshell bar only |
| `qs-2-modules` | + media, tray, title, submap, privacy, bluetooth |
| `qs-3-osd` | + OSD |
| `qs-pi` | + Ask pi |
| `qs-4-panels` | + bar panels |
| `qs-5-notifications` | + notification daemon |
| `qs-6-launcher` | + launcher, power menu, wallpaper picker, displays menu |
| `qs-7-lock` | + lock screen |
| `qs-8-extras` | + island, screenshot tool, overview, kitty colours |
| `pre-calm-bar` | full bar with every module (before the calm bar) |
| `qs-9-calm-bar` | + calm bar: dashboard, quick settings, attention area, primary monitor |

```sh
# restore the quickshell config of a step (keeps other dotfiles as they are)
config checkout qs-4-panels -- .config/quickshell .config/hypr/quickshell.conf

# back to waybar/dunst/rofi completely
config checkout pre-quickshell -- .config/hypr/hyprland.conf
systemctl --user unmask dunst
pkill -x qs; hyprctl reload; ~/.local/bin/launch-waybar &
```

Note: all tags above predate the Lua migration (`hypr-lua` and later). They
contain hyprlang `.conf` files, which Hyprland >= 0.57 can no longer load -
translate the relevant parts to `hyprland.lua` / `quickshell.lua` instead.

Outside git: `systemctl --user mask dunst` (undo with `unmask`), package
`hypridle` (idle lock, see `hypr/hypridle.conf`).
