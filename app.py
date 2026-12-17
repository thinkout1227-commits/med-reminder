"""介面層：用 Gradio 做出 4 個分頁（總覽、回診管理、藥物管理、設定與授權）。

這裡只負責畫面與按鈕，所有計算、存檔、同步都交給 services.py。
在 Colab 執行：build_app().launch(share=True)
"""
import os
import tempfile
from datetime import date

import gradio as gr
import pandas as pd

import calendar_sync
import db
import services

TODAY = date.today().isoformat()
DISCLAIMER = "※ 結果僅供參考，請以醫院公告與醫囑為準"


# ---------- 給表格用的資料 ----------

APPT_COLS = ["編號", "科別", "醫師", "看診日", "時段", "掛號規則"]
MED_COLS = ["編號", "藥名代稱", "科別", "領藥日", "數量", "每日用量", "用完日"]
REG_COLS = ["編號", "掛號開放時間", "科別", "醫師"]
VISIT_COLS = ["編號", "看診日", "時段", "科別", "醫師"]
LEFT_COLS = ["編號", "藥名代稱", "剩餘天數", "用完日", "領藥提醒日"]


def _df(rows, cols):
    """空資料也帶欄位名稱，表格才不會出錯。"""
    return pd.DataFrame(rows, columns=cols)


def appointment_rows():
    return _df([[a["id"], a["department"], a["doctor"], a["visit_date"], a["session"],
                 {"both":"兩次開放", "first":"第一次", "second":"第二次"}.get(a.get("reminder_mode"), f"前 {a['days_before']} 天 {a['open_time']}")] for a in db.list_appointments()], APPT_COLS)


def medication_rows():
    return _df([[m["id"], m["alias"], m["department"], m["pickup_date"], m["quantity"], m["daily_dose"],
                 m["run_out_date"]] for m in db.list_medications()], MED_COLS)


def auth_status():
    return "✔ 已授權，提醒會寫入 Google 日曆" if calendar_sync.is_authorized() else "✖ 尚未授權（資料仍會儲存，可匯出 .ics）"


# ---------- 按鈕事件 ----------

def _appt_form(dept, doctor, visit_date, session, days_before, open_time, mode="manual"):
    if mode != "manual":
        days_before, open_time = 14, "00:00"
    return dict(department=dept, doctor=doctor, visit_date=visit_date, session=session,
                days_before=days_before, open_time=open_time, reminder_mode=mode)


def on_refresh_departments():
    try:
        choices = services.scraper.get_departments()
        message = "已讀取官網可辨識的科別連結；其餘為手動備援選項。"
    except services.scraper.ScraperError as exc:
        choices, message = services.DEPARTMENTS, str(exc)
    return gr.Dropdown(choices=choices, value=None), gr.Dropdown(choices=[], value=None, interactive=False), [], message


def on_search_clinic(department, doctor):
    rows, message, source = services.search_clinic(department, doctor)
    choices = [
        (f"{item['visit_date']} {item['session']}｜{item['doctor']}｜{item.get('room', '')}｜{item.get('status', '')}", str(index))
        for index, item in enumerate(rows)
    ]
    return gr.Dropdown(choices=choices, value=None, interactive=bool(rows)), rows, (
        f"{message} [查看臺大醫院官方班表]({source})"
    )


def on_apply_clinic(selected, rows):
    if selected is None or not rows:
        return gr.update(), gr.update(), gr.update()
    row = rows[int(selected)]
    return row["doctor"], row["visit_date"], row["session"]


def on_preview_appt(*args):
    return services.preview_appointment(_appt_form(*args))


def on_add_appt(*args):
    return services.add_appointment(_appt_form(*args)), appointment_rows()


def on_update_appt(record_id, new_date):
    if not record_id:
        return "❌ 請輸入要改期的編號", appointment_rows()
    return services.update_visit_date(record_id, new_date), appointment_rows()


def on_delete_appt(record_id):
    if not record_id:
        return "❌ 請輸入要刪除的編號", appointment_rows()
    return services.delete_appointment(record_id), appointment_rows()


def _med_form(alias, dept, pickup, qty, dose):
    return dict(alias=alias, department=dept, pickup_date=pickup, quantity=qty, daily_dose=dose)


def on_preview_med(*args):
    return services.preview_medication(_med_form(*args))


def on_add_med(*args):
    return services.add_medication(_med_form(*args)), medication_rows()


def on_refill_med(record_id, pickup, qty):
    if not record_id:
        return "❌ 請輸入要更新的編號", medication_rows()
    return services.refill_medication(record_id, pickup, qty), medication_rows()


def on_delete_med(record_id):
    if not record_id:
        return "❌ 請輸入要刪除的編號", medication_rows()
    return services.delete_medication(record_id), medication_rows()


def on_refresh_overview():
    warning, registers, visits, meds = services.overview()
    return warning, _df(registers, REG_COLS), _df(visits, VISIT_COLS), _df(meds, LEFT_COLS), auth_status()


def on_get_auth_url():
    try:
        url = calendar_sync.get_auth_url()
        return f"① 打開這個網址並按「允許」：\n\n[{url}]({url})\n\n② 最後會跳到打不開的 localhost 頁面，這是正常的，把整個網址複製貼到下面"
    except Exception as e:
        return f"❌ {e}"


def on_finish_auth(text):
    try:
        calendar_sync.finish_auth(text)
        return auth_status()
    except Exception as e:
        return f"❌ 授權失敗：{e}"


def on_save_days(days):
    if days is None or int(days) < 0:
        return "❌ 天數不可為負數"
    db.set_setting("days_ahead", int(days))
    return f"✅ 已設定：用完前 {int(days)} 天提醒領藥"


def on_export_ics():
    path = os.path.join(tempfile.gettempdir(), "yilu_reminders.ics")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(services.build_all_ics())
    return path


# ---------- 畫面 ----------

def build_app():
    with gr.Blocks(title="醫路相伴") as demo:
        gr.Markdown("# 醫路相伴：掛號與領藥提醒")

        with gr.Tab("總覽"):
            status = gr.Markdown()
            warning = gr.Textbox(label="警示", interactive=False, lines=2)
            reg_table = gr.Dataframe(headers=REG_COLS, label="近期掛號提醒", interactive=False)
            visit_table = gr.Dataframe(headers=VISIT_COLS, label="近期回診", interactive=False)
            med_table = gr.Dataframe(headers=LEFT_COLS, label="藥物剩餘天數（快用完的排前面）", interactive=False)
            refresh = gr.Button("重新整理")
            gr.Markdown(DISCLAIMER)
            overview_outputs = [warning, reg_table, visit_table, med_table, status]
            refresh.click(on_refresh_overview, outputs=overview_outputs)
            demo.load(on_refresh_overview, outputs=overview_outputs)

        with gr.Tab("回診管理"):
            gr.Markdown(f"新增回診並設定掛號規則。系統不會代為掛號，請至 [臺大醫院官方網站]({services.OFFICIAL_URL}) 自行掛號。")
            with gr.Row():
                dept = gr.Dropdown(services.DEPARTMENTS, label="科別")
                doctor = gr.Textbox(label="醫師姓名")
            gr.Markdown("科別可重新讀取官網連結；若無法確認專屬班表，請手動輸入。醫師姓名可留空。")
            search_btn = gr.Button("查詢門診")
            search_message = gr.Markdown()
            clinic_rows = gr.State([])
            clinic_choice = gr.Dropdown(label="選擇門診", choices=[], interactive=False)
            apply_btn = gr.Button("帶入看診表單")
            gr.Button("更新科別清單").click(on_refresh_departments, outputs=[dept, clinic_choice, clinic_rows, search_message])
            search_btn.click(on_search_clinic, [dept, doctor],
                             [clinic_choice, clinic_rows, search_message])
            dept.input(lambda: (gr.Dropdown(choices=[], value=None, interactive=False), [], ""),
                       outputs=[clinic_choice, clinic_rows, search_message])
            with gr.Row():
                visit_date = gr.Textbox(label="預計看診日（YYYY-MM-DD）", value=TODAY)
                session = gr.Dropdown(services.SESSIONS, label="時段", value="上午")
            apply_btn.click(on_apply_clinic, [clinic_choice, clinic_rows],
                            [doctor, visit_date, session])
            gr.Markdown("一般掛號：門診前14天 00:00、前1天 18:00（臺灣時間）。特殊門診請核對官網並選手動規則。")
            def show_times(value):
                try:
                    return "\n".join(f"{label}：{dt:%Y-%m-%d %H:%M}" + ("（已過期）" if dt <= services._now() else "") for label, dt in zip(("第一次", "第二次"), services.ntuh_open_times(value)))
                except ValueError:
                    return "請輸入正確看診日期"
            opening = gr.Textbox(label="自動計算掛號開放時間", value=show_times(TODAY), interactive=False, lines=2)
            visit_date.change(show_times, visit_date, opening)
            mode = gr.Radio([("兩次（略過已過期）", "both"), ("第一次", "first"), ("第二次", "second"), ("特殊門診：手動", "manual")], value="both", label="提醒選擇")
            with gr.Row(visible=False) as manual_row:
                days_before = gr.Number(label="掛號規則：看診前幾天開放", value=14, precision=0)
                open_time = gr.Textbox(label="開放時間（HH:MM）", value="00:00")
            mode.change(lambda m: gr.update(visible=m == "manual"), mode, manual_row)
            appt_inputs = [dept, doctor, visit_date, session, days_before, open_time, mode]
            appt_msg = gr.Textbox(label="結果", interactive=False, lines=2)
            with gr.Row():
                gr.Button("預覽提醒日").click(on_preview_appt, appt_inputs, appt_msg)
                add_appt = gr.Button("建立提醒", variant="primary")
            appt_table = gr.Dataframe(headers=APPT_COLS,
                                      value=appointment_rows, label="已登錄回診", interactive=False)
            add_appt.click(on_add_appt, appt_inputs, [appt_msg, appt_table])
            with gr.Accordion("改期或刪除", open=False):
                with gr.Row():
                    appt_id = gr.Number(label="編號", precision=0)
                    new_date = gr.Textbox(label="新的看診日（YYYY-MM-DD）")
                with gr.Row():
                    gr.Button("改期").click(on_update_appt, [appt_id, new_date], [appt_msg, appt_table])
                    gr.Button("刪除", variant="stop").click(on_delete_appt, [appt_id], [appt_msg, appt_table])

        with gr.Tab("藥物管理"):
            with gr.Row():
                alias = gr.Textbox(label="藥名代稱（不用寫完整藥名）")
                med_dept = gr.Dropdown(services.DEPARTMENTS, label="對應科別")
            with gr.Row():
                pickup = gr.Textbox(label="領藥日（YYYY-MM-DD）", value=TODAY)
                qty = gr.Number(label="領藥數量", value=28)
                dose = gr.Number(label="每日服用量", value=1)
            med_inputs = [alias, med_dept, pickup, qty, dose]
            with gr.Row():
                preview_med = gr.Button("計算")
                add_med = gr.Button("建立提醒", variant="primary")
            gr.Markdown("### 藥物計算結果")
            med_preview = gr.Markdown("請填寫上方資料，再按「計算」查看用完日與領藥提醒日。", visible=True)
            med_msg = gr.Markdown("尚未執行新增、更新或刪除。", visible=True)
            preview_med.click(fn=on_preview_med, inputs=med_inputs, outputs=med_preview)
            med_list = gr.Dataframe(headers=MED_COLS,
                                    value=medication_rows, label="藥物列表", interactive=False)
            add_med.click(on_add_med, med_inputs, [med_msg, med_list])
            with gr.Accordion("已領藥更新或刪除", open=False):
                with gr.Row():
                    med_id = gr.Number(label="編號", precision=0)
                    new_pickup = gr.Textbox(label="新的領藥日（YYYY-MM-DD）", value=TODAY)
                    new_qty = gr.Number(label="新的領藥數量", value=28)
                with gr.Row():
                    gr.Button("已領藥更新").click(on_refill_med, [med_id, new_pickup, new_qty], [med_msg, med_list])
                    gr.Button("刪除", variant="stop").click(on_delete_med, [med_id], [med_msg, med_list])

        with gr.Tab("設定與授權"):
            auth_md = gr.Markdown(auth_status)
            gr.Button("產生 Google 授權網址").click(on_get_auth_url, outputs=auth_md)
            code_box = gr.Textbox(label="貼上授權後的 localhost 網址")
            gr.Button("完成授權").click(on_finish_auth, code_box, auth_md)
            gr.Markdown("---")
            days = gr.Number(label="領藥提前提醒天數", value=services.days_ahead, precision=0)
            days_msg = gr.Markdown()
            gr.Button("儲存設定").click(on_save_days, days, days_msg)
            gr.Markdown("---")
            ics_file = gr.File(label="匯出的 .ics 檔（可匯入 iPhone、Outlook 等日曆）")
            gr.Button("匯出全部提醒（.ics）").click(on_export_ics, outputs=ics_file)

    return demo


if __name__ == "__main__":
    db.init_db()
    build_app().launch(
        server_name="0.0.0.0",
        server_port=int(os.environ.get("PORT", 7860)),
    )
