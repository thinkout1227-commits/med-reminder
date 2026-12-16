"""匯出備援模組：把事件寫成 .ics 檔，未授權 Google 日曆時也能匯入其他日曆。

只用 Python 內建功能，不需要另外安裝套件。
"""
from datetime import datetime, timedelta, timezone


def _escape(text):
    return str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics(events):
    """events：[{'uid', 'title', 'start'(date 或 datetime), 'all_day'(bool), 'remind_minutes'}]"""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//yilu-xiangban//TW", "CALSCALE:GREGORIAN"]
    for e in events:
        start = e["start"]
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}@yilu", f"DTSTAMP:{stamp}", f"SUMMARY:{_escape(e['title'])}"]
        if e.get("all_day") or not isinstance(start, datetime):
            day = start.date() if isinstance(start, datetime) else start
            lines += [f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
        else:
            lines += [f"DTSTART;TZID=Asia/Taipei:{start:%Y%m%dT%H%M%S}",
                      f"DTEND;TZID=Asia/Taipei:{start + timedelta(minutes=30):%Y%m%dT%H%M%S}"]
        minutes = int(e.get("remind_minutes", 60))
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(e['title'])}",
                  f"TRIGGER:-PT{minutes}M", "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def export_ics(events, path):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(build_ics(events))
    return path
