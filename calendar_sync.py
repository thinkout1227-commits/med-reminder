"""日曆同步模組：改用 Google Service Account（服務帳號），部署到雲端免手動授權且永久有效。"""
import json
import os
from datetime import datetime, timedelta

SCOPES = ["https://www.googleapis.com/auth/calendar"]
TIMEZONE = "Asia/Taipei"

CREDENTIALS_PATH = "credentials.json"
TOKEN_PATH = "token.json"


def set_paths(credentials_path, token_path):
    """保留介面相容性。"""
    global CREDENTIALS_PATH, TOKEN_PATH
    CREDENTIALS_PATH, TOKEN_PATH = credentials_path, token_path


def _get_calendar_id():
    return os.environ.get("GOOGLE_CALENDAR_ID", "").strip()


def _load_credentials():
    from google.oauth2 import service_account

    creds_json = os.environ.get("GOOGLE_CREDENTIALS_JSON", "").strip()
    if not creds_json or not _get_calendar_id():
        return None
    try:
        creds_info = json.loads(creds_json)
        return service_account.Credentials.from_service_account_info(creds_info, scopes=SCOPES)
    except Exception:
        return None


def is_authorized():
    return _load_credentials() is not None


def get_auth_url():
    raise RuntimeError("目前為雲端服務帳號模式，已自動連線共用日曆，無需手動產生授權網址。")


def finish_auth(code_or_url):
    return is_authorized()


def get_service():
    from googleapiclient.discovery import build

    creds = _load_credentials()
    if creds is None:
        raise PermissionError("雲端尚未設定 GOOGLE_CREDENTIALS_JSON 或 GOOGLE_CALENDAR_ID")
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def _event_body(title, start, all_day, remind_minutes, description):
    if all_day:
        day = start.date() if isinstance(start, datetime) else start
        times = {
            "start": {"date": day.isoformat()},
            "end": {"date": (day + timedelta(days=1)).isoformat()},
        }
    else:
        times = {
            "start": {"dateTime": start.isoformat(), "timeZone": TIMEZONE},
            "end": {"dateTime": (start + timedelta(minutes=30)).isoformat(), "timeZone": TIMEZONE},
        }
    return {
        "summary": title,
        "description": description or "由「醫路相伴」建立，結果僅供參考，請以醫院公告與醫囑為準",
        **times,
        "reminders": {
            "useDefault": False,
            "overrides": [{"method": "popup", "minutes": int(remind_minutes)}],
        },
    }


def create_event(title, start, all_day=False, remind_minutes=60, description=None):
    """建立事件並回傳 event_id（完全對齊 services.py 呼叫格式）。"""
    body = _event_body(title, start, all_day, remind_minutes, description)
    event = get_service().events().insert(calendarId=_get_calendar_id(), body=body).execute()
    return event["id"]


def update_event(event_id, title, start, all_day=False, remind_minutes=60, description=None):
    body = _event_body(title, start, all_day, remind_minutes, description)
    get_service().events().update(calendarId=_get_calendar_id(), eventId=event_id, body=body).execute()


def delete_event(event_id):
    get_service().events().delete(calendarId=_get_calendar_id(), eventId=event_id).execute()