-- Monitor layout for host rpi5 (Raspberry Pi 5: XREAL glasses or a monitor on HDMI-A-1).
-- Loaded via the monitors.lua symlink (see ~/.local/bin/switch-monitor-layout).

-- XREAL glasses: 60 Hz instead of the preferred 90 Hz - a third less GPU work
-- for the Pi, and the standard CEA mode for the KIHENG HDMI->USB-C adapter.
hl.monitor({ output = "desc:Nreal XREAL 1 Pro+", mode = "1920x1080@60", position = "auto", scale = 1.0 })
-- anything else (monitor, projector): its preferred mode
hl.monitor({ output = "", mode = "preferred", position = "auto", scale = 1.0 })
