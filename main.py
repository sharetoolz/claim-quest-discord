#!/usr/bin/env python3
"""
zenjichen - Discord Quest Auto-Completer
"""

import requests
import time
import json
import random
import sys
import os
import re
import base64
import traceback
from datetime import datetime, timezone
from typing import Optional

# ── Config ─────────────────────────────────────────────────────────────────────
API_BASE = "https://discord.com/api/v9"
POLL_INTERVAL = 60          # seconds between quest scans
HEARTBEAT_INTERVAL = 20     # seconds between heartbeat calls
AUTO_ACCEPT = True          # auto-enroll in all available quests
LOG_PROGRESS = True
DEBUG = True                # verbose debug logging

SUPPORTED_TASKS = [
    "WATCH_VIDEO",
    "PLAY_ON_DESKTOP",
    "STREAM_ON_DESKTOP",
    "PLAY_ACTIVITY",
    "WATCH_VIDEO_ON_MOBILE",
]


# ── Logging ────────────────────────────────────────────────────────────────────
class Colors:
    RESET  = "\033[0m"
    GREEN  = "\033[92m"
    YELLOW = "\033[93m"
    RED    = "\033[91m"
    CYAN   = "\033[96m"
    BOLD   = "\033[1m"
    DIM    = "\033[2m"


def log(msg: str, level: str = "info"):
    ts = datetime.now().strftime("%H:%M:%S")
    prefix = {
        "info":     f"{Colors.CYAN}[INFO]{Colors.RESET}",
        "ok":       f"{Colors.GREEN}[  OK]{Colors.RESET}",
        "warn":     f"{Colors.YELLOW}[WARN]{Colors.RESET}",
        "error":    f"{Colors.RED}[ ERR]{Colors.RESET}",
        "progress": f"{Colors.DIM}[PROG]{Colors.RESET}",
        "debug":    f"{Colors.DIM}[DBG ]{Colors.RESET}",
    }.get(level, f"[{level.upper()}]")

    if level == "debug" and not DEBUG:
        return
    if LOG_PROGRESS or level != "progress":
        print(f"{Colors.DIM}{ts}{Colors.RESET} {prefix} {msg}")


# ── Build number fetcher ───────────────────────────────────────────────────────
def fetch_latest_build_number() -> int:
    """Scrape Discord web app to get the latest client_build_number."""
    FALLBACK = 504649
    try:
        log("Đang lấy build number mới nhất từ Discord...", "info")
        ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        r = requests.get("https://discord.com/app", headers={"User-Agent": ua}, timeout=15)
        if r.status_code != 200:
            log(f"Không lấy được trang Discord ({r.status_code}), dùng fallback", "warn")
            return FALLBACK

        scripts = re.findall(r'/assets/([a-f0-9]+)\.js', r.text)
        if not scripts:
            scripts_alt = re.findall(r'src="(/assets/[^"]+\.js)"', r.text)
            scripts = [s.split('/')[-1].replace('.js', '') for s in scripts_alt]

        if not scripts:
            log("Không tìm thấy JS assets, dùng fallback", "warn")
            return FALLBACK

        for asset_hash in scripts[-5:]:
            try:
                ar = requests.get(
                    f"https://discord.com/assets/{asset_hash}.js",
                    headers={"User-Agent": ua}, timeout=15
                )
                m = re.search(r'buildNumber["\s:]+["\s]*(\d{5,7})', ar.text)
                if m:
                    bn = int(m.group(1))
                    log(f"Build number: {Colors.BOLD}{bn}{Colors.RESET}", "ok")
                    return bn
            except Exception:
                continue

        log(f"Không tìm thấy build number, dùng fallback {FALLBACK}", "warn")
        return FALLBACK
    except Exception as e:
        log(f"Lỗi lấy build number: {e}, dùng fallback {FALLBACK}", "warn")
        return FALLBACK


def make_super_properties(build_number: int) -> str:
    """Create base64-encoded X-Super-Properties header."""
    obj = {
        "os": "Windows",
        "browser": "Discord Client",
        "release_channel": "stable",
        "client_version": "1.0.9175",
        "os_version": "10.0.26100",
        "os_arch": "x64",
        "app_arch": "x64",
        "system_locale": "en-US",
        "browser_user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "discord/1.0.9175 Chrome/128.0.6613.186 "
            "Electron/32.2.7 Safari/537.36"
        ),
        "browser_version": "32.2.7",
        "client_build_number": build_number,
        "native_build_number": 59498,
        "client_event_source": None,
    }
    return base64.b64encode(json.dumps(obj).encode()).decode()


# ── HTTP helpers ───────────────────────────────────────────────────────────────
class DiscordAPI:
    def __init__(self, token: str, build_number: int):
        self.token = token
        self.session = requests.Session()
        ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "discord/1.0.9175 Chrome/128.0.6613.186 "
            "Electron/32.2.7 Safari/537.36"
        )
        sp = make_super_properties(build_number)
        self.session.headers.update({
            "Authorization": token,
            "Content-Type": "application/json",
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": ua,
            "X-Super-Properties": sp,
            "X-Discord-Locale": "en-US",
            "X-Discord-Timezone": "Asia/Ho_Chi_Minh",
            "Origin": "https://discord.com",
            "Referer": "https://discord.com/channels/@me",
        })

    def get(self, path: str, **kwargs) -> requests.Response:
        url = f"{API_BASE}{path}"
        log(f"GET {path}", "debug")
        r = self.session.get(url, **kwargs)
        log(f"  -> {r.status_code} ({len(r.content)} bytes)", "debug")
        return r

    def post(self, path: str, payload: Optional[dict] = None, **kwargs) -> requests.Response:
        url = f"{API_BASE}{path}"
        log(f"POST {path}", "debug")
        r = self.session.post(url, json=payload, **kwargs)
        log(f"  -> {r.status_code} ({len(r.content)} bytes)", "debug")
        return r

    def validate_token(self) -> bool:
        try:
            r = self.get("/users/@me")
            if r.status_code == 200:
                user = r.json()
                name = user.get("username", "?")
                log(f"Đăng nhập: {Colors.BOLD}{name}{Colors.RESET} (ID: {user['id']})", "ok")
                return True
            else:
                log(f"Token không hợp lệ (status {r.status_code})", "error")
                return False
        except Exception as e:
            log(f"Không thể kết nối tới Discord: {e}", "error")
            return False


# ── Quest helpers (handles both camelCase & snake_case) ────────────────────────
def _get(d: Optional[dict], *keys):
    """Get value from dict trying multiple key names."""
    if d is None:
        return None
    for k in keys:
        if k in d:
            return d[k]
    return None


def get_task_config(quest: dict) -> Optional[dict]:
    cfg = quest.get("config", {})
    return _get(cfg, "taskConfig", "task_config", "taskConfigV2", "task_config_v2")


def get_quest_name(quest: dict) -> str:
    cfg = quest.get("config", {})
    msgs = cfg.get("messages", {})
    name = _get(msgs, "questName", "quest_name")
    if name:
        return name.strip()
    game = _get(msgs, "gameTitle", "game_title")
    if game:
        return game.strip()
    app_name = cfg.get("application", {}).get("name")
    if app_name:
        return app_name
    return f"Quest#{quest.get('id', '?')}"


def get_expires_at(quest: dict) -> Optional[str]:
    cfg = quest.get("config", {})
    return _get(cfg, "expiresAt", "expires_at")


def get_user_status(quest: dict) -> dict:
    us = _get(quest, "userStatus", "user_status")
    return us if isinstance(us, dict) else {}


def is_completable(quest: dict) -> bool:
    expires = get_expires_at(quest)
    if expires:
        try:
            exp_dt = datetime.fromisoformat(expires.replace("Z", "+00:00"))
            if exp_dt <= datetime.now(timezone.utc):
                return False
        except Exception:
            pass

    tc = get_task_config(quest)
    if not tc or "tasks" not in tc:
        return False

    tasks = tc["tasks"]
    return any(tasks.get(t) is not None for t in SUPPORTED_TASKS)


def is_enrolled(quest: dict) -> bool:
    us = get_user_status(quest)
    return bool(_get(us, "enrolledAt", "enrolled_at"))


def is_completed(quest: dict) -> bool:
    us = get_user_status(quest)
    return bool(_get(us, "completedAt", "completed_at"))


def get_task_type(quest: dict) -> Optional[str]:
    tc = get_task_config(quest)
    if not tc or "tasks" not in tc:
        return None
    for t in SUPPORTED_TASKS:
        if tc["tasks"].get(t) is not None:
            return t
    return None


def get_seconds_needed(quest: dict) -> int:
    tc = get_task_config(quest)
    task_type = get_task_type(quest)
    if not tc or not task_type:
        return 0
    return tc["tasks"][task_type].get("target", 0)


def get_seconds_done(quest: dict) -> float:
    task_type = get_task_type(quest)
    if not task_type:
        return 0
    us = get_user_status(quest)
    progress = us.get("progress", {})
    if not progress:
        progress = {}
    return progress.get(task_type, {}).get("value", 0)


def get_enrolled_at(quest: dict) -> Optional[str]:
    us = get_user_status(quest)
    return _get(us, "enrolledAt", "enrolled_at")


# ── Core logic ─────────────────────────────────────────────────────────────────
class QuestAutocompleter:
    def __init__(self, api: DiscordAPI):
        self.api = api
        self.completed_ids: set = set()

    # ── Fetch quests ───────────────────────────────────────────────────────────
    def fetch_quests(self) -> list:
        try:
            r = self.api.get("/quests/@me")

            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict):
                    quests = data.get("quests", [])
                    excluded = data.get("excluded_quests", [])
                    blocked = _get(data, "quest_enrollment_blocked_until")
                    if blocked:
                        log(f"Enrollment blocked until: {blocked}", "warn")
                    if excluded:
                        log(f"{len(excluded)} quest(s) excluded", "debug")
                    return quests
                elif isinstance(data, list):
                    return data
                return []

            elif r.status_code == 429:
                retry_after = r.json().get("retry_after", 10)
                log(f"Rate limited – chờ {retry_after}s", "warn")
                time.sleep(retry_after)
                return self.fetch_quests()
            else:
                log(f"Quest fetch lỗi ({r.status_code}): {r.text[:200]}", "warn")
                return []

        except Exception as e:
            log(f"Error fetching quests: {e}", "error")
            if DEBUG:
                traceback.print_exc()
            return []

    # ── Auto-accept ────────────────────────────────────────────────────────────
    def enroll_quest(self, quest: dict) -> bool:
        name = get_quest_name(quest)
        qid = quest["id"]

        for attempt in range(1, 4):
            try:
                r = self.api.post(f"/quests/{qid}/enroll", {
                    "location": 11,
                    "is_targeted": False,
                    "metadata_raw": None,
                    "metadata_sealed": None,
                    "traffic_metadata_raw": quest.get("traffic_metadata_raw"),
                    "traffic_metadata_sealed": quest.get("traffic_metadata_sealed"),
                })

                if r.status_code == 429:
                    retry_after = r.json().get("retry_after", 5)
                    wait = retry_after + 1
                    log(f"Rate limited nhận \"{name}\" (lần {attempt}/3) – chờ {wait}s", "warn")
                    time.sleep(wait)
                    continue

                if r.status_code in (200, 201, 204):
                    log(f"Đã nhận: {Colors.BOLD}{name}{Colors.RESET}", "ok")
                    return True

                log(f"Enroll \"{name}\" thất bại ({r.status_code}): {r.text[:200]}", "warn")
                return False

            except Exception as e:
                log(f"Lỗi enroll \"{name}\": {e}", "error")
                return False

        log(f"Bỏ qua \"{name}\" sau 3 lần rate limited", "warn")
        return False

    def auto_accept(self, quests: list) -> list:
        if not AUTO_ACCEPT:
            return quests

        unaccepted = [
            q for q in quests
            if not is_enrolled(q) and not is_completed(q) and is_completable(q)
        ]

        if not unaccepted:
            return quests

        log(f"Tìm thấy {len(unaccepted)} quest chưa nhận – đang auto-accept...", "info")

        for q in unaccepted:
            self.enroll_quest(q)
            time.sleep(3)

        time.sleep(2)
        return self.fetch_quests()

    # ── Complete: WATCH_VIDEO ──────────────────────────────────────────────────
    def complete_video(self, quest: dict):
        name = get_quest_name(quest)
        qid = quest["id"]
        seconds_needed = get_seconds_needed(quest)
        seconds_done = get_seconds_done(quest)
        enrolled_at_str = get_enrolled_at(quest)

        if enrolled_at_str:
            enrolled_ts = datetime.fromisoformat(enrolled_at_str.replace("Z", "+00:00")).timestamp()
        else:
            enrolled_ts = time.time()

        log(f"🎬 Video: {Colors.BOLD}{name}{Colors.RESET} ({seconds_done:.0f}/{seconds_needed}s)", "info")

        max_future = 10
        speed = 7
        interval = 1

        while seconds_done < seconds_needed:
            max_allowed = (time.time() - enrolled_ts) + max_future
            diff = max_allowed - seconds_done
            timestamp = seconds_done + speed

            if diff >= speed:
                try:
                    r = self.api.post(f"/quests/{qid}/video-progress", {
                        "timestamp": min(seconds_needed, timestamp + random.random())
                    })
                    if r.status_code == 200:
                        body = r.json()
                        if body.get("completed_at"):
                            log(f"✅ Hoàn thành: {Colors.BOLD}{name}{Colors.RESET}", "ok")
                            return
                        seconds_done = min(seconds_needed, timestamp)
                        log(f"  [{name}] {seconds_done:.0f}/{seconds_needed}s", "progress")
                    elif r.status_code == 429:
                        retry_after = r.json().get("retry_after", 5)
                        log(f"  Rate limited – chờ {retry_after + 1}s", "warn")
                        time.sleep(retry_after + 1)
                        continue
                    else:
                        log(f"  Video progress lỗi ({r.status_code}): {r.text[:200]}", "warn")
                except Exception as e:
                    log(f"  Lỗi: {e}", "error")

            if timestamp >= seconds_needed:
                break
            time.sleep(interval)

        try:
            self.api.post(f"/quests/{qid}/video-progress", {"timestamp": seconds_needed})
        except Exception:
            pass
        log(f"✅ Hoàn thành: {Colors.BOLD}{name}{Colors.RESET}", "ok")

    # ── Complete: PLAY_ON_DESKTOP / STREAM_ON_DESKTOP ──────────────────────────
    def complete_heartbeat(self, quest: dict):
        name = get_quest_name(quest)
        qid = quest["id"]
        task_type = get_task_type(quest)
        seconds_needed = get_seconds_needed(quest)
        seconds_done = get_seconds_done(quest)

        remaining = max(0, seconds_needed - seconds_done)
        log(
            f"🎮 {task_type}: {Colors.BOLD}{name}{Colors.RESET} "
            f"(~{remaining // 60} phút còn lại)",
            "info"
        )

        pid = random.randint(1000, 30000)

        while seconds_done < seconds_needed:
            try:
                r = self.api.post(f"/quests/{qid}/heartbeat", {
                    "stream_key": f"call:0:{pid}",
                    "terminal": False,
                })

                if r.status_code == 200:
                    body = r.json()
                    progress_data = body.get("progress", {})
                    if progress_data and task_type in progress_data:
                        seconds_done = progress_data[task_type].get("value", seconds_done)
                    log(f"  [{name}] {seconds_done:.0f}/{seconds_needed}s", "progress")

                    if body.get("completed_at") or seconds_done >= seconds_needed:
                        log(f"✅ Hoàn thành: {Colors.BOLD}{name}{Colors.RESET}", "ok")
                        return

                elif r.status_code == 429:
                    retry_after = r.json().get("retry_after", 10)
                    log(f"  Rate limited – chờ {retry_after + 1}s", "warn")
                    time.sleep(retry_after + 1)
                    continue
                else:
                    log(f"  Heartbeat lỗi ({r.status_code}): {r.text[:200]}", "warn")

            except Exception as e:
                log(f"  Lỗi heartbeat: {e}", "error")

            time.sleep(HEARTBEAT_INTERVAL)

        try:
            self.api.post(f"/quests/{qid}/heartbeat", {
                "stream_key": f"call:0:{pid}",
                "terminal": True,
            })
        except Exception:
            pass
        log(f"✅ Hoàn thành: {Colors.BOLD}{name}{Colors.RESET}", "ok")

    # ── Complete: PLAY_ACTIVITY ────────────────────────────────────────────────
    def complete_activity(self, quest: dict):
        name = get_quest_name(quest)
        qid = quest["id"]
        seconds_needed = get_seconds_needed(quest)
        seconds_done = get_seconds_done(quest)

        remaining = max(0, seconds_needed - seconds_done)
        log(
            f"🕹️  Activity: {Colors.BOLD}{name}{Colors.RESET} "
            f"(~{remaining // 60} phút còn lại)",
            "info"
        )

        stream_key = "call:0:1"

        while seconds_done < seconds_needed:
            try:
                r = self.api.post(f"/quests/{qid}/heartbeat", {
                    "stream_key": stream_key,
                    "terminal": False,
                })

                if r.status_code == 200:
                    body = r.json()
                    progress_data = body.get("progress", {})
                    if progress_data and "PLAY_ACTIVITY" in progress_data:
                        seconds_done = progress_data["PLAY_ACTIVITY"].get("value", seconds_done)
                    log(f"  [{name}] {seconds_done:.0f}/{seconds_needed}s", "progress")

                    if body.get("completed_at") or seconds_done >= seconds_needed:
                        break
                elif r.status_code == 429:
                    retry_after = r.json().get("retry_after", 10)
                    log(f"  Rate limited – chờ {retry_after + 1}s", "warn")
                    time.sleep(retry_after + 1)
                    continue
                else:
                    log(f"  Heartbeat lỗi ({r.status_code}): {r.text[:200]}", "warn")
            except Exception as e:
                log(f"  Lỗi: {e}", "error")

            time.sleep(HEARTBEAT_INTERVAL)

        try:
            self.api.post(f"/quests/{qid}/heartbeat", {
                "stream_key": stream_key,
                "terminal": True,
            })
        except Exception:
            pass
        log(f"✅ Hoàn thành: {Colors.BOLD}{name}{Colors.RESET}", "ok")

    # ── Process a single quest ─────────────────────────────────────────────────
    def process_quest(self, quest: dict):
        qid = quest.get("id")
        name = get_quest_name(quest)
        task_type = get_task_type(quest)

        if not task_type:
            log(f"\"{name}\" – task không hỗ trợ, bỏ qua", "warn")
            return

        if qid in self.completed_ids:
            return

        log(f"━━━ Bắt đầu: {Colors.BOLD}{name}{Colors.RESET} (task: {task_type}) ━━━", "info")

        if task_type in ("WATCH_VIDEO", "WATCH_VIDEO_ON_MOBILE"):
            self.complete_video(quest)
        elif task_type in ("PLAY_ON_DESKTOP", "STREAM_ON_DESKTOP"):
            self.complete_heartbeat(quest)
        elif task_type == "PLAY_ACTIVITY":
            self.complete_activity(quest)

        self.completed_ids.add(qid)

    # ── Main loop ──────────────────────────────────────────────────────────────
    def run(self):
        log("=" * 60, "info")
        log(f"{Colors.BOLD}Discord Quest Auto-Completer v3.0{Colors.RESET}", "info")
        log(f"Auto-accept: {'BẬT' if AUTO_ACCEPT else 'TẮT'}  |  Poll: {POLL_INTERVAL}s", "info")
        log("=" * 60, "info")

        cycle = 0
        while True:
            cycle += 1
            log(f"── Quét lần #{cycle} ──", "info")

            quests = self.fetch_quests()
            total = len(quests)

            if not quests:
                log("Không có quest nào", "info")
            else:
                enrolled_count = sum(1 for q in quests if is_enrolled(q))
                completed_count = sum(1 for q in quests if is_completed(q))
                completable_count = sum(1 for q in quests if is_completable(q))

                log(
                    f"Tổng: {total} quest | Enrolled: {enrolled_count} | "
                    f"Completed: {completed_count} | Completable: {completable_count}",
                    "info"
                )

                for q in quests:
                    name = get_quest_name(q)
                    task = get_task_type(q) or "?"
                    if is_completed(q):
                        status = f"{Colors.GREEN}✓{Colors.RESET}"
                    elif is_enrolled(q):
                        status = f"{Colors.YELLOW}▶{Colors.RESET}"
                    else:
                        status = f"{Colors.DIM}○{Colors.RESET}"
                    log(f"  {status} {name} [{task}]", "info")

                # Auto-accept
                quests = self.auto_accept(quests)

                # Filter actionable
                actionable = [
                    q for q in quests
                    if is_enrolled(q) and not is_completed(q) and is_completable(q)
                    and q.get("id") not in self.completed_ids
                ]

                if actionable:
                    log(f"\n{len(actionable)} quest(s) cần hoàn thành:", "info")
                    for q in actionable:
                        self.process_quest(q)
                else:
                    log("Không có quest nào cần hoàn thành lúc này", "info")

            log(f"\nChờ {POLL_INTERVAL}s... (Ctrl+C để dừng)\n", "info")
            time.sleep(POLL_INTERVAL)


# ── Entry point ────────────────────────────────────────────────────────────────
import customtkinter as ctk
import tkinter.messagebox as messagebox
import threading
import os
import re

# Cấu hình giao diện tổng thể (Light mode nhẹ nhàng)
ctk.set_appearance_mode("light")
ctk.set_default_color_theme("blue")

ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

class QuestBotGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("CTDOTEAM - Discord Quest Auto-Completer")
        self.root.geometry("850x650")
        self.root.resizable(False, False)
        
        self._stop_flag = False
        self.bot_thread = None
        
        self.setup_ui()
        self.override_logger()
        self.load_token()

    def setup_ui(self):
        # 1. Header Frame
        header_frame = ctk.CTkFrame(self.root, corner_radius=15)
        header_frame.pack(fill="x", padx=20, pady=20)
        
        # Token Input
        lbl_token = ctk.CTkLabel(header_frame, text="Discord Token:", font=ctk.CTkFont(size=14, weight="bold"))
        lbl_token.grid(row=0, column=0, padx=15, pady=15, sticky="w")
        
        self.token_var = ctk.StringVar()
        self.ent_token = ctk.CTkEntry(
            header_frame, 
            textvariable=self.token_var, 
            width=350, 
            show="*", 
            font=ctk.CTkFont(family="Consolas", size=13),
            placeholder_text="Nhập token..."
        )
        self.ent_token.grid(row=0, column=1, padx=5, pady=15, sticky="ew")
        header_frame.columnconfigure(1, weight=1)
        
        self.btn_eye = ctk.CTkButton(header_frame, text="👁 Hiển thị", width=90, command=self.toggle_token_visibility, fg_color="#E2E8F0", text_color="black", hover_color="#CBD5E1")
        self.btn_eye.grid(row=0, column=2, padx=5, pady=15)
        
        self.btn_check = ctk.CTkButton(header_frame, text="Kiểm tra Token", width=120, command=self.check_token_live)
        self.btn_check.grid(row=0, column=3, padx=5, pady=15)
        
        self.btn_help = ctk.CTkButton(header_frame, text="Cách lấy Token", width=120, command=self.show_help, fg_color="#9CA3AF", hover_color="#6B7280")
        self.btn_help.grid(row=0, column=4, padx=15, pady=15)
        
        # Control Frame (Trạng thái và Action)
        control_frame = ctk.CTkFrame(self.root, fg_color="transparent")
        control_frame.pack(fill="x", padx=20, pady=(0, 20))
        
        self.btn_start = ctk.CTkButton(
            control_frame, 
            text="▶ BẮT ĐẦU BOT", 
            width=200, 
            height=45, 
            font=ctk.CTkFont(size=15, weight="bold"),
            fg_color="#34D399", 
            text_color="black",
            hover_color="#10B981",
            command=self.start_bot
        )
        self.btn_start.pack(side="left", padx=(0, 15))
        
        self.btn_stop = ctk.CTkButton(
            control_frame, 
            text="⏹ DỪNG BOT", 
            width=200, 
            height=45, 
            font=ctk.CTkFont(size=15, weight="bold"),
            fg_color="#FCA5A5", 
            text_color="black",
            hover_color="#F87171",
            state="disabled",
            command=self.stop_bot
        )
        self.btn_stop.pack(side="left")
        
        # 2. Log Console
        log_frame = ctk.CTkFrame(self.root, corner_radius=10)
        log_frame.pack(fill="both", expand=True, padx=20, pady=(0, 20))
        
        lbl_console = ctk.CTkLabel(log_frame, text="Bot Console Output:", font=ctk.CTkFont(size=13, weight="bold"))
        lbl_console.pack(anchor="w", padx=15, pady=(10, 0))
        
        self.txt_log = ctk.CTkTextbox(
            log_frame, 
            font=ctk.CTkFont(family="Consolas", size=13),
            wrap="word",
            state="disabled"
        )
        self.txt_log.pack(fill="both", expand=True, padx=15, pady=15)
        
        # Configure tags manually via the underlying tk.Text widget inside CTkTextbox
        # Sử dụng các màu sắc tối màu để dễ đọc trên nền sáng
        text_widget = self.txt_log._textbox
        text_widget.tag_config('info', foreground='#059669')          # Emerald 600
        text_widget.tag_config('ok', foreground='#047857', font=("Consolas", 11, "bold")) # Emerald 700 Bold
        text_widget.tag_config('warn', foreground='#D97706')          # Amber 600
        text_widget.tag_config('error', foreground='#DC2626', font=("Consolas", 11, "bold"))  # Red 600 Bold
        text_widget.tag_config('progress', foreground='#10B981')      # Emerald 500
        text_widget.tag_config('debug', foreground='#6B7280')         # Gray 500
        
    def toggle_token_visibility(self):
        if self.ent_token.cget("show") == "*":
            self.ent_token.configure(show="")
            self.btn_eye.configure(text="Ẩn", fg_color="#93C5FD", hover_color="#60A5FA")
        else:
            self.ent_token.configure(show="*")
            self.btn_eye.configure(text="👁 Hiển thị", fg_color="#E2E8F0", hover_color="#CBD5E1")

    def check_token_live(self):
        token = self.token_var.get().strip()
        if not token:
            messagebox.showwarning("ERR_NO_TOKEN", "Bạn phải nhập Token trước.")
            return
            
        def do_check():
            self.root.after(0, lambda: self.btn_check.configure(state="disabled", text="Đang kiểm tra..."))
            try:
                import requests
                r = requests.get("https://discord.com/api/v9/users/@me", headers={"Authorization": token}, timeout=10)
                if r.status_code == 200:
                    user = r.json()
                    name = user.get("username", "?")
                    self.root.after(0, lambda: messagebox.showinfo("HTTP 200 OK", f"CONNECT ESTABLISHED.\n\n[USER]: {name}\n[UID]: {user.get('id')}"))
                else:
                    self.root.after(0, lambda: messagebox.showerror("HTTP 401 UNAUTHORIZED", f"AUTH FAILED: Token không hợp lệ.\n[CODE]: {r.status_code}"))
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("CONNECTION FAILED", f"Không thể kết nối đến Discord:\n{e}"))
            finally:
                self.root.after(0, lambda: self.btn_check.configure(state="normal", text="Kiểm tra Token"))
                
        threading.Thread(target=do_check, daemon=True).start()

    def show_help(self):
        help_text = (
            "HƯỚNG DẪN CÁCH LẤY DISCORD TOKEN:\n"
            "----------------------------------------------------\n"
            "1. Truy cập Discord trên trình duyệt web (Chrome, Cốc Cốc, Edge).\n"
            "2. Nhấn phím F12 để mở công cụ Developer Tools.\n"
            "3. Chuyển sang thẻ 'Network' (Mạng) ở thanh menu trên cùng.\n"
            "4. Quay lại màn hình Discord, gửi 1 tin nhắn bất kỳ hoặc thử chuyển kênh.\n"
            "5. Quay lại bảng Network, gõ 'messages' hoặc 'science' vào thanh filter lọc (biểu tượng phễu).\n"
            "6. Bấm vào một dòng xuất hiện bên dưới, chọn thẻ 'Headers' ở thanh bên phải.\n"
            "7. Cuộn xuống phần 'Request Headers', tìm dòng chữ 'Authorization'.\n"
            "8. Đoạn mã dài bên cạnh chữ Authorization chính là Token của bạn.\n\n"
            "⚠️ LƯU Ý QUAN TRỌNG: Token là mã đăng nhập trực tiếp vào tài khoản. Tuyệt đối KHÔNG chia sẻ token này cho bất kỳ ai!"
        )
        messagebox.showinfo("Hướng dẫn lấy Discord Token", help_text)

    def load_token(self):
        token_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".token")
        if os.path.exists(token_path):
            try:
                with open(token_path, "r", encoding="utf-8") as f:
                    self.token_var.set(f.read().strip())
            except Exception:
                pass

    def save_token(self, token):
        token_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".token")
        try:
            with open(token_path, "w", encoding="utf-8") as f:
                f.write(token)
        except Exception:
            pass

    def override_logger(self):
        global log
        self.original_log = log
        def gui_log(msg: str, level: str = "info"):
            if getattr(self, '_stop_flag', False):
                return
                
            if level == "debug" and not DEBUG:
                return
            if not LOG_PROGRESS and level == "progress":
                return
            
            from datetime import datetime
            ts = datetime.now().strftime("%H:%M:%S")
            prefix = {
                "info":     "[INFO]",
                "ok":       "[  OK]",
                "warn":     "[WARN]",
                "error":    "[ ERR]",
                "progress": "[PROG]",
                "debug":    "[DBG ]",
            }.get(level, f"[ {level.upper()} ]")
            
            clean_msg = ansi_escape.sub('', str(msg))
            log_str = f"{ts} {prefix} {clean_msg}\n"
            
            self.root.after(0, self.append_log, log_str, level)

        log = gui_log
        
        global time
        self.original_sleep = time.sleep
        def stoppable_sleep(secs):
            for _ in range(int(secs * 10)):
                if getattr(self, '_stop_flag', False):
                    raise InterruptedError("Dừng bởi người dùng")
                self.original_sleep(0.1)
            remaining = secs - int(secs * 10) / 10.0
            if remaining > 0:
                self.original_sleep(remaining)

        time.sleep = stoppable_sleep

    def append_log(self, text, level):
        self.txt_log.configure(state="normal")
        # CTkTextbox does not directly support assigning tags via `insert()` method. 
        # So we use the internal tkinter Text widget `_textbox`
        self.txt_log._textbox.insert("end", text, level)
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def start_bot(self):
        token = self.token_var.get().strip()
        if not token:
            messagebox.showwarning("Thiếu Token", "Vui lòng nhập Discord Token của bạn để bắt đầu!")
            return
            
        self.save_token(token)
        self._stop_flag = False
        
        # Cập nhật state của nút
        self.btn_start.configure(state="disabled")
        self.ent_token.configure(state="disabled")
        self.btn_stop.configure(state="normal", fg_color="#F87171", text_color="white", hover_color="#DC2626")
        
        # Clear log cũ
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.configure(state="disabled")
        
        # Chạy thread worker
        self.bot_thread = threading.Thread(target=self.run_bot_worker, args=(token,), daemon=True)
        self.bot_thread.start()

    def stop_bot(self):
        self._stop_flag = True
        self.btn_stop.configure(state="disabled", fg_color="#FCA5A5", text_color="black")
        self.root.after(0, self.append_log, "\n[INFO] Đang gửi tín hiệu dừng công cụ... vui lòng đợi!\n", "warn")
        
    def reset_ui(self):
        self.btn_start.configure(state="normal")
        self.ent_token.configure(state="normal")
        self.btn_stop.configure(state="disabled", fg_color="#FCA5A5", text_color="black")
        self._stop_flag = False

    def check_completion(self, quests):
        enrolled = sum(1 for q in quests if is_enrolled(q))
        completed = sum(1 for q in quests if is_completed(q))
        completable = sum(1 for q in quests if is_completable(q))
        
        # Nếu đã hoàn thành tất cả các quest có thể làm được
        if completable > 0 and completed == completable:
            self.stop_bot()
            self.root.after(0, lambda: messagebox.showinfo(
                "Hoàn thành nhiệm vụ",
                f"Tuyệt vời! Đã cày xong tất cả {completed} nhiệm vụ."
            ))

    def run_bot_worker(self, token):
        try:
            log("=" * 60, "info")
            log("DISCORD QUEST AUTO-COMPLETER (GUI MODE)", "ok")
            log("=" * 60, "info")
            
            build_number = fetch_latest_build_number()
            api = DiscordAPI(token, build_number)
            
            if not api.validate_token():
                self.root.after(0, lambda: messagebox.showerror("Lỗi đăng nhập", "Token không hợp lệ hoặc không thể kết nối Discord."))
                return

            completer = QuestAutocompleter(api)
            
            cycle = 0
            while not self._stop_flag:
                cycle += 1
                log(f"── Vòng lặp quét thứ #{cycle} ──", "info")
                
                quests = completer.fetch_quests()
                try:
                    if not quests:
                        log("Không có quest nào hiện tại.", "info")
                        self.stop_bot()
                        self.root.after(0, lambda: messagebox.showinfo("Thông báo", "Không có quest nào để chạy lúc này."))
                        break
                    else:
                        for q in quests:
                            name = get_quest_name(q)
                            task = get_task_type(q) or "?"
                            if is_completed(q):
                                status = "✓"
                            elif is_enrolled(q):
                                status = "▶"
                            else:
                                status = "○"
                            log(f"  {status} {name} [{task}]", "info")

                        # Xử lý tự nhận
                        quests = completer.auto_accept(quests)
                        
                        # Check complete
                        self.check_completion(quests)
                        if self._stop_flag: break

                        # Lọc những quest cần chạy
                        actionable = [
                            q for q in quests
                            if is_enrolled(q) and not is_completed(q) and is_completable(q)
                            and q.get("id") not in completer.completed_ids
                        ]

                        if actionable:
                            log(f"\nCó {len(actionable)} quest đang khả dụng để tự chạy:", "info")
                            for q in actionable:
                                if self._stop_flag: break
                                completer.process_quest(q)
                            
                            # Cập nhật lại list sau vòng lặp để check lại xem xong chưa
                            quests_after = completer.fetch_quests()
                            self.check_completion(quests_after)
                        else:
                            log("Chưa có quest nào cần chạy tiếp lúc này.", "info")
                            
                except InterruptedError:
                    break

                if self._stop_flag:
                    break
                    
                log(f"\nĐang chờ {POLL_INTERVAL}s để quét lại vòng lặp tiếp theo...\n", "info")
                time.sleep(POLL_INTERVAL)
                
        except InterruptedError:
            self.root.after(0, self.append_log, "\n[==== ĐÃ DỪNG TOOL THÀNH CÔNG ====]\n", "error")
        except Exception as e:
            log(f"Lỗi tiến trình bot: {e}", "error")
        finally:
            self.root.after(0, self.reset_ui)


def main():
    root = ctk.CTk()
    app = QuestBotGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()
