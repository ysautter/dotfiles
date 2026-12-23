import QtQuick
import qs.config
import qs.components
import qs.services

// News tab: top Hacker News stories of the last days, merged latest headlines,
// or one column per feed (the last two with source filter).
Column {
    id: root
    width: parent.width
    spacing: Theme.s(8)

    property bool active: false
    readonly property string view: News.view   // hn | latest | source
    readonly property bool bySource: view === "source"
    readonly property bool isHn: view === "hn"
    // the feeds only count as seen when they are on screen
    readonly property bool feedsActive: active && !isHn
    readonly property var hnTop: News.hn[String(hnRange)] ?? null
    readonly property int hnRange: News.hnDays.includes(News.hnRange) ? News.hnRange : News.hnDays[0]
    property var hidden: ({})          // feed name -> true when filtered out
    property int maxHeight: Theme.s(640)
    // items at least this new were unread when the tab opened (kept while visible)
    property real newSince: Infinity

    function snapshot() {
        const n = News.unread, l = News.latest;
        newSince = n > 0 && l.length >= n ? l[n - 1].time : Infinity;
    }
    onFeedsActiveChanged: {
        if (feedsActive) { snapshot(); seenTimer.restart(); }
        else seenTimer.stop();
    }
    Component.onCompleted: if (feedsActive) { snapshot(); seenTimer.restart(); }
    Timer { id: seenTimer; interval: 1500; onTriggered: News.markSeen() }

    function age(t) {
        const s = Date.now() / 1000 - t;
        if (s < 3600) return Math.max(1, Math.round(s / 60)) + " min";
        if (s < 86400) return Math.round(s / 3600) + " h";
        return Math.round(s / 86400) + " d";
    }
    function wrap(s, n) {
        s = (s ?? "").replace(/\s+/g, " ").trim();
        if (s.length > 360) s = s.slice(0, 360) + "…";
        const out = []; let line = "";
        for (const w of s.split(" ")) {
            if (line.length + w.length + 1 > n && line) { out.push(line); line = w; }
            else line = line ? line + " " + w : w;
        }
        if (line) out.push(line);
        return out.join("\n");
    }
    function tip(it) { return wrap(it.summary, 80) || it.title; }
    readonly property var shown: News.latest.filter(i => !hidden[i.source])
    readonly property bool empty: News.feeds.length === 0

    // ---- toolbar ----
    Item {
        width: root.width
        height: Theme.s(26)
        Row {
            spacing: Theme.s(6)
            PanelButton { text: "Hacker News"; active: root.isHn; onClicked: News.view = "hn" }
            PanelButton {
                text: "Latest" + (News.unread > 0 ? `  ${News.unread}` : "")
                active: root.view === "latest"
                onClicked: News.view = "latest"
            }
            PanelButton { text: "By source"; active: root.bySource; onClicked: News.view = "source" }
            Item { width: Theme.s(10); height: 1 }
            Repeater {
                model: root.isHn ? News.hnDays : []
                PanelButton {
                    required property var modelData
                    text: modelData === 1 ? "24 h" : modelData + " days"
                    active: root.hnRange === modelData
                    onClicked: News.hnRange = modelData
                }
            }
            Repeater {
                model: root.isHn ? [] : News.feeds
                PanelButton {
                    required property var modelData
                    text: modelData.name
                    active: !root.hidden[modelData.name]
                    textColor: modelData.error ? Colors.critical : Colors.fg
                    onClicked: {
                        const h = Object.assign({}, root.hidden);
                        if (h[modelData.name]) delete h[modelData.name]; else h[modelData.name] = true;
                        root.hidden = h;
                    }
                }
            }
        }
        Row {
            anchors.right: parent.right
            spacing: Theme.s(8)
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: News.busy ? "updating…" : News.updated.getTime() > 0 ? "updated " + Qt.formatTime(News.updated, "HH:mm") : ""
                color: Qt.alpha(Colors.fg, 0.5)
                font.family: Theme.font
                font.pixelSize: Theme.fontSize - 2
            }
            PanelButton { icon: "\uf021"; available: !News.busy; onClicked: News.refresh() }
        }
    }

    // ---- empty state ----
    Text {
        visible: root.isHn ? !root.hnTop?.items.length && !root.hnTop?.error : root.empty
        text: News.busy ? "Loading news…" : "No news yet"
        color: Qt.alpha(Colors.fg, 0.5)
        font.family: Theme.font
        font.pixelSize: Theme.fontSize
    }

    // ---- Hacker News: most points in the chosen range ----
    Flickable {
        id: hnView
        visible: root.isHn && hnRows.count > 0
        width: root.width
        height: visible ? Math.min(contentHeight, root.maxHeight) : 0
        contentHeight: hnCol.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Connections {
            target: root
            function onHnRangeChanged() { hnView.contentY = 0; }
        }
        Column {
            id: hnCol
            width: parent.width
            Repeater {
                id: hnRows
                model: root.hnTop?.items ?? []
                delegate: Item {
                    id: story
                    required property var modelData
                    required property int index
                    width: hnCol.width
                    height: storyText.implicitHeight + Theme.s(16)
                    Rectangle {   // the story: opens the article
                        id: article
                        readonly property bool navigable: true
                        function navActivate() { News.open(story.modelData.link); }
                        width: parent.width - discuss.width
                        height: parent.height
                        color: storyMouse.containsMouse ? Qt.alpha(Colors.hover, 0.35) : "transparent"
                        Text {
                            width: Theme.s(56)
                            anchors.verticalCenter: parent.verticalCenter
                            horizontalAlignment: Text.AlignRight
                            text: story.modelData.points
                            color: Colors.accent
                            font.family: Theme.font
                            font.pixelSize: Theme.fontSize + 1
                            font.bold: true
                        }
                        Column {
                            id: storyText
                            x: Theme.s(74)
                            width: parent.width - x - Theme.s(12)
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Theme.s(2)
                            Text {
                                width: parent.width
                                text: story.modelData.title
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: Colors.fg
                                font.family: Theme.readFont
                                font.pixelSize: Theme.fontSize + 2
                            }
                            Text {
                                width: parent.width
                                text: `${story.modelData.domain} · ${root.age(story.modelData.time)}`
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                color: Qt.alpha(Colors.fg, 0.6)
                                font.family: Theme.readFont
                                font.pixelSize: Theme.fontSize - 1
                            }
                        }
                        MouseArea {
                            id: storyMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: article.navActivate()
                        }
                    }
                    PanelButton {   // the discussion on news.ycombinator.com
                        id: discuss
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        width: Theme.s(84)
                        icon: "\uf086"
                        text: story.modelData.comments
                        onClicked: News.open(story.modelData.discussion)
                    }
                    Rectangle {
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 1
                        color: Qt.alpha(Colors.fg, 0.08)
                    }
                }
            }
        }
    }
    Text {
        visible: root.isHn && !!root.hnTop?.error
        width: root.width
        elide: Text.ElideRight
        text: "Hacker News: " + (root.hnTop?.error ?? "")
        color: Colors.critical
        font.family: Theme.font
        font.pixelSize: Theme.fontSize - 2
    }

    // ---- latest ----
    Flickable {
        id: latestView
        visible: root.view === "latest" && !root.empty
        width: root.width
        height: visible ? Math.min(contentHeight, root.maxHeight) : 0
        contentHeight: latestCol.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Column {
            id: latestCol
            width: parent.width
            Repeater {
                model: root.shown
                delegate: Rectangle {
                    id: row
                    required property var modelData
                    required property int index
                    readonly property bool navigable: true
                    function navActivate() { News.open(modelData.link); }
                    readonly property bool isNew: modelData.time >= root.newSince
                    width: latestCol.width
                    height: rowText.implicitHeight + Theme.s(16)
                    color: rowMouse.containsMouse ? Qt.alpha(Colors.hover, 0.35) : "transparent"
                    Rectangle {
                        x: Theme.s(6); y: Theme.s(15); width: Theme.s(6); height: Theme.s(6)
                        radius: Theme.s(3)
                        color: Colors.accent
                        visible: row.isNew
                    }
                    Column {
                        id: rowText
                        x: Theme.s(22)
                        width: parent.width - x - Theme.s(12)
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.s(2)
                        Text {
                            width: parent.width
                            text: row.modelData.title
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: Colors.fg
                            font.family: Theme.readFont
                            font.pixelSize: Theme.fontSize + 2
                        }
                        Text {
                            width: parent.width
                            text: `${row.modelData.source} · ${root.age(row.modelData.time)}`
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: Qt.alpha(Colors.fg, 0.6)
                            font.family: Theme.readFont
                            font.pixelSize: Theme.fontSize - 1
                        }
                    }
                    Rectangle {
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 1
                        color: Qt.alpha(Colors.fg, 0.08)
                    }
                    MouseArea {
                        id: rowMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: row.navActivate()
                    }
                    Tooltip {
                        target: row
                        text: root.tip(row.modelData)
                        hovered: rowMouse.containsMouse
                    }
                }
            }
        }
    }

    // ---- by source ----
    Flickable {
        id: sourceView
        visible: root.bySource && !root.empty
        width: root.width
        height: visible ? Math.min(contentHeight, root.maxHeight) : 0
        contentHeight: grid.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Grid {
            id: grid
            columns: 3
            spacing: Theme.s(16)
            width: parent.width
            Repeater {
                model: News.feeds.filter(f => !root.hidden[f.name])
                delegate: Column {
                    id: col
                    required property var modelData
                    width: (grid.width - 2 * grid.spacing) / 3
                    spacing: Theme.s(2)
                    SectionHeader { text: col.modelData.name }
                    Text {
                        visible: !!col.modelData.error
                        width: col.width
                        text: col.modelData.error ?? ""
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        color: Colors.critical
                        font.family: Theme.font
                        font.pixelSize: Theme.fontSize - 3
                    }
                    Repeater {
                        model: col.modelData.items.slice(0, 6)
                        delegate: Rectangle {
                            id: item
                            required property var modelData
                            readonly property bool navigable: true
                            function navActivate() { News.open(modelData.link); }
                            readonly property bool isNew: modelData.time >= root.newSince
                            width: col.width
                            height: itemText.implicitHeight + Theme.s(10)
                            color: im.containsMouse ? Qt.alpha(Colors.hover, 0.35) : "transparent"
                            Rectangle {
                                x: Theme.s(2); y: Theme.s(7); width: Theme.s(6); height: Theme.s(6); radius: Theme.s(3)
                                color: Colors.accent
                                visible: item.isNew
                            }
                            Column {
                                id: itemText
                                x: Theme.s(14)
                                y: Theme.s(4)
                                width: parent.width - Theme.s(18)
                                Text {
                                    width: parent.width
                                    text: item.modelData.title
                                    textFormat: Text.PlainText
                                    wrapMode: Text.Wrap
                                    maximumLineCount: 3
                                    elide: Text.ElideRight
                                    color: Colors.fg
                                    font.family: Theme.readFont
                                    font.pixelSize: Theme.fontSize
                                }
                                Text {
                                    text: root.age(item.modelData.time)
                                    color: Qt.alpha(Colors.fg, 0.6)
                                    font.family: Theme.readFont
                                    font.pixelSize: Theme.fontSize - 2
                                }
                            }
                            MouseArea {
                                id: im
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: item.navActivate()
                            }
                            Tooltip {
                                target: item
                                text: root.tip(item.modelData)
                                hovered: im.containsMouse
                            }
                        }
                    }
                }
            }
        }
    }

    // ---- feed errors ----
    Column {
        width: root.width
        Repeater {
            model: root.isHn ? [] : News.feeds.filter(f => f.error)
            Text {
                required property var modelData
                width: root.width
                elide: Text.ElideRight
                text: `${modelData.name}: ${modelData.error}`
                color: Colors.critical
                font.family: Theme.font
                font.pixelSize: Theme.fontSize - 3
            }
        }
    }
}
