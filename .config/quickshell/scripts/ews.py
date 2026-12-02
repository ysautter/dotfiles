"""Work groupware via Exchange Web Services (Kopano/groupios). Standard library only.

Used by caldav-events.py and caldav-tasks.py: work calendars join the
calendar list, open work tasks the task list. Hrefs of work items are
"ews:<ItemId>" so writes can be routed here.

Config "work": {url, label, color, calendars[], exclude[], addTag};
credentials work.username + password | passwordCommand in private.json.

Server quirks handled: IsAllDayEvent is sometimes missing (midnight-to-
midnight events count as all-day), broken series expand to 0-minute events at
UTC midnight (dropped).
"""
import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from xml.sax.saxutils import escape as xesc

import qsconf
from caldav import CACHE_DIR, Fail

T = "{http://schemas.microsoft.com/exchange/services/2006/types}"
M = "{http://schemas.microsoft.com/exchange/services/2006/messages}"
PREFIX = "ews:"
FOLDER_CACHE = os.path.join(CACHE_DIR, "ews-folders.json")
PALETTE = ["#f08a5d", "#b8a04a", "#a86fd0", "#5fa8a0", "#c76b98"]


def config():
    return qsconf.section("work")


def configured(cfg=None):
    cfg = cfg if cfg is not None else config()
    return bool(cfg.get("url") and cfg.get("username"))


def is_work(href):
    return (href or "").startswith(PREFIX)


# ---- dates ------------------------------------------------------------------------------
def parse_utc(s):
    s = (s or "").strip()
    if not s:
        return None
    s = re.sub(r"\.\d+", "", s).replace("Z", "+00:00")
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def utc(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_midnight(day):
    return datetime(day.year, day.month, day.day).astimezone()


def as_date(d):
    """date-only value stored as (local or UTC) midnight -> date"""
    return (d.astimezone(timezone.utc) + timedelta(hours=12)).date()


def is_midnight(d):
    l = d.astimezone()
    return l.hour == 0 and l.minute == 0


# ---- client ------------------------------------------------------------------------------
class Client:
    def __init__(self, cfg):
        self.cfg = cfg
        url = (cfg.get("url") or "").rstrip("/")
        if not url or not cfg.get("username"):
            raise Fail("work.url / work.username is not set")
        self.url = url if url.lower().endswith(".asmx") else url + "/EWS/Exchange.asmx"
        pw = cfg.get("password", "")
        if not pw and cfg.get("passwordCommand"):
            pw = subprocess.run(cfg["passwordCommand"], shell=True, capture_output=True,
                                text=True).stdout.rstrip("\n")
        if not pw:
            raise Fail("work: no password (private.json work.password / passwordCommand)")
        self.auth = "Basic " + base64.b64encode(f"{cfg['username']}:{pw}".encode()).decode()

    def call(self, body):
        env = ('<?xml version="1.0" encoding="utf-8"?><soap:Envelope '
               'xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" '
               'xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types" '
               'xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages"><soap:Header>'
               '<t:RequestServerVersion Version="Exchange2013"/></soap:Header><soap:Body>'
               f'{body}</soap:Body></soap:Envelope>').encode()
        req = urllib.request.Request(self.url, data=env, method="POST", headers={
            "Authorization": self.auth, "Content-Type": "text/xml; charset=utf-8", "User-Agent": qsconf.UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise Fail("work: login failed (401)") from None
            data = e.read()
            if b"<faultstring>" not in data:
                raise Fail(f"work: HTTP {e.code}") from None
        except urllib.error.URLError as e:
            raise Fail(f"work: {e.reason}") from None
        root = ET.fromstring(data)
        fault = root.findtext(".//faultstring")
        if fault:
            raise Fail(f"work: {fault}")
        msgs = [e for e in root.iter() if e.get("ResponseClass")]
        for m in msgs:
            if m.get("ResponseClass") == "Error":
                raise Fail(f"work: {m.findtext(M + 'MessageText') or m.findtext(M + 'ResponseCode')}")
        return msgs

    # ---- folders ----
    def folders(self, refresh=False):
        """{"calendars": [{id, name, color, default}], "tasks": id} (cached for an hour)"""
        key = f"{self.url}|{self.cfg.get('username')}"
        try:
            with open(FOLDER_CACHE) as f:
                c = json.load(f)
            if not refresh and c.get("key") == key and time.time() - c.get("at", 0) < 3600:
                return c["folders"]
        except (OSError, ValueError):
            pass
        default = self.call('<m:GetFolder><m:FolderShape><t:BaseShape>IdOnly</t:BaseShape></m:FolderShape>'
                            '<m:FolderIds><t:DistinguishedFolderId Id="calendar"/>'
                            '<t:DistinguishedFolderId Id="tasks"/></m:FolderIds></m:GetFolder>')
        ids = [m.find(f".//{T}FolderId").get("Id") for m in default]
        found = self.call('<m:FindFolder Traversal="Deep"><m:FolderShape><t:BaseShape>Default</t:BaseShape>'
                          '</m:FolderShape><m:ParentFolderIds><t:DistinguishedFolderId Id="msgfolderroot"/>'
                          '</m:ParentFolderIds></m:FindFolder>')
        cals = []
        for f in found[0].iter(T + "CalendarFolder"):
            fid = f.find(T + "FolderId").get("Id")
            cals.append({"id": fid, "folder": f.findtext(T + "DisplayName", ""), "default": fid == ids[0]})
        if not any(c["default"] for c in cals):
            cals.insert(0, {"id": ids[0], "folder": "Calendar", "default": True})
        cals.sort(key=lambda c: (not c["default"], c["folder"].lower()))
        out = {"calendars": cals, "tasks": ids[1]}
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(FOLDER_CACHE, "w") as f:
            json.dump({"key": key, "at": time.time(), "folders": out}, f)
        return out

    def calendars(self, refresh=False):
        """selected work calendars: [{id, name, color}] (name = "Work" / "Work · Folder")"""
        label = self.cfg.get("label", "Work")
        want = [n.lower() for n in self.cfg.get("calendars", [])]
        skip = [n.lower() for n in self.cfg.get("exclude", [])]
        colors = self.cfg.get("colors", {})
        out = []
        for c in self.folders(refresh)["calendars"]:
            name = label if c["default"] else f"{label} · {c['folder']}"
            if (want and c["folder"].lower() not in want and name.lower() not in want) or \
                    c["folder"].lower() in skip or name.lower() in skip:
                continue
            color = colors.get(name) or colors.get(c["folder"]) or \
                (self.cfg.get("color") if c["default"] and self.cfg.get("color") else PALETTE[len(out) % len(PALETTE)])
            out.append({"id": c["id"], "name": name, "color": color})
        return out

    # ---- bodies (FindItem cannot return them) ----
    def bodies(self, ids):
        out = {}
        for i in range(0, len(ids), 50):
            chunk = ids[i:i + 50]
            try:
                msgs = self.call(
                    '<m:GetItem><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape><t:BodyType>Text</t:BodyType>'
                    '<t:AdditionalProperties><t:FieldURI FieldURI="item:Body"/></t:AdditionalProperties>'
                    '</m:ItemShape><m:ItemIds>' + "".join(f'<t:ItemId Id="{xesc(x)}"/>' for x in chunk) +
                    '</m:ItemIds></m:GetItem>')
            except Fail:
                continue                        # descriptions are optional
            for iid, m in zip(chunk, msgs):
                body = m.findtext(f".//{T}Body") or ""
                out[iid] = body.replace("\r\n", "\n").strip()
        return out


# ---- events -------------------------------------------------------------------------------
EVENT_PROPS = "".join(f'<t:FieldURI FieldURI="{p}"/>' for p in (
    "item:Subject", "calendar:Start", "calendar:End", "calendar:IsAllDayEvent", "calendar:CalendarItemType",
    "calendar:IsCancelled", "calendar:MyResponseType", "calendar:Location", "calendar:IsMeeting",
    "calendar:UID"))


def events(cli, start, end):
    """work events overlapping [start, end) (aware datetimes) in caldav-events.py's format"""
    cals = cli.calendars()
    out, single = [], []
    for cal in cals:
        msgs = cli.call(
            f'<m:FindItem Traversal="Shallow"><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>'
            f'<t:AdditionalProperties>{EVENT_PROPS}</t:AdditionalProperties></m:ItemShape>'
            f'<m:CalendarView StartDate="{utc(start)}" EndDate="{utc(end)}"/>'
            f'<m:ParentFolderIds><t:FolderId Id="{xesc(cal["id"])}"/></m:ParentFolderIds></m:FindItem>')
        for it in msgs[0].iter(T + "CalendarItem"):
            g = lambda n: it.findtext(T + n) or ""
            s, e = parse_utc(g("Start")), parse_utc(g("End"))
            if s is None or g("IsCancelled") == "true" or g("MyResponseType") == "Decline":
                continue
            e = e or s
            if e == s and s.astimezone(timezone.utc).hour == 0 and s.minute == 0:
                continue                        # broken series (no times) -> skip
            iid = it.find(T + "ItemId").get("Id")
            kind = g("CalendarItemType")
            recurring = kind in ("Occurrence", "Exception", "RecurringMaster")
            meeting = g("IsMeeting") == "true" or g("MyResponseType") not in ("", "Organizer", "Unknown")
            all_day = g("IsAllDayEvent") == "true" or (
                e > s and is_midnight(s) and is_midnight(e) and (e - s) % timedelta(days=1) == timedelta(0))
            ev = {"uid": g("UID") or iid, "href": PREFIX + iid, "etag": "", "summary": g("Subject"),
                  "location": g("Location"), "description": "", "url": "", "calendar": cal["name"],
                  "color": cal["color"], "allDay": all_day, "recurring": recurring,
                  "locked": "Meeting – change it in the groupware." if meeting and not recurring else ""}
            if all_day:
                sd = s.astimezone().date() if is_midnight(s) else as_date(s)
                ed = e.astimezone().date() if is_midnight(e) else as_date(e)
                ev["start"], ev["end"] = sd.isoformat(), max(ed, sd + timedelta(days=1)).isoformat()
            else:
                ev["start"], ev["end"] = int(s.timestamp() * 1000), int(e.timestamp() * 1000)
            out.append(ev)
            single.append(iid)
    bodies = cli.bodies(list(dict.fromkeys(single)))
    for ev in out:
        ev["description"] = bodies.get(ev["href"][len(PREFIX):], "")[:500]
    return out, [{"name": c["name"], "color": c["color"]} for c in cals]


def _times(data):
    """{allDay, start, end} (editor format) -> (start, end, allDay) as UTC strings"""
    if data.get("allDay"):
        s = date.fromisoformat(data["start"][:10])
        e = date.fromisoformat(data["end"][:10]) if data.get("end") else s + timedelta(days=1)
        e = max(e, s + timedelta(days=1))
        return utc(local_midnight(s)), utc(local_midnight(e)), True
    s = datetime.fromisoformat(data["start"]).astimezone()
    e = datetime.fromisoformat(data["end"]).astimezone() if data.get("end") else s + timedelta(hours=1)
    if e < s:
        raise Fail("the event ends before it starts")
    return utc(s), utc(e), False


def _item_id(href):
    return xesc(href[len(PREFIX):] if is_work(href) else href)


def create_event(cli, calendar, data):
    if not (data.get("summary") or "").strip():
        raise Fail("the event needs a title")
    cal = next((c for c in cli.calendars() if c["name"].lower() == (calendar or "").lower()), None)
    if cal is None:
        raise Fail(f"no work calendar '{calendar}'")
    s, e, day = _times(data)
    loc = (data.get("location") or "").strip()
    msgs = cli.call(
        f'<m:CreateItem SendMeetingInvitations="SendToNone"><m:SavedItemFolderId><t:FolderId Id="{xesc(cal["id"])}"/>'
        f'</m:SavedItemFolderId><m:Items><t:CalendarItem><t:Subject>{xesc(data["summary"].strip())}</t:Subject>'
        f'<t:Body BodyType="Text">{xesc((data.get("description") or "").strip())}</t:Body>'
        f'<t:Start>{s}</t:Start><t:End>{e}</t:End><t:IsAllDayEvent>{str(day).lower()}</t:IsAllDayEvent>'
        + (f'<t:Location>{xesc(loc)}</t:Location>' if loc else "") +
        '</t:CalendarItem></m:Items></m:CreateItem>')
    iid = msgs[0].find(f".//{T}ItemId").get("Id")
    return {"ok": True, "href": PREFIX + iid}


def _get(cli, href, kind):
    msgs = cli.call(f'<m:GetItem><m:ItemShape><t:BaseShape>AllProperties</t:BaseShape><t:BodyType>Text</t:BodyType>'
                    f'</m:ItemShape><m:ItemIds><t:ItemId Id="{_item_id(href)}"/></m:ItemIds></m:GetItem>')
    it = msgs[0].find(f".//{T}{kind}")
    if it is None:
        raise Fail("work: item not found")
    return it


def _set(kind, field, tag, value):
    return (f'<t:SetItemField><t:FieldURI FieldURI="{field}"/><t:{kind}><t:{tag}>{value}</t:{tag}></t:{kind}>'
            f'</t:SetItemField>')


def _update(cli, href, change_key, updates, kind="CalendarItem"):
    extra = ' SendMeetingInvitationsOrCancellations="SendToNone"' if kind == "CalendarItem" else ""
    cli.call(f'<m:UpdateItem ConflictResolution="AlwaysOverwrite"{extra}><m:ItemChanges><t:ItemChange>'
             f'<t:ItemId Id="{_item_id(href)}" ChangeKey="{xesc(change_key)}"/><t:Updates>{"".join(updates)}'
             f'</t:Updates></t:ItemChange></m:ItemChanges></m:UpdateItem>')


def _check_editable(it):
    if it.findtext(T + "CalendarItemType") not in (None, "", "Single"):
        raise Fail("recurring event: change it in the groupware")
    if it.findtext(T + "IsMeeting") == "true" and it.find(f"{T}RequiredAttendees") is not None:
        raise Fail("meeting: change it in the groupware")


def update_event(cli, href, data):
    if not (data.get("summary") or "").strip():
        raise Fail("the event needs a title")
    it = _get(cli, href, "CalendarItem")
    _check_editable(it)
    s, e, day = _times(data)
    loc = (data.get("location") or "").strip()
    ups = [_set("CalendarItem", "item:Subject", "Subject", xesc(data["summary"].strip())),
           '<t:SetItemField><t:FieldURI FieldURI="item:Body"/><t:CalendarItem><t:Body BodyType="Text">'
           f'{xesc((data.get("description") or "").strip())}</t:Body></t:CalendarItem></t:SetItemField>',
           _set("CalendarItem", "calendar:Start", "Start", s), _set("CalendarItem", "calendar:End", "End", e),
           _set("CalendarItem", "calendar:IsAllDayEvent", "IsAllDayEvent", str(day).lower())]
    ups.append(_set("CalendarItem", "calendar:Location", "Location", xesc(loc)) if loc else
               '<t:DeleteItemField><t:FieldURI FieldURI="calendar:Location"/></t:DeleteItemField>')
    _update(cli, href, it.find(T + "ItemId").get("ChangeKey"), ups)
    return {"ok": True, "href": href}


def delete_event(cli, href):
    it = _get(cli, href, "CalendarItem")
    _check_editable(it)
    g = lambda n: it.findtext(T + n) or ""
    s, e = parse_utc(g("Start")), parse_utc(g("End"))
    day = g("IsAllDayEvent") == "true"
    snap = {"calendarId": it.find(T + "ParentFolderId").get("Id") if it.find(T + "ParentFolderId") is not None else "",
            "summary": g("Subject"), "description": g("Body"), "location": g("Location"),
            "allDay": day, "startUtc": utc(s), "endUtc": utc(e or s)}
    cli.call(f'<m:DeleteItem DeleteType="MoveToDeletedItems" SendMeetingCancellations="SendToNone">'
             f'<m:ItemIds><t:ItemId Id="{_item_id(href)}"/></m:ItemIds></m:DeleteItem>')
    return {"ok": True, "href": href, "ics": json.dumps(snap)}


def restore_event(cli, snapshot):
    snap = json.loads(snapshot)
    folder = snap.get("calendarId") or cli.folders()["calendars"][0]["id"]
    loc = snap.get("location") or ""
    msgs = cli.call(
        f'<m:CreateItem SendMeetingInvitations="SendToNone"><m:SavedItemFolderId><t:FolderId Id="{xesc(folder)}"/>'
        f'</m:SavedItemFolderId><m:Items><t:CalendarItem><t:Subject>{xesc(snap["summary"])}</t:Subject>'
        f'<t:Body BodyType="Text">{xesc(snap.get("description") or "")}</t:Body>'
        f'<t:Start>{snap["startUtc"]}</t:Start><t:End>{snap["endUtc"]}</t:End>'
        f'<t:IsAllDayEvent>{str(bool(snap.get("allDay"))).lower()}</t:IsAllDayEvent>'
        + (f'<t:Location>{xesc(loc)}</t:Location>' if loc else "") +
        '</t:CalendarItem></m:Items></m:CreateItem>')
    return {"ok": True, "href": PREFIX + msgs[0].find(f".//{T}ItemId").get("Id")}


# ---- tasks ---------------------------------------------------------------------------------
TASK_PROPS = "".join(f'<t:FieldURI FieldURI="{p}"/>' for p in (
    "item:Subject", "item:Importance", "item:Categories", "task:Status", "task:DueDate", "task:StartDate",
    "task:IsRecurring"))
IMPORTANCE = {"High": 1, "Normal": 0, "Low": 9}


def _date_ms(s):
    d = parse_utc(s)
    if d is None:
        return 0
    day = as_date(d)
    return int(datetime(day.year, day.month, day.day).timestamp() * 1000)


def tasks(cli):
    """open work tasks in caldav-tasks.py's format"""
    tid = cli.folders()["tasks"]
    msgs = cli.call(f'<m:FindItem Traversal="Shallow"><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape>'
                    f'<t:AdditionalProperties>{TASK_PROPS}</t:AdditionalProperties></m:ItemShape>'
                    f'<m:ParentFolderIds><t:FolderId Id="{xesc(tid)}"/></m:ParentFolderIds></m:FindItem>')
    out = []
    for it in msgs[0].iter(T + "Task"):
        g = lambda n: it.findtext(T + n) or ""
        if g("Status") in ("Completed", "Deferred"):
            continue
        iid = it.find(T + "ItemId").get("Id")
        cats = [c.text for c in it.iter(T + "String") if c.text]
        out.append({"href": PREFIX + iid, "etag": "", "uid": iid, "summary": g("Subject"), "description": "",
                    "status": g("Status"), "priority": IMPORTANCE.get(g("Importance"), 0),
                    "due": _date_ms(g("DueDate")), "allDay": True, "start": _date_ms(g("StartDate")),
                    "parent": "", "recurring": g("IsRecurring") == "true",
                    "categories": cats, "work": True})
    bodies = cli.bodies([t["uid"] for t in out])
    for t in out:
        t["description"] = bodies.get(t["uid"], "")[:500]
    return out


def set_task_status(cli, href, done):
    it = _get(cli, href, "Task")
    if done and it.findtext(T + "IsRecurring") == "true":
        raise Fail("recurring work task: complete it in the groupware")
    status = "Completed" if done else "NotStarted"
    ups = [_set("Task", "task:Status", "Status", status)]
    if not done:
        ups.append(_set("Task", "task:PercentComplete", "PercentComplete", "0"))
    _update(cli, href, it.find(T + "ItemId").get("ChangeKey"), ups, kind="Task")
    return {"ok": True}


def add_task(cli, summary, due=None, prio=0):
    tid = cli.folders()["tasks"]
    xml = f'<t:Subject>{xesc(summary)}</t:Subject>'
    if prio:
        xml += '<t:Importance>High</t:Importance>'
    if due:
        xml += f'<t:DueDate>{due.isoformat()}T00:00:00Z</t:DueDate>'
    msgs = cli.call(f'<m:CreateItem><m:SavedItemFolderId><t:FolderId Id="{xesc(tid)}"/></m:SavedItemFolderId>'
                    f'<m:Items><t:Task>{xml}</t:Task></m:Items></m:CreateItem>')
    return {"ok": True, "href": PREFIX + msgs[0].find(f".//{T}ItemId").get("Id")}
