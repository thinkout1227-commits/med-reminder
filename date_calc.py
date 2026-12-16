"""日期計算模組：掛號開放時間、藥物用完日、提醒日。

所有函式只做計算，不碰資料庫或網路，方便單獨測試。
"""
from datetime import date, datetime, time, timedelta


def parse_date(text):
    """把 'YYYY-MM-DD' 字串轉成 date；已經是 date 就直接回傳。"""
    if isinstance(text, datetime):
        return text.date()
    if isinstance(text, date):
        return text
    return datetime.strptime(str(text).strip(), "%Y-%m-%d").date()


def parse_time(text):
    """把 'HH:MM' 字串轉成 time。"""
    if isinstance(text, time):
        return text
    return datetime.strptime(str(text).strip(), "%H:%M").time()


def calc_register_open(visit_date, days_before, open_time):
    """掛號開放時間 = 看診日往前 days_before 天，在 open_time 開放。

    例：看診 2026-12-30、前 14 天 09:00 開放 → 2026-12-16 09:00
    """
    d = parse_date(visit_date) - timedelta(days=int(days_before))
    return datetime.combine(d, parse_time(open_time))


def calc_days_available(quantity, daily_dose):
    """可用天數 = 領藥數量 ÷ 每日服用量（無條件捨去）。"""
    return int(float(quantity) // float(daily_dose))


def calc_run_out(pickup_date, quantity, daily_dose):
    """預計用完日 = 領藥日 + 可用天數。

    例：12/1 領 28 顆、每日 1 顆 → 吃到 12/28，12/29 就沒藥了 → 回傳 12/29
    """
    return parse_date(pickup_date) + timedelta(days=calc_days_available(quantity, daily_dose))


def calc_reminder(run_out_date, days_ahead=7):
    """領藥提醒日（也是最晚應看診日）= 用完日往前 days_ahead 天。"""
    return parse_date(run_out_date) - timedelta(days=int(days_ahead))


def days_left(run_out_date, today=None):
    """距離用完還剩幾天（今天算起）；已經用完會是 0 或負數。"""
    today = today or date.today()
    return (parse_date(run_out_date) - today).days


def ntuh_open_times(visit_date):
    return (calc_register_open(visit_date, 14, "00:00"),
            calc_register_open(visit_date, 1, "18:00"))
