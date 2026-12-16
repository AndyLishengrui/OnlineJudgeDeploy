#!/usr/bin/env python3
"""PixelTyper API — 排行榜 + 自定义关卡 后端（纯标准库，零 pip 依赖）

为什么不用 FastAPI：服务器 Docker 19.03 拉不了新基础镜像，只有 python 3.7 基础层，
且 modern FastAPI/pydantic v2 需要 3.8+。标准库 http.server 对这个 API 面（10 条路由、
教学班并发）绰绰有余，而且构建完全离线、无供应链风险。

认证：把浏览器 Cookie 转发给 OJ（PT_OJ_PROFILE_URL）验证会话，60s 缓存。
管理员：OJ 账号 admin_type 为 Super Admin / Admin（即老师本人，零配置）。
写操作统一要求请求头 X-PT-Client: pixeltyper（自定义头跨站表单无法伪造 → 防 CSRF）。

兼容 Python 3.7+（容器基础镜像是 py3.7-alpine）。
"""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ─────────── 配置 ───────────
OJ_PROFILE_URL = os.environ.get("PT_OJ_PROFILE_URL", "http://oj-backend:8000/api/profile")
# 2026-12-16 考试期间门禁：查 /api/website 的 exam_mode（active/locked 按当前会话算）
OJ_WEBSITE_URL = os.environ.get("PT_OJ_WEBSITE_URL", "http://oj-backend:8000/api/website")
EXAM_GATE_CACHE_TTL = 5     # 秒，session→exam_mode 短缓存（考试开始/结束最多延迟 ~5s）
DB_PATH = os.environ.get("PT_DB_PATH", "/data/pixeltyper.db")
LISTEN_PORT = int(os.environ.get("PT_PORT", "9100"))
AUTH_CACHE_TTL = 60          # 秒，session→user 缓存
AUTH_TIMEOUT = 4             # 秒，转发 OJ 验证超时
MAX_WPM = 300
MIN_MS, MAX_MS = 1000, 3600000
MIN_CHARS, MAX_CHARS = 10, 4000
SCORE_MIN_INTERVAL = 1.5     # 秒，同一用户两次提交最小间隔
ADMIN_TYPES = ("Super Admin", "Admin")
XP_FACTOR = [0, 0.6, 1, 1.6]  # 与前端星级 XP 口径一致（不含 BOSS/每日加成）
SID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# 蓝桥杯速通执行包（/SuTong/ = py，/SuTongCpp/ = cpp）打勾进度
SUT_SITES = ("py", "cpp")
SUT_KEY_RE = re.compile(r"^w(0[1-9]|1[0-9]|2[0-4]):([0-9]{1,3})$")
SUT_MAX_IDX = 200

# ─────────── 数据库 ───────────
_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id   INTEGER PRIMARY KEY,
    username  TEXT NOT NULL,
    name      TEXT NOT NULL DEFAULT '',
    first_seen REAL NOT NULL,
    last_seen  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS scores (
    user_id    INTEGER NOT NULL,
    snippet_id TEXT NOT NULL,
    stars      INTEGER NOT NULL,
    wpm        INTEGER NOT NULL,
    acc        REAL NOT NULL,
    ms         INTEGER NOT NULL,
    chars      INTEGER NOT NULL,
    max_combo  INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, snippet_id)
);
CREATE TABLE IF NOT EXISTS packs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    desc       TEXT NOT NULL DEFAULT '',
    snippets   TEXT NOT NULL,
    created_by INTEGER NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sut_progress (
    user_id    INTEGER NOT NULL,
    site       TEXT NOT NULL,
    item_key   TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, site, item_key)
);
"""

_db_lock = threading.Lock()


def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    parent = os.path.dirname(DB_PATH)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with _db_lock, _db() as conn:
        conn.executescript(_SCHEMA)


# ─────────── OJ 会话认证 ───────────
_auth_cache = {}          # session_hash -> (ts, user_dict|None)
_auth_lock = threading.Lock()


def _oj_profile(session_value):
    """向 OJ 验证会话。返回 user dict 或 None（未登录/验证失败）。"""
    h = hashlib.sha256(session_value.encode()).hexdigest()
    now = time.time()
    with _auth_lock:
        hit = _auth_cache.get(h)
        if hit and now - hit[0] < AUTH_CACHE_TTL:
            return hit[1]
    user = None
    try:
        req = urllib.request.Request(
            OJ_PROFILE_URL,
            headers={"Cookie": "sessionid=" + session_value, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=AUTH_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        data = payload.get("data")
        if data and isinstance(data, dict) and data.get("user"):
            u = data["user"]
            user = {
                "id": int(u["id"]),
                "username": str(u.get("username", "")),
                # ⚠️ real_name 在 profile 的 data 顶层，不在 data.user 里面
                # （data.user 只有 id/username/email/admin_type 等）
                "name": str(data.get("real_name") or u.get("real_name") or u.get("username") or ""),
                "admin": u.get("admin_type") in ADMIN_TYPES,
            }
    except Exception:
        user = None
    with _auth_lock:
        if len(_auth_cache) > 512:      # 单教学站点量级，超了直接清空
            _auth_cache.clear()
        _auth_cache[h] = (now, user)
    return user


def current_user(headers):
    cookie = headers.get("Cookie", "")
    session_value = None
    for part in cookie.split(";"):
        part = part.strip()
        if part.startswith("sessionid="):
            session_value = part[len("sessionid="):]
            break
    if not session_value:
        return None
    user = _oj_profile(session_value)
    if user:
        now = time.time()
        with _db_lock, _db() as conn:
            conn.execute(
                "INSERT INTO users(user_id, username, name, first_seen, last_seen) VALUES(?,?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, name=excluded.name, "
                "last_seen=excluded.last_seen",
                (user["id"], user["username"], user["name"], now, now))
    return user


# ─────────── 考试期间 PixelTyper 门禁（2026-12-16） ───────────
_gate_cache = {}          # session_hash|'anon' -> (ts, exam_mode dict|None)
_gate_lock = threading.Lock()


def _session_of(headers):
    cookie = headers.get("Cookie", "")
    for part in cookie.split(";"):
        part = part.strip()
        if part.startswith("sessionid="):
            return part[len("sessionid="):]
    return None


def _exam_mode_for(session_value):
    key = hashlib.sha256(session_value.encode()).hexdigest() if session_value else "anon"
    now = time.time()
    with _gate_lock:
        hit = _gate_cache.get(key)
        if hit and now - hit[0] < EXAM_GATE_CACHE_TTL:
            return hit[1]
    mode = None
    try:
        headers = {"Accept": "application/json"}
        if session_value:
            headers["Cookie"] = "sessionid=" + session_value
        req = urllib.request.Request(OJ_WEBSITE_URL, headers=headers)
        with urllib.request.urlopen(req, timeout=AUTH_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        mode = (payload.get("data") or {}).get("exam_mode")
    except Exception:
        mode = None
    with _gate_lock:
        if len(_gate_cache) > 1024:
            _gate_cache.clear()
        _gate_cache[key] = (now, mode)
    return mode


def exam_gate_allows(headers):
    """考试期间 PixelTyper 门禁（nginx auth_request 用）：

    - 没有考试在进行 → 放行；
    - 有考试在进行：匿名 / 无效会话 → 拒绝（防止退出登录看参考代码）；
      已登录但被考试锁锁定（exam_mode.locked=true）→ 拒绝；
      管理员 / 名单外学生 → 放行。
    查询 OJ 失败时放行（避免误伤正常访问）。
    """
    session_value = _session_of(headers)
    mode = _exam_mode_for(session_value)
    if not isinstance(mode, dict) or not mode.get("active"):
        return True
    if not session_value:
        return False
    if mode.get("locked"):
        return False
    return bool(_oj_profile(session_value))


def _xp_of(stars, chars):
    """星级 XP，与前端口径一致（不含 BOSS/每日加成）。库里若有越界的 stars
    （旧数据、手改库）按 0 算——裸下标会让整条路由 500。"""
    f = XP_FACTOR[stars] if 0 <= stars < len(XP_FACTOR) else 0
    return round(chars * f)


def _shape_board_rows(rows, show_real_name):
    """排行榜对外的统一口径。

    - `username`（学号）本来就公开，保留；
    - `name` 统一回落到 username，避免旧前端/外部调用误拿到真名；
    - `real_name`（真名）**只给已登录用户**（2026-11-04 起同学之间也互相可见），
      匿名请求一律为 None。
    """
    out = []
    for r in rows:
        d = dict(r)
        real = d.get("name")
        d["name"] = d.get("username") or ""
        d["real_name"] = real if show_real_name else None
        out.append(d)
    return out


# ─────────── 输入校验 ───────────
class BadInput(Exception):
    pass


def _num(body, key, lo, hi, is_int=True, required=True, default=None):
    v = body.get(key, default if not required else None)
    if v is None:
        raise BadInput("缺字段 " + key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise BadInput(key + " 类型不对")
    if is_int and int(v) != v:
        raise BadInput(key + " 必须是整数")
    v = int(v) if is_int else float(v)
    if not (lo <= v <= hi):
        raise BadInput("%s 超出范围 (%s~%s)" % (key, lo, hi))
    return v


def validate_score(body):
    if not isinstance(body, dict):
        raise BadInput("请求体必须是 JSON 对象")
    sid = body.get("snippet_id")
    if not isinstance(sid, str) or not SID_RE.match(sid):
        raise BadInput("snippet_id 不合法")
    s = {
        "snippet_id": sid,
        "tier": _num(body, "tier", 0, 6),   # 6 = 面向对象大关（2026-11-04 新增）
        "chars": _num(body, "chars", MIN_CHARS, MAX_CHARS),
        "stars": _num(body, "stars", 1, 3),
        "wpm": _num(body, "wpm", 1, MAX_WPM),
        "acc": _num(body, "acc", 0.8, 1.0, is_int=False),
        "ms": _num(body, "ms", MIN_MS, MAX_MS),
        "max_combo": _num(body, "max_combo", 0, MAX_CHARS, required=False, default=0),
    }
    # wpm 与 chars/ms 一致性复核（防直接调 API 刷榜）
    wpm_calc = round((s["chars"] / 5) / (s["ms"] / 60000))
    if abs(wpm_calc - s["wpm"]) > max(3, int(0.15 * s["wpm"])):
        raise BadInput("成绩数据不自洽")
    return s


def validate_snippet(s, idx):
    no = "第 %d 关" % (idx + 1)
    if not isinstance(s, dict):
        raise BadInput(no + "：不是对象")
    title = str(s.get("title") or "").strip()
    if not title or len(title) > 60:
        raise BadInput(no + "：title 缺失或超过 60 字")
    code = str(s.get("code") or "").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if len(code) < 5:
        raise BadInput(no + "：code 太短（至少 5 字符）")
    if len(code) > 2000:
        raise BadInput(no + "：code 超过 2000 字符")
    if any(ord(c) > 127 for c in code):
        raise BadInput(no + "：代码必须纯 ASCII")
    lines = code.split("\n")
    if len(lines) > 60:
        raise BadInput(no + "：超过 60 行")
    if max(len(l) for l in lines) > 80:
        raise BadInput(no + "：有行超过 80 字符")
    tier = s.get("tier", 1)
    if isinstance(tier, bool) or not isinstance(tier, int) or not (0 <= tier <= 6):
        raise BadInput(no + "：tier 必须是 0~6 的整数")
    lang = s.get("lang", "py")
    if lang not in ("py", "c", "drill"):
        raise BadInput(no + "：lang 必须是 py / c / drill")
    hint = str(s.get("hint") or "")[:120]
    return {"title": title, "tier": tier, "lang": lang, "code": code, "hint": hint}


def validate_pack(body):
    if not isinstance(body, dict):
        raise BadInput("请求体必须是 JSON 对象")
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 40:
        raise BadInput("包名称缺失或超过 40 字")
    desc = str(body.get("desc") or "")[:200]
    arr = body.get("snippets")
    if not isinstance(arr, list) or not arr:
        raise BadInput("snippets 必须是非空数组")
    if len(arr) > 30:
        raise BadInput("一个包最多 30 关")
    return {"name": name, "desc": desc,
            "snippets": [validate_snippet(s, i) for i, s in enumerate(arr)]}


def _sut_site(v):
    if v not in SUT_SITES:
        raise BadInput("site 必须是 py 或 cpp")
    return v


def _sut_key_ok(k):
    if not isinstance(k, str):
        return False
    m = SUT_KEY_RE.match(k)
    return bool(m) and int(m.group(2)) <= SUT_MAX_IDX


def validate_sut_changes(body):
    """POST /sut/progress 的请求体：{site, changes:{key: true|false}}。"""
    if not isinstance(body, dict):
        raise BadInput("请求体必须是 JSON 对象")
    site = _sut_site(body.get("site"))
    changes = body.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise BadInput("changes 必须是非空对象")
    if len(changes) > 500:
        raise BadInput("一次最多提交 500 条")
    out = {}
    for k, v in changes.items():
        if not _sut_key_ok(k):
            raise BadInput("item key 不合法")
        if not isinstance(v, bool):
            raise BadInput("changes 的值必须是 true / false")
        out[k] = v
    return site, out


# ─────────── HTTP 层 ───────────
_last_submit = {}         # user_id -> ts
_last_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PixelTyperAPI/1.0"

    # ── 工具 ──
    def _send(self, code, obj, headers=None):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        # 全是带 Cookie 的私有数据（含管理员才看得到的真名）：任何缓存层都不许存
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _err(self, code, msg):
        self._send(code, {"ok": False, "error": msg})

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 256 * 1024:
            raise BadInput("请求体为空或过大")
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise BadInput("JSON 解析失败")

    def _require_write_guard(self):
        if self.headers.get("X-PT-Client") != "pixeltyper":
            raise Forbidden("bad client header")

    def _require_sut_write_guard(self):
        if self.headers.get("X-SUT-Client") != "sutong":
            raise Forbidden("bad client header")

    def _require_admin(self):
        self._require_write_guard()
        user = current_user(self.headers)
        if not user:
            raise Unauthorized("请先登录 xmuoj")
        if not user["admin"]:
            raise Forbidden("需要管理员权限")
        return user

    def log_message(self, fmt, *args):
        pass  # 静默；nginx 已有访问日志

    # ── 路由 ──
    def do_GET(self):
        try:
            path, _, query = self.path.partition("?")
            q = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            if path == "/ping":
                return self._send(200, {"ok": True, "ts": time.time()})
            if path == "/exam_gate":
                return self._h_exam_gate()
            if path == "/me":
                return self._h_me()
            if path == "/my-scores":
                return self._h_my_scores()
            if path == "/sut/progress":
                return self._h_sut_get(q)
            if path == "/leaderboard/overall":
                return self._h_board_overall(q)
            m = re.match(r"^/leaderboard/snippet/([A-Za-z0-9._-]+)$", path)
            if m:
                return self._h_board_snippet(m.group(1), q)
            if path == "/packs":
                return self._h_list_packs()
            m = re.match(r"^/packs/(\d+)$", path)
            if m:
                return self._h_get_pack(int(m.group(1)))
            self._err(404, "not found")
        except BrokenPipeError:
            pass
        except (Unauthorized, Forbidden, BadInput) as e:
            # 与 do_POST 对齐：GET 侧若有人改用 raise 写鉴权，别被兜底成 500
            self._err({Unauthorized: 401, Forbidden: 403, BadInput: 422}[type(e)], str(e))
        except Exception:
            self._err(500, "server error")

    def do_POST(self):
        try:
            if self.path == "/scores":
                return self._h_submit_score()
            if self.path == "/sut/progress":
                return self._h_sut_post()
            if self.path == "/packs":
                return self._h_create_pack()
            self._err(404, "not found")
        except Unauthorized as e:
            self._err(401, str(e))
        except Forbidden as e:
            self._err(403, str(e))
        except BadInput as e:
            self._err(422, str(e))
        except BrokenPipeError:
            pass
        except Exception:
            self._err(500, "server error")

    def do_PUT(self):
        try:
            m = re.match(r"^/packs/(\d+)$", self.path)
            if m:
                return self._h_update_pack(int(m.group(1)))
            self._err(404, "not found")
        except Unauthorized as e:
            self._err(401, str(e))
        except Forbidden as e:
            self._err(403, str(e))
        except BadInput as e:
            self._err(422, str(e))
        except BrokenPipeError:
            pass
        except Exception:
            self._err(500, "server error")

    def do_DELETE(self):
        try:
            m = re.match(r"^/packs/(\d+)$", self.path)
            if m:
                return self._h_delete_pack(int(m.group(1)))
            self._err(404, "not found")
        except Unauthorized as e:
            self._err(401, str(e))
        except Forbidden as e:
            self._err(403, str(e))
        except BrokenPipeError:
            pass
        except Exception:
            self._err(500, "server error")

    # ── 端点实现 ──
    def _h_exam_gate(self):
        if exam_gate_allows(self.headers):
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._err(403, "考试进行中，PixelTyper 暂不可用")

    def _h_me(self):
        user = current_user(self.headers)
        if not user:
            return self._send(200, {"logged_in": False})
        self._send(200, {
            "logged_in": True,
            "user": {"id": user["id"], "username": user["username"], "name": user["name"]},
            "admin": user["admin"],
        })

    def _h_my_scores(self):
        """本账号在服务器上的全部最佳成绩。前端登录后拉它回灌本机进度
        （星星/战绩/XP 只存在 localStorage，换电脑就「进度没了」）。

        ⚠️ current_user 内部自己会取 _db_lock（threading.Lock 不可重入）：
        必须在下面的 with 之前调用，两者绝不能嵌套，否则整个 API 死锁。
        """
        user = current_user(self.headers)
        if not user:
            return self._send(401, {"ok": False, "error": "请先登录 xmuoj"})
        uid = user["id"]
        with _db_lock, _db() as conn:
            rows = conn.execute(
                "SELECT snippet_id, stars, wpm, acc, ms, chars, max_combo, updated_at "
                "FROM scores WHERE user_id=?", (uid,)).fetchall()
        scores = {}
        xp = 0
        for r in rows:
            xp += _xp_of(r["stars"], r["chars"])
            scores[r["snippet_id"]] = {
                "stars": r["stars"], "wpm": r["wpm"], "acc": r["acc"],
                "ms": r["ms"], "chars": r["chars"],
                "max_combo": r["max_combo"], "updated_at": r["updated_at"],
            }
        self._send(200, {"ok": True, "user_id": uid, "count": len(scores),
                         "xp": xp, "scores": scores},
                   {"Vary": "Cookie"})

    def _h_sut_get(self, q):
        """GET /sut/progress?site=py|cpp —— 本账号在速通执行包上打勾的题目 key 列表。"""
        site = _sut_site(q.get("site"))
        user = current_user(self.headers)
        if not user:
            return self._send(401, {"ok": False, "error": "请先登录 xmuoj"})
        with _db_lock, _db() as conn:
            rows = conn.execute(
                "SELECT item_key FROM sut_progress WHERE user_id=? AND site=? ORDER BY item_key",
                (user["id"], site)).fetchall()
        self._send(200, {"ok": True, "user_id": user["id"], "site": site,
                         "items": [r["item_key"] for r in rows]},
                   {"Vary": "Cookie"})

    def _h_sut_post(self):
        """POST /sut/progress —— 增量写入打勾状态（true=完成，false=取消）。"""
        self._require_sut_write_guard()
        user = current_user(self.headers)
        if not user:
            raise Unauthorized("请先登录 xmuoj")
        site, changes = validate_sut_changes(self._body())
        now = time.time()
        with _db_lock, _db() as conn:
            for k, done in changes.items():
                if done:
                    conn.execute(
                        "INSERT INTO sut_progress(user_id, site, item_key, updated_at) "
                        "VALUES(?,?,?,?) ON CONFLICT(user_id, site, item_key) "
                        "DO UPDATE SET updated_at=excluded.updated_at",
                        (user["id"], site, k, now))
                else:
                    conn.execute(
                        "DELETE FROM sut_progress WHERE user_id=? AND site=? AND item_key=?",
                        (user["id"], site, k))
        self._send(200, {"ok": True, "site": site, "saved": len(changes)})

    def _h_submit_score(self):
        self._require_write_guard()
        user = current_user(self.headers)
        if not user:
            raise Unauthorized("请先登录 xmuoj")
        s = validate_score(self._body())

        now = time.time()
        with _last_lock:
            last = _last_submit.get(user["id"], 0)
            if now - last < SCORE_MIN_INTERVAL:
                raise BadInput("提交太频繁")
            _last_submit[user["id"]] = now

        with _db_lock, _db() as conn:
            old = conn.execute(
                "SELECT stars, wpm FROM scores WHERE user_id=? AND snippet_id=?",
                (user["id"], s["snippet_id"])).fetchone()
            better = old is None or (s["stars"], s["wpm"]) > (old["stars"], old["wpm"])
            if better:
                conn.execute(
                    "INSERT INTO scores(user_id,snippet_id,stars,wpm,acc,ms,chars,max_combo,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(user_id,snippet_id) DO UPDATE SET "
                    "stars=excluded.stars,wpm=excluded.wpm,acc=excluded.acc,ms=excluded.ms,"
                    "chars=excluded.chars,max_combo=excluded.max_combo,updated_at=excluded.updated_at",
                    (user["id"], s["snippet_id"], s["stars"], s["wpm"], s["acc"], s["ms"],
                     s["chars"], s["max_combo"], now))
            row = conn.execute(
                "SELECT stars, wpm, acc FROM scores WHERE user_id=? AND snippet_id=?",
                (user["id"], s["snippet_id"])).fetchone()
        self._send(200, {"ok": True, "improved": better,
                         "best": {"stars": row["stars"], "wpm": row["wpm"], "acc": row["acc"]}})

    def _h_board_overall(self, q):
        # 分页：默认 50/页，上限 200；offset 供前端「加载更多」。
        # 聚合本来就要扫全表，末尾切片几乎零成本。
        try:
            limit = max(1, min(int(q.get("limit", 50)), 200))
        except (ValueError, TypeError):
            limit = 50
        try:
            offset = max(0, int(q.get("offset", 0)))
        except (ValueError, TypeError):
            offset = 0
        with _db_lock, _db() as conn:
            rows = conn.execute(
                "SELECT s.user_id, u.username, u.name, s.stars, s.chars, s.acc "
                "FROM scores s JOIN users u ON u.user_id=s.user_id").fetchall()
        agg = {}
        for r in rows:
            a = agg.setdefault(r["user_id"], {
                "user_id": r["user_id"], "username": r["username"], "name": r["name"],
                "stars": 0, "xp": 0, "clears": 0, "_acc": 0.0})
            a["stars"] += r["stars"]
            a["xp"] += _xp_of(r["stars"], r["chars"])
            a["clears"] += 1
            a["_acc"] += r["acc"]
        board = []
        for a in agg.values():
            a["avg_acc"] = round(a.pop("_acc") / a["clears"], 4)
            board.append(a)
        board.sort(key=lambda x: (-x["stars"], -x["xp"], -x["avg_acc"]))
        me_rank = None
        user = current_user(self.headers)
        show_real_name = bool(user)          # 所有登录用户都能看到彼此真名
        if user:
            for i, r in enumerate(board):
                if r["user_id"] == user["id"]:
                    me_rank = dict(r, rank=i + 1)
                    break
        me = _shape_board_rows([me_rank], show_real_name)[0] if me_rank else None
        self._send(200, {"rows": _shape_board_rows(board[offset:offset + limit], show_real_name),
                         "me": me, "total": len(board), "offset": offset, "limit": limit})

    def _h_board_snippet(self, snippet_id, q):
        try:
            limit = max(1, min(int(q.get("limit", 20)), 200))
        except (ValueError, TypeError):
            limit = 20
        try:
            offset = max(0, int(q.get("offset", 0)))
        except (ValueError, TypeError):
            offset = 0
        with _db_lock, _db() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM scores WHERE snippet_id=?", (snippet_id,)).fetchone()[0]
            rows = conn.execute(
                "SELECT u.username, u.name, s.stars, s.wpm, s.acc, s.ms "
                "FROM scores s JOIN users u ON u.user_id=s.user_id "
                "WHERE s.snippet_id=? ORDER BY s.stars DESC, s.wpm DESC, s.acc DESC "
                "LIMIT ? OFFSET ?",
                (snippet_id, limit, offset)).fetchall()
        user = current_user(self.headers)
        self._send(200, {"rows": _shape_board_rows(
            [dict(r) for r in rows], bool(user)),
            "total": total, "offset": offset, "limit": limit})

    def _h_list_packs(self):
        with _db_lock, _db() as conn:
            rows = conn.execute("SELECT * FROM packs ORDER BY id").fetchall()
        self._send(200, {"packs": [
            {"id": r["id"], "name": r["name"], "desc": r["desc"],
             "count": len(json.loads(r["snippets"])), "updated_at": r["updated_at"]}
            for r in rows]})

    def _h_get_pack(self, pack_id):
        with _db_lock, _db() as conn:
            r = conn.execute("SELECT * FROM packs WHERE id=?", (pack_id,)).fetchone()
        if not r:
            return self._err(404, "关卡包不存在")
        snippets = json.loads(r["snippets"])
        for i, s in enumerate(snippets):
            s["id"] = "pk%d-%d" % (pack_id, i)   # 前端进度/成绩主键，稳定且唯一
        self._send(200, {"id": r["id"], "name": r["name"], "desc": r["desc"],
                         "snippets": snippets, "updated_at": r["updated_at"]})

    def _h_create_pack(self):
        user = self._require_admin()
        p = validate_pack(self._body())
        now = time.time()
        with _db_lock, _db() as conn:
            cur = conn.execute(
                "INSERT INTO packs(name,desc,snippets,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (p["name"], p["desc"], json.dumps(p["snippets"], ensure_ascii=False),
                 user["id"], now, now))
            pid = cur.lastrowid
        self._send(200, {"ok": True, "id": pid})

    def _h_update_pack(self, pack_id):
        self._require_admin()
        p = validate_pack(self._body())
        with _db_lock, _db() as conn:
            cur = conn.execute(
                "UPDATE packs SET name=?, desc=?, snippets=?, updated_at=? WHERE id=?",
                (p["name"], p["desc"], json.dumps(p["snippets"], ensure_ascii=False),
                 time.time(), pack_id))
        if cur.rowcount == 0:
            return self._err(404, "关卡包不存在")
        self._send(200, {"ok": True})

    def _h_delete_pack(self, pack_id):
        self._require_admin()
        with _db_lock, _db() as conn:
            cur = conn.execute("DELETE FROM packs WHERE id=?", (pack_id,))
        if cur.rowcount == 0:
            return self._err(404, "关卡包不存在")
        self._send(200, {"ok": True})


class Unauthorized(Exception):
    pass


class Forbidden(Exception):
    pass


def main():
    init_db()
    srv = ThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), Handler)
    srv.daemon_threads = True
    print("PixelTyper API listening on :%d" % LISTEN_PORT, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
