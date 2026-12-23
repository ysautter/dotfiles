pragma Singleton

import Quickshell
import Quickshell.Io
import QtQuick

// Headlines from the RSS/Atom feeds in config "news" (scripts/news.py).
// Items newer than the last time the news tab was looked at count as unread.
Singleton {
    id: root

    property var feeds: []             // [{name, url, error, items: [{title, link, time, summary}]}]
    property date updated
    readonly property bool busy: !!(proc.running || hnProc.running)

    // top Hacker News stories by points: {"<days>": {error, items: [...]}}
    property var hn: ({})
    readonly property var hnDays: DashConfig.news.hackernews?.days ?? [1, 3, 7]
    // remembered choices of the news tab
    property alias view: seen.view         // hn | latest | source
    property alias hnRange: seen.hnRange   // days
    readonly property var latest: {
        const all = [];
        for (const f of feeds) for (const i of f.items) all.push(Object.assign({ source: f.name }, i));
        return all.sort((a, b) => b.time - a.time);
    }
    readonly property int unread: latest.filter(i => i.time > seen.lastSeen).length

    function refresh() {
        if (!proc.running) proc.running = true;
        if (!hnProc.running) hnProc.running = true;
    }
    function markSeen() { seen.lastSeen = Math.floor(Date.now() / 1000); }
    function open(link) { HyprState.openUrl(link); }

    Process {
        id: proc
        command: [DashConfig.python, DashConfig.script("news.py")]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    root.feeds = JSON.parse(text);
                    root.updated = new Date();
                } catch (e) { console.warn("news:", e); }
            }
        }
    }

    Process {
        id: hnProc
        command: [DashConfig.python, DashConfig.script("news.py"), "hn"]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const next = JSON.parse(text);
                    // keep the previous list when a refresh fails (offline)
                    for (const d in next)
                        if (next[d].error && root.hn[d]) next[d].items = root.hn[d].items;
                    root.hn = next;
                } catch (e) { console.warn("news hn:", e); }
            }
        }
    }

    FileView {
        path: Quickshell.statePath("news.json")
        watchChanges: false
        onAdapterUpdated: writeAdapter()
        onLoadFailed: err => { if (err === FileViewError.FileNotFound) writeAdapter(); }
        JsonAdapter {
            id: seen
            property real lastSeen: 0
            property string view: "hn"
            property int hnRange: 3
        }
    }

    Connections {
        target: DashConfig
        function onGenerationChanged() { root.refresh(); }
    }

    Timer {
        interval: (DashConfig.news.refreshMinutes ?? 30) * 60 * 1000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }
}
