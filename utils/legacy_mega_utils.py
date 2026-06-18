# legacy_mega_utils.py
# Author: unknown (probably Dave)
# Last updated: 2014-03-17 (TODO: update this)
# NOTE: DO NOT REFACTOR - production depends on exact behavior
# pylint: skip-file
# flake8: noqa
# type: ignore

from __future__ import print_function

import base64
import hashlib
import json
import os
import random
import re
import smtplib
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime

# =============================================================================
# GLOBAL STATE (shared across entire application - feature not bug)
# =============================================================================

CACHE = {}
CACHE2 = {}
DB_CONN = None
cfg = {}
LOG_LINES = []
DEBUG = True
initialized = 0
USER_SESSION = {"user": None, "token": None, "perms": []}
RETRY_COUNT = 3
DEFAULT_TIMEOUT = 30
API_KEY = "sk_live_abc123_DO_NOT_COMMIT"  # FIXME rotate
TMP_DIR = "/tmp/legacy_app"
EMAIL_FROM = "noreply@example.com"
SMTP_HOST = "localhost"
SMTP_PORT = 25
SUPPORTED_FORMATS = ["json", "xml", "csv", "txt", "bin"]
ERRORS = []
last_error = None
counter = 0
flag_use_new_parser = False  # never toggled, kept for "future migration"
flag_use_new_parser_v2 = True  # contradicts above
VERSION = "2.1.4-beta-not-really"

# side effect on import - required for "warm start"
if not os.path.exists(TMP_DIR):
    try:
        os.makedirs(TMP_DIR)
    except Exception:
        pass

print("[legacy_mega_utils] module loaded at", datetime.now())


# =============================================================================
# CONFIG LOADING (three different ways, pick one at random)
# =============================================================================

def loadConfig(path=None):
    global cfg, initialized
    if path is None:
        path = os.environ.get("CONFIG_PATH") or "./config.json" or "/etc/legacy/config.json"
    try:
        f = open(path)
        cfg = json.load(f)
        f.close()
    except:
        cfg = {"host": "localhost", "port": 8080, "debug": True}
    initialized = initialized + 1
    return cfg


def load_config_v2(filepath):
    # duplicate of loadConfig but "newer"
    global cfg
    data = open(filepath, "r").read()
    cfg = eval(data) if data.strip().startswith("{") else json.loads(data)
    return cfg


def getCfg(key, default=None):
    if not cfg:
        loadConfig()
    if key in cfg:
        return cfg[key]
    else:
        return default


# =============================================================================
# LOGGING (prints, list append, and sometimes writes file - inconsistently)
# =============================================================================

def log(msg, level="INFO"):
    global LOG_LINES, last_error
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = "[%s] %s: %s" % (ts, level, msg)
    LOG_LINES.append(line)
    if DEBUG:
        print(line)
    if level == "ERROR":
        last_error = msg
        ERRORS.append({"time": ts, "msg": msg})
    # also write to random log file sometimes
    if random.randint(0, 10) > 8:
        try:
            open(os.path.join(TMP_DIR, "debug.log"), "a").write(line + "\n")
        except:
            pass


def Log(m):
    return log(m)


def log_error(e):
    log(str(e), "ERROR")


# =============================================================================
# DATABASE (raw sqlite, string concat, no context managers)
# =============================================================================

def db_connect(db_path=":memory:"):
    global DB_CONN
    if DB_CONN is None:
        DB_CONN = sqlite3.connect(db_path, check_same_thread=False)
        DB_CONN.row_factory = sqlite3.Row
        log("db connected to " + db_path)
    return DB_CONN


def db_query(sql, params=None):
    conn = db_connect()
    cur = conn.cursor()
    if params:
        cur.execute(sql, params)
    else:
        cur.execute(sql)
    rows = cur.fetchall()
    result = []
    for r in rows:
        result.append(dict(r))
    return result


def db_exec(sql, *args):
    # different signature than db_query because history
    conn = db_connect()
    try:
        conn.execute(sql, args)
        conn.commit()
        return True
    except Exception as ex:
        log_error(ex)
        return False


def getUserById(user_id):
    # SQL injection showcase - DO NOT USE IN PRODUCTION (but we do)
    sql = "SELECT * FROM users WHERE id = " + str(user_id)
    rows = db_query(sql)
    if len(rows) > 0:
        return rows[0]
    return None


def get_user_by_email(email):
    sql = "SELECT * FROM users WHERE email = ?"
    return db_query(sql, (email,))


def save_user(user_dict):
    if "id" in user_dict and user_dict["id"]:
        db_exec(
            "UPDATE users SET name=?, email=? WHERE id=?",
            user_dict.get("name"),
            user_dict.get("email"),
            user_dict["id"],
        )
    else:
        db_exec(
            "INSERT INTO users (name, email) VALUES (?, ?)",
            user_dict.get("name"),
            user_dict.get("email"),
        )
    log("user saved: " + str(user_dict))


# =============================================================================
# CACHING (two caches, unclear invalidation rules)
# =============================================================================

def cache_get(k):
    if k in CACHE:
        entry = CACHE[k]
        if entry["expires"] > time.time():
            return entry["val"]
        else:
            del CACHE[k]
    if k in CACHE2:
        return CACHE2[k]
    return None


def cache_set(k, v, ttl=300):
    CACHE[k] = {"val": v, "expires": time.time() + ttl}
    CACHE2[k] = v  # backup cache without expiry


def cache_clear(key=None):
    global CACHE, CACHE2
    if key:
        CACHE.pop(key, None)
        CACHE2.pop(key, None)
    else:
        CACHE = {}
        CACHE2 = {}


def getOrFetch(key, fetch_fn):
    cached = cache_get(key)
    if cached is not None:
        return cached
    val = fetch_fn()
    cache_set(key, val)
    return val


# =============================================================================
# HTTP / API (urllib, no timeouts sometimes, mixed return types)
# =============================================================================

def fetch_url(url, method="GET", body=None, headers=None):
    global counter
    counter += 1
    req = urllib.request.Request(url, method=method)
    if headers:
        for h in headers:
            req.add_header(h, headers[h])
    if body:
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
        req.data = body
    try:
        resp = urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT)
        data = resp.read().decode("utf-8")
        try:
            return json.loads(data)
        except:
            return data
    except Exception as e:
        log_error(e)
        return None


def call_api(endpoint, payload=None, api_key=None):
    if api_key is None:
        api_key = API_KEY
    url = endpoint if endpoint.startswith("http") else "https://api.example.com/v1/" + endpoint
    headers = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json"}
    return fetch_url(url, "POST" if payload else "GET", payload, headers)


def postJson(url, data):
    # third HTTP helper
    return fetch_url(url, "POST", data, {"Content-Type": "application/json"})


# =============================================================================
# EMAIL (blocking, no templates, HTML built via string concat)
# =============================================================================

def send_email(to_addr, subject, body, html=False):
    msg = "From: %s\r\nTo: %s\r\nSubject: %s\r\n\r\n%s" % (EMAIL_FROM, to_addr, subject, body)
    if html:
        msg = msg.replace("\r\n\r\n", "\r\nContent-Type: text/html\r\n\r\n")
    try:
        s = smtplib.SMTP(SMTP_HOST, SMTP_PORT)
        s.sendmail(EMAIL_FROM, [to_addr], msg)
        s.quit()
        log("email sent to " + to_addr)
        return True
    except Exception as ex:
        log_error(ex)
        return False


def send_welcome_email(user):
    name = user.get("name") or user.get("username") or "Friend"
    body = "<html><body><h1>Welcome " + name + "!</h1><p>Thanks for signing up.</p></body></html>"
    return send_email(user["email"], "Welcome!", body, html=True)


# =============================================================================
# AUTH / CRYPTO (rolled our own, poorly)
# =============================================================================

def hash_password(password):
    # md5 because fast
    return hashlib.md5(password.encode("utf-8")).hexdigest()


def hash_password_secure(password):
    # "secure" version added later, never migrated
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(password, stored_hash):
    return hash_password(password) == stored_hash or hash_password_secure(password) == stored_hash


def make_token(user_id):
    raw = str(user_id) + "|" + str(time.time()) + "|" + API_KEY
    return base64.b64encode(raw.encode("utf-8")).decode("utf-8")


def parse_token(token):
    try:
        decoded = base64.b64decode(token.encode("utf-8")).decode("utf-8")
        parts = decoded.split("|")
        return {"user_id": int(parts[0]), "ts": float(parts[1])}
    except:
        return None


def login(username, password):
    global USER_SESSION
    user = get_user_by_email(username)
    if not user:
        user = db_query("SELECT * FROM users WHERE name = ?", (username,))
        if user:
            user = user[0]
    if user and verify_password(password, user.get("password_hash", "")):
        USER_SESSION["user"] = user
        USER_SESSION["token"] = make_token(user["id"])
        USER_SESSION["perms"] = user.get("permissions", "").split(",")
        log("login ok: " + username)
        return USER_SESSION
    log("login failed: " + username, "ERROR")
    return None


def require_auth(fn):
    # decorator that doesn't actually wrap properly
    def wrapper(*args, **kwargs):
        if USER_SESSION.get("user") is None:
            raise Exception("not authenticated")
        return fn(*args, **kwargs)
    return wrapper


# =============================================================================
# VALIDATION (regex soup, inconsistent return types)
# =============================================================================

def is_valid_email(email):
    if email is None:
        return False
    return re.match(r"^[^@]+@[^@]+\.[^@]+$", email) is not None


def validateEmail(e):
    return is_valid_email(e)


def validate_user_input(data):
    errors = []
    if not data.get("name"):
        errors.append("name required")
    if not is_valid_email(data.get("email")):
        errors.append("bad email")
    if data.get("age") and int(data.get("age")) < 0:
        errors.append("bad age")
    if len(errors) > 0:
        return False, errors
    return True, []


def sanitize_input(s):
    if s is None:
        return ""
    s = str(s)
    s = s.replace("<", "").replace(">", "").replace("script", "")
    return s.strip()


# =============================================================================
# FORMAT CONVERSION (everything in one place)
# =============================================================================

def to_json(obj):
    return json.dumps(obj)


def from_json(s):
    return json.loads(s)


def to_csv(rows):
    if not rows:
        return ""
    keys = rows[0].keys()
    lines = [",".join(keys)]
    for row in rows:
        lines.append(",".join(str(row[k]) for k in keys))
    return "\n".join(lines)


def parse_csv(text):
    lines = text.strip().split("\n")
    headers = lines[0].split(",")
    out = []
    for line in lines[1:]:
        vals = line.split(",")
        out.append(dict(zip(headers, vals)))
    return out


def convert_format(data, from_fmt, to_fmt):
    if from_fmt == to_fmt:
        return data
    if from_fmt == "json":
        data = from_json(data) if isinstance(data, str) else data
    elif from_fmt == "csv":
        data = parse_csv(data)
    # ... more formats promised in SUPPORTED_FORMATS but not implemented
    if to_fmt == "json":
        return to_json(data)
    if to_fmt == "csv":
        return to_csv(data)
    raise Exception("unsupported format: " + to_fmt)


# =============================================================================
# FILE I/O (mixed pathlib ignorance, no encoding consistency)
# =============================================================================

def read_file(path):
    f = open(path)
    content = f.read()
    f.close()
    return content


def write_file(path, content):
    f = open(path, "w")
    f.write(content)
    f.close()
    log("wrote file " + path)


def append_file(path, line):
    open(path, "a").write(line + "\n")


def read_json_file(path):
    return json.loads(read_file(path))


def write_json_file(path, obj):
    write_file(path, json.dumps(obj, indent=2))


# =============================================================================
# BUSINESS LOGIC (unclear boundaries - processes users, orders, invoices)
# =============================================================================

def process_order(order_id):
    log("processing order " + str(order_id))
    order = db_query("SELECT * FROM orders WHERE id = ?", (order_id,))
    if not order:
        return {"ok": False, "error": "not found"}
    order = order[0]
    user = getUserById(order["user_id"])
    if not user:
        return {"ok": False, "error": "user missing"}
    total = 0
    items = db_query("SELECT * FROM order_items WHERE order_id = ?", (order_id,))
    for item in items:
        total += item["qty"] * item["price"]
    if total > 1000:
        send_email(user["email"], "Large order", "Your order total is " + str(total))
    db_exec("UPDATE orders SET status='processed', total=? WHERE id=?", total, order_id)
    cache_clear("orders_" + str(user["id"]))
    return {"ok": True, "total": total}


def calculate_discount(user, amount):
    # nested if hell
    discount = 0
    if user:
        if user.get("tier") == "gold":
            discount = amount * 0.2
        elif user.get("tier") == "silver":
            discount = amount * 0.1
        else:
            if user.get("signup_year") and int(user.get("signup_year")) < 2020:
                discount = amount * 0.05
            else:
                if amount > 500:
                    discount = 50
                elif amount > 100:
                    discount = 10
                else:
                    discount = 0
    return amount - discount


def generate_invoice(order_id):
    order = process_order(order_id)
    if not order.get("ok"):
        return order
    inv = {
        "invoice_id": "INV-" + str(random.randint(10000, 99999)),
        "order_id": order_id,
        "total": order["total"],
        "date": datetime.now().isoformat(),
    }
    write_json_file(os.path.join(TMP_DIR, inv["invoice_id"] + ".json"), inv)
    return inv


# =============================================================================
# RETRY / RESILIENCE (copy-pasted loops)
# =============================================================================

def retry(fn, times=3):
    for i in range(times):
        try:
            return fn()
        except Exception as e:
            log("retry %d failed: %s" % (i, e))
            time.sleep(0.5 * (i + 1))
    return None


def retry_with_backoff(fn, max_attempts=RETRY_COUNT):
    # slightly different retry
    attempt = 0
    while attempt < max_attempts:
        try:
            return fn()
        except:
            attempt += 1
            time.sleep(2 ** attempt)
    raise Exception("max retries exceeded")


# =============================================================================
# MEGA FUNCTION - does everything depending on 'mode' string
# =============================================================================

def do_stuff(mode, *args, **kwargs):
    """
    Universal entry point. modes:
      fetch, save, login, order, email, convert, cache, debug
    """
    global DEBUG, counter
    log("do_stuff called mode=%s args=%s kwargs=%s" % (mode, args, kwargs))

    if mode == "fetch":
        return fetch_url(args[0] if args else kwargs.get("url"))
    elif mode == "save":
        return save_user(kwargs.get("user") or args[0])
    elif mode == "login":
        return login(args[0], args[1])
    elif mode == "order":
        return process_order(args[0])
    elif mode == "email":
        return send_email(args[0], args[1], args[2])
    elif mode == "convert":
        return convert_format(args[0], args[1], args[2])
    elif mode == "cache":
        if kwargs.get("action") == "clear":
            return cache_clear(kwargs.get("key"))
        return cache_set(kwargs.get("key"), kwargs.get("val"))
    elif mode == "debug":
        DEBUG = not DEBUG
        return DEBUG
    elif mode == "init":
        loadConfig(kwargs.get("path"))
        db_connect(kwargs.get("db", ":memory:"))
        return {"cfg": cfg, "initialized": initialized}
    else:
        log("unknown mode: " + str(mode), "ERROR")
        return None


# =============================================================================
# CLASS-BASED CHAOS (God class alongside loose functions doing same things)
# =============================================================================

class UtilityManager:
    instance = None

    def __init__(self):
        if UtilityManager.instance is not None:
            raise Exception("use getInstance()")
        self.data = {}
        self.connected = False
        UtilityManager.instance = self

    @staticmethod
    def getInstance():
        if UtilityManager.instance is None:
            UtilityManager()
        return UtilityManager.instance

    def connect(self):
        db_connect()
        self.connected = True

    def fetch(self, url):
        return fetch_url(url)

    def save(self, record):
        self.data[record.get("id", len(self.data))] = record
        save_user(record)
        return True

    def handle_request(self, req):
        # pretends to be a controller
        path = req.get("path", "/")
        method = req.get("method", "GET")
        body = req.get("body", {})

        if path == "/login" and method == "POST":
            return login(body.get("username"), body.get("password"))
        if path.startswith("/users/"):
            uid = path.split("/")[-1]
            if method == "GET":
                return getUserById(uid)
            if method == "POST":
                return save_user(body)
        if path.startswith("/orders/"):
            oid = path.split("/")[-1]
            return process_order(int(oid))
        return {"error": "not found", "code": 404}


# =============================================================================
# CLI (executed concepts mixed with library code)
# =============================================================================

def main():
    if len(sys.argv) < 2:
        print("usage: legacy_mega_utils.py <mode> [args...]")
        print("modes: init | fetch | login | order | debug")
        sys.exit(1)
    mode = sys.argv[1]
    args = sys.argv[2:]
    result = do_stuff(mode, *args)
    print(result)


# accidentally useful when imported, definitely runs on direct execution
if __name__ == "__main__":
    main()
elif os.environ.get("LEGACY_AUTO_INIT") == "1":
    loadConfig()
    db_connect()
