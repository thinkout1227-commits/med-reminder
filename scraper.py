"""讀取臺大醫院總院公開門診班表。"""
from datetime import date, datetime
import re
import json
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlparse, parse_qs
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import requests

BASE = "https://reg.ntuh.gov.tw/WebReg/WebReg/"
OFFICIAL_URL = BASE + "RegDeptInfo?showBlock=A&vHospCode=T0"
# 舊名稱仍可讀取，但不再猜測子科代碼。
ALIASES = {"心臟內科": "心臟血管科", "胸腔內科": "胸腔科", "新陳代謝科": "代謝內分泌科"}
DEPARTMENTS = ["一般內科", "心臟血管科", "胃腸肝膽科", "腎臟科", "胸腔科", "感染科", "血液腫瘤科", "代謝內分泌科", "免疫風濕過敏科", "整合醫學科", "家庭醫學科", "神經科", "眼科", "其他"]
CATALOG = json.loads(Path(__file__).with_name("department_links.json").read_text(encoding="utf-8"))
DEPARTMENTS = list(CATALOG) + ["其他"]
MED = set()
DATE_LABELS = {"date", "日期", "看診日期", "門診日期", "看診時間", "門診時間", "日期時間", "看診日期時間"}
SESSIONS = {"Morning": "上午", "Afternoon": "下午", "Evening": "晚上",
            "上午": "上午", "下午": "下午", "晚上": "晚上", "夜間": "晚上", "黃昏": "晚上"}
DATE_PATTERN = re.compile(
    r"(?<!\d)(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?!\d)|"
    r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)"
)
SESSION_PATTERN = re.compile("|".join(SESSIONS), re.IGNORECASE)


class ScraperError(Exception):
    """介面可以直接顯示的查詢錯誤。"""


def schedule_url(department):
    department = ALIASES.get(department, department)
    return CATALOG.get(department, OFFICIAL_URL)


def discover_links(html, base=OFFICIAL_URL):
    """只接受官網明確標示的門診連結，不推測代碼。"""
    links = {}
    soup = BeautifulSoup(html, "html.parser")
    for dep in soup.select("#deptInfoList .dep"):
        title = dep.select_one(".dep-title").get_text(" ", strip=True)
        for card in dep.select(".dep-subspec"):
            a = card.select_one('a[href*="RegDeptSchedule"]')
            if not a:
                continue
            node = card.select_one(".dep-name")
            name = node.get_text(" ", strip=True) if node else ""
            name = title if not name or name == "門診全覽" else name
            url = urljoin(base, a["href"])
            if urlparse(url).netloc != "reg.ntuh.gov.tw":
                continue
            if name in links and links[name] != url:
                name = title + "｜" + name
            links[name] = url
    if links:
        return links
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        name = a.get_text(" ", strip=True)
        url = urljoin(base, a["href"])
        u = urlparse(url)
        if (name and u.scheme == "https" and u.netloc == "reg.ntuh.gov.tw"
                and u.path.lower().endswith("/regdeptschedule")):
            links[name] = url
    return links


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Referer": OFFICIAL_URL,
}

CACHE_PATH = Path(__file__).with_name("schedule_cache.json")


def _fetch(url):
    last_exc = None
    for attempt in range(1, 3):
        try:
            response = requests.get(
                url,
                timeout=(5, 12),
                headers=DEFAULT_HEADERS,
            )
            if response.status_code != 200:
                print(
                    f"[NTUH] attempt={attempt} status={response.status_code} "
                    f"url={url} body={response.text[:200]!r}",
                    flush=True,
                )
            response.raise_for_status()
            return response.content
        except requests.RequestException as exc:
            last_exc = exc
            print(
                f"[NTUH] attempt={attempt} {type(exc).__name__}: {exc} url={url}",
                flush=True,
            )
    raise ScraperError("目前無法連線到臺大醫院班表。請稍後再試，或手動輸入。") from last_exc


def get_departments():
    links = {}
    for block in "ABEF":
        url = BASE + "RegDeptInfo?vHospCode=T0&showBlock=" + block
        links.update(discover_links(_fetch(url), url))
    if not links:
        raise ScraperError("無法辨識官網科別清單。")
    CATALOG.update(links)
    return list(CATALOG) + ["其他"]


def _name_key(name):
    return "".join(name.casefold().split())


def _parse_date_and_session(value, today=None):
    match = DATE_PATTERN.search(value)
    session = SESSION_PATTERN.search(value)
    if not session:
        return None
    try:
        if match:
            y, m, d, m2, d2, y2 = match.groups()
            day = date(int(y or y2), int(m or m2), int(d or d2))
        else:
            short = re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", value)
            if not short or today is None:
                return None
            m, d = map(int, short.groups())
            from datetime import timedelta
            candidates = []
            for year in (today.year-1, today.year, today.year+1):
                try:
                    candidate = date(year, m, d)
                except ValueError:
                    continue
                if abs(candidate-today) <= timedelta(days=31):
                    candidates.append(candidate)
            if len(candidates) != 1:
                return None
            day = candidates[0]
    except ValueError:
        return None
    session_name = session.group()
    return day, SESSIONS.get(session_name, SESSIONS.get(session_name.title()))


def parse_clinics(html, doctor="", today=None):
    """以醫師詳情標題及其後的日期欄配對，避免把不同醫師的時段混在一起。"""
    if today is None:
        today = datetime.now(ZoneInfo("Asia/Taipei")).date()
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("#deptScheduleList button.doctor-tag")
    if cards:
        results = []
        for card in cards:
            name_node = card.select_one(".doc-name")
            if not name_node:
                continue
            name, _, room = name_node.get_text(" ", strip=True).partition("|")
            name = name.strip()
            day_row = card.find_parent(id="deptScheduleResult")
            header = day_row.select_one(".sm-table-header") if day_row else None
            session_row = card.parent.parent
            session_node = session_row.select_one(":scope > div > span.date")
            if not header or not session_node:
                continue
            parsed = _parse_date_and_session(header.get_text(" ", strip=True) + " " + session_node.get_text(" ", strip=True), today)
            if not parsed:
                continue
            day, session = parsed
            if day < today or _name_key(doctor) not in _name_key(name):
                continue
            status_node = card.select_one(".row > div:nth-of-type(2)")
            status = status_node.get_text(" ", strip=True) if status_node else ""
            target = card.get("data-bs-target")
            modal = soup.find(id=target.lstrip("#")) if target else None
            if modal and not status:
                footer = modal.select_one(".modal-footer .text-end")
                status = footer.get_text(" ", strip=True) if footer else ""
            status = status or ("可掛號" if "avaliable" in card.get("class", []) else "不可掛號／請確認")
            results.append(dict(doctor=name, visit_date=day.isoformat(), session=session, room=room.strip(), status=status))
        return results
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    headings = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    seen = set()
    valid_records = 0
    results = []
    keyword = _name_key(doctor)
    for heading in headings:
        title = heading.get_text(" ", strip=True)
        parts = re.split(r"[|｜]", title, maxsplit=1)
        if len(parts) < 2 or not parts[0].strip():
            continue
        name = parts[0].strip()
        tokens = []
        for node in heading.next_elements:
            if getattr(node, "name", None) in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                break
            if isinstance(node, str) and node.strip():
                tokens.append(node.strip())
                if len(tokens) >= 30:
                    break
        for i, token in enumerate(tokens):
            if token.casefold().rstrip(" :：") in DATE_LABELS:
                parsed = _parse_date_and_session(" ".join(tokens[i + 1:i + 8]), today)
                if parsed:
                    break
        else:
            continue
        day, session = parsed
        valid_records += 1
        key = (name, day, session)
        if day >= today and keyword in _name_key(name) and key not in seen:
            seen.add(key)
            results.append(dict(doctor=name, visit_date=day.isoformat(), session=session))
    if not valid_records:
        raise ScraperError("無法辨識官網班表格式。請開啟官方班表，確認後手動輸入。")
    return sorted(results, key=lambda row: (row["visit_date"], list(SESSIONS.values()).index(row["session"]), row["doctor"]))


import os

CACHE_PATH = Path(__file__).with_name("schedule_cache.json")
IS_RENDER = bool(os.environ.get("RENDER"))


def _load_cached_clinics(department, doctor=""):
    if not CACHE_PATH.exists():
        return None
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if department not in data:
        return None
    rows = data.get(department) or []
    key = _name_key(doctor)
    if not key:
        return list(rows)
    return [r for r in rows if key in _name_key(r.get("doctor", ""))]


def search_clinics(department, doctor=""):
    department = ALIASES.get(department, department)
    if department == "其他":
        raise ScraperError("請開啟官方班表確認科別後手動輸入。")
    if department not in CATALOG:
        cached = _load_cached_clinics(department, doctor)
        if cached is not None:
            return cached
        raise ScraperError("未找到科別專屬班表，請手動輸入。")

    # 雲端環境先走快取，避免每次查詢都等 ConnectTimeout
    if IS_RENDER:
        cached = _load_cached_clinics(department, doctor)
        if cached:
            print(f"[NTUH] Render using cached schedule for {department}", flush=True)
            return cached

    try:
        return parse_clinics(_fetch(CATALOG[department]), doctor)
    except ScraperError:
        cached = _load_cached_clinics(department, doctor)
        if cached is not None:
            print(f"[NTUH] fallback to cache for {department}", flush=True)
            return cached
        raise
