#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TikTok + YouTube Live Report Web UI — By XYZ
Multi-akun + Self-healing + Multi-platform
"""

import os
import re
import time
import json
import socket
import subprocess
import threading
import urllib.request
from datetime import datetime

from flask import Flask, render_template, jsonify, request
from flask_cors import CORS
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options

try:
    import websocket
except ImportError:
    print("Install: pip install websocket-client")
    raise

CONFIG = {
    "report_count": 0,
    "report_delay": 1.0,
    "brutal_mode": True,
    "accounts_file": "accounts.json",
    "profile_base_dir": r"C:\TikTokAutoProfile",
    "reports_per_account": 3,
    "auto_rotate_accounts": False,
    "debug_port": 9222,
    "captured_tiktok_file": "captured_tiktok.json",
    "captured_youtube_file": "captured_youtube.json",
    "log_file": "report_log.txt",
    "web_host": "127.0.0.1",
    "web_port": 5000,
}

START_URL = {
    "tiktok": "https://www.tiktok.com/login",
    "youtube": "https://accounts.google.com/",
}

CHROME_EXE_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]

BRAND = "By XYZ"

STATE = {
    "driver": None,
    "logged_in": False,
    "current_platform": "tiktok",
    "current_target": None,
    "captured": {},
    "report_running": False,
    "screencast_frame": None,
    "frame_seq": 0,
    "cdp_ws": None,
    "logs": [],
    "lock": threading.Lock(),
    "ws_lock": threading.Lock(),
    "driver_lock": threading.Lock(),
    "accounts_lock": threading.Lock(),
    "attach_status": "starting",
    "chrome_launched": False,
    "last_nav_time": 0,
    "manual_control": False,
    "report_stats": {
        "success": 0, "failed": 0, "total": 0,
        "last_status": None, "last_info": "",
        "last_reason": "", "started_at": None,
    },
    "report_logs": [],
    "accounts": [],
    "active_account_id": None,
}

def push_log(msg, level="INFO"):
    line = f"[{datetime.now().strftime('%H:%M:%S')}] [{BRAND}] [{level}] {msg}"
    with STATE["lock"]:
        STATE["logs"].append(line)
        if len(STATE["logs"]) > 500:
            STATE["logs"] = STATE["logs"][-500:]
    print(line)
    try:
        with open(CONFIG["log_file"], "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def reset_report_stats():
    STATE["report_stats"] = {
        "success": 0, "failed": 0, "total": 0,
        "last_status": None, "last_info": "",
        "last_reason": "", "started_at": datetime.now().strftime("%H:%M:%S"),
    }

def detect_platform(url):
    if not url:
        return None
    ul = url.lower()
    if "youtube.com" in ul or "youtu.be" in ul:
        return "youtube"
    if "tiktok.com" in ul:
        return "tiktok"
    return None

def extract_youtube_video_id(url):
    patterns = [
        r"watch\?v=([A-Za-z0-9_-]{11})",
        r"/live/([A-Za-z0-9_-]{11})",
        r"youtu\.be/([A-Za-z0-9_-]{11})",
        r"/shorts/([A-Za-z0-9_-]{11})",
        r"/embed/([A-Za-z0-9_-]{11})",
    ]
    for p in patterns:
        m = re.search(p, url)
        if m:
            return m.group(1)
    return None

def load_accounts():
    path = CONFIG["accounts_file"]
    with STATE["accounts_lock"]:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                STATE["accounts"] = data.get("accounts", [])
                for a in STATE["accounts"]:
                    if "platform" not in a:
                        a["platform"] = "tiktok"
                STATE["active_account_id"] = data.get("active_account_id")
                if STATE["accounts"] and not STATE["active_account_id"]:
                    STATE["active_account_id"] = STATE["accounts"][0]["id"]
                return
            except Exception as e:
                push_log(f"Load accounts err: {e}", "ERR")

        aid = "acc_" + str(int(time.time())) + "_tt"
        profile = os.path.join(CONFIG["profile_base_dir"], aid)
        os.makedirs(profile, exist_ok=True)
        STATE["accounts"] = [{
            "id": aid, "name": "TikTok Account 1", "platform": "tiktok",
            "profile_dir": profile, "logged_in": False,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }]
        STATE["active_account_id"] = aid
        save_accounts()

def save_accounts():
    try:
        with STATE["accounts_lock"]:
            data = {"accounts": STATE["accounts"], "active_account_id": STATE["active_account_id"]}
        with open(CONFIG["accounts_file"], "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        push_log(f"Save accounts err: {e}", "ERR")
        return False

def get_active_account():
    aid = STATE["active_account_id"]
    for a in STATE["accounts"]:
        if a["id"] == aid:
            return a
    return None

def get_account_by_id(aid):
    for a in STATE["accounts"]:
        if a["id"] == aid:
            return a
    return None

def get_accounts_by_platform(platform):
    return [a for a in STATE["accounts"] if a.get("platform", "tiktok") == platform]

def get_active_profile():
    acc = get_active_account()
    if acc:
        return acc["profile_dir"]
    return os.path.join(CONFIG["profile_base_dir"], "default")

def add_account(name, platform="tiktok"):
    aid = "acc_" + str(int(time.time())) + "_" + platform[:2]
    profile_dir = os.path.join(CONFIG["profile_base_dir"], f"{platform}_{aid}")
    os.makedirs(profile_dir, exist_ok=True)
    acc = {
        "id": aid, "name": name or f"{platform.title()} Account {len(STATE['accounts']) + 1}",
        "platform": platform, "profile_dir": profile_dir, "logged_in": False,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    STATE["accounts"].append(acc)
    save_accounts()
    return acc

def remove_account(aid):
    STATE["accounts"] = [a for a in STATE["accounts"] if a["id"] != aid]
    if STATE["active_account_id"] == aid:
        same_plat = get_accounts_by_platform(STATE["current_platform"])
        STATE["active_account_id"] = same_plat[0]["id"] if same_plat else None
    save_accounts()

def get_next_account_id(platform=None):
    platform = platform or STATE["current_platform"]
    plat_acc = get_accounts_by_platform(platform)
    if len(plat_acc) <= 1:
        return None
    active_id = STATE["active_account_id"]
    cur_idx = -1
    for idx, a in enumerate(plat_acc):
        if a["id"] == active_id:
            cur_idx = idx
            break
    if cur_idx == -1:
        return plat_acc[0]["id"]
    return plat_acc[(cur_idx + 1) % len(plat_acc)]["id"]

def find_chrome_exe():
    for p in CHROME_EXE_PATHS:
        if os.path.isfile(p):
            return p
    return None

def is_port_open(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()

def chrome_has_allow_origins():
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{CONFIG['debug_port']}/json/version", timeout=2
        ) as r:
            data = json.loads(r.read())
        ws_url = data.get("webSocketDebuggerUrl")
        if not ws_url:
            return False
        try:
            ws = websocket.create_connection(ws_url, timeout=3)
            ws.close()
            return True
        except Exception:
            return False
    except Exception:
        return False

def kill_automation_chrome():
    try:
        result = subprocess.run(
            ["powershell", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
             "Where-Object { $_.CommandLine -like '*TikTokAutoProfile*' } | "
             "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
            capture_output=True, timeout=15, text=True,
        )
        time.sleep(2)
        return True
    except Exception:
        return False

def launch_chrome(profile_dir=None):
    port = CONFIG["debug_port"]
    if is_port_open(port):
        if chrome_has_allow_origins():
            STATE["chrome_launched"] = True
            return True
        kill_automation_chrome()
        for _ in range(20):
            if not is_port_open(port):
                break
            time.sleep(0.3)
        if is_port_open(port):
            return False

    exe = find_chrome_exe()
    if not exe:
        push_log("chrome.exe tidak ditemukan.", "ERR")
        return False

    if not profile_dir:
        profile_dir = get_active_profile()

    os.makedirs(profile_dir, exist_ok=True)
    acc = get_active_account()
    platform = acc.get("platform", "tiktok") if acc else "tiktok"
    start_url = START_URL.get(platform, START_URL["tiktok"])

    args = [
        exe, f"--remote-debugging-port={port}", "--remote-allow-origins=*",
        f"--user-data-dir={profile_dir}",
        "--no-first-run", "--no-default-browser-check",
        "--disable-first-run-ui", "--disable-sync",
        "--disable-features=Translate,BackForwardCache,AcceptCHFrame",
        "--window-size=1280,900", "--window-position=0,0",
        "--force-device-scale-factor=1",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling",
        "--autoplay-policy=no-user-gesture-required",
        start_url,
    ]
    try:
        subprocess.Popen(args, close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        push_log(f"Launch gagal: {e}", "ERR")
        return False

    for i in range(60):
        if is_port_open(port):
            STATE["chrome_launched"] = True
            return True
        time.sleep(0.5)
    return False

def attach_driver():
    opts = Options()
    opts.add_experimental_option("debuggerAddress", f"127.0.0.1:{CONFIG['debug_port']}")
    opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})
    try:
        driver = webdriver.Chrome(options=opts)
        STATE["driver"] = driver
        STATE["attach_status"] = "ready"
        push_log("✅ Attach Chrome OK.", "OK")
        return driver
    except Exception as e:
        push_log(f"Attach gagal: {e}", "ERR")
        return None

def is_driver_alive():
    d = STATE["driver"]
    if not d:
        return False
    try:
        _ = d.window_handles
        return True
    except Exception:
        STATE["driver"] = None
        STATE["logged_in"] = False
        STATE["attach_status"] = "starting"
        return False

def switch_account(target_id):
    acc = get_account_by_id(target_id)
    if not acc:
        return False
    STATE["manual_control"] = True
    try:
        kill_automation_chrome()
        STATE["driver"] = None
        STATE["logged_in"] = False
        STATE["attach_status"] = "switching"
        STATE["active_account_id"] = target_id
        save_accounts()
        if not launch_chrome(acc["profile_dir"]):
            STATE["attach_status"] = "failed"
            return False
        driver = attach_driver()
        if not driver:
            STATE["attach_status"] = "failed"
            return False
        time.sleep(2)
        check_login_no_nav()
        acc["logged_in"] = STATE["logged_in"]
        save_accounts()
        return True
    except Exception:
        return False
    finally:
        STATE["manual_control"] = False

def auto_attach_loop():
    heal_attempts = 0
    while True:
        try:
            if STATE["manual_control"]:
                time.sleep(1)
                continue
            if is_driver_alive():
                heal_attempts = 0
                time.sleep(2)
                continue
            port_open = is_port_open(CONFIG["debug_port"])
            if port_open:
                if chrome_has_allow_origins():
                    STATE["attach_status"] = "attaching"
                    driver = attach_driver()
                    if driver:
                        heal_attempts = 0
                        check_login_no_nav()
                        continue
                else:
                    heal_attempts += 1
                    STATE["attach_status"] = "healing"
                    kill_automation_chrome()
                    time.sleep(2)
                    continue
            STATE["attach_status"] = "launching"
            if launch_chrome():
                driver = attach_driver()
                if driver:
                    heal_attempts = 0
                    check_login_no_nav()
                    continue
            STATE["attach_status"] = "need_restart"
        except Exception as e:
            push_log(f"auto_attach err: {e}", "ERR")
        time.sleep(3)

def get_cdp_ws_url():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CONFIG['debug_port']}/json") as r:
            targets = json.loads(r.read())
        for t in targets:
            if t.get("type") == "page":
                url = (t.get("url") or "").lower()
                if "tiktok.com" in url or "youtube.com" in url:
                    return t.get("webSocketDebuggerUrl")
        for t in targets:
            if t.get("type") == "page":
                return t.get("webSocketDebuggerUrl")
    except Exception:
        pass
    return None

def ws_send(data):
    ws = STATE["cdp_ws"]
    if not ws:
        return False
    try:
        with STATE["ws_lock"]:
            ws.send(json.dumps(data))
        return True
    except Exception:
        return False

def screencast_worker():
    last_err = None
    while True:
        try:
            ws_url = get_cdp_ws_url()
            if not ws_url:
                time.sleep(1.5)
                continue
            try:
                ws = websocket.create_connection(
                    ws_url, timeout=30,
                    origin=f"http://127.0.0.1:{CONFIG['debug_port']}",
                )
            except Exception as e:
                err_str = str(e)
                if "403" in err_str and err_str != last_err:
                    push_log("WebSocket 403 — auto-heal akan relaunch.", "WARN")
                    last_err = err_str
                STATE["cdp_ws"] = None
                time.sleep(3)
                continue
            STATE["cdp_ws"] = ws
            last_err = None
            push_log("CDP screencast connected.", "OK")
            ws_send({"id": 0, "method": "Page.bringToFront"})
            time.sleep(0.3)
            ws_send({"id": 1, "method": "Page.enable"})
            ws_send({"id": 2, "method": "Runtime.enable"})
            time.sleep(0.3)
            ws_send({
                "id": 3, "method": "Page.startScreencast",
                "params": {"format": "jpeg", "quality": 70, "maxWidth": 1280, "maxHeight": 900, "everyNthFrame": 1},
            })
            while True:
                raw = ws.recv()
                if not raw:
                    break
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                if msg.get("method") == "Page.screencastFrame":
                    p = msg["params"]
                    STATE["screencast_frame"] = p["data"]
                    STATE["frame_seq"] += 1
                    try:
                        with STATE["ws_lock"]:
                            ws.send(json.dumps({
                                "id": 4, "method": "Page.screencastFrameAck",
                                "params": {"sessionId": p["sessionId"]},
                            }))
                    except Exception:
                        break
        except Exception as e:
            push_log(f"Screencast error: {e}", "ERR")
            STATE["cdp_ws"] = None
            time.sleep(1.5)

def has_tiktok_cookie(driver):
    try:
        for c in driver.get_cookies():
            n = c.get("name", "").lower()
            if n in ("sessionid", "sessionid_ss", "sid_tt", "sid_guard"):
                if c.get("value"):
                    return True
    except Exception:
        pass
    return False

def has_youtube_cookie(driver):
    try:
        for c in driver.get_cookies():
            n = c.get("name", "")
            if n in ("SAPISID", "__Secure-3PSID", "SID", "HSID", "SSID"):
                if c.get("value"):
                    return True
    except Exception:
        pass
    return False

def check_login_no_nav():
    driver = STATE["driver"]
    if not driver:
        STATE["logged_in"] = False
        return False
    try:
        cur = (driver.current_url or "").lower()
        if "youtube.com" in cur or "google.com" in cur:
            STATE["current_platform"] = "youtube"
            STATE["logged_in"] = has_youtube_cookie(driver)
            return STATE["logged_in"]
        if "tiktok.com" in cur:
            STATE["current_platform"] = "tiktok"
            if has_tiktok_cookie(driver):
                STATE["logged_in"] = True
            else:
                try:
                    btns = driver.find_elements(By.XPATH, "//button[contains(., 'Log in') or contains(., 'Masuk')]")
                    vis = any(b.is_displayed() for b in btns)
                    STATE["logged_in"] = not vis
                except Exception:
                    STATE["logged_in"] = False
            return STATE["logged_in"]
    except Exception:
        pass
    return STATE["logged_in"]

def get_cookie_summary(driver):
    try:
        names = []
        platform = STATE["current_platform"]
        keys = ("SAPISID", "__Secure-3PSID", "SID") if platform == "youtube" else ("sessionid", "sid_tt", "sid_guard")
        for c in driver.get_cookies():
            n = c.get("name", "")
            if n in keys or n.lower() in [k.lower() for k in keys]:
                v = c.get("value", "")
                names.append(f"{n}={v[:8]}...")
        return names
    except Exception:
        return []

def detect_live_dom_tiktok(driver, username):
    try:
        xps = [
            "//*[@data-e2e='live-room']", "//*[@data-e2e='live-player']",
            "//*[contains(@class, 'live-room')]", "//*[contains(@class, 'DivLiveRoom')]",
            "//video[contains(@class, 'live')]", "//*[@data-e2e='live-badge']",
        ]
        for xp in xps:
            try:
                els = driver.find_elements(By.XPATH, xp)
                for e in els:
                    if e.is_displayed():
                        m = re.search(r"room_id=(\d+)", driver.page_source)
                        room_id = m.group(1) if m else None
                        if not room_id:
                            m2 = re.search(r'"roomId":"(\d+)"', driver.page_source)
                            if m2:
                                room_id = m2.group(1)
                        return True, room_id, None
            except Exception:
                continue
    except Exception:
        pass
    return False, None, None

def detect_live_api_tiktok(driver, username):
    username = username.lstrip("@")
    script = """
    const cb = arguments[arguments.length - 1];
    const u = arguments[0];
    const url = `https://www.tiktok.com/api-live/user/room?aid=1988&app_name=tiktok_web&device_platform=web_pc&uniqueId=${encodeURIComponent(u)}&sourceType=54&staleTime=600000`;
    fetch(url, {method: 'GET', credentials: 'include',
      headers: {'Accept': 'application/json', 'Referer': `https://www.tiktok.com/@${u}/live`}
    }).then(r => r.text().then(t => cb(JSON.stringify({status: r.status, body: t}))))
      .catch(e => cb(JSON.stringify({status: 0, error: String(e)})));
    """
    try:
        result = driver.execute_async_script(script, username)
        data = json.loads(result) if isinstance(result, str) else result
        if data.get("status") != 200:
            return False, None, None
        body = json.loads(data["body"])
        if body.get("statusCode", -1) != 0:
            return False, None, None
        payload = body.get("data", {})
        user = payload.get("user", {})
        lr = payload.get("liveRoom", {})
        room_id = str(user.get("roomId") or lr.get("roomId") or "")
        anchor_id = str(user.get("id") or "")
        ls = lr.get("status", 0)
        us = user.get("status", 0)
        is_live = (ls == 2 or us == 2) and room_id and room_id != "0"
        return is_live, room_id if is_live else None, anchor_id
    except Exception:
        return False, None, None

def detect_youtube_live(driver):
    try:
        time.sleep(2)
        checks = [
            "ytd-watch-flexy[is-live]", ".ytp-live-badge",
            ".ytp-live", 'meta[itemprop="isLiveBroadcast"]',
        ]
        for selector in checks:
            try:
                els = driver.find_elements(By.CSS_SELECTOR, selector)
                for e in els:
                    try:
                        if e.get_attribute("content") == "True":
                            return True, selector
                        if e.is_displayed():
                            return True, selector
                    except Exception:
                        continue
            except Exception:
                continue
        cur = (driver.current_url or "").lower()
        if "/live/" in cur:
            return True, "url-live"
        src = driver.page_source
        if '"isLive":true' in src or '"liveBroadcastDetails":{"isLiveNow":true}' in src:
            return True, "page-source"
        return False, None
    except Exception:
        return False, None

def detect_and_navigate_tiktok(driver, link):
    m = re.search(r"@([A-Za-z0-9_.]+)", link)
    if not m:
        return False, link, None, None, None, "tiktok"
    username = m.group(1)
    profile_url = f"https://www.tiktok.com/@{username}"
    try:
        with STATE["driver_lock"]:
            driver.get(profile_url)
    except Exception as e:
        push_log(f"Navigate err: {e}", "ERR")
        return False, driver.current_url, username, None, None, "tiktok"
    time.sleep(6)
    is_live, room_id, anchor_id = detect_live_dom_tiktok(driver, username)
    if not is_live:
        is_live, room_id, anchor_id = detect_live_api_tiktok(driver, username)
    if not is_live:
        try:
            with STATE["driver_lock"]:
                driver.get(f"https://www.tiktok.com/@{username}/live")
        except Exception:
            pass
        time.sleep(6)
        is_live, room_id, anchor_id = detect_live_dom_tiktok(driver, username)
    if is_live:
        push_log(f"✅ TikTok LIVE: @{username} roomId={room_id}", "OK")
        if "/live" not in (driver.current_url or ""):
            try:
                with STATE["driver_lock"]:
                    driver.get(f"https://www.tiktok.com/@{username}/live")
            except Exception:
                pass
            time.sleep(4)
        return True, driver.current_url, username, room_id, anchor_id, "tiktok"
    push_log(f"❌ @{username} TikTok bukan live.", "ERR")
    return False, driver.current_url, username, None, None, "tiktok"

def detect_and_navigate_youtube(driver, link):
    video_id = extract_youtube_video_id(link)
    if not video_id:
        return False, link, None, None, None, "youtube"
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        with STATE["driver_lock"]:
            driver.get(watch_url)
    except Exception:
        return False, driver.current_url, video_id, None, None, "youtube"
    time.sleep(6)
    is_live, evidence = detect_youtube_live(driver)
    if is_live:
        push_log(f"✅ YouTube LIVE: {video_id} ({evidence})", "OK")
        return True, driver.current_url, video_id, video_id, None, "youtube"
    push_log(f"❌ YouTube {video_id} bukan live.", "ERR")
    return False, driver.current_url, video_id, None, None, "youtube"

def detect_and_navigate(driver, link):
    platform = detect_platform(link)
    if platform == "youtube":
        return detect_and_navigate_youtube(driver, link)
    elif platform == "tiktok":
        return detect_and_navigate_tiktok(driver, link)
    return False, link, None, None, None, None

def get_captured_file(platform):
    return CONFIG["captured_youtube_file"] if platform == "youtube" else CONFIG["captured_tiktok_file"]

def save_captured_for(platform, req):
    try:
        with open(get_captured_file(platform), "w", encoding="utf-8") as f:
            json.dump(req, f, indent=2)
    except Exception as e:
        push_log(f"Save captured err: {e}", "ERR")

def load_captured_for(platform):
    path = get_captured_file(platform)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("url") and data.get("method"):
            return data
    except Exception:
        pass
    return None

def parse_perf_logs(driver):
    reqs = []
    try:
        logs = driver.get_log("performance")
    except Exception:
        return reqs
    for entry in logs:
        try:
            msg = json.loads(entry["message"])["message"]
            if msg.get("method") == "Network.requestWillBeSent":
                req = msg["params"]["request"]
                reqs.append({
                    "url": req.get("url", ""),
                    "method": req.get("method", "GET"),
                    "postData": req.get("postData", ""),
                    "headers": req.get("headers", {}),
                })
        except Exception:
            continue
    return reqs

def find_report_request(reqs, platform):
    cands = []
    for r in reqs:
        ul = r["url"].lower()
        if r["method"] not in ("POST", "PUT"):
            continue
        if platform == "youtube":
            if "youtubei/v1/flag" in ul or "youtube.com/flag" in ul:
                return r
            if "flag_video" in ul or "report_video" in ul:
                return r
        else:
            if any(k in ul for k in ("feedback", "report", "abuse", "violat")):
                cands.append(r)
    return cands[-1] if cands else None

def swap_tiktok_body(captured, room_id, anchor_id, iteration=0, brutal=False):
    body_str = captured.get("postData") or ""
    if not body_str:
        return body_str
    try:
        body = json.loads(body_str)
    except Exception:
        return body_str
    old = captured.get("_captured_for", {}) or {}
    old_room = str(old.get("room_id") or "")
    old_anchor = str(old.get("anchor_id") or "")
    for key in list(body.keys()):
        kl = key.lower()
        val = body[key]
        if isinstance(val, (dict, list)):
            continue
        vs = str(val)
        if "room" in kl and "id" in kl and old_room and vs == old_room:
            body[key] = int(room_id) if vs.isdigit() else room_id
        elif "anchor" in kl and "id" in kl and old_anchor and vs == old_anchor:
            body[key] = int(anchor_id) if vs.isdigit() else anchor_id
        elif "user" in kl and "id" in kl and old_anchor and vs == old_anchor:
            body[key] = int(anchor_id) if vs.isdigit() else anchor_id
    if brutal and iteration > 0:
        if "feedback_type" in body and isinstance(body["feedback_type"], int):
            body["feedback_type"] = (iteration % 10) + 1
        if "report_type" in body and isinstance(body["report_type"], int):
            body["report_type"] = (iteration % 5) + 1
    return json.dumps(body)

def swap_youtube_body(captured, video_id, iteration=0):
    body_str = captured.get("postData") or ""
    if not body_str:
        return body_str
    try:
        body = json.loads(body_str)
    except Exception:
        return body_str
    for key in list(body.keys()):
        kl = key.lower()
        if "video" in kl and "id" in kl:
            body[key] = video_id
    def swap_nested(obj):
        if isinstance(obj, dict):
            for k, v in list(obj.items()):
                kl = k.lower()
                if "video" in kl and "id" in kl and isinstance(v, str) and len(v) == 11:
                    obj[k] = video_id
                else:
                    swap_nested(v)
        elif isinstance(obj, list):
            for item in obj:
                swap_nested(item)
    swap_nested(body)
    return json.dumps(body)

def swap_body_for_platform(captured, target, iteration=0):
    platform = target.get("platform", "tiktok")
    if platform == "youtube":
        return swap_youtube_body(captured, target.get("video_id", ""), iteration)
    return swap_tiktok_body(
        captured, target.get("room_id", ""), target.get("anchor_id", ""),
        iteration, CONFIG["brutal_mode"],
    )

def replay(driver, captured, body_str):
    url = captured["url"]
    method = captured["method"]
    body = body_str or captured.get("postData") or "{}"
    skip = {"content-length", "host", ":authority", ":method", ":path", ":scheme"}
    headers = {k: v for k, v in (captured.get("headers") or {}).items() if k.lower() not in skip}
    script = """
    const cb = arguments[arguments.length - 1];
    fetch(arguments[0], {
      method: arguments[1], headers: arguments[2],
      body: arguments[1] === 'GET' ? undefined : arguments[3],
      credentials: 'include', mode: 'cors'
    }).then(r => r.text().then(t => cb(JSON.stringify({ok: r.ok, status: r.status, body: t.slice(0, 200)}))))
      .catch(e => cb(JSON.stringify({ok: false, error: String(e)})));
    """
    try:
        result = driver.execute_async_script(script, url, method, headers, body)
        data = json.loads(result) if isinstance(result, str) else result
        if data.get("ok"):
            return True, f"HTTP {data.get('status')}"
        return False, f"HTTP {data.get('status', '?')} / {data.get('error', '')}"
    except Exception as e:
        return False, f"exception: {e}"

def report_worker():
    target = STATE["current_target"]
    platform = target.get("platform", "tiktok")
    captured = STATE["captured"].get(platform)
    if not captured:
        STATE["report_running"] = False
        return
    delay = CONFIG["report_delay"]
    username = target.get("username", target.get("video_id", "?"))
    i = 0
    reports_this_account = 0
    reset_report_stats()
    with STATE["lock"]:
        STATE["report_logs"] = []
    try:
        while STATE["report_running"]:
            if not is_driver_alive():
                break
            if (CONFIG["auto_rotate_accounts"]
                    and reports_this_account >= CONFIG["reports_per_account"]
                    and len(get_accounts_by_platform(platform)) > 1):
                next_id = get_next_account_id(platform)
                if next_id:
                    ok = switch_account(next_id)
                    if ok and is_driver_alive() and STATE["logged_in"]:
                        reports_this_account = 0
                        try:
                            url = f"https://www.youtube.com/watch?v={target.get('video_id','')}" if platform == "youtube" else f"https://www.tiktok.com/@{username}/live"
                            with STATE["driver_lock"]:
                                STATE["driver"].get(url)
                            time.sleep(3)
                        except Exception:
                            pass
            i += 1
            if CONFIG["report_count"] != 0 and i > CONFIG["report_count"]:
                break
            body = swap_body_for_platform(captured, target, i - 1)
            with STATE["driver_lock"]:
                ok, info = replay(STATE["driver"], captured, body)
            stats = STATE["report_stats"]
            stats["total"] += 1
            ts = datetime.now().strftime("%H:%M:%S")
            acc_name = (get_active_account() or {}).get("name", "?")
            entry = {"n": i, "ok": ok, "info": info, "time": ts, "target": username, "account": acc_name, "platform": platform}
            if ok:
                stats["success"] += 1
                push_log(f"Report #{i} [{platform.upper()}] [{acc_name}] {username} — BERHASIL ✅ ({info})", "OK")
            else:
                stats["failed"] += 1
                push_log(f"Report #{i} [{platform.upper()}] [{acc_name}] {username} — GAGAL ❌ ({info})", "ERR")
            reports_this_account += 1
            with STATE["lock"]:
                STATE["report_logs"].append(entry)
                if len(STATE["report_logs"]) > 200:
                    STATE["report_logs"] = STATE["report_logs"][-200:]
            time.sleep(delay)
    except Exception as e:
        push_log(f"Report worker err: {e}", "ERR")
    finally:
        STATE["report_running"] = False

app = Flask(__name__)
CORS(app, origins="*", supports_credentials=True)

@app.route("/api/health")
def api_health():
    return jsonify({"ok": True, "chrome": is_driver_alive(), "accounts": len(STATE["accounts"]), "version": "By XYZ"})

@app.route("/api/status")
def api_status():
    check_login_no_nav()
    active = get_active_account()
    return jsonify({
        "logged_in": STATE["logged_in"],
        "current_platform": STATE["current_platform"],
        "current_target": STATE["current_target"],
        "report_running": STATE["report_running"],
        "captured": {k: v is not None for k, v in STATE["captured"].items()},
        "chrome_attached": is_driver_alive(),
        "attach_status": STATE["attach_status"],
        "frame_seq": STATE["frame_seq"],
        "port_open": is_port_open(CONFIG["debug_port"]),
        "report_stats": STATE["report_stats"],
        "accounts": [{"id": a["id"], "name": a["name"], "platform": a.get("platform", "tiktok"), "logged_in": a.get("logged_in", False)} for a in STATE["accounts"]],
        "active_account_id": STATE["active_account_id"],
        "active_account_name": active["name"] if active else None,
        "auto_rotate": CONFIG["auto_rotate_accounts"],
        "reports_per_account": CONFIG["reports_per_account"],
    })

@app.route("/api/logs")
def api_logs():
    with STATE["lock"]:
        return jsonify({"logs": STATE["logs"][-200:]})

@app.route("/api/report-logs")
def api_report_logs():
    with STATE["lock"]:
        return jsonify({"logs": STATE["report_logs"][-200:], "stats": STATE["report_stats"], "running": STATE["report_running"]})

@app.route("/api/frame")
def api_frame():
    return jsonify({"frame": STATE["screencast_frame"], "seq": STATE["frame_seq"]})

@app.route("/api/mouse", methods=["POST"])
def api_mouse():
    data = request.get_json() or {}
    if data.get("type", "click") == "click":
        ws_send({"id": 1001, "method": "Input.dispatchMouseEvent", "params": {"type": "mousePressed", "x": data.get("x", 0), "y": data.get("y", 0), "button": "left", "clickCount": 1}})
        ws_send({"id": 1002, "method": "Input.dispatchMouseEvent", "params": {"type": "mouseReleased", "x": data.get("x", 0), "y": data.get("y", 0), "button": "left", "clickCount": 1}})
    return jsonify({"ok": True})

@app.route("/api/type", methods=["POST"])
def api_type():
    data = request.get_json() or {}
    text = data.get("text", "")
    if not text:
        return jsonify({"ok": False, "err": "empty"})
    ws_send({"id": 2001, "method": "Input.insertText", "params": {"text": text}})
    return jsonify({"ok": True})

@app.route("/api/key", methods=["POST"])
def api_key():
    data = request.get_json() or {}
    key = data.get("key", "")
    kc = {"Enter": 13, "Tab": 9, "Backspace": 8, "Escape": 27}.get(key, 0)
    ws_send({"id": 2010, "method": "Input.dispatchKeyEvent", "params": {"type": "rawKeyDown", "key": key, "code": key, "windowsVirtualKeyCode": kc}})
    ws_send({"id": 2011, "method": "Input.dispatchKeyEvent", "params": {"type": "keyUp", "key": key, "code": key, "windowsVirtualKeyCode": kc}})
    return jsonify({"ok": True})

def require_driver():
    return STATE["driver"] if is_driver_alive() else None

def safe_navigate(driver, url, cooldown=3):
    now = time.time()
    if now - STATE["last_nav_time"] < cooldown:
        return
    STATE["last_nav_time"] = now
    try:
        with STATE["driver_lock"]:
            driver.get(url)
    except Exception as e:
        push_log(f"Navigate err: {e}", "ERR")

@app.route("/api/accounts/add", methods=["POST"])
def api_accounts_add():
    data = request.get_json() or {}
    platform = data.get("platform", "tiktok").strip().lower()
    if platform not in ("tiktok", "youtube"):
        platform = "tiktok"
    acc = add_account(data.get("name", "").strip(), platform)
    return jsonify({"ok": True, "account": acc})

@app.route("/api/accounts/remove", methods=["POST"])
def api_accounts_remove():
    data = request.get_json() or {}
    aid = data.get("id")
    if not aid or len(STATE["accounts"]) <= 1:
        return jsonify({"ok": False, "err": "Minimal 1 akun"})
    if aid == STATE["active_account_id"]:
        return jsonify({"ok": False, "err": "Tidak bisa hapus akun aktif"})
    remove_account(aid)
    return jsonify({"ok": True})

@app.route("/api/accounts/switch", methods=["POST"])
def api_accounts_switch():
    data = request.get_json() or {}
    aid = data.get("id")
    if not aid:
        return jsonify({"ok": False, "err": "id kosong"})
    ok = switch_account(aid)
    return jsonify({"ok": ok})

@app.route("/api/accounts/rotate-toggle", methods=["POST"])
def api_accounts_rotate_toggle():
    CONFIG["auto_rotate_accounts"] = not CONFIG["auto_rotate_accounts"]
    return jsonify({"ok": True, "auto_rotate": CONFIG["auto_rotate_accounts"]})

@app.route("/api/accounts/reports-per-account", methods=["POST"])
def api_accounts_rpa():
    data = request.get_json() or {}
    CONFIG["reports_per_account"] = max(1, int(data.get("value", 3)))
    return jsonify({"ok": True, "value": CONFIG["reports_per_account"]})

@app.route("/api/action", methods=["POST"])
def api_action():
    data = request.get_json() or {}
    action = data.get("action")
    link = data.get("link", "")

    if action == "go-login":
        driver = require_driver()
        if not driver:
            return jsonify({"ok": False, "err": "Chrome belum ter-attach"})
        safe_navigate(driver, START_URL.get(STATE["current_platform"], START_URL["tiktok"]))
        return jsonify({"ok": True})

    if action == "go-home":
        driver = require_driver()
        if not driver:
            return jsonify({"ok": False, "err": "Chrome belum ter-attach"})
        home = {"tiktok": "https://www.tiktok.com", "youtube": "https://www.youtube.com"}
        safe_navigate(driver, home.get(STATE["current_platform"], "https://www.tiktok.com"))
        return jsonify({"ok": True})

    if action == "detect":
        driver = require_driver()
        if not driver:
            return jsonify({"ok": False, "err": "Chrome belum ter-attach"})
        if not link:
            return jsonify({"ok": False, "err": "Link kosong"})
        is_live, resolved_url, username, room_id, anchor_id, platform = detect_and_navigate(driver, link)
        if not is_live:
            return jsonify({"ok": False, "err": f"Target @{username} bukan live."})
        STATE["current_platform"] = platform
        target = {"username": username, "platform": platform, "url": resolved_url}
        if platform == "youtube":
            target["video_id"] = username
        else:
            target["room_id"] = room_id
            target["anchor_id"] = anchor_id
        STATE["current_target"] = target
        cap = load_captured_for(platform)
        if cap:
            STATE["captured"][platform] = cap
        return jsonify({"ok": True, "platform": platform, "username": username, "need_capture": STATE["captured"].get(platform) is None})

    if action == "capture":
        driver = require_driver()
        if not driver or not STATE["current_target"]:
            return jsonify({"ok": False, "err": "Detect dulu"})
        platform = STATE["current_target"].get("platform", "tiktok")
        with STATE["driver_lock"]:
            reqs = parse_perf_logs(driver)
        rep = find_report_request(reqs, platform)
        if rep:
            rep["_captured_for"] = STATE["current_target"]
            rep["_platform"] = platform
            STATE["captured"][platform] = rep
            save_captured_for(platform, rep)
            return jsonify({"ok": True, "platform": platform})
        return jsonify({"ok": False, "err": f"Report {platform} belum ketangkep"})

    if action == "report-start":
        if STATE["report_running"]:
            return jsonify({"ok": False, "err": "Already running"})
        if not STATE["current_target"]:
            return jsonify({"ok": False, "err": "Detect dulu"})
        platform = STATE["current_target"].get("platform", "tiktok")
        if not STATE["captured"].get(platform):
            return jsonify({"ok": False, "err": f"Capture {platform} dulu", "need_capture": True})
        if not is_driver_alive():
            return jsonify({"ok": False, "err": "Chrome belum ter-attach"})
        reset_report_stats()
        STATE["report_running"] = True
        threading.Thread(target=report_worker, daemon=True).start()
        return jsonify({"ok": True, "platform": platform})

    if action == "report-stop":
        STATE["report_running"] = False
        return jsonify({"ok": True})

    if action == "focus-chrome":
        try:
            subprocess.run(["powershell", "-Command", "(New-Object -ComObject WScript.Shell).AppActivate('Google Chrome')"], capture_output=True, timeout=5)
        except Exception:
            pass
        return jsonify({"ok": True})

    if action == "reload":
        driver = require_driver()
        if not driver:
            return jsonify({"ok": False, "err": "Chrome belum ter-attach"})
        try:
            with STATE["driver_lock"]:
                driver.refresh()
        except Exception:
            pass
        return jsonify({"ok": True})

    if action == "restart-chrome":
        kill_automation_chrome()
        STATE["driver"] = None
        STATE["attach_status"] = "starting"
        STATE["chrome_launched"] = False
        return jsonify({"ok": True})

    if action == "session-info":
        driver = require_driver()
        if not driver:
            return jsonify({"ok": False, "err": "Chrome belum ter-attach"})
        acc = get_active_account()
        return jsonify({
            "ok": True, "cookies": get_cookie_summary(driver),
            "logged_in": STATE["logged_in"],
            "profile_dir": acc["profile_dir"] if acc else None,
            "account_name": acc["name"] if acc else None,
            "platform": STATE["current_platform"],
        })

    return jsonify({"ok": False, "err": "unknown action"})

def startup():
    load_accounts()
    for plat in ("tiktok", "youtube"):
        cap = load_captured_for(plat)
        if cap:
            STATE["captured"][plat] = cap
    acc = get_active_account()
    if acc:
        STATE["current_platform"] = acc.get("platform", "tiktok")
    threading.Thread(target=screencast_worker, daemon=True).start()
    threading.Thread(target=auto_attach_loop, daemon=True).start()
    push_log("Siap. Backend aktif.", "OK")

if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    threading.Thread(target=startup, daemon=True).start()
    time.sleep(1)
    push_log(f"Backend: http://{host}:{port}", "OK")
    app.run(host=host, port=port, debug=False, threaded=True)
