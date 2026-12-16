"""功能流程模組：把「驗證 → 計算 → 存資料庫 → 同步日曆」串成一個個功能。

介面層（app.py）只要呼叫這裡的函式，不用知道底下怎麼算、怎麼存。
日曆同步失敗（未授權、過期、沒網路）時，資料仍會存進資料庫，並回傳提示。
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from date_calc import ntuh_open_times

import calendar_sync
import db
import scraper
from date_calc import (calc_register_open, calc_reminder, calc_run_out,
                       days_left, parse_date)
from export_ics import build_ics
from validators import validate_appointment, validate_medication

DEPARTMENTS = scraper.DEPARTMENTS
SESSIONS = ["上午", "下午", "晚上"]
OFFICIAL_URL = scraper.OFFICIAL_URL
WARN_DAYS = 7          # 剩餘天數小於等於這個值就顯示警示
ALL_DAY_REMIND = 540   # 整天事件：前一天 15:00 跳通知（00:00 往前 540 分鐘）
REGISTER_REMIND = 60   # 掛號事件：開放前 60 分鐘跳通知


def days_ahead():
    return int(db.get_setting("days_ahead", 7))


# ---------- 日曆同步（失敗不影響存檔） ----------

def _try_calendar(action, *args, **kwargs):
    """執行日曆動作；成功回傳 (結果, '')，失敗回傳 (None, 提示訊息)。"""
    try:
        return action(*args, **kwargs), ""
    except Exception as e:  # 未授權、過期、網路錯誤都會到這裡
        return None, f"（日曆未同步：{e}。可到「設定與授權」重新授權，或匯出 .ics）"


def _appointment_events(a):
    register_at = calc_register_open(a["visit_date"], a["days_before"], a["open_time"])
    register = dict(title=f"掛號提醒：{a['department']} {a['doctor']}", start=register_at,
                    all_day=False, remind_minutes=REGISTER_REMIND,
                    description=f"掛號開放時間 {register_at:%Y-%m-%d %H:%M}，請至官方網站掛號：{OFFICIAL_URL}")
    visit = dict(title=f"回診：{a['department']} {a['doctor']}（{a.get('session') or ''}）",
                 start=parse_date(a["visit_date"]), all_day=True, remind_minutes=ALL_DAY_REMIND)
    return register_at, register, visit


def _medication_event(m):
    remind_day = calc_reminder(m["run_out_date"], days_ahead())
    return remind_day, dict(title=f"領藥提醒：{m['alias']}", start=remind_day, all_day=True,
                            remind_minutes=ALL_DAY_REMIND,
                            description=f"預計 {m['run_out_date']} 用完，請安排回診或領藥")


# ---------- 回診與掛號 ----------

def search_clinic(department, doctor):
    """回傳門診資料、提示與官方班表網址，供回診管理介面使用。"""
    if not department:
        return [], "請先選擇科別。", OFFICIAL_URL
    if department == "其他":
        return [], "此科別請開啟官網確認班表後手動輸入。", OFFICIAL_URL
    source = scraper.schedule_url(department)
    try:
        rows = scraper.search_clinics(department, (doctor or "").strip())
    except scraper.ScraperError as exc:
        return [], str(exc), source
    if not rows:
        return [], "班表沒有符合條件的當日或未來門診，請核對姓名或手動輸入。", source
    return rows, f"找到 {len(rows)} 筆門診。請選擇門診並確認官網掛號狀態及開放規則。", source


def _now():
    return datetime.now(ZoneInfo("Asia/Taipei")).replace(tzinfo=None)


def _selected_events(a):
    mode = a.get("reminder_mode", "manual")
    _, register, visit = _appointment_events(a)
    if mode == "manual":
        return [("register_event_id", register)], visit
    first, second = ntuh_open_times(a["visit_date"])
    pairs = []
    for key, when, label, modes in (("register_event_id", first, "第一次", ("first", "both")),
                                    ("second_event_id", second, "第二次", ("second", "both"))):
        if mode in modes:
            pairs.append((key, {**register, "start": when, "title": f"{label}{register['title']}",
                                "description": f"掛號開放 {when:%Y-%m-%d %H:%M}：{OFFICIAL_URL}"}))
    return pairs, visit


def _future_events(a):
    pairs, visit = _selected_events(a)
    return [(k, e) for k, e in pairs if e["start"] > _now()], visit


def preview_appointment(form):
    errors = validate_appointment(form)
    if errors:
        return "❌ " + "；".join(errors)
    pairs, _ = _selected_events(form)
    return "\n".join(f"{e['title']}：{e['start']:%Y-%m-%d %H:%M}" + ("（已過期，不建立）" if e['start'] <= _now() else "") for _, e in pairs)


def add_appointment(form):
    errors = validate_appointment(form)
    if errors:
        return "❌ " + "；".join(errors)
    data = {k: form.get(k) for k in ("department", "doctor", "visit_date", "session", "days_before", "open_time")}
    data.update(visit_date=parse_date(data["visit_date"]).isoformat(), days_before=int(data["days_before"]), reminder_mode=form.get("reminder_mode", "manual"))
    pairs, visit = _future_events(data)
    if parse_date(data['visit_date']) < _now().date():
        return "❌ 看診日已過期"
    if not pairs:
        return "❌ 選擇的掛號時間均已過期，請選擇其他門診或提醒時段。"
    record_id = db.add_appointment(data)
    notes = []
    for key, event in pairs + [("visit_event_id", visit)]:
        event_id, note = _try_calendar(calendar_sync.create_event, **event)
        db.update_record("appointments", record_id, {key: event_id})
        if note: notes.append(note)
    return f"✅ 已新增（編號 {record_id}），{len(pairs)} 次掛號提醒；" + (notes[0] if notes else "已加入 Google 日曆")


def update_visit_date(record_id, new_date):
    a = db.get_record("appointments", int(record_id))
    if not a: return "❌ 找不到這筆回診"
    try: a["visit_date"] = parse_date(new_date).isoformat()
    except ValueError: return "❌ 日期格式錯誤，請用 YYYY-MM-DD"
    pairs, visit = _future_events(a)
    if not pairs: return "❌ 新日期的掛號提醒均已過期"
    desired = dict(pairs + [("visit_event_id", visit)])
    notes = []
    for key in ("register_event_id", "second_event_id", "visit_event_id"):
        old = a.get(key)
        if key in desired:
            if old: _, note = _try_calendar(calendar_sync.update_event, old, **desired[key])
            else:
                new_id, note = _try_calendar(calendar_sync.create_event, **desired[key])
                if new_id: db.update_record("appointments", a['id'], {key: new_id})
        elif old:
            _, note = _try_calendar(calendar_sync.delete_event, old)
            if not note: db.update_record("appointments", a['id'], {key: None})
        else: continue
        if note: notes.append(note)
    db.update_record("appointments", a['id'], {"visit_date": a['visit_date']})
    return "✅ 已改期；" + (notes[0] if notes else "日曆已同步更新")


def delete_appointment(record_id):
    a = db.get_record("appointments", int(record_id))
    if not a: return "❌ 找不到這筆回診"
    for key in ("register_event_id", "second_event_id", "visit_event_id"):
        if a.get(key):
            _, note = _try_calendar(calendar_sync.delete_event, a[key])
            if note: return "❌ 日曆刪除未完成，保留紀錄供重試。" + note
            db.update_record("appointments", a['id'], {key: None})
    db.delete_record("appointments", a['id'])
    return "✅ 已刪除回診"


# ---------- 藥物與領藥 ----------

def preview_medication(form):
    errors = validate_medication(form)
    if errors:
        return "❌ " + "；".join(errors)
    run_out = calc_run_out(form["pickup_date"], form["quantity"], form["daily_dose"])
    remind = calc_reminder(run_out, days_ahead())
    return (f"可用 {(run_out - parse_date(form['pickup_date'])).days} 天，預計 {run_out} 用完，"
            f"領藥提醒日／最晚應看診日：{remind}")


def add_medication(form):
    errors = validate_medication(form)
    if errors:
        return "❌ " + "；".join(errors)
    run_out = calc_run_out(form["pickup_date"], form["quantity"], form["daily_dose"])
    data = {"alias": form["alias"].strip(), "department": form.get("department"),
            "pickup_date": parse_date(form["pickup_date"]).isoformat(),
            "quantity": float(form["quantity"]), "daily_dose": float(form["daily_dose"]),
            "run_out_date": run_out.isoformat()}
    record_id = db.add_medication(data)

    remind_day, event = _medication_event(data)
    event_id, note = _try_calendar(calendar_sync.create_event, **event)
    db.update_record("medications", record_id, {"event_id": event_id})

    msg = f"✅ 已新增（編號 {record_id}），預計 {run_out} 用完，{remind_day} 提醒領藥，"
    msg += note or "已加入 Google 日曆"
    if data["department"] and not any(a["department"] == data["department"] and a["visit_date"] >= date.today().isoformat()
                                      for a in db.list_appointments()):
        msg += f"\n⚠ {data['department']}尚未登錄之後的回診，請確認是否已掛號"
    return msg


def refill_medication(record_id, pickup_date, quantity):
    """領藥後更新：輸入新的領藥日與數量，重新計算並同步日曆。"""
    m = db.get_record("medications", int(record_id))
    if not m:
        return "❌ 找不到這筆藥物"
    form = {"alias": m["alias"], "pickup_date": pickup_date, "quantity": quantity, "daily_dose": m["daily_dose"]}
    errors = validate_medication(form)
    if errors:
        return "❌ " + "；".join(errors)
    run_out = calc_run_out(pickup_date, quantity, m["daily_dose"])
    m.update(pickup_date=parse_date(pickup_date).isoformat(), quantity=float(quantity), run_out_date=run_out.isoformat())
    db.update_record("medications", m["id"], {k: m[k] for k in ("pickup_date", "quantity", "run_out_date")})

    remind_day, event = _medication_event(m)
    if m.get("event_id"):
        _, note = _try_calendar(calendar_sync.update_event, m["event_id"], **event)
    else:
        new_id, note = _try_calendar(calendar_sync.create_event, **event)
        if new_id:
            db.update_record("medications", m["id"], {"event_id": new_id})
    return f"✅ 已更新，預計 {run_out} 用完，{remind_day} 提醒領藥，" + (note or "日曆已同步更新")


def delete_medication(record_id):
    m = db.get_record("medications", int(record_id))
    if not m:
        return "❌ 找不到這筆藥物"
    if m.get("event_id"):
        _try_calendar(calendar_sync.delete_event, m["event_id"])
    db.delete_record("medications", m["id"])
    return f"✅ 已刪除藥物（編號 {m['id']}）"


# ---------- 總覽與匯出 ----------

def overview(today=None):
    """回傳總覽頁需要的資料：警示文字、三張表（list of list）。"""
    today = today or date.today()
    ahead = days_ahead()
    registers, visits, meds, warnings = [], [], [], []

    for a in db.list_appointments():
        for _, event in _selected_events(a)[0]:
            register_at = event["start"]
            if register_at.date() >= today and register_at > _now():
                registers.append([a["id"], f"{register_at:%Y-%m-%d %H:%M}", a["department"], a["doctor"]])
        if parse_date(a["visit_date"]) >= today:
            visits.append([a["id"], a["visit_date"], a["session"], a["department"], a["doctor"]])

    for m in db.list_medications():
        left = days_left(m["run_out_date"], today)
        meds.append([m["id"], m["alias"], left, m["run_out_date"], str(calc_reminder(m["run_out_date"], ahead))])
        if left <= WARN_DAYS:
            warnings.append(f"⚠ {m['alias']} 剩 {max(left, 0)} 天（{m['run_out_date']} 用完），請安排回診或領藥")

    registers.sort(key=lambda r: r[1])
    meds.sort(key=lambda r: r[2])
    warning_text = "\n".join(warnings) if warnings else "目前沒有快用完的藥物 🙂"
    return warning_text, registers, visits, meds


def build_all_ics():
    events = []
    for a in db.list_appointments():
        pairs, visit = _future_events(a)
        for key, register in pairs:
            events.append({**register, "uid": f"{'reg' if key == 'register_event_id' else 'reg2'}-{a['id']}"})
        events.append({**visit, "uid": f"visit-{a['id']}"})
    for m in db.list_medications():
        _, event = _medication_event(m)
        events.append({**event, "uid": f"med-{m['id']}"})
    return build_ics(events)
