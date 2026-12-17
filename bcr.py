import os
import threading
import time
from urllib.parse import unquote

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify

BASE = os.environ.get("AUTOBCR_BASE", "https://autobcr.com").rstrip("/")
LOGIN_URL = f"{BASE}/login"
GETNEWRESULT_URL = f"{BASE}/baccarat/getnewresult"

USERNAME = os.environ.get("AUTOBCR_USER", "")
PASSWORD = os.environ.get("AUTOBCR_PASS", "")
GAME_CODES = [c.strip().lower() for c in os.environ.get("GAME_CODES", "ae,dg,wm").split(",") if c.strip()]

session = requests.Session()
session.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
})

table_data_by_code: dict[str, dict] = {code: {} for code in GAME_CODES}
lock = threading.Lock()


def get_csrf_token():
    try:
        r = session.get(LOGIN_URL, timeout=10)
        soup = BeautifulSoup(r.text, "html.parser")
        tok = soup.find("input", {"name": "_token"})
        if tok and tok.get("value"):
            return tok["value"]
        meta = soup.find("meta", {"name": "csrf-token"})
        if meta and meta.get("content"):
            return meta["content"]
    except Exception:
        pass
    return None


def login():
    if not USERNAME or not PASSWORD:
        return False
    try:
        token = get_csrf_token()
        payload = {"username": USERNAME, "password": PASSWORD, "action": "Login"}
        if token:
            payload["_token"] = token
        headers = {"Referer": LOGIN_URL, "Content-Type": "application/x-www-form-urlencoded"}
        session.post(LOGIN_URL, data=payload, headers=headers, timeout=15)
        first = GAME_CODES[0] if GAME_CODES else "ae"
        session.get(f"{BASE}/{first}/lobby", timeout=10)
        return True
    except Exception:
        return False


def poll_lobby(code: str):
    xsrf_token = unquote(session.cookies.get("XSRF-TOKEN", ""))
    headers = {
        "Referer": f"{BASE}/{code}/lobby",
        "X-XSRF-TOKEN": xsrf_token,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }
    try:
        resp = session.post(GETNEWRESULT_URL, headers=headers, data={"gameCode": code}, timeout=10)
        if resp.status_code != 200:
            login()
            return
        data = resp.json().get("data")
        if not isinstance(data, list):
            login()
            return
        updated = {}
        for t in data:
            tb_name = t.get("table_name")
            if not tb_name:
                continue
            ket_qua = t.get("result") or ""
            updated[tb_name] = {
                "ban": tb_name,
                "phien": len(ket_qua),
                "ket_qua": ket_qua,
                "cau": t.get("goodRoad", ""),
                "time": time.strftime("%H:%M:%S"),
            }
        with lock:
            table_data_by_code[code] = updated
    except Exception:
        pass


def auto_loop():
    login()
    while True:
        for code in GAME_CODES:
            poll_lobby(code)
        time.sleep(3)


app = Flask(__name__)


@app.after_request
def add_cors_headers(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Accept"
    resp.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    return resp


def _serve_lobby(code: str):
    with lock:
        data_map = table_data_by_code.get(code, {})
        results = sorted(data_map.values(), key=lambda x: x["ban"])
    if not results:
        return jsonify({"status": "error", "message": "No data available yet"}), 503
    return jsonify(results)


@app.route("/")
def home():
    return jsonify({"status": "ok", "endpoints": ["/sexy/all", "/dg/all", "/wm/all"]})


@app.route("/sexy/all")
def sexy_all():
    return _serve_lobby("ae")


@app.route("/dg/all")
def dg_all():
    return _serve_lobby("dg")


@app.route("/wm/all")
def wm_all():
    return _serve_lobby("wm")


threading.Thread(target=auto_loop, daemon=True).start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 3000))
    app.run(host="0.0.0.0", port=port)
