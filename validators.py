"""輸入驗證模組：檢查表單資料，回傳錯誤訊息清單（空清單代表通過）。"""
from date_calc import parse_date, parse_time


def _check_date(value, label, errors):
    if not str(value or "").strip():
        errors.append(f"請填寫{label}")
        return
    try:
        parse_date(value)
    except ValueError:
        errors.append(f"{label}格式錯誤，請用 YYYY-MM-DD（例如 2026-12-30）")


def _check_positive(value, label, errors):
    try:
        if value is None or float(value) <= 0:
            errors.append(f"{label}必須大於 0")
    except (TypeError, ValueError):
        errors.append(f"{label}必須是數字")


def validate_appointment(form):
    """form 需要的鍵：department, doctor, visit_date, days_before, open_time"""
    errors = []
    if not str(form.get("department") or "").strip():
        errors.append("請選擇科別")
    if not str(form.get("doctor") or "").strip():
        errors.append("請填寫醫師姓名")
    _check_date(form.get("visit_date"), "預計看診日", errors)
    try:
        if form.get("days_before") is None or int(form["days_before"]) < 0:
            errors.append("掛號開放天數不可為負數")
    except (TypeError, ValueError):
        errors.append("掛號開放天數必須是整數")
    try:
        parse_time(form.get("open_time") or "")
    except ValueError:
        errors.append("開放時間格式錯誤，請用 HH:MM（例如 09:00）")
    return errors


def validate_medication(form):
    """form 需要的鍵：alias, pickup_date, quantity, daily_dose"""
    errors = []
    if not str(form.get("alias") or "").strip():
        errors.append("請填寫藥名代稱")
    _check_date(form.get("pickup_date"), "領藥日", errors)
    _check_positive(form.get("quantity"), "領藥數量", errors)
    _check_positive(form.get("daily_dose"), "每日服用量", errors)
    return errors
