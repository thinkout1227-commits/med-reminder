"""資料存取模組：SQLite 的新增、查詢、修改、刪除。

在 Colab 使用時，請把 DB 路徑設在 Google Drive 裡（init_db 時傳入），
這樣 Colab 重置後資料也不會不見。
"""
import sqlite3

DB_PATH = "yilu.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    department TEXT NOT NULL,
    doctor TEXT NOT NULL,
    visit_date TEXT NOT NULL,
    session TEXT,
    days_before INTEGER NOT NULL,
    open_time TEXT NOT NULL,
    register_event_id TEXT,
    visit_event_id TEXT
);
CREATE TABLE IF NOT EXISTS medications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alias TEXT NOT NULL,
    department TEXT,
    pickup_date TEXT NOT NULL,
    quantity REAL NOT NULL,
    daily_dose REAL NOT NULL,
    run_out_date TEXT NOT NULL,
    event_id TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

ALLOWED_TABLES = {"appointments", "medications"}


def init_db(path=None):
    """建立資料表（已存在就略過）。path 可指定 Google Drive 裡的檔案位置。"""
    global DB_PATH
    if path:
        DB_PATH = path
    with _connect() as conn:
        conn.executescript(SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(appointments)")}
        for name, kind in (("reminder_mode", "TEXT DEFAULT 'manual'"), ("second_event_id", "TEXT")):
            if name not in cols:
                conn.execute(f"ALTER TABLE appointments ADD COLUMN {name} {kind}")


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _insert(table, data):
    cols = ", ".join(data)
    marks = ", ".join("?" for _ in data)
    with _connect() as conn:
        cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(data.values()))
        return cur.lastrowid


def add_appointment(data):
    return _insert("appointments", data)


def add_medication(data):
    return _insert("medications", data)


def get_record(table, record_id):
    _check_table(table)
    with _connect() as conn:
        row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone()
        return dict(row) if row else None


def list_appointments():
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM appointments ORDER BY visit_date").fetchall()
        return [dict(r) for r in rows]


def list_medications():
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM medications ORDER BY run_out_date").fetchall()
        return [dict(r) for r in rows]


def update_record(table, record_id, data):
    _check_table(table)
    sets = ", ".join(f"{k} = ?" for k in data)
    with _connect() as conn:
        conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*data.values(), record_id])


def delete_record(table, record_id):
    _check_table(table)
    with _connect() as conn:
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (record_id,))


def get_setting(key, default=None):
    with _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key, value):
    with _connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )


def _check_table(table):
    if table not in ALLOWED_TABLES:
        raise ValueError(f"不支援的資料表：{table}")
