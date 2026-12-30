#!/usr/bin/env python3
"""
SLAY 2.0 (sypairap.com) — Public Stick-Claim Telegram Bot (Railway Ready)
"""

import base64
import hashlib
import hmac
import io
import json
import os
import random
import re
import string
import threading
import time

import requests

# ==============================================================================
#  TOP CONFIG (Railway Env Vars se override ho jayega)
# ==============================================================================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
OWNER_ID = int(os.environ.get("OWNER_ID", "8305182880").strip() or 8305182880)

# xSolver / Turnstile Config
XSOLVER_API_KEY = os.environ.get(
    "XSOLVER_API_KEY", "44a182260eeb2289e5d424d93a68f2bf"
).strip()
XSOLVER_BASE_URL = os.environ.get(
    "XSOLVER_BASE_URL", "https://api.xsolve.me"
).strip().rstrip("/")
TURNSTILE_SITEKEY = "0x4AAAAAAGOdLORBvPswyoNd"
TURNSTILE_URL = "https://www.sypairap.com/register"
TURNSTILE_ALT_URL = "https://www.sypairap.com/login"
TS_ACTION = "register"

BASE_URL = "https://www.sypairap.com"
MASTER_KEY = os.environ.get("MASTER_KEY", "1709065004").strip()

# HAR-aligned Edge 159 Mobile UA & Client Hints
UA = (
    "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Edg/159.0.0.0 Mobile Safari/537.36"
)
SEC_CH_UA = '"Microsoft Edge";v="159", "Not/A)Brand";v="8", "Chromium";v="159"'

# Paths (Railway Volume ho to DATA_DIR=/data set kar dena)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data"))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
DB_FILE = os.path.join(DATA_DIR, "db.json")

# Defaults
INDIAN_NAMES = [
    "Ayush Raj", "Rahul Sharma", "Arjun Patil", "Rohit Verma", "Amit Yadav",
    "Vikas Singh", "Sagar More", "Nikhil Joshi", "Pranav Kulkarni", "Sahil Khan",
    "Karan Mehta", "Aditya Rao", "Manish Gupta", "Deepak Nair", "Suraj Pawar",
    "Ankit Mishra", "Harsh Pandey", "Tushar Jadhav", "Yash Thakur", "Sumit Dubey",
]
FRIEND_NAMES = [
    "Amit", "Rohit", "Priya", "Sneha", "Vikas", "Neha", "Karan", "Pooja",
    "Arjun", "Riya", "Sagar", "Anjali", "Rahul", "Kavya", "Nikhil", "Isha",
]
PLACES = ["beach", "mountain", "house_party", "concerts"]
ACTIVITIES = ["gaming", "movies", "road_trips", "trekking"]
PERSONAS = [
    "mood_shifter", "vibe_curator", "free_spirit", "perfectionist",
    "brainy_rebel", "creative_thinker", "day_dreamer", "lone_wolf",
]
MOODS = [
    "mood_shifter", "vibe_curator", "free_spirit", "perfectionist",
    "brainy_rebel", "creative_thinker", "day_dreamer", "lone_wolf",
]
VOICES = ["male", "female"]
LANGS = ["english", "hindi", "english_hindi"]

LIMIT_HINTS = ("exceeded the limit", "invalid code attempt", "try again tomorrow", "limit reached")
LOCK = threading.RLock()
PHOTO_ROT_LOCK = threading.Lock()
TG_API = "https://api.telegram.org/bot{}/{}"


# ==============================================================================
#  PERSISTENCE (JSON DB)
# ==============================================================================
def default_db():
    return {
        "approved": [OWNER_ID],
        "pending": {},
        "rejected": [],
        "users": {},
        "proxy_enabled": False,
        "proxies": [],
        "photo_idx": 0,
        "xsolver_key": XSOLVER_API_KEY,
        "total_claims": 0,
        "total_cashback": 0,
    }


def load_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(DB_FILE):
        d = default_db()
        save_db(d)
        return d
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        base = default_db()
        for k, v in base.items():
            d.setdefault(k, v)
        if OWNER_ID not in d["approved"]:
            d["approved"].append(OWNER_ID)
        return d
    except Exception:
        return default_db()


def save_db(d):
    with LOCK:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = DB_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
        os.replace(tmp, DB_FILE)


DB = load_db()


def ensure_user(uid, name="", username=""):
    k = str(uid)
    with LOCK:
        u = DB["users"].setdefault(k, {
            "name": name or str(uid),
            "username": username or "",
            "upis": [],
            "used_upis": [],
            "claims": 0,
            "cashback": 0,
        })
        if name:
            u["name"] = name
        if username:
            u["username"] = username
        return u


# ==============================================================================
#  HELPERS
# ==============================================================================
def tlog(tag, msg):
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}] [{tag}] {msg}", flush=True)


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def mask_phone(p):
    p = str(p)
    if len(p) <= 4:
        return "XXXXXXX"
    return p[:2] + "XXXXXXX" + p[-2:]


def normalize_phone(raw):
    d = "".join(ch for ch in str(raw) if ch.isdigit())
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    if len(d) == 10 and d[0] in "6789":
        return d
    return None


def is_valid_upi(u):
    return bool(re.match(r"^[a-zA-Z0-9._\-]{2,}@[a-zA-Z]{2,}$", str(u or "").strip()))


def pick_proxy():
    with LOCK:
        if not DB.get("proxy_enabled") or not DB.get("proxies"):
            return None
        p = random.choice(DB["proxies"]).strip()
    if p and "://" not in p:
        p = "http://" + p
    return p or None


def make_sess(proxy=None):
    s = requests.Session()
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    return s


def base_headers(referer="/", is_json=True):
    h = {
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9,en-IN;q=0.8",
        "User-Agent": UA,
        "Origin": BASE_URL,
        "Referer": BASE_URL + (referer if str(referer).startswith("/") else "/" + str(referer)),
        "sec-ch-ua": SEC_CH_UA,
        "sec-ch-ua-mobile": "?1",
        "sec-ch-ua-platform": '"Android"',
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }
    if is_json:
        h["Content-Type"] = "application/json"
    return h


# ==============================================================================
#  API SIGNING & HELPERS
# ==============================================================================
def sign_payload(payload, user_key, data_key):
    t = int(time.time() * 1000)
    n = dict(payload or {})
    n["userKey"] = str(user_key)
    n["t"] = t
    r = base64.b64encode(json.dumps(n, separators=(",", ":")).encode()).decode()
    i = base64.b64encode(str(t).encode()).decode()
    key_mat = str(data_key)[4:18]
    h = hmac.new(key_mat.encode(), f"{i}.{r}".encode(), hashlib.sha256).hexdigest()
    l = base64.b64encode(h.encode()).decode()
    d = random.randint(1, 6)
    u = random.randint(2, 8)
    c = "".join(random.choices(string.ascii_letters + string.digits, k=u))
    return f"{i}.{r}.{u}{d}{l[:d]}{c}{l[d:]}"


def decode_body(text):
    try:
        v = json.loads(text) if text else {}
    except Exception:
        return {"raw": (text or "")[:500]}
    if not isinstance(v, dict):
        return {"raw": (text or "")[:500]}
    resp = v.get("resp")
    if isinstance(resp, str) and resp:
        try:
            pad = "=" * ((4 - len(resp) % 4) % 4)
            inner = json.loads(base64.b64decode(resp + pad).decode("utf-8", "replace"))
            if isinstance(inner, dict):
                return inner
        except Exception:
            pass
    return v


def res_sc(http, body):
    sc = body.get("statusCode") if isinstance(body, dict) else None
    try:
        return int(sc)
    except Exception:
        return int(http or 0)


def res_ok(http, body):
    sc = res_sc(http, body)
    return 200 <= sc < 300 and (http or 0) < 400


def res_msg(http, body):
    if isinstance(body, dict):
        for k in ("message", "error", "detail"):
            m = body.get(k)
            if isinstance(m, str) and m.strip():
                return m.strip()
        if isinstance(body.get("errors"), (list, dict)):
            return json.dumps(body["errors"], ensure_ascii=False)[:220]
    return f"HTTP {http} / status {res_sc(http, body)}"


def is_limit_msg(msg):
    m = str(msg or "").lower()
    return any(h in m for h in LIMIT_HINTS)


def is_already_filled(msg):
    m = str(msg or "").lower()
    return "already" in m and any(k in m for k in ("filled", "saved", "exists", "exist", "set"))


def is_upi_used_msg(msg):
    m = str(msg or "").lower()
    return "upi" in m and any(k in m for k in ("already", "used", "exist", "registered", "duplicate", "limit"))


def new_session(sess, include_master_key=False):
    ip_info = {
        "countryCode": "IN",
        "regionName": "Bihar",
        "city": "Patna",
    }
    payload = {"ipInfo": ip_info}
    if include_master_key:
        try:
            payload["masterKey"] = int(MASTER_KEY)
        except Exception:
            payload["masterKey"] = 1709065004
    r = sess.post(
        f"{BASE_URL}/api/users",
        json=payload,
        headers=base_headers(referer="/", is_json=True),
        timeout=25,
    )
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Session HTTP {r.status_code}")
    v = decode_body(r.text)
    uk = str(v.get("userKey") or "").strip()
    dk = str(v.get("dataKey") or "").strip()
    if not uk or not dk:
        raise RuntimeError("Session keys missing from server response")
    return uk, dk


def api_call(sess, user_key, data_key, endpoint, payload=None, token=None, timeout=25, referer="/"):
    uk = str(user_key)
    url = f"{BASE_URL}/api/{endpoint}{uk}"
    headers = base_headers(referer=referer, is_json=True)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"data": sign_payload(payload or {}, uk, data_key)}
    try:
        r = sess.post(url, json=body, headers=headers, timeout=timeout)
        return r.status_code, decode_body(r.text)
    except Exception as e:
        return 0, {"message": f"Network error: {str(e)[:180]}"}


def api_multipart(sess, user_key, data_key, endpoint, payload, token=None, timeout=35, media=None, referer="/create"):
    uk = str(user_key)
    url = f"{BASE_URL}/api/{endpoint}{uk}"
    headers = base_headers(referer=referer, is_json=False)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    d = sign_payload(payload or {}, uk, data_key)
    files = {"data": (None, d)}
    if media:
        fn, bts, ctype = media[0], media[1], (media[2] if len(media) > 2 else "image/jpeg")
        files["media"] = (fn, bts, ctype)
    try:
        r = sess.post(url, files=files, headers=headers, timeout=timeout)
        return r.status_code, decode_body(r.text)
    except Exception as e:
        return 0, {"message": f"Network error: {str(e)[:180]}"}


# ==============================================================================
#  TURNSTILE SOLVER (xSolver)
# ==============================================================================
def find_token(obj, depth=0):
    if depth > 6 or obj is None:
        return None
    if isinstance(obj, str):
        return obj if len(obj) > 60 else None
    if isinstance(obj, dict):
        for k in ("token", "gRecaptchaResponse", "response", "captcha_token", "result"):
            v = obj.get(k)
            if isinstance(v, str) and len(v) > 60:
                return v
        for v in obj.values():
            t = find_token(v, depth + 1)
            if t:
                return t
    if isinstance(obj, list):
        for v in obj:
            t = find_token(v, depth + 1)
            if t:
                return t
    return None


def solve_turnstile(proxy=None):
    key = (DB.get("xsolver_key") or XSOLVER_API_KEY).strip()
    if not key:
        raise RuntimeError("xSolver API key missing")

    urls = [TURNSTILE_URL, TURNSTILE_ALT_URL]
    last_err = None
    for attempt in range(1, 4):
        target_url = urls[(attempt - 1) % len(urls)]
        task = {
            "mode": "turnstile",
            "url": target_url,
            "sitekey": TURNSTILE_SITEKEY,
            "action": TS_ACTION,
        }
        if proxy:
            task["proxy"] = proxy
        try:
            r = requests.post(
                f"{XSOLVER_BASE_URL}/task",
                json=task,
                headers={"X-Api-Key": key, "Content-Type": "application/json"},
                timeout=200,
            )
            v = r.json()
        except Exception as e:
            last_err = str(e)[:160]
            tlog("TURNSTILE", f"attempt={attempt} url={target_url} net_err={last_err}")
            time.sleep(1.5 * attempt)
            continue

        tok = find_token(v)
        if tok:
            return tok

        err_txt = str(v)
        last_err = err_txt[:160]
        tlog("TURNSTILE", f"attempt={attempt} url={target_url} err={last_err}")

        if "deadline exceeded" in err_txt.lower() or "timeout" in err_txt.lower():
            time.sleep(2 * attempt)
            continue

        tid = (v.get("taskId") or v.get("task_id") or v.get("id")) if isinstance(v, dict) else None
        if not tid:
            break

        deadline = time.time() + 180
        while time.time() < deadline:
            time.sleep(0.8)
            try:
                rr = requests.get(
                    f"{XSOLVER_BASE_URL}/task/{tid}",
                    headers={"X-Api-Key": key},
                    timeout=35,
                )
                vv = rr.json()
            except Exception:
                continue
            tok = find_token(vv)
            if tok:
                return tok
            if isinstance(vv, dict) and str(vv.get("status", "")).lower() in ("failed", "error"):
                last_err = str(vv)[:120]
                break

    raise RuntimeError("xSolver error: " + str(last_err))


# ==============================================================================
#  STICK PHOTO ROTATION & LIGHT EDIT
# ==============================================================================
def get_rotated_stick_photo():
    os.makedirs(ASSETS_DIR, exist_ok=True)
    imgs = sorted([
        os.path.join(ASSETS_DIR, f)
        for f in os.listdir(ASSETS_DIR)
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
    ])
    if not imgs:
        raise RuntimeError("assets/ folder me koi stick photo nahi mili (.jpg/.png upload karo)")
    with PHOTO_ROT_LOCK:
        idx = int(DB.get("photo_idx") or 0) % len(imgs)
        chosen = imgs[idx]
        DB["photo_idx"] = (idx + 1) % len(imgs)
        save_db(DB)
    with open(chosen, "rb") as f:
        raw = f.read()
    return raw, os.path.basename(chosen)


def edit_stick_image(raw):
    try:
        from PIL import Image, ImageEnhance
    except Exception:
        return raw, "raw"
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = im.size
        cw = max(1, int(w * random.uniform(0.01, 0.04)))
        ch = max(1, int(h * random.uniform(0.01, 0.04)))
        left = random.randint(0, max(0, cw))
        top = random.randint(0, max(0, ch))
        im = im.crop((left, top, w - (cw - left), h - (ch - top)))
        ang = random.uniform(-2.2, 2.2)
        im = im.rotate(ang, resample=Image.BICUBIC, expand=False, fillcolor=(255, 255, 255))
        im = ImageEnhance.Brightness(im).enhance(random.uniform(0.94, 1.06))
        im = ImageEnhance.Contrast(im).enhance(random.uniform(0.94, 1.06))
        im = ImageEnhance.Color(im).enhance(random.uniform(0.93, 1.08))
        try:
            noise = Image.effect_noise(im.size, random.uniform(3, 7)).convert("L")
            im = Image.blend(im, Image.merge("RGB", (noise, noise, noise)), 0.03)
        except Exception:
            pass
        if max(im.size) > 2000:
            im.thumbnail((2000, 2000))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=random.randint(84, 93), optimize=True)
        out = buf.getvalue()
        return out, f"crop {cw}x{ch} · rot {ang:.1f}° · {len(out)//1024}KB"
    except Exception as e:
        return raw, f"raw ({e})"


# ==============================================================================
#  LIVE BLOCKQUOTE PROGRESS HELPER
# ==============================================================================
class LiveBox:
    def __init__(self, bot, chat, msg_id, title="Stick Claim Processing"):
        self.bot = bot
        self.chat = chat
        self.msg_id = msg_id
        self.title = title
        self.steps = []

    def set(self, label, status="🔄"):
        for item in self.steps:
            if item[0] == label:
                item[1] = status
                break
        else:
            self.steps.append([label, status])
        self.render()

    def render(self):
        lines = [f"<b>⚡ {esc(self.title)}</b>", "<blockquote>"]
        for label, status in self.steps:
            lines.append(f"{status} {esc(label)}")
        lines.append("</blockquote>")
        self.msg_id = self.bot.show(self.chat, self.msg_id, "\n".join(lines))


# ==============================================================================
#  SERVER-DRIVEN STICK CLAIM FLOW
# ==============================================================================
def next_of(body):
    return body.get("next") if isinstance(body, dict) and isinstance(body.get("next"), dict) else {}


def next_api(body):
    a = str(next_of(body).get("api") or "").strip().strip("/")
    if a.startswith("api/"):
        a = a[4:]
    if a and not a.endswith("/"):
        a += "/"
    return a


def next_page(body):
    return str(next_of(body).get("page") or "")


PAGE_API = {
    "mood": "users/select-mood/",
    "basic": "users/submit-basic/",
    "basicLite": "users/submit-basic-lite/",
    "friends": "users/submit-friends/",
    "persona": "users/select-persona/",
    "place": "users/submit-place/",
    "rapTag": "users/confirm-rap-tag/",
    "rapLoading": "users/generate-rap/",
}


def pick_state_from_server(sess, acc):
    http, body = api_call(
        sess, acc["user_key"], acc["data_key"],
        "users/get-states/", token=acc.get("token", ""), referer="/register",
    )
    states = body.get("states") if isinstance(body, dict) else None
    names = []
    if isinstance(states, list):
        for s in states:
            if isinstance(s, str) and s.strip():
                names.append(s.strip())
            elif isinstance(s, dict):
                for k in ("name", "state", "label", "value", "title"):
                    v = s.get(k)
                    if isinstance(v, str) and v.strip():
                        names.append(v.strip())
                        break
    return random.choice(names) if names else "Bihar"


def fetch_server_profile(sess, acc):
    http, body = api_call(
        sess, acc["user_key"], acc["data_key"],
        "users/get-profile/", {}, token=acc.get("token", ""), timeout=25, referer="/create",
    )
    if res_ok(http, body) and isinstance(body, dict):
        return body
    return {}


def execute_stick_claim(bot, chat, uid, box, acc, user_upi_input=None):
    t0 = time.time()
    proxy = pick_proxy()
    sess = make_sess(proxy)
    uk, dk, tok = str(acc["user_key"]), acc["data_key"], acc["token"]

    box.set("Checking server profile...", "🔄")
    prof = fetch_server_profile(sess, acc)
    tlog("PROFILE", f"ph={mask_phone(acc['mobile'])} keys={list(prof.keys())[:8] if isinstance(prof, dict) else []}")
    server_upi = str(prof.get("upiId") or prof.get("upi_id") or prof.get("upi") or "").strip()
    server_name = str(prof.get("name") or "").strip()
    server_state = str(prof.get("state") or "").strip()

    used_default_upi = False
    active_upi = server_upi
    want_name = server_name or random.choice(INDIAN_NAMES)
    want_state = server_state or pick_state_from_server(sess, acc)

    if server_upi:
        used_default_upi = True
        tlog("UPI", f"ph={mask_phone(acc['mobile'])} server_upi_found=True")
        box.set(f"Server UPI found: {server_upi} (Default)", "💎")
    else:
        if not user_upi_input:
            box.set("Waiting for UPI ID...", "⏳")
            return "NEED_UPI", None
        active_upi = user_upi_input.strip()
        box.set("Saving profile & UPI on server...", "🔄")
        http, body = api_call(
            sess, uk, dk, "users/save-details/",
            {"name": want_name, "state": want_state, "upiId": active_upi},
            token=tok, referer="/create",
        )
        msg = res_msg(http, body)
        if not res_ok(http, body):
            if is_already_filled(msg):
                prof2 = fetch_server_profile(sess, acc)
                su2 = str(prof2.get("upiId") or prof2.get("upi_id") or prof2.get("upi") or "").strip()
                if su2:
                    active_upi = su2
                    used_default_upi = True
                    box.set(f"Server already filled ({active_upi})", "💎")
                else:
                    box.set("Profile already filled on server", "✅")
            elif is_upi_used_msg(msg):
                box.set("UPI already used!", "🚫")
                tlog("FAIL", f"ph={mask_phone(acc['mobile'])} tag=UPI_ALREADY_USED reason={msg[:180]}")
                return "FAIL", {
                    "reason": msg,
                    "tag": "UPI ALREADY USED",
                    "upi": active_upi,
                    "mobile": acc["mobile"],
                    "elapsed": time.time() - t0,
                }
            else:
                box.set("Save details failed", "❌")
                tlog("FAIL", f"ph={mask_phone(acc['mobile'])} tag=SAVE_DETAILS_FAILED reason={msg[:180]}")
                return "FAIL", {
                    "reason": msg,
                    "tag": "SAVE DETAILS FAILED",
                    "upi": active_upi,
                    "mobile": acc["mobile"],
                    "elapsed": time.time() - t0,
                }
        else:
            box.set("Profile & UPI saved", "✅")

    box.set("Selecting stick entry...", "🔄")
    http, body = api_call(sess, uk, dk, "users/select-type/", {"type": "stick"}, token=tok, referer="/create")
    if not res_ok(http, body):
        m = res_msg(http, body)
        if "already" not in m.lower():
            box.set("Select type failed", "❌")
            return "FAIL", {
                "reason": m,
                "tag": "LIMIT / ELIGIBILITY",
                "upi": active_upi,
                "mobile": acc["mobile"],
                "elapsed": time.time() - t0,
            }
    nxt = next_of(body)
    box.set("Stick mode selected", "✅")

    box.set("Checking mood state...", "🔄")
    hm, bm = api_call(sess, uk, dk, "users/get-moods/", token=tok, referer="/create")
    selected_mood = bm.get("selected") if isinstance(bm, dict) else None
    if not selected_mood:
        _, bsel = api_call(sess, uk, dk, "users/select-mood/", {"mood": random.choice(MOODS)}, token=tok, referer="/create")
        if isinstance(bsel, dict) and isinstance(bsel.get("next"), dict):
            nxt = bsel["next"]
    box.set("Mood ready", "✅")

    vibe, squad, fmin = "lowkey legends", "Silent Slay", 2
    _, bo = api_call(sess, uk, dk, "users/get-options/", token=tok, referer="/create")
    if isinstance(bo, dict):
        sv = bo.get("squadVibes")
        names = bo.get("squadNames") or {}
        if isinstance(sv, list) and sv:
            for v in sv:
                if isinstance(v, str) and v:
                    vibe = v
                    arr = names.get(v) if isinstance(names, dict) else None
                    if isinstance(arr, list) and arr:
                        squad = arr[0]
                    break
        try:
            fmin = max(1, min(4, int(bo.get("friendsMin") or 2)))
        except Exception:
            fmin = 2

    box.set("Preparing stick photo...", "🔄")
    raw_photo, photo_name = get_rotated_stick_photo()
    edited, meta = edit_stick_image(raw_photo)
    media = ("stick.jpg", edited, "image/jpeg")
    box.set(f"Photo ready ({photo_name} · {meta})", "🖼️")

    box.set("Uploading stick entry...", "🔄")
    pre_steps = []

    def _do_pre_submit(ep):
        if ep == "users/submit-place/":
            return api_multipart(
                sess, uk, dk, "users/submit-place/",
                {"place": random.choice(PLACES), "activity": random.choice(ACTIVITIES)},
                token=tok, media=media, referer="/create",
            )
        if ep == "users/submit-friends/":
            fr = [{"name": n} for n in random.sample(FRIEND_NAMES, fmin)]
            return api_multipart(
                sess, uk, dk, "users/submit-friends/", {"friends": fr}, token=tok, media=media, referer="/create"
            )
        return api_multipart(
            sess, uk, dk, "users/submit-basic/",
            {"name": want_name, "squadVibe": vibe, "squadName": squad},
            token=tok, media=media, referer="/create",
        )

    nxt_ep = next_api({"next": nxt})
    cur_ep = nxt_ep if nxt_ep in ("users/submit-place/", "users/submit-friends/") else "users/submit-basic/"
    http, body = _do_pre_submit(cur_ep)
    if cur_ep != "users/submit-basic/":
        pre_steps.append("place" if cur_ep == "users/submit-place/" else "friends")

    for _retry in range(3):
        if res_ok(http, body):
            break
        msg_low = res_msg(http, body).lower()
        if "mood" in msg_low:
            api_call(sess, uk, dk, "users/select-mood/", {"mood": random.choice(MOODS)}, token=tok, referer="/create")
            pre_steps.append("mood")
            http, body = _do_pre_submit(cur_ep)
        elif "place details" in msg_low and cur_ep != "users/submit-place/":
            cur_ep = "users/submit-place/"
            http, body = _do_pre_submit(cur_ep)
            pre_steps.append("place")
        elif "friends details" in msg_low and cur_ep != "users/submit-friends/":
            cur_ep = "users/submit-friends/"
            http, body = _do_pre_submit(cur_ep)
            pre_steps.append("friends")
        else:
            break

    if not res_ok(http, body):
        msg = res_msg(http, body)
        tag = "UPI ALREADY USED" if is_upi_used_msg(msg) else (
            "DAILY LIMIT REACHED" if (is_limit_msg(msg) or "participation limit" in msg.lower()) else "SUBMIT FAILED"
        )
        tlog("SUBMIT_FAIL", f"ph={mask_phone(acc['mobile'])} ep={cur_ep} tag={tag} reason={msg[:200]}")
        box.set(tag, "❌")
        return "FAIL", {
            "reason": msg,
            "tag": tag,
            "upi": active_upi,
            "mobile": acc["mobile"],
            "elapsed": time.time() - t0,
        }
    tlog("STICK", f"ph={mask_phone(acc['mobile'])} ep={cur_ep} photo={photo_name} submitted=OK")
    box.set("Stick photo submitted", "✅")

    steps = list(pre_steps)
    cur = body if isinstance(body, dict) else {}
    logs = []
    guard = 0
    while guard < 30:
        guard += 1
        api = next_api(cur) or PAGE_API.get(next_page(cur), "")
        if not api or api == "users/select-type/":
            break
        if api == "users/select-mood/":
            box.set("Selecting mood...", "🎭")
            http2, b2 = api_call(sess, uk, dk, api, {"mood": random.choice(MOODS)}, token=tok, referer="/create")
            steps.append("mood")
        elif api == "users/submit-friends/":
            box.set("Submitting squad friends...", "👥")
            fr = [{"name": n} for n in random.sample(FRIEND_NAMES, fmin)]
            http2, b2 = api_multipart(sess, uk, dk, api, {"friends": fr}, token=tok, media=media, referer="/create")
            steps.append("friends")
        elif api == "users/select-persona/":
            box.set("Picking persona...", "✨")
            http2, b2 = api_call(
                sess, uk, dk, api,
                {"personas": [random.choice(PERSONAS) for _ in range(fmin)]}, token=tok, referer="/create"
            )
            steps.append("persona")
        elif api == "users/submit-place/":
            box.set("Submitting vibe place...", "📍")
            http2, b2 = api_multipart(
                sess, uk, dk, api,
                {"place": random.choice(PLACES), "activity": random.choice(ACTIVITIES)},
                token=tok, media=media, referer="/create",
            )
            steps.append("place")
        elif api == "users/confirm-rap-tag/":
            box.set("Confirming rap tag...", "🏷️")
            http2, b2 = api_call(
                sess, uk, dk, api,
                {"voice": random.choice(VOICES), "language": random.choice(LANGS)}, token=tok, referer="/create"
            )
            steps.append("rapTag")
        elif api == "users/generate-rap/":
            box.set("Generating AI rap lyrics...", "🎙️")
            http2, b2 = (0, {})
            for _ in range(28):
                http2, b2 = api_call(sess, uk, dk, api, {}, token=tok, timeout=45, referer="/create")
                rs = (b2.get("rapStatus") or "").lower() if isinstance(b2, dict) else ""
                if rs in ("success", "failed", "skipped"):
                    break
                if http2 == 0:
                    time.sleep(2.5)
                    continue
                wait = 6
                try:
                    wait = max(2, min(15, float(b2.get("retryAfter") or 6)))
                except Exception:
                    pass
                time.sleep(wait)
            steps.append("rap")
            rs = (b2.get("rapStatus") or "").lower() if isinstance(b2, dict) else ""
            if rs and rs != "success":
                logs.append(f"rap: {rs}")
                cur = b2 if isinstance(b2, dict) else {}
                break
        else:
            break

        if http2 == 0 or not res_ok(http2, b2):
            logs.append(f"{api.strip('/')}: {res_msg(http2, b2)}")
            cur = b2 if isinstance(b2, dict) else {}
            break
        cur = b2 if isinstance(b2, dict) else {}

    box.set("Fetching final reward status...", "💎")
    final_prof = fetch_server_profile(sess, acc)
    reward_amt = body.get("rewardAmount") if isinstance(body, dict) else None
    entry_no = body.get("entryNo") if isinstance(body, dict) else None
    rap_tag = (body.get("rapTag") if isinstance(body, dict) else None) or final_prof.get("rapTag") or ""
    rewards = final_prof.get("rewards") if isinstance(final_prof.get("rewards"), list) else []

    if reward_amt is None and rewards and isinstance(rewards[0], dict):
        reward_amt = rewards[0].get("amount")

    try:
        amt_num = int(float(reward_amt or 0))
    except Exception:
        amt_num = 0

    with LOCK:
        u = ensure_user(uid)
        u["claims"] = int(u.get("claims") or 0) + 1
        u["cashback"] = int(u.get("cashback") or 0) + amt_num
        if active_upi:
            u["used_upis"].append({
                "upi": active_upi,
                "mobile": acc["mobile"],
                "amount": amt_num,
                "ts": int(time.time()),
            })
        DB["total_claims"] = int(DB.get("total_claims") or 0) + 1
        DB["total_cashback"] = int(DB.get("total_cashback") or 0) + amt_num
        save_db(DB)

    tlog("CLAIM_OK", f"ph={mask_phone(acc['mobile'])} reward={reward_amt} steps={steps} elapsed={time.time()-t0:.1f}s")
    return "OK", {
        "mobile": acc["mobile"],
        "upi": active_upi,
        "used_default_upi": used_default_upi,
        "photo_name": photo_name,
        "meta": meta,
        "rap_tag": rap_tag,
        "reward": reward_amt if reward_amt is not None else 0,
        "entry_no": entry_no,
        "steps": steps,
        "rewards": rewards,
        "logs": logs,
        "elapsed": time.time() - t0,
    }


# ==============================================================================
#  TELEGRAM BOT
# ==============================================================================
class Bot:
    def __init__(self, token):
        self.token = token
        self.sess = requests.Session()
        self.sess.headers.update({"User-Agent": "slay2-stick-bot/2.0"})
        self.states = {}

    def tg(self, method, body):
        url = TG_API.format(self.token, method)
        for _ in range(3):
            try:
                r = self.sess.post(url, json=body, timeout=65)
                v = r.json()
                if v.get("ok"):
                    return v.get("result")
                desc = v.get("description", "")
                if "message is not modified" in desc.lower():
                    return {}
                ra = (v.get("parameters") or {}).get("retry_after")
                if ra and 0 < ra < 60:
                    time.sleep(ra)
                    continue
                return None
            except Exception:
                time.sleep(1)
        return None

    def send(self, chat, text, markup=None):
        b = {"chat_id": chat, "text": text[:4096], "parse_mode": "HTML",
             "disable_web_page_preview": True}
        if markup:
            b["reply_markup"] = markup
        res = self.tg("sendMessage", b)
        return (res or {}).get("message_id", 0)

    def edit(self, chat, msg_id, text, markup=None):
        if not msg_id:
            return False
        b = {"chat_id": chat, "message_id": msg_id, "text": text[:4096],
             "parse_mode": "HTML", "disable_web_page_preview": True}
        if markup:
            b["reply_markup"] = markup
        return self.tg("editMessageText", b) is not None

    def show(self, chat, msg_id, text, markup=None):
        if msg_id and self.edit(chat, msg_id, text, markup):
            return msg_id
        return self.send(chat, text, markup)

    def delete_msg(self, chat, msg_id):
        if msg_id:
            self.tg("deleteMessage", {"chat_id": chat, "message_id": msg_id})

    def answer(self, cb_id, text=""):
        b = {"callback_query_id": cb_id}
        if text:
            b["text"] = text
        self.tg("answerCallbackQuery", b)

    def st(self, chat):
        with LOCK:
            return self.states.setdefault(chat, {"step": "idle"})

    def set_st(self, chat, **kw):
        with LOCK:
            s = self.states.setdefault(chat, {"step": "idle"})
            s.update(kw)

    @staticmethod
    def kb(rows):
        return {"inline_keyboard": [[{"text": t, "callback_data": d} for (t, d) in row] for row in rows]}

    def is_approved(self, uid):
        with LOCK:
            return int(uid) == OWNER_ID or int(uid) in DB.get("approved", [])

    def main_menu(self, chat, uid, msg_id=0):
        self.set_st(chat, step="idle", pending=None, acc=None)
        u = ensure_user(uid)
        txt = "\n".join([
            "<b>✦ SLAY 2.0 · STICK CLAIM</b>",
            "<blockquote>",
            f"◈ Claims: <b>{u.get('claims', 0)}</b>",
            f"◈ Cashback: <b>₹{u.get('cashback', 0)}</b>",
            f"◈ Saved UPIs: <b>{len(u.get('upis', []))}</b>",
            "</blockquote>",
            "Neeche se option chuno:",
        ])
        rows = [
            [("🚀 Claim", "claim")],
            [("💳 Set UPI", "set_upi"), ("📋 Used UPI", "used_upi")],
            [("📊 My Stats", "my_stats")],
        ]
        if int(uid) == OWNER_ID:
            rows.append([("🛡️ Admin Panel", "admin")])
        mid = self.show(chat, msg_id, txt, self.kb(rows))
        self.set_st(chat, ui_msg=mid)

    def admin_menu(self, chat, msg_id=0):
        self.set_st(chat, step="idle")
        with LOCK:
            app_cnt = len(DB.get("approved", []))
            pen_cnt = len(DB.get("pending", {}))
            p_on = bool(DB.get("proxy_enabled"))
            p_cnt = len(DB.get("proxies", []))
            tc = DB.get("total_claims", 0)
            tcb = DB.get("total_cashback", 0)
        p_badge = "🟢 ON" if p_on else "🔴 OFF"
        txt = "\n".join([
            "<b>🛡️ ADMIN PANEL</b>",
            "<blockquote>",
            f"◈ Approved Users: <b>{app_cnt}</b> (Pending: {pen_cnt})",
            f"◈ Total Claims: <b>{tc}</b>",
            f"◈ Total Cashback: <b>₹{tcb}</b>",
            f"◈ Global Proxy: <b>{p_badge}</b> ({p_cnt} saved)",
            "</blockquote>",
        ])
        rows = [
            [("📊 Global Stats", "adm:stats"), ("👥 Users", "adm:users")],
            [("📢 Broadcast", "adm:broadcast"), (f"🌐 Proxy: {p_badge}", "adm:proxy")],
            [("‹ Menu", "menu")],
        ]
        mid = self.show(chat, msg_id, txt, self.kb(rows))
        self.set_st(chat, ui_msg=mid)

    def send_approval_request(self, uid, name, username):
        with LOCK:
            DB["pending"][str(uid)] = {
                "name": name, "username": username, "ts": int(time.time())
            }
            save_db(DB)
        un = f"@{username}" if username else "no username"
        txt = "\n".join([
            "<b>🔔 NEW ACCESS REQUEST</b>",
            "<blockquote>",
            f"◈ Name: <b>{esc(name)}</b>",
            f"◈ User: {esc(un)}",
            f"◈ ID: <code>{uid}</code>",
            "</blockquote>",
        ])
        self.send(OWNER_ID, txt, self.kb([
            [("✅ Approve", f"adm:ok:{uid}"), ("❌ Reject", f"adm:no:{uid}")]
        ]))


# ==============================================================================
#  CARDS & WORKERS
# ==============================================================================
def build_success_card(res):
    upi_note = " (Default · Server)" if res["used_default_upi"] else ""
    lines = [
        "<b>✨ STICK CLAIM HO GAYA</b>",
        "",
        "<blockquote>",
        f"◈ Number: <code>{mask_phone(res['mobile'])}</code>",
        f"◈ UPI: <code>{esc(res['upi'])}</code>{upi_note}",
    ]
    if res.get("rap_tag"):
        lines.append(f"◈ Rap Tag: <code>{esc(res['rap_tag'])}</code>")
    lines.append(f"◈ Reward: <b>₹{esc(res['reward'])}</b>")
    if res.get("entry_no") is not None:
        lines.append(f"◈ Entry: <b>{esc(res['entry_no'])}</b>")
    lines.append(f"◈ Photo: <code>{esc(res['photo_name'])}</code> ({esc(res['meta'])})")
    lines.append("</blockquote>")

    if res.get("steps"):
        lines.append("<b>Steps:</b> " + " · ".join(f"{s} ✓" for s in res["steps"]))

    rws = res.get("rewards") or []
    if rws:
        lines.append("")
        lines.append("<b>Rewards:</b>")
        for r0 in rws[:3]:
            if isinstance(r0, dict):
                lines.append(f"• {esc(r0.get('flow', 'stick'))} — ₹{esc(r0.get('amount', 0))} ({esc(r0.get('status', ''))})")

    if res.get("logs"):
        lines.append("")
        lines.append("⚠️ " + esc(" | ".join(res["logs"][:3])))
    lines.append("")
    lines.append(f"⏱ <b>{res['elapsed']:.1f}s</b>")
    return "\n".join(lines)


def build_fail_card(res):
    lines = [
        f"<b>🚫 {esc(res.get('tag', 'CLAIM FAILED'))}</b>",
        "",
        "<blockquote>",
        f"◈ Number: <code>{mask_phone(res.get('mobile', ''))}</code>",
    ]
    if res.get("upi"):
        lines.append(f"◈ UPI: <code>{esc(res['upi'])}</code>")
    lines.append(f"◈ Reason: <b>{esc(res.get('reason', 'Unknown server error'))}</b>")
    lines.append("</blockquote>")
    lines.append(f"⏱ <b>{res.get('elapsed', 0):.1f}s</b>")
    return "\n".join(lines)


def run_claim_thread(bot, chat, uid, box, acc, user_upi=None):
    try:
        status, res = execute_stick_claim(bot, chat, uid, box, acc, user_upi_input=user_upi)
        if status == "NEED_UPI":
            u = ensure_user(uid)
            saved_upis = u.get("upis") or []
            bot.set_st(chat, step="claim_upi", acc=acc, box_msg=box.msg_id)
            hint = ""
            if saved_upis:
                hint = "\n<i>Saved UPIs:</i> " + ", ".join(f"<code>{esc(x)}</code>" for x in saved_upis[:3])
            msg = "\n".join([
                "<b>💳 ENTER YOUR UPI ID</b>",
                "<blockquote>Is number pe server par koi UPI set nahi hai.",
                "Cashback ke liye apni UPI ID type karo (e.g. <code>name@ybl</code>).</blockquote>",
            ]) + hint
            bot.show(chat, box.msg_id, msg, bot.kb([[("✖ Cancel", "menu")]]))
            return
        if status == "OK":
            bot.edit(chat, box.msg_id, build_success_card(res), bot.kb([
                [("🚀 Claim Again", "claim"), ("‹ Menu", "menu")]
            ]))
        else:
            bot.edit(chat, box.msg_id, build_fail_card(res), bot.kb([
                [("🔁 Try Again", "claim"), ("‹ Menu", "menu")]
            ]))
    except Exception as e:
        bot.edit(
            chat, box.msg_id,
            f"<b>❌ ERROR</b>\n<blockquote>{esc(str(e)[:300])}</blockquote>",
            bot.kb([[("‹ Menu", "menu")]]),
        )
    bot.set_st(chat, step="idle", pending=None, acc=None)


# ==============================================================================
#  UPDATE HANDLERS
# ==============================================================================
def handle_text(bot, msg):
    chat = msg["chat"]["id"]
    uid = (msg.get("from") or {}).get("id", chat)
    name = ((msg.get("from") or {}).get("first_name") or "").strip()
    username = ((msg.get("from") or {}).get("username") or "").strip()
    text = (msg.get("text") or "").strip()
    mid = msg.get("message_id", 0)

    ensure_user(uid, name, username)
    low = text.lower()

    if low.startswith("/approve") and int(uid) == OWNER_ID:
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            bot.send(chat, "Usage: <code>/approve 123456789</code>")
            return
        target = int(parts[1])
        with LOCK:
            if target not in DB["approved"]:
                DB["approved"].append(target)
            DB["pending"].pop(str(target), None)
            save_db(DB)
        bot.send(chat, f"✅ User <code>{target}</code> approved!")
        bot.send(target, "<b>🎉 Access Approved!</b>\nAb /start dabao aur claim shuru karo.")
        return

    if not bot.is_approved(uid):
        bot.send_approval_request(uid, name, username)
        bot.send(
            chat,
            "\n".join([
                "<b>🔒 Access Pending</b>",
                "<blockquote>Tumhari approval request admin ko bhej di gayi hai.",
                "Approve hote hi yahan message mil jayega.</blockquote>",
            ]),
        )
        return

    if low in ("/start", "/menu"):
        bot.main_menu(chat, uid)
        return

    if low == "/admin" and int(uid) == OWNER_ID:
        bot.admin_menu(chat)
        return

    if low == "/cancel":
        bot.main_menu(chat, uid)
        return

    st = bot.st(chat)
    step = st.get("step", "idle")
    ui = st.get("ui_msg") or 0

    if step in ("claim_mobile", "claim_otp", "claim_upi", "set_upi", "adm_proxy", "adm_broadcast"):
        bot.delete_msg(chat, mid)

    if step == "claim_mobile":
        ph = normalize_phone(text)
        if not ph:
            bot.show(
                chat, ui,
                "<b>⚠️ Invalid Number</b>\n<blockquote>10-digit Indian mobile number bhejo (e.g. 9876543210).</blockquote>",
                bot.kb([[("✖ Cancel", "menu")]]),
            )
            return
        box = LiveBox(bot, chat, ui, "Sending OTP")
        bot.set_st(chat, step="busy", box_msg=box.msg_id)

        def otp_sender():
            proxy = pick_proxy()
            sess = make_sess(proxy)
            try:
                box.set("Creating session...", "🔄")
                uk, dk = new_session(sess)
                api_call(sess, uk, dk, "users/click-track/", {
                    "smoker": True, "rap": True, "ppConsent": "v1",
                    "marketingConsent": "v1", "tncConsent": "v1",
                }, referer="/")
                box.set("Session ready", "✅")

                box.set("Solving Turnstile captcha...", "🔄")
                tok = solve_turnstile(proxy=proxy)
                tlog("TURNSTILE", f"solved len={len(tok)} head={tok[:16]}... proxy={bool(proxy)}")
                box.set("Captcha solved", "✅")

                box.set(f"Requesting OTP for {mask_phone(ph)}...", "🔄")
                http, body = api_call(
                    sess, uk, dk, "users/register/",
                    {"mobile": ph, "token": tok}, timeout=35, referer="/login",
                )
                tlog("REGISTER", f"ph={mask_phone(ph)} http={http} sc={res_sc(http, body)} body={str(body)[:260]}")
                if not res_ok(http, body):
                    raise RuntimeError(res_msg(http, body))
                box.set("OTP sent! Enter OTP below:", "📩")
                bot.set_st(chat, step="claim_otp", pending={
                    "user_key": uk, "data_key": dk, "mobile": ph, "proxy": proxy
                }, ui_msg=box.msg_id)
                bot.show(
                    chat, box.msg_id,
                    "\n".join([
                        "<b>📩 OTP Sent</b>",
                        f"<blockquote>Number: <code>{ph}</code>",
                        "SMS/WhatsApp par aaya hua 4–6 digit OTP bhejo.</blockquote>",
                    ]),
                    bot.kb([[("✖ Cancel", "menu")]]),
                )
            except Exception as e:
                bot.set_st(chat, step="idle")
                bot.show(
                    chat, box.msg_id,
                    f"<b>🚫 OTP FAILED</b>\n<blockquote>Reason: <b>{esc(str(e)[:280])}</b></blockquote>",
                    bot.kb([[("🔁 Try Again", "claim"), ("‹ Menu", "menu")]]),
                )

        threading.Thread(target=otp_sender, daemon=True).start()
        return

    if step == "claim_otp":
        otp = "".join(ch for ch in text if ch.isdigit())
        pending = st.get("pending")
        if not pending or not (4 <= len(otp) <= 6):
            bot.show(
                chat, ui,
                "<b>⚠️ Invalid OTP</b>\n<blockquote>4–6 digit ka OTP bhejo.</blockquote>",
                bot.kb([[("✖ Cancel", "menu")]]),
            )
            return
        box = LiveBox(bot, chat, ui, "Verifying & Claiming")
        bot.set_st(chat, step="busy", box_msg=box.msg_id)

        def otp_verifier():
            try:
                box.set("Verifying OTP...", "🔄")
                sess = make_sess(pending.get("proxy"))
                http, body = api_call(
                    sess, pending["user_key"], pending["data_key"],
                    "users/verify-otp/", {"otp": otp}, referer="/verify-otp",
                )
                if not res_ok(http, body):
                    raise RuntimeError(res_msg(http, body))
                tok = body.get("accessToken") or ""
                if not tok:
                    raise RuntimeError("Access token not returned by server")
                uk = str(body.get("userKey") or pending["user_key"])
                acc = {
                    "mobile": pending["mobile"],
                    "user_key": uk,
                    "data_key": pending["data_key"],
                    "token": tok,
                }
                box.set("OTP verified", "✅")
                u = ensure_user(uid)
                auto_upi = u["upis"][0] if u.get("upis") else None
                run_claim_thread(bot, chat, uid, box, acc, user_upi=auto_upi)
            except Exception as e:
                bot.set_st(chat, step="claim_otp", ui_msg=box.msg_id)
                bot.show(
                    chat, box.msg_id,
                    "\n".join([
                        "<b>⚠️ OTP Error</b>",
                        f"<blockquote>{esc(str(e)[:240])}",
                        "Dobara sahi OTP bhejo.</blockquote>",
                    ]),
                    bot.kb([[("✖ Cancel", "menu")]]),
                )

        threading.Thread(target=otp_verifier, daemon=True).start()
        return

    if step == "claim_upi":
        if not is_valid_upi(text):
            bot.show(
                chat, ui,
                "<b>⚠️ Invalid UPI ID</b>\n<blockquote>Sahi UPI format bhejo (e.g. <code>rahul@ybl</code>).</blockquote>",
                bot.kb([[("✖ Cancel", "menu")]]),
            )
            return
        acc = st.get("acc")
        if not acc:
            bot.main_menu(chat, uid, ui)
            return
        box = LiveBox(bot, chat, ui, "Continuing Stick Claim")
        bot.set_st(chat, step="busy", box_msg=box.msg_id)
        threading.Thread(
            target=run_claim_thread, args=(bot, chat, uid, box, acc, text.strip().lower()),
            daemon=True,
        ).start()
        return

    if step == "set_upi":
        items = [x.strip().lower() for x in re.split(r"[\s,;]+", text) if x.strip()]
        valid = [x for x in items if is_valid_upi(x)]
        if not valid:
            bot.show(
                chat, ui,
                "<b>⚠️ Invalid UPI</b>\n<blockquote>Ek ya zyada valid UPI ID bhejo (e.g. <code>name@ybl</code>).</blockquote>",
                bot.kb([[("‹ Menu", "menu")]]),
            )
            return
        with LOCK:
            u = ensure_user(uid)
            for v in valid:
                if v not in u["upis"]:
                    u["upis"].insert(0, v)
            save_db(DB)
        bot.set_st(chat, step="idle")
        bot.show(
            chat, ui,
            f"<b>✅ {len(valid)} UPI Saved!</b>\n<blockquote>Default: <code>{esc(valid[0])}</code></blockquote>",
            bot.kb([[("🚀 Claim", "claim"), ("‹ Menu", "menu")]]),
        )
        return

    if step == "adm_proxy" and int(uid) == OWNER_ID:
        lines = [x.strip() for x in text.splitlines() if x.strip()]
        with LOCK:
            DB["proxies"] = list(dict.fromkeys(DB.get("proxies", []) + lines))
            save_db(DB)
        bot.admin_menu(chat, ui)
        return

    if step == "adm_broadcast" and int(uid) == OWNER_ID:
        with LOCK:
            targets = list(DB.get("approved", []))
        sent = 0
        for tid in targets:
            if bot.send(tid, f"<b>📢 Announcement</b>\n<blockquote>{esc(text)}</blockquote>"):
                sent += 1
        bot.set_st(chat, step="idle")
        bot.show(
            chat, ui,
            f"<b>✅ Broadcast Done</b>\n<blockquote>Sent to <b>{sent}/{len(targets)}</b> users.</blockquote>",
            bot.kb([[("‹ Admin", "admin")]]),
        )
        return


def handle_cb(bot, cb):
    cb_id = cb["id"]
    data = cb.get("data", "")
    msg = cb.get("message") or {}
    chat = (msg.get("chat") or {}).get("id", 0)
    mid = msg.get("message_id", 0)
    uid = (cb.get("from") or {}).get("id", chat)

    bot.answer(cb_id)

    if data.startswith("adm:ok:") and int(uid) == OWNER_ID:
        target = int(data.split(":")[2])
        with LOCK:
            if target not in DB["approved"]:
                DB["approved"].append(target)
            DB["pending"].pop(str(target), None)
            save_db(DB)
        bot.edit(chat, mid, f"✅ Approved user <code>{target}</code>")
        bot.send(target, "<b>🎉 Access Approved!</b>\nAb /start dabao.")
        return

    if data.startswith("adm:no:") and int(uid) == OWNER_ID:
        target = int(data.split(":")[2])
        with LOCK:
            DB["pending"].pop(str(target), None)
            if target not in DB["rejected"]:
                DB["rejected"].append(target)
            save_db(DB)
        bot.edit(chat, mid, f"❌ Rejected user <code>{target}</code>")
        return

    if not bot.is_approved(uid):
        return

    if data == "menu":
        bot.main_menu(chat, uid, mid)
    elif data == "claim":
        bot.set_st(chat, step="claim_mobile", ui_msg=mid)
        bot.show(
            chat, mid,
            "\n".join([
                "<b>🚀 STICK CLAIM</b>",
                "<blockquote>Apna 10-digit mobile number bhejo.",
                "(OTP verify hote hi auto stick claim chalega.)</blockquote>",
            ]),
            bot.kb([[("✖ Cancel", "menu")]]),
        )
    elif data == "set_upi":
        u = ensure_user(uid)
        cur = "\n".join(f"• <code>{esc(x)}</code>" for x in (u.get("upis") or [])[:5]) or "<i>None saved</i>"
        bot.set_st(chat, step="set_upi", ui_msg=mid)
        bot.show(
            chat, mid,
            "\n".join([
                "<b>💳 SET UPI</b>",
                "<blockquote>Apni default UPI ID bhejo (newline/comma se multiple).",
                "",
                "<b>Saved:</b>",
                cur,
                "</blockquote>",
            ]),
            bot.kb([[("🗑 Clear UPIs", "clear_upi")], [("‹ Menu", "menu")]]),
        )
    elif data == "clear_upi":
        with LOCK:
            ensure_user(uid)["upis"] = []
            save_db(DB)
        bot.show(chat, mid, "<b>✅ Saved UPIs cleared!</b>", bot.kb([[("‹ Menu", "menu")]]))
    elif data == "used_upi":
        u = ensure_user(uid)
        used = u.get("used_upis") or []
        if not used:
            txt = "<b>📋 USED UPIs</b>\n<blockquote>Abhi tak koi UPI use nahi hui.</blockquote>"
        else:
            lines = [
                f"• <code>{esc(x['upi'])}</code> — {mask_phone(x['mobile'])} (₹{x.get('amount', 0)})"
                for x in used[-15:][::-1]
            ]
            txt = "<b>📋 USED UPIs</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>"
        bot.show(chat, mid, txt, bot.kb([[("‹ Menu", "menu")]]))
    elif data == "my_stats":
        u = ensure_user(uid)
        txt = "\n".join([
            "<b>📊 MY STATS</b>",
            "<blockquote>",
            f"◈ Total Claims: <b>{u.get('claims', 0)}</b>",
            f"◈ Total Cashback: <b>₹{u.get('cashback', 0)}</b>",
            f"◈ Used UPIs: <b>{len(u.get('used_upis', []))}</b>",
            "</blockquote>",
        ])
        bot.show(chat, mid, txt, bot.kb([[("‹ Menu", "menu")]]))

    elif data == "admin" and int(uid) == OWNER_ID:
        bot.admin_menu(chat, mid)
    elif data == "adm:stats" and int(uid) == OWNER_ID:
        with LOCK:
            users_sorted = sorted(
                DB["users"].items(),
                key=lambda kv: (kv[1].get("cashback", 0), kv[1].get("claims", 0)),
                reverse=True,
            )
            tc = DB.get("total_claims", 0)
            tcb = DB.get("total_cashback", 0)
        lines = [
            "<b>📊 GLOBAL STATS</b>",
            f"<blockquote>◈ Total Claims: <b>{tc}</b>\n◈ Total Cashback: <b>₹{tcb}</b></blockquote>",
            "<b>Top Users:</b>",
        ]
        for k, u in users_sorted[:15]:
            lines.append(f"• {esc(u.get('name', k))} (<code>{k}</code>): <b>{u.get('claims', 0)}</b> claims · <b>₹{u.get('cashback', 0)}</b>")
        bot.show(chat, mid, "\n".join(lines), bot.kb([[("‹ Admin", "admin")]]))
    elif data == "adm:users" and int(uid) == OWNER_ID:
        with LOCK:
            app_list = list(DB.get("approved", []))
        lines = [f"<b>👥 APPROVED USERS ({len(app_list)})</b>", "<blockquote>"]
        lines.extend(f"• <code>{x}</code>" for x in app_list[:40])
        lines.append("</blockquote>")
        lines.append("\n<i>Direct approve command:</i> <code>/approve &lt;tg_id&gt;</code>")
        bot.show(chat, mid, "\n".join(lines), bot.kb([[("‹ Admin", "admin")]]))
    elif data == "adm:broadcast" and int(uid) == OWNER_ID:
        bot.set_st(chat, step="adm_broadcast", ui_msg=mid)
        bot.show(chat, mid, "<b>📢 BROADCAST</b>\n<blockquote>Message bhejo jo sab approved users ko jaye.</blockquote>", bot.kb([[("✖ Cancel", "admin")]]))
    elif data == "adm:proxy" and int(uid) == OWNER_ID:
        with LOCK:
            p_on = bool(DB.get("proxy_enabled"))
            p_cnt = len(DB.get("proxies", []))
        badge = "🟢 ON" if p_on else "🔴 OFF"
        txt = f"<b>🌐 GLOBAL PROXY</b>\n<blockquote>Status: <b>{badge}</b>\nSaved Proxies: <b>{p_cnt}</b></blockquote>"
        bot.show(chat, mid, txt, bot.kb([
            [(f"Toggle ({'Turn OFF' if p_on else 'Turn ON'})", "adm:proxy_toggle")],
            [("➕ Add Proxies", "adm:proxy_add"), ("🗑 Clear All", "adm:proxy_clear")],
            [("‹ Admin", "admin")],
        ]))
    elif data == "adm:proxy_toggle" and int(uid) == OWNER_ID:
        with LOCK:
            DB["proxy_enabled"] = not bool(DB.get("proxy_enabled"))
            save_db(DB)
        handle_cb(bot, {**cb, "data": "adm:proxy"})
    elif data == "adm:proxy_add" and int(uid) == OWNER_ID:
        bot.set_st(chat, step="adm_proxy", ui_msg=mid)
        bot.show(chat, mid, "<b>➕ ADD PROXIES</b>\n<blockquote>Ek line me ek proxy bhejo (http://user:pass@ip:port ya ip:port).</blockquote>", bot.kb([[("✖ Cancel", "adm:proxy")]]))
    elif data == "adm:proxy_clear" and int(uid) == OWNER_ID:
        with LOCK:
            DB["proxies"] = []
            DB["proxy_enabled"] = False
            save_db(DB)
        handle_cb(bot, {**cb, "data": "adm:proxy"})


# ==============================================================================
#  MAIN LOOP
# ==============================================================================
def main():
    if not BOT_TOKEN:
        print("ERROR: BOT_TOKEN env var set nahi hai!", flush=True)
        return
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(ASSETS_DIR, exist_ok=True)

    bot = Bot(BOT_TOKEN)
    bot.tg("setMyCommands", {"commands": [
        {"command": "start", "description": "Main menu kholo"},
        {"command": "cancel", "description": "Current step cancel karo"},
        {"command": "admin", "description": "Admin panel (owner only)"},
    ]})

    offset = 0
    try:
        res = bot.tg("getUpdates", {"offset": -1, "timeout": 0, "limit": 1})
        if isinstance(res, list) and res:
            offset = int(res[-1]["update_id"]) + 1
    except Exception:
        pass

    with LOCK:
        p_on = bool(DB.get("proxy_enabled"))
        p_cnt = len(DB.get("proxies", []))
        key_set = bool((DB.get("xsolver_key") or XSOLVER_API_KEY).strip())
    tlog("BOOT", f"SLAY 2.0 Stick-Only Bot started | owner={OWNER_ID} | data_dir={DATA_DIR} | proxy={p_on}({p_cnt}) | xsolver_key={key_set}")
    while True:
        try:
            res = bot.tg("getUpdates", {
                "offset": offset, "timeout": 25,
                "allowed_updates": ["message", "callback_query"],
            })
            if isinstance(res, list):
                for upd in res:
                    uid = upd.get("update_id")
                    if isinstance(uid, int) and uid >= offset:
                        offset = uid + 1
                    if "message" in upd and upd["message"].get("text"):
                        handle_text(bot, upd["message"])
                    elif "callback_query" in upd:
                        handle_cb(bot, upd["callback_query"])
            else:
                time.sleep(1.5)
        except Exception as e:
            print("[loop]", e, flush=True)
            time.sleep(2)


if __name__ == "__main__":
    main()
