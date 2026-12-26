#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WEB THI ONLINE CHẠY TRONG MẠNG LAN
Flask + SQLite (một file duy nhất).  Chạy:  python3 app.py
Tài khoản admin gốc: admin / admin
"""
import os, re, json, time, sqlite3, secrets, csv, io, sys, hashlib, base64, threading
from datetime import timedelta
from fractions import Fraction
from functools import wraps
from flask import (Flask, g, request, session, redirect, render_template, abort,
                   flash, jsonify, Response)
from jinja2 import DictLoader
from markupsafe import Markup
from werkzeug.security import generate_password_hash, check_password_hash

for _st in (sys.stdout, sys.stderr):  # tránh lỗi font tiếng Việt trên console Windows
    try:
        _st.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("EXAM_DB", os.path.join(BASE, "exam.db"))
PORT = int(os.environ.get("PORT", "8000"))
ONLINE_TTL = 150           # giây: quá thời gian này không có tín hiệu thì coi là Offline
REG_TTL = 30 * 60          # yêu cầu đăng ký tự hủy sau 30 phút
GRACE = 30                 # giây du di khi nộp bài trễ do mạng
HASH_METHOD = "pbkdf2:sha256:50000"
LET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

app = Flask(__name__)
_keyf = os.path.join(BASE, "secret.key")
if not os.path.exists(_keyf):
    with open(_keyf, "w", encoding="utf-8") as _f:
        _f.write(secrets.token_hex(32))
app.secret_key = open(_keyf, encoding="utf-8").read().strip()
app.permanent_session_lifetime = timedelta(days=7)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  MAX_CONTENT_LENGTH=25 * 1024 * 1024)

# ----------------------------------------------------------------- DATABASE
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL COLLATE NOCASE,
  pw TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, created INTEGER NOT NULL, last_seen INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS reqs(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL COLLATE NOCASE,
  pw TEXT NOT NULL, name TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS grp(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, closed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS members(gid INTEGER NOT NULL REFERENCES grp(id) ON DELETE CASCADE,
  uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, PRIMARY KEY(gid,uid));
CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY, title TEXT NOT NULL, duration INTEGER NOT NULL,
  data TEXT NOT NULL, closed INTEGER NOT NULL DEFAULT 0, public INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL, show_answers INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS exam_groups(eid INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
  gid INTEGER NOT NULL REFERENCES grp(id) ON DELETE CASCADE, PRIMARY KEY(eid,gid));
CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, eid INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
  uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, started INTEGER NOT NULL, deadline INTEGER NOT NULL,
  submitted INTEGER, answers TEXT NOT NULL DEFAULT '{}', score REAL, maxscore REAL, details TEXT);
CREATE TABLE IF NOT EXISTS images(id INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, mime TEXT NOT NULL, name TEXT, data BLOB NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_att_eid ON attempts(eid);
CREATE INDEX IF NOT EXISTS ix_att_uid ON attempts(uid);
"""


def db():
    if "db" not in g:
        c = sqlite3.connect(DB_PATH, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=15000")
        g.db = c
    return g.db


@app.teardown_appcontext
def close_db(_e):
    c = g.pop("db", None)
    if c is not None:
        c.close()


def rows(sql, *a):
    return db().execute(sql, a).fetchall()


def row(sql, *a):
    return db().execute(sql, a).fetchone()


def run(sql, *a):
    c = db().execute(sql, a)
    db().commit()
    return c


def init_db():
    c = sqlite3.connect(DB_PATH)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=NORMAL")
    c.executescript(SCHEMA)
    if "last_seen" not in [r[1] for r in c.execute("PRAGMA table_info(users)")]:
        c.execute("ALTER TABLE users ADD COLUMN last_seen INTEGER NOT NULL DEFAULT 0")
    if "show_answers" not in [r[1] for r in c.execute("PRAGMA table_info(exams)")]:
        c.execute("ALTER TABLE exams ADD COLUMN show_answers INTEGER NOT NULL DEFAULT 1")
    if "closed" not in [r[1] for r in c.execute("PRAGMA table_info(grp)")]:
        c.execute("ALTER TABLE grp ADD COLUMN closed INTEGER NOT NULL DEFAULT 0")
    if not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        c.execute("DELETE FROM users WHERE username='admin'")
        c.execute("INSERT INTO users(username,pw,name,role,created) VALUES('admin',?,?,?,?)",
                  (generate_password_hash("admin", method=HASH_METHOD), "Quản trị viên", "admin", int(time.time())))
    c.commit()
    c.close()


BEAT = 3  # giây: nhịp ghi "server còn chạy"


def beat(c):
    c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('beat',?)", (int(time.time()),))
    c.commit()


def resume_after_downtime():
    """Bù thời gian server bị tắt cho các bài đang làm dở. Gọi trước khi nhận request."""
    c = sqlite3.connect(DB_PATH, timeout=15)
    r = c.execute("SELECT v FROM meta WHERE k='beat'").fetchone()
    if r:
        gap = int(time.time()) - r[0]
        if gap > BEAT * 3:
            n = c.execute("UPDATE attempts SET deadline=deadline+? WHERE submitted IS NULL AND deadline>=?",
                          (gap, r[0])).rowcount
            print("Server đã tắt %d giây, bù giờ cho %d bài đang làm." % (gap, n))
    beat(c)
    c.close()


def heartbeat():
    while True:
        time.sleep(BEAT)
        try:
            c = sqlite3.connect(DB_PATH, timeout=15)
            beat(c)
            c.close()
        except sqlite3.Error:
            pass


# ------------------------------------------------------------ EXAM FORMAT
def num(v, default=None):
    if isinstance(v, bool) or v is None:
        return default
    try:
        return float(str(v).replace(",", "."))
    except Exception:
        return default


def parse_val(s, kind):
    s = str(s).strip().replace("−", "-").replace(",", ".").replace(" ", "")
    try:
        if kind == "number":
            return Fraction(s) if re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", s) else None
        if kind == "fraction":
            m = re.fullmatch(r"([+-]?\d+)/(\d+)", s)
            return Fraction(int(m.group(1)), int(m.group(2))) if m and int(m.group(2)) else None
    except Exception:
        return None
    return None


def norm_text(s):
    return re.sub(r"\s+", " ", str(s).strip()).casefold()


TF_RATIO = (0.1, 0.25, 0.5, 1)  # thang điểm THPTQG: đúng 1, 2, 3, 4 ý


def tf_val(x):
    if isinstance(x, bool):
        return "Đ" if x else "S"
    t = str(x).strip().casefold()
    if t in ("đ", "d", "đúng", "dung", "true", "t"):
        return "Đ"
    return "S" if t in ("s", "sai", "false", "f") else None


def norm_exam(o):
    E = []
    if not isinstance(o, dict):
        return None, ["Dữ liệu đề phải là một object { ... }."]
    title = str(o.get("title") or "").strip()
    if not title:
        E.append("Thiếu tên bài thi (title).")
    dur = num(o.get("duration"))
    if not dur or dur <= 0:
        E.append("Thời gian thi (duration) phải là số phút lớn hơn 0.")
    secs = []
    for k, s in enumerate(o.get("sections") or []):
        if isinstance(s, dict):
            secs.append({"id": int(num(s.get("id"), k + 1)), "name": str(s.get("name") or "").strip()})
        else:
            secs.append({"id": k + 1, "name": str(s).strip()})
    ids = [s["id"] for s in secs]
    if len(set(ids)) != len(ids):
        E.append("Mã phần (sections.id) bị trùng.")
    pas, pids = [], set()
    for k, p in enumerate(o.get("passages") or []):
        if not isinstance(p, dict):
            E.append("Đoạn văn #%d không hợp lệ." % (k + 1))
            continue
        pid = str(p.get("id") or "p%d" % (k + 1))
        pas.append({"id": pid, "text": str(p.get("text") or "")})
        pids.add(pid)
    raw = o.get("questions")
    if not isinstance(raw, list) or not raw:
        E.append("Đề chưa có câu hỏi nào (questions).")
        raw = []
    qs = []
    for k, q in enumerate(raw):
        tag = "Câu hỏi #%d" % (k + 1)
        if not isinstance(q, dict):
            E.append(tag + ": không hợp lệ.")
            continue
        sec = int(num(q.get("section"), ids[0] if ids else 1))
        if secs and sec not in ids:
            E.append("%s: phần %d không được khai báo." % (tag, sec))
        if not secs:
            sec = 1
        typ = {"mcq": "mcq", "choice": "mcq", "tracnghiem": "mcq", "fill": "fill", "dien": "fill",
               "short": "fill", "tf": "tf", "truefalse": "tf", "dungsai": "tf"}.get(str(q.get("type") or "").lower())
        if not typ:
            E.append(tag + ': "type" phải là "mcq", "fill" hoặc "tf".')
            continue
        pts = num(q.get("points"), 1)
        if pts is None or pts < 0:
            E.append(tag + ": điểm (points) không hợp lệ.")
            pts = 0
        content = str(q.get("content") or "").strip()
        if not content:
            E.append(tag + ": thiếu nội dung (content).")
        pid = str(q.get("passage") or "")
        if pid and pid not in pids:
            E.append("%s: đoạn văn '%s' không tồn tại." % (tag, pid))
            pid = ""
        order = num(q.get("order"))
        it = {"section": sec, "order": int(order) if order is not None else None, "type": typ,
              "points": pts, "passage": pid, "content": content}
        if typ == "tf":
            opts = [str(x).strip() for x in (q.get("options") or [])]
            if len(opts) == 4 and all(re.match(r"^%s[\.\)]\s+" % "abcd"[j], x, re.I) for j, x in enumerate(opts)):
                opts = [re.sub(r"^[A-Da-d][\.\)]\s+", "", x) for x in opts]
            if len(opts) != 4 or any(not x for x in opts):
                E.append(tag + ": câu đúng/sai cần đúng 4 nhận định, không để trống.")
            a = q.get("answer")
            a = [tf_val(x) for x in (a if isinstance(a, (list, str)) else [])]
            if len(a) != 4 or None in a:
                E.append(tag + ': answer phải gồm 4 giá trị "Đ" hoặc "S".')
            sc = q.get("scale")
            if sc is None:
                sc = [round(pts * r, 4) for r in TF_RATIO]
            sc = [num(x) for x in sc] if isinstance(sc, list) else []
            if len(sc) != 4 or None in sc or sc[0] < 0 or sc != sorted(sc):
                E.append(tag + ": thang điểm (scale) cần 4 số không âm, không giảm dần.")
                sc = [round(pts * r, 4) for r in TF_RATIO]
            it.update(options=opts, answer=a, scale=sc, points=sc[3])
        elif typ == "mcq":
            opts = [str(x).strip() for x in (q.get("options") or [])]
            if all(re.match(r"^%s[\.\)]\s+" % LET[i], o_) for i, o_ in enumerate(opts)) and opts:
                opts = [re.sub(r"^[A-Za-z][\.\)]\s+", "", o_) for o_ in opts]
            if len(opts) < 2 or len(opts) > 26 or any(not x for x in opts):
                E.append(tag + ": trắc nghiệm cần 2–26 phương án, không để trống.")
            a = q.get("answer")
            if isinstance(a, (int, float)) and not isinstance(a, bool):
                i_ = int(a) - 1
                a = LET[i_] if 0 <= i_ < len(opts) else ""
            a = str(a or "").strip().upper()
            if a not in LET[:max(len(opts), 1)]:
                E.append(tag + ": đáp án (answer) phải là một chữ cái A, B, C... có trong phương án.")
            it.update(options=opts, answer=a)
        else:
            kind = str(q.get("answer_type") or "number").lower()
            if kind not in ("number", "fraction", "text"):
                E.append(tag + ': answer_type phải là "number", "fraction" hoặc "text".')
                kind = "number"
            a = q.get("answer")
            if kind == "text":
                a = [str(x).strip() for x in (a if isinstance(a, list) else [a]) if x is not None and str(x).strip()]
                if not a:
                    E.append(tag + ": thiếu đáp án.")
            else:
                a = str(a if a is not None else "").strip()
                if parse_val(a, kind) is None:
                    E.append("%s: đáp án '%s' không đúng dạng %s." % (tag, a, "số" if kind == "number" else "phân số a/b"))
            it.update(answer_type=kind, answer=a)
        qs.append(it)
    # đánh số / sắp xếp
    nxt = {}
    for it in qs:
        if it["order"] is None:
            nxt[it["section"]] = nxt.get(it["section"], 0) + 1
            it["order"] = nxt[it["section"]]
        else:
            nxt[it["section"]] = max(nxt.get(it["section"], 0), it["order"])
    seen = set()
    for it in qs:
        key = (it["section"], it["order"])
        if key in seen:
            E.append("Trùng số thứ tự câu %d trong phần %d." % (it["order"], it["section"]))
        seen.add(key)
    sidx = {s: i for i, s in enumerate(ids)}
    qs.sort(key=lambda x: (sidx.get(x["section"], 0), x["order"]))
    return ({"title": title, "duration": int(dur or 0), "sections": secs, "passages": pas, "questions": qs}, E)


def strip_js_comments(s):
    out, i, n, st = [], 0, len(s), None
    while i < n:
        c = s[i]
        if st:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(s[i + 1]); i += 2; continue
            if c == st:
                st = None
            i += 1
        elif c in "\"'`":
            st = c; out.append(c); i += 1
        elif s.startswith("//", i):
            j = s.find("\n", i); i = n if j < 0 else j
        elif s.startswith("/*", i):
            j = s.find("*/", i + 2); i = n if j < 0 else j + 2
        else:
            out.append(c); i += 1
    return "".join(out)


def parse_js(text):
    t = strip_js_comments(text.lstrip("\ufeff"))
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b < a:
        return None, ["Không tìm thấy khối { ... } trong file."]
    body = t[a:b + 1]
    for cand in (body, re.sub(r",(\s*[}\]])", r"\1", body)):
        try:
            return json.loads(cand), []
        except json.JSONDecodeError as e:
            err = e
    return None, ["File không phải JSON hợp lệ (dòng %d, cột %d): %s" % (err.lineno, err.colno, err.msg)]


SAMPLE_HEADER = """/*
 ===== FILE MẪU ĐỀ THI =====
 QUY TẮC (dành cho AI khi chuyển đổi đề sang file này):
 - Chỉ xuất ra MỘT file .js có dạng:  const EXAM = { ... };
 - content, options, passages.text viết bằng MARKDOWN (in đậm **a**, in nghiêng *a*, danh sách, bảng...).
   Công thức toán viết bằng LaTeX: $x^2$ (trong dòng), $$\\frac{a}{b}$$ (riêng dòng).
   LƯU Ý: trong JSON mọi dấu gạch chéo ngược phải viết gấp đôi: "$\\\\frac{1}{2}$" (hiển thị \\frac{1}{2}).
 - Phần trong { } phải là JSON hợp lệ: tên khóa và chuỗi dùng dấu nháy kép ", không có dấu phẩy thừa,
   xuống dòng trong chuỗi viết là \\n. Không dùng HTML.
 - HÌNH ẢNH: AI không tạo được ảnh, nên KHÔNG tự bịa đường dẫn ảnh. Chỗ nào đề có hình, chỉ ghi chữ [HÌNH 1],
   [HÌNH 2]... vào đúng vị trí; sau khi tải đề lên, admin sẽ dán ảnh thật vào chỗ đó trong trình soạn đề.
 - title      : tên bài thi
 - duration   : thời gian làm bài, tính bằng phút
 - sections   : danh sách phần [{ "id": 1, "name": "Trắc nghiệm" }, ...]. name KHÔNG ghi chữ "Phần 1".
                Đề chỉ có 1 phần thì để [] hoặc bỏ hẳn khóa này (khi đó bỏ luôn "section" ở câu hỏi).
 - passages   : (không bắt buộc) đoạn văn dùng chung cho nhiều câu, vd bài đọc tiếng Anh:
                [{ "id": "p1", "text": "..." }]. Câu nào thuộc đoạn văn thì ghi "passage": "p1".
 - questions  : danh sách câu hỏi, mỗi câu gồm:
     section     : phần mấy (1, 2, 3...)  — bỏ qua nếu đề 1 phần
     order       : số thứ tự câu trong phần (đề 1 phần thì là trong đề)
     type        : "mcq" (trắc nghiệm), "fill" (điền đáp án) hoặc "tf" (đúng/sai kiểu THPTQG)
     points      : số điểm của câu
     passage     : (không bắt buộc) id đoạn văn
     -- Câu "tf": content là đề bài chung; options là ĐÚNG 4 nhận định (KHÔNG ghi sẵn "a)" "b)");
        answer là mảng 4 giá trị "Đ" hoặc "S" theo thứ tự nhận định, vd ["Đ","S","S","Đ"];
        scale (không bắt buộc) là điểm khi đúng 1, 2, 3, 4 ý, mặc định [0.1, 0.25, 0.5, 1].
        Câu có scale thì không cần points (điểm tối đa của câu = số cuối trong scale).
     content     : nội dung câu hỏi
     options     : (chỉ mcq) mảng phương án, số lượng tùy ý (2–26), KHÔNG ghi sẵn "A." "B."
     answer      : mcq  -> chữ cái đáp án đúng: "A", "B", ...
                   fill -> đáp án đúng (xem answer_type)
     answer_type : (chỉ fill) "number"   = số nguyên hoặc thập phân (vd "12", "3.5")
                              "fraction" = phân số a/b (vd "3/4"; 6/8 và 3/4 được coi bằng nhau)
                              "text"     = chữ; answer có thể là mảng nhiều đáp án chấp nhận được
                                           (không phân biệt hoa/thường)
*/
"""
SAMPLE_OBJ = {
    "title": "Đề kiểm tra mẫu",
    "duration": 45,
    "sections": [{"id": 1, "name": "Trắc nghiệm"}, {"id": 2, "name": "Điền đáp án"}, {"id": 3, "name": "Bài đọc"}, {"id": 4, "name": "Đúng sai"}],
    "passages": [{"id": "p1", "text": "Tom has a cat. The cat is black. Tom feeds it every morning."}],
    "questions": [
        {"section": 1, "order": 1, "type": "mcq", "points": 0.5, "content": "2 + 3 = ?",
         "options": ["4", "5", "6", "7"], "answer": "B"},
        {"section": 1, "order": 2, "type": "mcq", "points": 0.5, "content": "Thủ đô của Việt Nam là gì?",
         "options": ["Huế", "Đà Nẵng", "Hà Nội"], "answer": "C"},
        {"section": 1, "order": 3, "type": "mcq", "points": 0.5,
         "content": "Tính $\\frac{1}{2}+\\frac{1}{3}$ (có thể dùng **Markdown** và công thức $$x=\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}$$).",
         "options": ["$\\frac{5}{6}$", "$\\frac{2}{5}$", "$\\frac{1}{6}$"], "answer": "A"},
        {"section": 2, "order": 1, "type": "fill", "points": 1, "content": "Tính 7 : 2 (ghi số thập phân).",
         "answer_type": "number", "answer": "3.5"},
        {"section": 2, "order": 2, "type": "fill", "points": 1, "content": "Rút gọn 6/8.",
         "answer_type": "fraction", "answer": "3/4"},
        {"section": 2, "order": 3, "type": "fill", "points": 1, "content": "Viết tên con sông dài nhất Việt Nam (chảy trong nước).",
         "answer_type": "text", "answer": ["sông Đồng Nai", "Đồng Nai"]},
        {"section": 3, "order": 1, "type": "mcq", "points": 1, "passage": "p1", "content": "What color is the cat?",
         "options": ["White", "Black", "Brown"], "answer": "B"},
        {"section": 3, "order": 2, "type": "fill", "points": 1, "passage": "p1", "content": "Who feeds the cat?",
         "answer_type": "text", "answer": ["Tom"]},
        {"section": 4, "order": 1, "type": "tf", "content": "Cho hàm số $y=x^2-2x$. Xét tính đúng sai của các nhận định sau.",
         "options": ["Hàm số xác định với mọi số thực $x$.", "Đồ thị đi qua điểm $(1;1)$.",
                     "Đỉnh của parabol là $(1;-1)$.", "Hàm số đồng biến trên $(-\\infty;1)$."],
         "answer": ["Đ", "S", "Đ", "S"], "scale": [0.1, 0.25, 0.5, 1]},
    ],
}


def sniff_img(b):
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:4] == b"GIF8":
        return "image/gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    h = b[:4000].lstrip().lower()
    if (h.startswith(b"<?xml") or h.startswith(b"<svg")) and b"<svg" in h:
        return "image/svg+xml"
    return None


def save_image(b, name=""):
    mime = sniff_img(b)
    if not mime:
        return None
    h = hashlib.sha256(b).hexdigest()
    r = row("SELECT id FROM images WHERE hash=?", h)
    if r:
        return r["id"]
    c = run("INSERT INTO images(hash,mime,name,data,created) VALUES(?,?,?,?,?)", h, mime, (name or "")[:100], b, int(time.time()))
    return c.lastrowid


DATA_RE = re.compile(r"data:image/(?:png|jpeg|gif|webp|svg\+xml);base64,([A-Za-z0-9+/=]+)")


def store_data_uris(t):  # ảnh nhúng trong file .js -> lưu vào CSDL
    def f(m):
        try:
            i = save_image(base64.b64decode(m.group(1)))
        except Exception:
            return m.group(0)
        return "/img/%d" % i if i else m.group(0)
    return DATA_RE.sub(f, t)


def inline_images(t):  # /img/ID -> nhúng ảnh vào file .js để chia sẻ
    def f(m):
        r = row("SELECT mime,data FROM images WHERE id=?", int(m.group(1)))
        return m.group(0) if not r else "data:%s;base64,%s" % (r["mime"], base64.b64encode(r["data"]).decode())
    return re.sub(r"(?<![\w/])/img/(\d+)", f, t)


def map_exam_text(d, fn):
    for p in d["passages"]:
        p["text"] = fn(p["text"])
    for q in d["questions"]:
        q["content"] = fn(q["content"])
        if q["type"] == "mcq":
            q["options"] = [fn(o) for o in q["options"]]
    return d


def exam_to_js(d):
    head = "/* Đề thi xuất từ hệ thống. Có thể tải lên lại ở trang Admin. */\n"
    return head + "const EXAM = " + json.dumps(d, ensure_ascii=False, indent=2) + ";\n"


def sample_js():
    return SAMPLE_HEADER + "const EXAM = " + json.dumps(SAMPLE_OBJ, ensure_ascii=False, indent=2) + ";\n"


def grade(ex, ans):
    total = got = 0
    det = []
    for i, q in enumerate(ex["questions"]):
        a = ans.get(str(i))
        a = "" if a is None else str(a).strip()
        ok = False
        if q["type"] == "tf":
            n = sum(x == y for x, y in zip(a, q["answer"])) if len(a) == 4 else 0
            pts = q["scale"][n - 1] if n else 0
            total += q["points"]
            got += pts
            det.append({"ok": n == 4, "pts": pts, "n": n})
            continue
        if a:
            if q["type"] == "mcq":
                ok = a.upper() == q["answer"]
            elif q["answer_type"] == "text":
                ok = norm_text(a) in [norm_text(x) for x in q["answer"]]
            else:
                v = parse_val(a, q["answer_type"])
                ok = v is not None and v == parse_val(q["answer"], q["answer_type"])
        pts = q["points"] if ok else 0
        total += q["points"]
        got += pts
        det.append({"ok": ok, "pts": pts})
    return round(got, 2), round(total, 2), det


def answer_text(q):
    if q["type"] == "mcq":
        return q["answer"]
    if q["type"] == "tf":
        return "  ".join("%s) %s" % (k, v) for k, v in zip("abcd", q["answer"]))
    return " / ".join(q["answer"]) if isinstance(q["answer"], list) else q["answer"]


def form_answers(form):
    ans, tf = {}, {}
    for k, v in form.items():
        m = re.fullmatch(r"q(\d+)(?:_([0-3]))?", k)
        if not m or not v.strip():
            continue
        if m.group(2) is None:
            ans[m.group(1)] = v.strip()[:300]
        else:
            tf.setdefault(m.group(1), ["-"] * 4)[int(m.group(2))] = v.strip()[:1]
    ans.update((i, "".join(x)) for i, x in tf.items())
    return ans


def finalize(a, answers=None):
    e = row("SELECT data FROM exams WHERE id=?", a["eid"])
    ex = json.loads(e["data"])
    ans = answers if answers is not None else json.loads(a["answers"] or "{}")
    sc, mx, det = grade(ex, ans)
    t = min(int(time.time()), a["deadline"])
    db().execute("UPDATE attempts SET submitted=?,answers=?,score=?,maxscore=?,details=? WHERE id=? AND submitted IS NULL",
                 (t, json.dumps(ans), sc, mx, json.dumps(det), a["id"]))


# ------------------------------------------------------------- JINJA SETUP
def fmt_g(v):
    return "" if v is None else ("%g" % round(float(v), 2))


def fmt_dt(v):
    return time.strftime("%H:%M %d/%m/%Y", time.localtime(v)) if v else ""


app.add_template_filter(fmt_g, "g")
app.add_template_filter(fmt_dt, "dt")
HINTS = {"number": "Nhập số (có thể là số thập phân)", "fraction": "Nhập phân số dạng a/b", "text": "Nhập câu trả lời"}


# ---------------------------------------------------------------- REQUEST
_last = [0]


def maintenance():
    now = time.time()
    if now - _last[0] < 10:
        return
    _last[0] = now
    db().execute("DELETE FROM reqs WHERE created<?", (now - REG_TTL,))
    for a in db().execute("SELECT * FROM attempts WHERE submitted IS NULL AND deadline<?", (now - GRACE,)).fetchall():
        finalize(a)
    db().commit()


@app.before_request
def pre():
    if request.endpoint == "static":
        g.user = None
        return
    session.setdefault("csrf", secrets.token_hex(16))
    g.user = None
    if session.get("uid"):
        g.user = row("SELECT * FROM users WHERE id=?", session["uid"])
        if not g.user:
            session.pop("uid", None)
        elif time.time() - g.user["last_seen"] > 20:
            run("UPDATE users SET last_seen=? WHERE id=?", int(time.time()), g.user["id"])
    maintenance()
    if request.method == "POST":
        tok = request.form.get("_csrf") or request.headers.get("X-CSRF")
        if not tok or tok != session.get("csrf"):
            abort(400)


@app.context_processor
def ctx():
    npend = 0
    if g.get("user") and g.user["role"] == "admin":
        npend = row("SELECT COUNT(*) c FROM reqs")["c"]
    return dict(user=g.get("user"), csrf=session.get("csrf", ""), npend=npend,
                csrf_field=lambda: Markup('<input type="hidden" name="_csrf" value="%s">' % session.get("csrf", "")))


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def err(e):
    msg = {400: "Yêu cầu không hợp lệ hoặc phiên đã hết hạn. Hãy tải lại trang.", 403: "Bạn không có quyền truy cập.",
           404: "Không tìm thấy trang."}[e.code]
    return render_template("msg.html", msg=msg), e.code


def need(role=None):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if not g.user:
                return redirect("/login")
            if role and g.user["role"] != role:
                abort(403)
            return f(*a, **k)
        return w
    return deco


def uname_ok(u):
    return re.fullmatch(r"[A-Za-z0-9_.@-]{2,32}", u or "") is not None


def go(url, msg=None, cat="ok"):
    if msg:
        flash(msg, cat)
    return redirect(url)


# ------------------------------------------------------------------- AUTH
@app.route("/")
def index():
    if not g.user:
        return redirect("/login")
    return redirect("/admin/exams" if g.user["role"] == "admin" else "/home")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = row("SELECT * FROM users WHERE username=?", request.form.get("username", "").strip())
        if u and check_password_hash(u["pw"], request.form.get("password", "")):
            session.clear()
            session["uid"] = u["id"]
            session["csrf"] = secrets.token_hex(16)
            session.permanent = True
            return redirect("/")
        flash("Sai tên đăng nhập hoặc mật khẩu.", "error")
    return render_template("login.html")


@app.route("/ping", methods=["POST"])
@need()
def ping():
    return "ok"


@app.route("/logout")
def logout():
    if g.user:
        run("UPDATE users SET last_seen=0 WHERE id=?", g.user["id"])
    session.clear()
    return redirect("/login")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:80]
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        if not name or not uname_ok(u) or len(p) < 3:
            flash("Nhập đủ họ tên, tên đăng nhập (2–32 ký tự chữ/số/._-@) và mật khẩu (≥ 3 ký tự).", "error")
        elif row("SELECT 1 FROM users WHERE username=?", u) or row("SELECT 1 FROM reqs WHERE username=?", u):
            flash("Tên đăng nhập đã tồn tại hoặc đang chờ duyệt.", "error")
        elif row("SELECT COUNT(*) c FROM reqs")["c"] >= 500:
            flash("Quá nhiều yêu cầu đang chờ, hãy thử lại sau.", "error")
        else:
            run("INSERT INTO reqs(username,pw,name,created) VALUES(?,?,?,?)",
                u, generate_password_hash(p, method=HASH_METHOD), name, int(time.time()))
            return render_template("msg.html", ok=True,
                                   msg="Đã gửi yêu cầu tạo tài khoản. Hãy báo admin chấp nhận trong vòng 30 phút, nếu không yêu cầu sẽ tự hủy.")
    return render_template("register.html")


@app.route("/password", methods=["GET", "POST"])
@need()
def password():
    if request.method == "POST":
        if not check_password_hash(g.user["pw"], request.form.get("old", "")):
            flash("Mật khẩu cũ không đúng.", "error")
        elif len(request.form.get("new", "")) < 3:
            flash("Mật khẩu mới quá ngắn (≥ 3 ký tự).", "error")
        else:
            run("UPDATE users SET pw=? WHERE id=?", generate_password_hash(request.form["new"], method=HASH_METHOD), g.user["id"])
            return go("/", "Đã đổi mật khẩu.")
    return render_template("password.html")


# ---------------------------------------------------------------- STUDENT
def visible_exams(uid):
    # ended: bài đã bị kết thúc. closed: với học sinh này thì không vào thi mới được nữa
    # (bài đã kết thúc, hoặc không công khai và mọi lớp/kì thi giao bài cho em đều đã đóng)
    return rows("""SELECT e.id, e.title, e.duration, e.data, e.public, e.created, e.show_answers, e.closed AS ended,
          (e.closed OR NOT (e.public OR EXISTS(SELECT 1 FROM exam_groups eg JOIN members m ON m.gid=eg.gid
             JOIN grp g ON g.id=eg.gid WHERE eg.eid=e.id AND m.uid=? AND g.closed=0))) AS closed
        FROM exams e WHERE e.public=1 OR e.id IN
          (SELECT eg.eid FROM exam_groups eg JOIN members m ON m.gid=eg.gid WHERE m.uid=?)
        ORDER BY e.id DESC""", uid, uid)


def get_visible(eid):
    for e in visible_exams(g.user["id"]):
        if e["id"] == eid:
            return e
    abort(404)


@app.route("/home")
@need("student")
def home():
    mine = {}
    for a in rows("SELECT * FROM attempts WHERE uid=?", g.user["id"]):
        s = mine.setdefault(a["eid"], {"n": 0, "best": None, "running": None})
        if a["submitted"] is None:
            if a["deadline"] >= time.time():
                s["running"] = a["id"]
        else:
            s["n"] += 1
            s["best"] = max(s["best"] or 0, a["score"] or 0)
    items = []
    for e in visible_exams(g.user["id"]):
        items.append(dict(e=e, s=mine.get(e["id"], {"n": 0, "best": None, "running": None})))
    # Lưu trữ = đã kết thúc và học sinh này không còn lượt đang làm dở
    active = [it for it in items if not it["e"]["closed"] or it["s"]["running"]]
    archived = [it for it in items if it["e"]["closed"] and not it["s"]["running"]]
    archive = request.args.get("tab") == "archive"
    return render_template("home.html", items=archived if archive else active, archive=archive,
                           n_active=len(active), n_archived=len(archived))


@app.route("/exam/<int:eid>")
@need("student")
def exam_detail(eid):
    e = get_visible(eid)
    ex = json.loads(e["data"])
    atts = rows("SELECT * FROM attempts WHERE eid=? AND uid=? ORDER BY id", eid, g.user["id"])
    running = next((a for a in atts if a["submitted"] is None and a["deadline"] >= time.time()), None)
    can_view = e["ended"] or any(a["submitted"] for a in atts)
    return render_template("exam_detail.html", e=e, ex=ex, atts=atts, running=running, can_view=can_view,
                           total=sum(q["points"] for q in ex["questions"]), now=time.time())


@app.route("/exam/<int:eid>/view")
@need("student")
def exam_view(eid):
    e = get_visible(eid)
    atts = rows("SELECT 1 FROM attempts WHERE eid=? AND uid=? AND submitted IS NOT NULL", eid, g.user["id"])
    if not (e["ended"] or atts):
        abort(403)
    ex = json.loads(e["data"])
    return render_template("print_exam.html", ex=ex, key=False, e=e, total=sum(q["points"] for q in ex["questions"]), student=True)


@app.route("/exam/<int:eid>/start", methods=["POST"])
@need("student")
def exam_start(eid):
    e = get_visible(eid)
    now = int(time.time())
    run_ = row("SELECT * FROM attempts WHERE eid=? AND uid=? AND submitted IS NULL AND deadline>=? ORDER BY id DESC",
               eid, g.user["id"], now)
    if run_:
        return redirect("/attempt/%d" % run_["id"])
    if e["closed"]:
        return go("/exam/%d" % eid, "Bài thi đã kết thúc, không thể tham gia thêm.", "error")
    c = run("INSERT INTO attempts(eid,uid,started,deadline) VALUES(?,?,?,?)", eid, g.user["id"], now, now + e["duration"] * 60)
    return redirect("/attempt/%d" % c.lastrowid)


def get_attempt(aid):
    a = row("SELECT * FROM attempts WHERE id=?", aid)
    if not a or (a["uid"] != g.user["id"] and g.user["role"] != "admin"):
        abort(404)
    return a


@app.route("/attempt/<int:aid>")
@need()
def attempt(aid):
    a = get_attempt(aid)
    e = row("SELECT * FROM exams WHERE id=?", a["eid"])
    ex = json.loads(e["data"])
    stu = row("SELECT * FROM users WHERE id=?", a["uid"])
    ans = json.loads(a["answers"] or "{}")
    now = time.time()
    if a["submitted"] is None and now > a["deadline"] + GRACE:
        finalize(a)
        db().commit()
        return redirect("/attempt/%d" % aid)
    if a["submitted"] is None and g.user["id"] == a["uid"]:
        return render_template("take.html", a=a, ex=ex, ans=ans, remain=max(0, int(a["deadline"] - now)))
    det = json.loads(a["details"]) if a["details"] else None
    hide = g.user["role"] != "admin" and not e["show_answers"]
    return render_template("review.html", a=a, e=e, ex=ex, ans=ans, det=None if hide else det, stu=stu, hide=hide, done=det is not None)


@app.route("/attempt/<int:aid>/save", methods=["POST"])
@need("student")
def attempt_save(aid):
    a = get_attempt(aid)
    if a["submitted"] is not None or time.time() > a["deadline"] + GRACE:
        return jsonify(ok=False), 409
    data = (request.get_json(silent=True) or {}).get("answers") or {}
    clean = {str(k): str(v)[:300] for k, v in data.items() if re.fullmatch(r"\d+", str(k)) and str(v).strip()}
    run("UPDATE attempts SET answers=? WHERE id=?", json.dumps(clean), aid)
    return jsonify(ok=True, remain=max(0, int(a["deadline"] - time.time())))


@app.route("/attempt/<int:aid>/submit", methods=["POST"])
@need("student")
def attempt_submit(aid):
    a = get_attempt(aid)
    if a["submitted"] is None:
        if time.time() <= a["deadline"] + GRACE:
            ans = form_answers(request.form)
        else:
            ans = None
        finalize(a, ans)
        db().commit()
    return redirect("/attempt/%d" % aid)


# ------------------------------------------------------------ ADMIN: EXAMS
def exams_url(eid):  # quay về đúng tab đang chứa bài thi
    r = row("SELECT closed, EXISTS(SELECT 1 FROM attempts WHERE eid=exams.id AND submitted IS NULL) p "
            "FROM exams WHERE id=?", eid)
    return "/admin/exams?tab=archive" if r and r["closed"] and not r["p"] else "/admin/exams"


@app.route("/admin/exams")
@need("admin")
def a_exams():
    out = []
    for e in rows("SELECT * FROM exams ORDER BY id DESC"):
        d = json.loads(e["data"])
        gs = rows("SELECT g.kind,g.name,g.closed FROM exam_groups eg JOIN grp g ON g.id=eg.gid WHERE eg.eid=? ORDER BY g.kind,g.name", e["id"])
        n = row("SELECT COUNT(*) c, SUM(submitted IS NULL) p FROM attempts WHERE eid=?", e["id"])
        out.append(dict(id=e["id"], title=e["title"], duration=e["duration"], nq=len(d["questions"]),
                        total=sum(q["points"] for q in d["questions"]), public=e["public"], closed=e["closed"],
                        groups=gs, attempts=n["c"], running=n["p"] or 0, show=e["show_answers"]))
    # Lưu trữ = đã kết thúc và không còn ai đang thi
    active = [x for x in out if not x["closed"] or x["running"]]
    archived = [x for x in out if x["closed"] and not x["running"]]
    archive = request.args.get("tab") == "archive"
    return render_template("a_exams.html", exams=archived if archive else active, archive=archive,
                           n_active=len(active), n_archived=len(archived))


@app.route("/admin/exam/sample")
@need("admin")
def a_sample():
    return Response(sample_js(), mimetype="application/javascript",
                    headers={"Content-Disposition": "attachment; filename=mau_de_thi.js"})


@app.route("/admin/exam/upload", methods=["POST"])
@need("admin")
def a_upload():
    f = request.files.get("file")
    if not f:
        return go("/admin/exams", "Chưa chọn file.", "error")
    try:
        text = f.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return go("/admin/exams", "File phải mã hóa UTF-8.", "error")
    obj, errs = parse_js(text)
    if not errs:
        obj, errs = norm_exam(obj)
    if errs:
        for m in errs[:12]:
            flash(m, "error")
        return redirect("/admin/exams")
    map_exam_text(obj, store_data_uris)
    run("INSERT INTO exams(title,duration,data,created) VALUES(?,?,?,?)", obj["title"], obj["duration"],
        json.dumps(obj, ensure_ascii=False), int(time.time()))
    return go("/admin/exams", "Đã thêm bài thi: %s (%d câu)." % (obj["title"], len(obj["questions"])))


@app.route("/admin/exam/new")
@need("admin")
def a_new():
    init = {"title": "", "duration": 45, "sections": [], "passages": [], "questions": []}
    return render_template("a_editor.html", init=init, eid=0)


@app.route("/admin/exam/<int:eid>/edit")
@need("admin")
def a_edit(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    if row("SELECT 1 FROM attempts WHERE eid=?", eid):
        return redirect("/admin/exam/%d/answers" % eid)
    return render_template("a_editor.html", init=json.loads(e["data"]), eid=eid)


def regrade_exam(eid, ex):
    n = 0
    for a in rows("SELECT id,answers FROM attempts WHERE eid=? AND submitted IS NOT NULL", eid):
        sc, mx, det = grade(ex, json.loads(a["answers"] or "{}"))
        db().execute("UPDATE attempts SET score=?,maxscore=?,details=? WHERE id=?", (sc, mx, json.dumps(det), a["id"]))
        n += 1
    return n


@app.route("/admin/exam/<int:eid>/answers")
@need("admin")
def a_answers(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    n = row("SELECT COUNT(*) c, SUM(submitted IS NULL) p FROM attempts WHERE eid=?", eid)
    return render_template("a_answers.html", e=e, ex=json.loads(e["data"]), n=n["c"], running=n["p"] or 0)


@app.route("/admin/api/exam/<int:eid>/answers", methods=["POST"])
@need("admin")
def a_api_answers(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    ex = json.loads(e["data"])
    body = request.get_json(silent=True) or {}
    new, scales = body.get("answers") or {}, body.get("scales") or {}
    for i, q in enumerate(ex["questions"]):
        if q["type"] == "tf":
            q["answer"] = new.get(str(i), q["answer"])
            q["scale"] = scales.get(str(i), q["scale"])
        elif str(i) in new:
            v = new[str(i)]
            q["answer"] = [x.strip() for x in str(v).split("\n") if x.strip()] if q["type"] == "fill" and q["answer_type"] == "text" else str(v).strip()
    chk, errs = norm_exam(ex)
    if errs or [q["content"] for q in chk["questions"]] != [q["content"] for q in ex["questions"]]:
        return jsonify(ok=False, errors=errs or ["Dữ liệu không hợp lệ."])
    db().execute("UPDATE exams SET data=? WHERE id=?", (json.dumps(chk, ensure_ascii=False), eid))
    n = regrade_exam(eid, chk)
    db().commit()
    flash("Đã lưu đáp án và chấm lại điểm cho %d bài đã nộp." % n, "ok")
    return jsonify(ok=True)


@app.route("/admin/api/exam", methods=["POST"])
@need("admin")
def a_api_exam():
    j = request.get_json(silent=True) or {}
    obj, errs = norm_exam(j.get("exam"))
    if errs:
        return jsonify(ok=False, errors=errs[:15])
    eid = int(j.get("id") or 0)
    if eid:
        if row("SELECT 1 FROM attempts WHERE eid=?", eid):
            return jsonify(ok=False, errors=["Bài thi đã có người làm: chỉ được sửa đáp án, không sửa nội dung đề."])
        run("UPDATE exams SET title=?,duration=?,data=? WHERE id=?", obj["title"], obj["duration"],
            json.dumps(obj, ensure_ascii=False), eid)
    else:
        run("INSERT INTO exams(title,duration,data,created) VALUES(?,?,?,?)", obj["title"], obj["duration"],
            json.dumps(obj, ensure_ascii=False), int(time.time()))
    flash("Đã lưu bài thi.", "ok")
    return jsonify(ok=True)


@app.route("/admin/exam/<int:eid>/download")
@need("admin")
def a_download(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    return Response(exam_to_js(map_exam_text(json.loads(e["data"]), inline_images)), mimetype="application/javascript",
                    headers={"Content-Disposition": "attachment; filename=de_thi_%d.js" % eid})


@app.route("/admin/exam/<int:eid>/print")
@need("admin")
def a_print(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    ex = json.loads(e["data"])
    return render_template("print_exam.html", ex=ex, e=e, key=request.args.get("key") == "1",
                           total=sum(q["points"] for q in ex["questions"]), student=False)


@app.route("/admin/exam/<int:eid>/assign", methods=["GET", "POST"])
@need("admin")
def a_assign(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    if request.method == "POST":
        db().execute("UPDATE exams SET public=? WHERE id=?", (1 if request.form.get("public") else 0, eid))
        db().execute("DELETE FROM exam_groups WHERE eid=?", (eid,))
        for gid in request.form.getlist("gid"):
            if gid.isdigit():
                db().execute("INSERT OR IGNORE INTO exam_groups(eid,gid) VALUES(?,?)", (eid, int(gid)))
        db().commit()
        return go(exams_url(eid), "Đã cập nhật phạm vi bài thi.")
    sel = {r["gid"] for r in rows("SELECT gid FROM exam_groups WHERE eid=?", eid)}
    return render_template("a_assign.html", e=e, sel=sel, classes=rows("SELECT * FROM grp WHERE kind='class' ORDER BY name"),
                           contests=rows("SELECT * FROM grp WHERE kind='contest' ORDER BY name"))


@app.route("/admin/exam/<int:eid>/toggle", methods=["POST"])
@need("admin")
def a_toggle(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    run("UPDATE exams SET closed=? WHERE id=?", 0 if e["closed"] else 1, eid)
    return go("/admin/exams", "Đã mở lại bài thi." if e["closed"] else "Đã kết thúc bài thi: không nhận thêm lượt vào thi mới, ai đang thi vẫn được làm tiếp.")


@app.route("/admin/exam/<int:eid>/showkey", methods=["POST"])
@need("admin")
def a_showkey(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    run("UPDATE exams SET show_answers=? WHERE id=?", 0 if e["show_answers"] else 1, eid)
    return go(exams_url(eid), "Đã ẨN đáp án với học sinh." if e["show_answers"] else "Đã HIỆN đáp án cho học sinh (sau khi các em nộp bài).")


@app.route("/img/<int:iid>")
@need()
def img(iid):
    r = row("SELECT mime,hash,data FROM images WHERE id=?", iid) or abort(404)
    et = '"%s"' % r["hash"]
    if request.headers.get("If-None-Match") == et:
        return Response(status=304)
    return Response(r["data"], mimetype=r["mime"], headers={
        "ETag": et, "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


@app.route("/admin/api/image", methods=["POST"])
@need("admin")
def a_api_image():
    f = request.files.get("file")
    b = f.read(4 * 1024 * 1024 + 1) if f else b""
    if not b or len(b) > 4 * 1024 * 1024:
        return jsonify(ok=False, error="Ảnh trống hoặc lớn hơn 4MB.")
    i = save_image(b, f.filename)
    if not i:
        return jsonify(ok=False, error="Chỉ hỗ trợ ảnh PNG, JPG, GIF, WEBP, SVG.")
    return jsonify(ok=True, id=i, url="/img/%d" % i)


@app.route("/admin/images")
@need("admin")
def a_images():
    return render_template("a_images.html", imgs=rows("SELECT id,name,mime,LENGTH(data) size FROM images ORDER BY id DESC"))


@app.route("/admin/images/upload", methods=["POST"])
@need("admin")
def a_images_upload():
    ok = bad = 0
    for f in request.files.getlist("file"):
        b = f.read(4 * 1024 * 1024 + 1)
        if b and len(b) <= 4 * 1024 * 1024 and save_image(b, f.filename):
            ok += 1
        else:
            bad += 1
    return go("/admin/images", "Đã tải %d ảnh." % ok + (" %d file không hợp lệ (chỉ PNG/JPG/GIF/WEBP/SVG, ≤ 4MB)." % bad if bad else ""), "ok" if ok else "error")


@app.route("/admin/images/<int:iid>/delete", methods=["POST"])
@need("admin")
def a_images_delete(iid):
    run("DELETE FROM images WHERE id=?", iid)
    return go("/admin/images", "Đã xóa ảnh.")


@app.route("/admin/exam/<int:eid>/delete", methods=["POST"])
@need("admin")
def a_delete_exam(eid):
    back = exams_url(eid)
    run("DELETE FROM exams WHERE id=?", eid)
    return go(back, "Đã xóa bài thi.")


@app.route("/admin/exam/<int:eid>/results")
@need("admin")
def a_results(eid):
    e = row("SELECT * FROM exams WHERE id=?", eid) or abort(404)
    at = rows("""SELECT a.*,u.name,u.username FROM attempts a JOIN users u ON u.id=a.uid
                 WHERE a.eid=? ORDER BY u.name COLLATE NOCASE, a.id""", eid)
    cnt, items, best = {}, [], {}
    for a in at:
        cnt[a["uid"]] = cnt.get(a["uid"], 0) + 1
        items.append(dict(a, n=cnt[a["uid"]]))
        if a["submitted"] is not None:
            best[a["uid"]] = max(best.get(a["uid"], 0), a["score"] or 0)
    avg = sum(best.values()) / len(best) if best else None
    if request.args.get("csv"):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Họ tên", "Tên đăng nhập", "Lần", "Bắt đầu", "Nộp", "Điểm", "Tối đa"])
        for a in items:
            w.writerow([a["name"], a["username"], a["n"], fmt_dt(a["started"]), fmt_dt(a["submitted"]), a["score"], a["maxscore"]])
        return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=ket_qua_%d.csv" % eid})
    return render_template("a_results.html", e=e, items=items, nstu=len(cnt), avg=avg, now=time.time())


@app.route("/admin/attempt/<int:aid>/delete", methods=["POST"])
@need("admin")
def a_del_attempt(aid):
    a = row("SELECT * FROM attempts WHERE id=?", aid) or abort(404)
    run("DELETE FROM attempts WHERE id=?", aid)
    return go(request.form.get("back") or "/admin/exams", "Đã xóa bài làm.")


# ---------------------------------------------------------- ADMIN: STUDENTS
def add_student(name, u, p):
    if not name or not uname_ok(u) or len(p) < 3:
        return "dữ liệu không hợp lệ"
    if row("SELECT 1 FROM users WHERE username=?", u):
        return "trùng tên đăng nhập"
    db().execute("DELETE FROM reqs WHERE username=?", (u,))
    db().execute("INSERT INTO users(username,pw,name,role,created) VALUES(?,?,?,?,?)",
                 (u, generate_password_hash(p, method=HASH_METHOD), name, "student", int(time.time())))
    return None


def student_status():
    now = time.time()
    out = {u["id"]: {"on": now - u["last_seen"] <= ONLINE_TTL, "ex": []}
           for u in rows("SELECT id,last_seen FROM users WHERE role='student'")}
    for a in rows("""SELECT a.uid,e.title FROM attempts a JOIN exams e ON e.id=a.eid
                     WHERE a.submitted IS NULL AND a.deadline>=? ORDER BY a.started""", now):
        if a["uid"] in out:
            out[a["uid"]]["ex"].append(a["title"])
    return out


@app.route("/admin/api/status")
@need("admin")
def a_api_status():
    return jsonify({str(k): v for k, v in student_status().items()})


@app.route("/admin/students")
@need("admin")
def a_students():
    gm = {}
    for r in rows("SELECT m.uid,g.name FROM members m JOIN grp g ON g.id=m.gid ORDER BY g.kind,g.name"):
        gm.setdefault(r["uid"], []).append(r["name"])
    reqs = [dict(r, left=max(1, int((r["created"] + REG_TTL - time.time()) // 60) + 1))
            for r in rows("SELECT * FROM reqs ORDER BY created")]
    return render_template("a_students.html", students=rows("SELECT * FROM users WHERE role='student' ORDER BY name COLLATE NOCASE"),
                           gm=gm, reqs=reqs, stat=student_status())


@app.route("/admin/students/add", methods=["POST"])
@need("admin")
def a_add_students():
    ok, bad = 0, []
    items = []
    if request.form.get("username"):
        items.append((request.form.get("name", "").strip(), request.form["username"].strip(), request.form.get("password", "")))
    for ln in request.form.get("bulk", "").splitlines():
        if ln.strip():
            parts = [x.strip() for x in re.split(r"[,;\t]", ln)]
            if len(parts) >= 3:
                items.append((parts[0], parts[1], parts[2]))
            else:
                bad.append(ln.strip() + " (thiếu cột)")
    for n, u, p in items:
        r = add_student(n, u, p)
        if r:
            bad.append("%s (%s)" % (u, r))
        else:
            ok += 1
    db().commit()
    if ok:
        flash("Đã thêm %d học sinh." % ok, "ok")
    if bad:
        flash("Không thêm được: " + "; ".join(bad[:15]), "error")
    return redirect("/admin/students")


@app.route("/admin/students/delete", methods=["POST"])
@need("admin")
def a_del_students():
    ids = [int(x) for x in request.form.getlist("uid") if x.isdigit()]
    for i in ids:
        db().execute("DELETE FROM users WHERE id=? AND role='student'", (i,))
    db().commit()
    return go("/admin/students", "Đã xóa %d học sinh." % len(ids))


@app.route("/admin/student/<int:uid>/password", methods=["POST"])
@need("admin")
def a_stu_pw(uid):
    p = request.form.get("password", "")
    if len(p) < 3:
        return go("/admin/students", "Mật khẩu quá ngắn (≥ 3 ký tự).", "error")
    run("UPDATE users SET pw=? WHERE id=? AND role='student'", generate_password_hash(p, method=HASH_METHOD), uid)
    return go("/admin/students", "Đã đổi mật khẩu.")


@app.route("/admin/student/<int:uid>")
@need("admin")
def a_student(uid):
    s = row("SELECT * FROM users WHERE id=?", uid) or abort(404)
    at = rows("""SELECT a.*,e.title FROM attempts a JOIN exams e ON e.id=a.eid WHERE a.uid=? ORDER BY a.id DESC""", uid)
    return render_template("a_student.html", s=s, at=at, now=time.time())


@app.route("/admin/requests", methods=["POST"])
@need("admin")
def a_requests():
    act = request.form.get("act")
    ids = [int(x) for x in request.form.getlist("rid") if x.isdigit()]
    if act == "all":
        ids = [r["id"] for r in rows("SELECT id FROM reqs")]
    n = 0
    for i in ids:
        r = row("SELECT * FROM reqs WHERE id=?", i)
        if not r:
            continue
        if act in ("accept", "all"):
            if not row("SELECT 1 FROM users WHERE username=?", r["username"]):
                db().execute("INSERT INTO users(username,pw,name,role,created) VALUES(?,?,?,?,?)",
                             (r["username"], r["pw"], r["name"], "student", int(time.time())))
                n += 1
        db().execute("DELETE FROM reqs WHERE id=?", (i,))
    db().commit()
    return go("/admin/students", ("Đã chấp nhận %d tài khoản." % n) if act != "reject" else "Đã từ chối yêu cầu.")


# ------------------------------------------------------- ADMIN: LỚP / KÌ THI
KIND = {"class": "Lớp", "contest": "Kì thi"}


@app.route("/admin/groups/<kind>", methods=["GET", "POST"])
@need("admin")
def a_groups(kind):
    if kind not in KIND:
        abort(404)
    if request.method == "POST":
        n = request.form.get("name", "").strip()[:80]
        if n:
            run("INSERT INTO grp(kind,name) VALUES(?,?)", kind, n)
        return redirect("/admin/groups/" + kind)
    gs = rows("""SELECT g.*, (SELECT COUNT(*) FROM members m WHERE m.gid=g.id) n,
                 (SELECT COUNT(*) FROM exam_groups eg WHERE eg.gid=g.id) ne FROM grp g WHERE kind=? ORDER BY name""", kind)
    archive = request.args.get("tab") == "archive"
    n_archived = sum(1 for x in gs if x["closed"])
    return render_template("a_groups.html", kind=kind, label=KIND[kind], archive=archive,
                           gs=[x for x in gs if bool(x["closed"]) == archive],
                           n_active=len(gs) - n_archived, n_archived=n_archived)


@app.route("/admin/group/<int:gid>", methods=["GET"])
@need("admin")
def a_group(gid):
    gp = row("SELECT * FROM grp WHERE id=?", gid) or abort(404)
    members = rows("SELECT u.* FROM members m JOIN users u ON u.id=m.uid WHERE m.gid=? ORDER BY u.name COLLATE NOCASE", gid)
    others = rows("""SELECT * FROM users WHERE role='student' AND id NOT IN (SELECT uid FROM members WHERE gid=?)
                     ORDER BY name COLLATE NOCASE""", gid)
    exams = rows("SELECT e.id,e.title FROM exam_groups eg JOIN exams e ON e.id=eg.eid WHERE eg.gid=?", gid)
    srcs = rows("SELECT * FROM grp WHERE id<>? ORDER BY kind,name", gid)
    return render_template("a_group.html", gp=gp, label=KIND[gp["kind"]], members=members, others=others, exams=exams, srcs=srcs)


@app.route("/admin/group/<int:gid>/members", methods=["POST"])
@need("admin")
def a_group_members(gid):
    row("SELECT 1 FROM grp WHERE id=?", gid) or abort(404)
    act = request.form.get("act")
    uids = [int(x) for x in request.form.getlist("uid") if x.isdigit()]
    msg = ""
    if act == "add":
        for u in uids:
            db().execute("INSERT OR IGNORE INTO members(gid,uid) VALUES(?,?)", (gid, u))
        msg = "Đã thêm %d học sinh." % len(uids)
    elif act == "remove":
        for u in uids:
            db().execute("DELETE FROM members WHERE gid=? AND uid=?", (gid, u))
        msg = "Đã xóa %d học sinh khỏi nhóm." % len(uids)
    elif act == "names":
        n, miss = 0, []
        for u in re.split(r"[\s,;]+", request.form.get("names", "").strip()):
            if not u:
                continue
            r = row("SELECT id FROM users WHERE username=? AND role='student'", u)
            if r:
                db().execute("INSERT OR IGNORE INTO members(gid,uid) VALUES(?,?)", (gid, r["id"]))
                n += 1
            else:
                miss.append(u)
        msg = "Đã thêm %d học sinh." % n + (" Không tìm thấy: " + ", ".join(miss[:20]) if miss else "")
    elif act == "import" and request.form.get("src", "").isdigit():
        db().execute("INSERT OR IGNORE INTO members(gid,uid) SELECT ?,uid FROM members WHERE gid=?", (gid, int(request.form["src"])))
        msg = "Đã thêm toàn bộ thành viên từ nhóm đã chọn."
    elif act == "all":
        db().execute("INSERT OR IGNORE INTO members(gid,uid) SELECT ?,id FROM users WHERE role='student'", (gid,))
        msg = "Đã thêm tất cả học sinh."
    db().commit()
    return go("/admin/group/%d" % gid, msg)


def groups_url(gp):
    return "/admin/groups/" + gp["kind"] + ("?tab=archive" if gp["closed"] else "")


@app.route("/admin/group/<int:gid>/toggle", methods=["POST"])
@need("admin")
def a_group_toggle(gid):
    gp = row("SELECT * FROM grp WHERE id=?", gid) or abort(404)
    run("UPDATE grp SET closed=? WHERE id=?", 0 if gp["closed"] else 1, gid)
    msg = "%s %s: %s." % ("Đã mở lại" if gp["closed"] else "Đã đóng", KIND[gp["kind"]].lower(), gp["name"])
    return go(groups_url(gp), msg)


@app.route("/admin/group/<int:gid>/delete", methods=["POST"])
@need("admin")
def a_group_delete(gid):
    gp = row("SELECT * FROM grp WHERE id=?", gid) or abort(404)
    run("DELETE FROM grp WHERE id=?", gid)
    return go(groups_url(gp), "Đã xóa.")


# --------------------------------------------------------- ADMIN: QUẢN TRỊ
@app.route("/admin/admins", methods=["GET", "POST"])
@need("admin")
def a_admins():
    if request.method == "POST":
        n, u, p = request.form.get("name", "").strip(), request.form.get("username", "").strip(), request.form.get("password", "")
        if not n:
            n = u
        r = None
        if not uname_ok(u) or len(p) < 3:
            r = "dữ liệu không hợp lệ"
        elif row("SELECT 1 FROM users WHERE username=?", u):
            r = "trùng tên đăng nhập"
        if r:
            flash("Không thêm được admin: " + r, "error")
        else:
            run("INSERT INTO users(username,pw,name,role,created) VALUES(?,?,?,?,?)",
                u, generate_password_hash(p, method=HASH_METHOD), n, "admin", int(time.time()))
            flash("Đã thêm admin.", "ok")
        return redirect("/admin/admins")
    return render_template("a_admins.html", admins=rows("SELECT * FROM users WHERE role='admin' ORDER BY id"))


@app.route("/admin/admins/<int:uid>/delete", methods=["POST"])
@need("admin")
def a_admin_delete(uid):
    if uid == g.user["id"]:
        return go("/admin/admins", "Không thể tự xóa chính mình.", "error")
    if row("SELECT COUNT(*) c FROM users WHERE role='admin'")["c"] <= 1:
        return go("/admin/admins", "Server phải còn ít nhất 1 admin.", "error")
    run("DELETE FROM users WHERE id=? AND role='admin'", uid)
    return go("/admin/admins", "Đã xóa admin.")


# --------------------------------------------------------------- TEMPLATES
T = {}
T["base.html"] = r"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{% block title %}Thi online{% endblock %}</title>
<style>
:root{--bg:#f4f6fa;--ink:#1d2433;--mut:#667085;--pri:#2457d6;--ok:#12805c;--bad:#c0362c;--line:#dde2ec}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--ink)}
.top{background:#fff;border-bottom:1px solid var(--line);padding:0 14px;display:flex;gap:2px;align-items:center;flex-wrap:wrap;position:sticky;top:0;z-index:9}
.top a{padding:12px 9px;color:var(--ink);text-decoration:none}.top a:hover{color:var(--pri)}.brand{font-weight:700;color:var(--pri)!important}.sp{flex:1}
.wrap{max-width:1100px;margin:18px auto;padding:0 12px}
.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px;overflow-x:auto}
h1{font-size:22px;margin:0 0 12px}h2{font-size:18px;margin:14px 0 6px}h3{font-size:16px;margin:0 0 8px}
table{width:100%;border-collapse:collapse}th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--mut);font-size:13px}
input,select,textarea{font:inherit;padding:7px 9px;border:1px solid #c5ccd8;border-radius:7px;background:#fff;max-width:100%}
textarea{width:100%;min-height:64px}
button,.btn{font:inherit;padding:7px 14px;border-radius:7px;border:1px solid var(--pri);background:var(--pri);color:#fff;cursor:pointer;text-decoration:none;display:inline-block}
button.s,.btn.s{background:#fff;color:var(--pri)}button.d,.btn.d{background:#fff;color:var(--bad);border-color:var(--bad)}
button.sm,.btn.sm{padding:3px 9px;font-size:13px}
.flash{padding:10px 14px;border-radius:8px;margin-bottom:10px;background:#e8f0fe}.flash.error{background:#fde8e6;color:var(--bad)}.flash.ok{background:#e3f6ee;color:var(--ok)}
.mut{color:var(--mut)}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}
.tag{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;background:#eef1f7;color:var(--mut);margin:1px}.tag.g{background:#e3f6ee;color:var(--ok)}.tag.r{background:#fde8e6;color:var(--bad)}
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin-bottom:12px}.tabs a{padding:8px 14px;text-decoration:none;color:var(--mut);border-bottom:3px solid transparent}.tabs a.on{color:var(--pri);border-color:var(--pri);font-weight:700}
.login{max-width:380px;margin:50px auto}.login input{width:100%;margin:4px 0 10px}
.sec{background:#eef3ff;padding:6px 10px;border-radius:8px;margin-top:18px}
.passage{border-left:4px solid var(--pri);background:#f7f9ff;padding:10px 14px;margin:14px 0}
.q{padding:10px 0;border-bottom:1px dashed var(--line);scroll-margin-top:160px}.qc{margin:4px 0 6px}.md p{margin:.3em 0}.md table{width:auto;border:1px solid var(--line)}.md th,.md td{border:1px solid var(--line)}.md img{max-width:100%}mjx-container[display="true"]{max-width:100%;overflow-x:auto;overflow-y:hidden}
.opt{display:flex;gap:8px;align-items:flex-start;padding:5px 8px;border-radius:7px;cursor:pointer}.opt:hover{background:#f1f4fb}
.tf{display:flex;flex-wrap:wrap;gap:4px 16px;justify-content:space-between;padding:5px 8px;border-radius:7px}.tft{flex:1;min-width:200px}.tfc{display:flex;gap:14px;align-items:center}.tf.correct,.opt.correct{background:#e3f6ee}.tf.incorrect{background:#fde8e6}.opt.correct{background:#e3f6ee}.opt.incorrect{background:#fde8e6}.fillin{width:320px}.okc{color:var(--ok)}
.q.right .qh .res{color:var(--ok)}.q.wrong .qh .res{color:var(--bad)}.res{float:right;font-weight:700}
.stick{position:sticky;top:46px;background:#fff;border:1px solid var(--line);border-radius:10px;padding:8px 12px;margin-bottom:12px;z-index:8}
.timer{font:700 20px monospace;color:var(--pri);margin:0 10px}.timer.warn{color:var(--bad)}
.qnav{display:flex;flex-wrap:wrap;gap:6px 16px;margin-top:6px}.qsec{display:flex;flex-wrap:wrap;gap:4px;align-items:center}.qsl{font-size:12px;color:var(--mut);margin-right:2px}.qnav a{width:30px;text-align:center;border:1px solid var(--line);border-radius:6px;text-decoration:none;color:var(--ink);font-size:13px}
.qnav a.done{background:var(--pri);color:#fff;border-color:var(--pri)}
@media print{.top,.noprint,.flash,.stick{display:none!important}body{background:#fff}.card{border:0;padding:0}.wrap{margin:0;max-width:none}.opt:hover{background:none}}
</style></head><body>
<nav class="top"><a class="brand" href="/">Thi online</a>
{% if user %}{% if user.role=='admin' %}<a href="/admin/exams">Bài thi</a><a href="/admin/students">Học sinh{% if npend %} <span class="tag r">{{ npend }} chờ duyệt</span>{% endif %}</a><a href="/admin/images">Ảnh</a><a href="/admin/groups/class">Lớp</a><a href="/admin/groups/contest">Kì thi</a><a href="/admin/admins">Quản trị viên</a>{% else %}<a href="/home">Bài thi của tôi</a>{% endif %}
<span class="sp"></span><span class="mut">{{ user.name }}</span><a href="/password">Đổi mật khẩu</a><a href="/logout">Đăng xuất</a>{% endif %}</nav>
<main class="wrap">{% for c,m in get_flashed_messages(with_categories=true) %}<div class="flash {{ c }}">{{ m }}</div>{% endfor %}
{% block body %}{% endblock %}</main>
<script>const CSRF="{{ csrf }}";</script>
<script>window.MathJax={tex:{inlineMath:[['$','$'],['\\(','\\)']],displayMath:[['$$','$$'],['\\[','\\]']],processEscapes:true},svg:{fontCache:'local'},options:{enableEnrichment:false,menuOptions:{settings:{enrich:false,speech:false,braille:false}},skipHtmlTags:['script','noscript','style','textarea','pre','code']},loader:{paths:{'mathjax-newcm':'/static/mathjax-newcm-font'}},startup:{typeset:false,pageReady:()=>MathJax.startup.defaultPageReady().then(()=>{window.__mj=true;if(window.__mdDone)MathJax.typesetPromise().catch(()=>{})})}};</script>
<script src="/static/marked.min.js"></script><script src="/static/purify.min.js"></script><script src="/static/tex-svg.js" async></script>
<script>
{% raw %}
(function(){
const esc=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
function renderMd(el){if(el.dataset.done)return;const inline=!!el.dataset.inline;let src=el.textContent;const maths=[];
const keep=m=>{maths.push(m);return 'MJXPH'+(maths.length-1)+'XHPJM'};
src=src.replace(/\$\$[\s\S]+?\$\$/g,keep).replace(/\\\[[\s\S]+?\\\]/g,keep).replace(/\\\([\s\S]+?\\\)/g,keep).replace(/\$(?!\s)(?:[^$\n\\]|\\.)+?\$/g,keep);
let h=inline?marked.parseInline(src,{breaks:true}):marked.parse(src,{breaks:true});
h=DOMPurify.sanitize(h);h=h.replace(/MJXPH(\d+)XHPJM/g,(_,i)=>esc(maths[+i]));
el.innerHTML=h;el.dataset.done='1';}
window.renderMdAll=function(root){(root||document).querySelectorAll('.md').forEach(renderMd);window.__mdDone=true;
if(window.__mj&&MathJax.typesetPromise)MathJax.typesetPromise([root||document.body]).catch(()=>{});};
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',()=>renderMdAll());else renderMdAll();
})();
{% endraw %}
</script>{% if user and user.role=='student' %}<script>setInterval(()=>fetch('/ping',{method:'POST',headers:{'X-CSRF':CSRF}}).catch(()=>{}),30000)</script>{% endif %}
{% block js %}{% endblock %}</body></html>"""

T["msg.html"] = r"""{% extends "base.html" %}{% block body %}<div class="card login"><p>{{ msg }}</p><a class="btn" href="/">{{ 'Về trang đăng nhập' if ok else 'Về trang chủ' }}</a></div>{% endblock %}"""

T["login.html"] = r"""{% extends "base.html" %}{% block body %}<form method="post" class="card login"><h1>Đăng nhập</h1>{{ csrf_field() }}
<label>Tên đăng nhập</label><input name="username" autofocus autocomplete="username"><label>Mật khẩu</label><input type="password" name="password" autocomplete="current-password">
<button>Đăng nhập</button> <a href="/register">Đăng ký tài khoản học sinh</a></form>{% endblock %}"""

T["register.html"] = r"""{% extends "base.html" %}{% block body %}<form method="post" class="card login"><h1>Đăng ký</h1>{{ csrf_field() }}
<label>Họ và tên</label><input name="name" required><label>Tên đăng nhập</label><input name="username" required autocomplete="off">
<label>Mật khẩu</label><input type="password" name="password" required><p class="mut">Sau khi gửi, admin cần chấp nhận trong vòng 30 phút.</p>
<button>Gửi yêu cầu</button> <a href="/login">Quay lại</a></form>{% endblock %}"""

T["password.html"] = r"""{% extends "base.html" %}{% block body %}<form method="post" class="card login"><h1>Đổi mật khẩu</h1>{{ csrf_field() }}
<label>Mật khẩu cũ</label><input type="password" name="old" required><label>Mật khẩu mới</label><input type="password" name="new" required><button>Lưu</button></form>{% endblock %}"""

T["macros.html"] = r"""{% macro paper(ex, mode, ans, det) %}{% set ns = namespace(sec=none, pas='') %}
{% for q in ex.questions %}{% set i = loop.index0 %}
{% if ex.sections and q.section != ns.sec %}{% set ns.sec = q.section %}<h2 class="sec">Phần {{ q.section }}{% for s in ex.sections if s.id == q.section %}{% if s.name %}: {{ s.name }}{% endif %}{% endfor %}</h2>{% endif %}
{% if q.passage and q.passage != ns.pas %}{% for p in ex.passages if p.id == q.passage %}<div class="passage md">{{ p.text }}</div>{% endfor %}{% endif %}
{% set ns.pas = q.passage or '' %}{% set given = (ans.get(i|string, '') if ans else '') %}
<div class="q{% if det %} {{ 'right' if det[i].ok else 'wrong' }}{% endif %}" id="q{{ i }}">
<div class="qh"><b>Câu {{ q.order }}.</b> <span class="mut">({{ q.points|g }} điểm)</span>{% if det %}<span class="res">{{ det[i].pts|g }}/{{ q.points|g }}</span>{% endif %}</div>
<div class="qc md">{{ q.content }}</div>
{% if q.type == 'tf' %}{% for o in q.options %}{% set j = loop.index0 %}{% set g = given[j] if given|length == 4 else '-' %}
<div class="tf{% if mode == 'review' %} {{ 'correct' if g == q.answer[j] else 'incorrect' }}{% endif %}"><div class="tft"><b>{{ 'abcd'[j] }})</b> <span class="md" data-inline="1">{{ o }}</span></div>
<div class="tfc">{% for v, t in [('Đ', 'Đúng'), ('S', 'Sai')] %}<label><input type="radio" name="q{{ i }}_{{ j }}" value="{{ v }}"{% if mode != 'take' %} disabled{% endif %}{% if (mode in ('take','review','myans') and g == v) or (mode == 'key' and q.answer[j] == v) %} checked{% endif %}> {{ t }}</label>{% endfor %}{% if mode == 'review' %}<b class="okc">Đáp án: {{ q.answer[j] }}</b>{% endif %}</div></div>
{% endfor %}{% if det %}<div class="mut">Đúng {{ det[i].n }}/4 ý</div>{% endif %}
{% elif q.type == 'mcq' %}{% for o in q.options %}{% set L = letters[loop.index0] %}
<label class="opt{% if mode in ('review','key') and q.answer == L %} correct{% elif mode == 'review' and given == L %} incorrect{% endif %}"><input type="radio" name="q{{ i }}" value="{{ L }}"{% if mode == 'take' %}{% if given == L %} checked{% endif %}{% else %} disabled{% if given == L and mode in ('review','myans') %} checked{% endif %}{% endif %}> <b>{{ L }}.</b> <span class="md" data-inline="1">{{ o }}</span></label>
{% endfor %}
{% else %}{% if mode == 'take' %}<input type="text" class="fillin" name="q{{ i }}" value="{{ given }}" autocomplete="off" placeholder="{{ hints[q.answer_type] }}">
{% elif mode == 'review' %}<div>Bài làm: <b>{{ given or '(bỏ trống)' }}</b></div><div>Đáp án: <b class="okc">{{ answer_text(q) }}</b></div>
{% elif mode == 'myans' %}<div>Bài làm: <b>{{ given or '(bỏ trống)' }}</b></div>
{% elif mode == 'key' %}<div>Đáp án: <b>{{ answer_text(q) }}</b></div>
{% else %}<div class="mut">Đáp án: ……………………………………………</div>{% endif %}{% endif %}
</div>{% endfor %}{% endmacro %}"""

T["home.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Bài thi của tôi</h1><div class="tabs"><a href="/home"{% if not archive %} class="on" aria-current="page"{% endif %}>Đang diễn ra ({{ n_active }})</a><a href="/home?tab=archive"{% if archive %} class="on" aria-current="page"{% endif %}>Lưu trữ ({{ n_archived }})</a></div><div class="card"><table>
<tr><th>Bài thi</th><th>Thời gian</th><th>Trạng thái</th><th>Điểm cao nhất</th><th></th></tr>
{% for it in items %}{% set e = it.e %}<tr><td><b>{{ e.title }}</b></td><td>{{ e.duration }} phút</td>
<td>{% if it.s.running %}<span class="tag g">Đang làm dở</span>{% elif e.closed %}<span class="tag r">Đã kết thúc</span>{% elif it.s.n %}<span class="tag">Đã nộp {{ it.s.n }} lần</span>{% else %}<span class="tag g">Chưa làm</span>{% endif %}</td>
<td>{{ it.s.best|g }}</td><td><a class="btn sm" href="/exam/{{ e.id }}">Mở</a></td></tr>
{% else %}<tr><td colspan="5" class="mut">{{ 'Chưa có bài thi nào đã kết thúc.' if archive else 'Hiện không có bài thi nào đang diễn ra.' }}</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["exam_detail.html"] = r"""{% extends "base.html" %}{% block body %}<h1>{{ e.title }}</h1><div class="card">
<p>Thời gian làm bài: <b>{{ e.duration }} phút</b> · {{ ex.questions|length }} câu · Tổng điểm: <b>{{ total|g }}</b> {% if e.closed %}<span class="tag r">Đã kết thúc</span>{% endif %}</p>
<div class="row">{% if running %}<a class="btn" href="/attempt/{{ running.id }}">Tiếp tục làm bài</a>
{% elif not e.closed %}<form method="post" action="/exam/{{ e.id }}/start">{{ csrf_field() }}<button>{{ 'Tham gia lại' if atts else 'Bắt đầu làm bài' }}</button></form>
{% else %}<span class="mut">Bài thi đã kết thúc, không thể tham gia thêm.</span>{% endif %}
{% if can_view %}<a class="btn s" href="/exam/{{ e.id }}/view">Xem đề bài</a>{% endif %}</div></div>
<div class="card"><h3>Các lần làm bài</h3><table><tr><th>Lần</th><th>Bắt đầu</th><th>Nộp</th><th>Điểm</th><th></th></tr>
{% for a in atts %}<tr><td>{{ loop.index }}</td><td>{{ a.started|dt }}</td><td>{% if a.submitted %}{{ a.submitted|dt }}{% else %}<span class="tag g">Đang làm</span>{% endif %}</td>
<td>{% if a.submitted %}{{ a.score|g }}/{{ a.maxscore|g }}{% endif %}</td><td>{% if a.submitted %}<a class="btn sm s" href="/attempt/{{ a.id }}">Xem lại bài làm</a>{% endif %}</td></tr>
{% else %}<tr><td colspan="5" class="mut">Bạn chưa làm bài này.</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["take.html"] = r"""{% extends "base.html" %}{% from "macros.html" import paper %}{% block body %}
<div class="stick"><b>{{ ex.title }}</b><span id="timer" class="timer">--:--</span><span id="saved" class="mut"></span>
<div class="qnav">{% set ns = namespace(sec=none) %}{% for q in ex.questions %}
{% if ex.sections and q.section != ns.sec %}{% if ns.sec is not none %}</div>{% endif %}{% set ns.sec = q.section %}<div class="qsec"><span class="qsl">Phần {{ q.section }}:</span>{% endif %}
<a href="#q{{ loop.index0 }}" data-i="{{ loop.index0 }}">{{ q.order }}</a>{% endfor %}{% if ex.sections %}</div>{% endif %}</div></div>
<form id="f" method="post" action="/attempt/{{ a.id }}/submit" class="card" autocomplete="off">{{ csrf_field() }}
{{ paper(ex, 'take', ans, none) }}<p><button type="submit">Nộp bài</button></p></form>
<div id="wait" role="alertdialog" aria-live="assertive" hidden><div class="card"><h3>Đang đợi phản hồi từ server…</h3>
<p id="waitmsg">Bài làm vẫn được giữ trên máy này. Không tải lại hoặc đóng trang.</p></div></div>
<style>#wait{position:fixed;inset:0;background:rgba(29,36,51,.6);z-index:20;display:flex;align-items:center;justify-content:center;padding:16px}#wait[hidden]{display:none}#wait .card{max-width:420px;text-align:center}</style>{% endblock %}
{% block js %}<script>const REMAIN={{ remain }},AID={{ a.id }};</script>{% raw %}<script>
const f=document.getElementById('f');let end=Date.now()+REMAIN*1000,submitting=false,leaving=false,tm=null;
const pad=n=>String(n).padStart(2,'0');
function tick(){const r=Math.max(0,Math.round((end-Date.now())/1000)),t=document.getElementById('timer');
t.textContent=pad(Math.floor(r/60))+':'+pad(r%60);if(r<=300)t.classList.add('warn');
if(r<=0&&!submitting)send(true);}
setInterval(tick,500);tick();
function collect(){const o={},tf={};new FormData(f).forEach((v,k)=>{const m=k.match(/^q(\d+)(?:_([0-3]))?$/);if(!m||String(v).trim()==='')return;
if(m[2]===undefined)o[m[1]]=String(v);else(tf[m[1]]=tf[m[1]]||['-','-','-','-'])[m[2]]=v});for(const i in tf)o[i]=tf[i].join('');return o}
function mark(){const o=collect();document.querySelectorAll('.qnav a').forEach(a=>{const i=a.dataset.i;a.classList.toggle('done',o[i]!==undefined&&!(f.querySelector('[name=q'+i+'_0]')&&o[i].includes('-')))})}
// fetch có giới hạn thời gian, để server treo cũng không làm trang đứng mãi
async function req(url,opt){const c=new AbortController(),k=setTimeout(()=>c.abort(),8000);
try{return await fetch(url,{...opt,signal:c.signal})}finally{clearTimeout(k)}}
async function save(){const s=document.getElementById('saved');try{const r=await req('/attempt/'+AID+'/save',{method:'POST',
headers:{'Content-Type':'application/json','X-CSRF':CSRF},body:JSON.stringify({answers:collect()})});
if(!r.ok){s.textContent='Không lưu được!';return r.status}
const j=await r.json();if(j.remain!==undefined)end=Date.now()+j.remain*1000;
s.textContent='Đã lưu '+new Date().toLocaleTimeString();return 200}catch(e){s.textContent='Mất kết nối, sẽ thử lại...';return 0}}
const wait=document.getElementById('wait'),sleep=ms=>new Promise(r=>setTimeout(r,ms));
function hold(on){wait.hidden=!on;f.inert=on}
// auto=true: trang tự nộp vì hết giờ
async function send(auto){submitting=true;clearTimeout(tm);
const slow=setTimeout(()=>hold(true),600);
for(;;){
 if(auto){const st=await save();
  if(st===0||st>=500){hold(true);await sleep(3000);continue}
  if(st===200&&end-Date.now()>1500){clearTimeout(slow);hold(false);submitting=false;return}} // server bù giờ: làm tiếp
 try{const r=await req('/attempt/'+AID+'/submit',{method:'POST',body:new URLSearchParams(new FormData(f))});
  if(r.ok&&new URL(r.url).pathname==='/attempt/'+AID){leaving=true;location.replace(r.url);return}
  if(r.status<500){document.getElementById('waitmsg').textContent='Server chưa nhận bài (có thể phiên đăng nhập đã hết). Giữ nguyên trang và báo giáo viên.';}
 }catch(e){}
 hold(true);await sleep(3000)}}
window.addEventListener('beforeunload',e=>{if(submitting&&!leaving){e.preventDefault();e.returnValue=''}});
f.addEventListener('input',()=>{mark();clearTimeout(tm);tm=setTimeout(save,700)});
f.addEventListener('change',()=>{mark();clearTimeout(tm);tm=setTimeout(save,300)});
f.addEventListener('submit',e=>{e.preventDefault();if(!submitting)send(false)});
setInterval(save,30000);mark();
</script>{% endraw %}{% endblock %}"""

T["review.html"] = r"""{% extends "base.html" %}{% from "macros.html" import paper %}{% block body %}
<div class="noprint row"><button onclick="window.print()">In bài làm</button>
{% if user.role=='admin' %}<a class="btn s" href="/admin/exam/{{ e.id }}/results">← Kết quả bài thi</a>{% else %}<a class="btn s" href="/exam/{{ e.id }}">← Bài thi</a>{% endif %}</div>
<div class="card"><h1>{{ ex.title }}</h1><p>Thí sinh: <b>{{ stu.name }}</b> ({{ stu.username }}) · Bắt đầu: {{ a.started|dt }} · Nộp: {{ a.submitted|dt if a.submitted else 'chưa nộp' }}</p>
{% if done %}<p style="font-size:18px">Điểm: <b>{{ a.score|g }} / {{ a.maxscore|g }}</b></p>{% else %}<p class="tag g">Đang làm bài (hiển thị bài làm đã lưu)</p>{% endif %}
{% if hide %}<p class="mut">Đáp án và kết quả từng câu hiện chưa được công khai.</p>{% endif %}
{{ paper(ex, 'myans' if hide else 'review', ans, det) }}</div>{% endblock %}"""

T["print_exam.html"] = r"""{% extends "base.html" %}{% from "macros.html" import paper %}{% block body %}
<div class="noprint row"><button onclick="window.print()">In đề</button>
{% if not student %}<a class="btn s" href="?key={{ '0' if key else '1' }}">{{ 'Bản không đáp án' if key else 'Bản có đáp án' }}</a><a class="btn s" href="/admin/exams">← Quay lại</a>{% else %}<a class="btn s" href="/exam/{{ e.id }}">← Quay lại</a>{% endif %}</div>
<div class="card"><h1 style="text-align:center">{{ ex.title }}</h1><p style="text-align:center">Thời gian: {{ ex.duration }} phút · Tổng điểm: {{ total|g }}</p>
{% if not student %}<p>Họ và tên: ……………………………………… Lớp: …………</p>{% endif %}
{{ paper(ex, 'key' if key else 'view', none, none) }}</div>{% endblock %}"""

T["a_exams.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Quản lý bài thi</h1>
<div class="tabs"><a href="/admin/exams"{% if not archive %} class="on" aria-current="page"{% endif %}>Đang diễn ra ({{ n_active }})</a><a href="/admin/exams?tab=archive"{% if archive %} class="on" aria-current="page"{% endif %}>Lưu trữ ({{ n_archived }})</a></div>
{% if not archive %}<div class="card"><div class="row"><a class="btn" href="/admin/exam/new">+ Tạo đề thủ công</a>
<form method="post" action="/admin/exam/upload" enctype="multipart/form-data" class="row">{{ csrf_field() }}<input type="file" name="file" accept=".js,.json,.txt" required><button class="s">Tải đề (file .js) lên</button></form>
<a class="btn s" href="/admin/exam/sample">⬇ Tải file mẫu (đưa cho AI chuyển đề)</a></div></div>{% endif %}
<div class="card"><table><tr><th>Bài thi</th><th>Chi tiết</th><th>Phạm vi</th><th>Trạng thái</th><th>Thao tác</th></tr>
{% for e in exams %}<tr><td><b>{{ e.title }}</b><br><span class="mut">#{{ e.id }}</span></td>
<td>{{ e.duration }} phút<br>{{ e.nq }} câu · {{ e.total|g }} điểm<br>{{ e.attempts }} lượt làm{% if e.running %} ({{ e.running }} đang thi){% endif %}</td>
<td>{% if e.public %}<span class="tag g">Công khai</span>{% endif %}{% for g_ in e.groups %}<span class="tag">{{ 'Lớp' if g_.kind=='class' else 'Kì thi' }}: {{ g_.name }}{{ ' (đã đóng)' if g_.closed }}</span>{% endfor %}{% if not e.public and not e.groups %}<span class="mut">Chưa gán</span>{% endif %}</td>
<td>{% if e.closed %}<span class="tag r">Đã kết thúc</span>{% else %}<span class="tag g">Đang mở</span>{% endif %}<br>{% if e.show %}<span class="tag g">Đáp án: hiện</span>{% else %}<span class="tag r">Đáp án: ẩn</span>{% endif %}</td>
<td><a class="btn sm s" href="/admin/exam/{{ e.id }}/assign">Gán</a> <a class="btn sm s" href="/admin/exam/{{ e.id }}/results">Kết quả</a>
<a class="btn sm s" href="/admin/exam/{{ e.id }}/edit">{{ 'Sửa đáp án' if e.attempts else 'Sửa' }}</a> <a class="btn sm s" href="/admin/exam/{{ e.id }}/print">In đề</a> <a class="btn sm s" href="/admin/exam/{{ e.id }}/download">Tải .js</a>
<form method="post" action="/admin/exam/{{ e.id }}/toggle" style="display:inline" onsubmit="return confirm('{{ 'Mở lại bài thi?' if e.closed else 'Kết thúc bài thi? Không ai vào thi mới được nữa (người đang thi vẫn làm tiếp). Bài sẽ chuyển vào Lưu trữ khi không còn ai đang thi.' }}')">{{ csrf_field() }}<button class="sm s">{{ 'Mở lại' if e.closed else 'Kết thúc thi' }}</button></form>
<form method="post" action="/admin/exam/{{ e.id }}/showkey" style="display:inline">{{ csrf_field() }}<button class="sm s" title="Học sinh {{ 'đang xem được' if e.show else 'đang không xem được' }} đáp án sau khi nộp">{{ 'Ẩn đáp án' if e.show else 'Hiện đáp án' }}</button></form>
<form method="post" action="/admin/exam/{{ e.id }}/delete" style="display:inline" onsubmit="return confirm('Xóa bài thi và toàn bộ bài làm?')">{{ csrf_field() }}<button class="sm d">Xóa</button></form></td></tr>
{% else %}<tr><td colspan="5" class="mut">{{ 'Chưa có bài thi nào đã kết thúc.' if archive else 'Không có bài thi nào đang diễn ra.' }}</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["a_assign.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Gán bài thi: {{ e.title }}</h1>
<form method="post" class="card">{{ csrf_field() }}<label><input type="checkbox" name="public" {{ 'checked' if e.public }}> <b>Công khai</b> (mọi học sinh đều thấy)</label>
<h3 style="margin-top:14px">Lớp</h3>{% for c in classes %}<label style="display:block"><input type="checkbox" name="gid" value="{{ c.id }}" {{ 'checked' if c.id in sel }}> {{ c.name }}{{ ' (đã đóng)' if c.closed }}</label>{% else %}<span class="mut">Chưa có lớp.</span>{% endfor %}
<h3 style="margin-top:14px">Kì thi</h3>{% for c in contests %}<label style="display:block"><input type="checkbox" name="gid" value="{{ c.id }}" {{ 'checked' if c.id in sel }}> {{ c.name }}{{ ' (đã đóng)' if c.closed }}</label>{% else %}<span class="mut">Chưa có kì thi.</span>{% endfor %}
<p><button>Lưu</button> <a class="btn s" href="/admin/exams">Hủy</a></p></form>{% endblock %}"""

T["a_results.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Kết quả: {{ e.title }}</h1>
<div class="card"><p>{{ items|length }} lượt làm · {{ nstu }} học sinh · Điểm TB (lần cao nhất mỗi HS): <b>{{ avg|g if avg is not none else '—' }}</b></p>
<div class="row"><a class="btn s" href="?csv=1">⬇ Xuất CSV</a><a class="btn s" href="/admin/exams">← Quay lại</a></div>
<table><tr><th>Học sinh</th><th>Lần</th><th>Bắt đầu</th><th>Nộp</th><th>Điểm</th><th></th></tr>
{% for a in items %}<tr><td>{{ a.name }} <span class="mut">({{ a.username }})</span></td><td>{{ a.n }}</td><td>{{ a.started|dt }}</td>
<td>{% if a.submitted %}{{ a.submitted|dt }}{% elif a.deadline < now %}<span class="mut">chờ chấm</span>{% else %}<span class="tag g">Đang thi</span>{% endif %}</td>
<td>{% if a.submitted %}{{ a.score|g }}/{{ a.maxscore|g }}{% endif %}</td>
<td><a class="btn sm s" href="/attempt/{{ a.id }}">Xem / In</a>
<form method="post" action="/admin/attempt/{{ a.id }}/delete" style="display:inline" onsubmit="return confirm('Xóa bài làm này?')">{{ csrf_field() }}<input type="hidden" name="back" value="/admin/exam/{{ e.id }}/results"><button class="sm d">Xóa</button></form></td></tr>
{% else %}<tr><td colspan="6" class="mut">Chưa có bài làm.</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["a_students.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Học sinh</h1>
{% if reqs %}<div class="card"><h3>Yêu cầu tạo tài khoản ({{ reqs|length }})</h3>
<form method="post" action="/admin/requests">{{ csrf_field() }}<table><tr><th></th><th>Họ tên</th><th>Tên đăng nhập</th><th>Còn lại</th></tr>
{% for r in reqs %}<tr><td><input type="checkbox" name="rid" value="{{ r.id }}"></td><td>{{ r.name }}</td><td>{{ r.username }}</td><td>~{{ r.left }} phút</td></tr>{% endfor %}</table>
<div class="row"><button name="act" value="accept">Chấp nhận đã chọn</button><button name="act" value="all" class="s">Chấp nhận tất cả</button><button name="act" value="reject" class="d">Từ chối đã chọn</button></div></form></div>{% endif %}
<div class="card"><h3>Thêm học sinh</h3><form method="post" action="/admin/students/add">{{ csrf_field() }}
<div class="row"><input name="name" placeholder="Họ tên"><input name="username" placeholder="Tên đăng nhập"><input name="password" placeholder="Mật khẩu"></div>
<p class="mut" style="margin:8px 0 4px">Hoặc thêm hàng loạt — mỗi dòng: <code>Họ tên, tên đăng nhập, mật khẩu</code></p><textarea name="bulk" placeholder="Nguyễn Văn A, hs01, 123456"></textarea><p><button>Thêm</button></p></form></div>
<div class="card"><div class="row"><h3 style="margin:0">Danh sách ({{ students|length }}) · <span id="onc">{{ stat.values()|selectattr('on')|list|length }}</span> online</h3><input id="flt" placeholder="Tìm..." oninput="flt()"></div>
<form id="bulkdel" method="post" action="/admin/students/delete" onsubmit="return confirm('Xóa các học sinh đã chọn (kể cả bài làm)?')">{{ csrf_field() }}</form>
<table id="tb"><tr><th></th><th>Họ tên</th><th>Tên đăng nhập</th><th>Trạng thái</th><th>Bài thi đang làm</th><th>Lớp / kì thi</th><th>Đổi mật khẩu</th><th></th></tr>
{% for s in students %}<tr data-s="{{ (s.name ~ ' ' ~ s.username)|lower }}"><td><input type="checkbox" form="bulkdel" name="uid" value="{{ s.id }}"></td><td>{{ s.name }}</td><td>{{ s.username }}</td>
{% set st = stat[s.id] %}<td class="st" data-uid="{{ s.id }}"><span class="tag {{ 'g' if st.on }}">{{ 'Online' if st.on else 'Offline' }}</span></td>
<td id="ex{{ s.id }}">{{ st.ex|join(', ') if st.ex else '-' }}</td>
<td>{% for n in gm.get(s.id, []) %}<span class="tag">{{ n }}</span>{% endfor %}</td>
<td><form method="post" action="/admin/student/{{ s.id }}/password" class="row" style="margin:0">{{ csrf_field() }}<input name="password" placeholder="Mật khẩu mới" style="width:130px"><button class="sm s">Đổi</button></form></td>
<td><a class="btn sm s" href="/admin/student/{{ s.id }}">Bài làm</a></td></tr>{% endfor %}</table>
<p><button form="bulkdel" class="d">Xóa các học sinh đã chọn</button></p></div>{% endblock %}
{% block js %}{% raw %}<script>function flt(){const v=document.getElementById('flt').value.toLowerCase();document.querySelectorAll('#tb tr[data-s]').forEach(r=>r.style.display=r.dataset.s.includes(v)?'':'none')}
async function poll(){try{const r=await fetch('/admin/api/status');const d=await r.json();let n=0;
document.querySelectorAll('td.st').forEach(td=>{const x=d[td.dataset.uid];if(!x)return;if(x.on)n++;td.textContent='';
const t=document.createElement('span');t.className='tag'+(x.on?' g':'');t.textContent=x.on?'Online':'Offline';td.appendChild(t);
const e=document.getElementById('ex'+td.dataset.uid);if(e)e.textContent=x.ex.length?x.ex.join(', '):'-'});
const o=document.getElementById('onc');if(o)o.textContent=n}catch(e){}}
setInterval(poll,10000);</script>{% endraw %}{% endblock %}"""

T["a_student.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Bài làm của {{ s.name }} <span class="mut">({{ s.username }})</span></h1>
<div class="card"><a class="btn s" href="/admin/students">← Quay lại</a><table><tr><th>Bài thi</th><th>Bắt đầu</th><th>Nộp</th><th>Điểm</th><th></th></tr>
{% for a in at %}<tr><td>{{ a.title }}</td><td>{{ a.started|dt }}</td><td>{% if a.submitted %}{{ a.submitted|dt }}{% elif a.deadline < now %}chờ chấm{% else %}đang thi{% endif %}</td>
<td>{% if a.submitted %}{{ a.score|g }}/{{ a.maxscore|g }}{% endif %}</td><td><a class="btn sm s" href="/attempt/{{ a.id }}">Xem / In</a></td></tr>
{% else %}<tr><td colspan="5" class="mut">Chưa có bài làm.</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["a_groups.html"] = r"""{% extends "base.html" %}{% block body %}<h1>{{ label }}</h1>
<div class="tabs"><a href="/admin/groups/{{ kind }}"{% if not archive %} class="on" aria-current="page"{% endif %}>Đang mở ({{ n_active }})</a><a href="/admin/groups/{{ kind }}?tab=archive"{% if archive %} class="on" aria-current="page"{% endif %}>Lưu trữ ({{ n_archived }})</a></div>
{% if not archive %}<form method="post" action="/admin/groups/{{ kind }}" class="card row">{{ csrf_field() }}<input name="name" placeholder="Tên {{ label|lower }} mới" required><button>Tạo</button></form>{% endif %}
<div class="card"><table><tr><th>Tên</th><th>Thành viên</th><th>Bài thi gán</th><th></th></tr>
{% for x in gs %}<tr><td><b>{{ x.name }}</b></td><td>{{ x.n }}</td><td>{{ x.ne }}</td><td><a class="btn sm" href="/admin/group/{{ x.id }}">Quản lý</a>
<form method="post" action="/admin/group/{{ x.id }}/toggle" style="display:inline" onsubmit="return confirm('{{ 'Mở lại ' ~ label|lower ~ ' này?' if x.closed else 'Đóng ' ~ label|lower ~ ' này? Học sinh sẽ không vào thi mới được các bài chỉ giao qua ' ~ label|lower ~ ' đã đóng.' }}')">{{ csrf_field() }}<button class="sm s">{{ 'Mở lại' if x.closed else 'Đóng ' ~ label|lower }}</button></form>
<form method="post" action="/admin/group/{{ x.id }}/delete" style="display:inline" onsubmit="return confirm('Xóa {{ label|lower }} này?')">{{ csrf_field() }}<button class="sm d">Xóa</button></form></td></tr>
{% else %}<tr><td colspan="4" class="mut">{{ 'Chưa đóng ' ~ label|lower ~ ' nào.' if archive else 'Chưa có.' }}</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["a_group.html"] = r"""{% extends "base.html" %}{% block body %}<h1>{{ label }}: {{ gp.name }}</h1>
<div class="card"><a class="btn s" href="/admin/groups/{{ gp.kind }}{{ '?tab=archive' if gp.closed }}">← Danh sách</a>{% if gp.closed %} <span class="tag r">Đã đóng</span>{% endif %}
{% if exams %}<p>Bài thi đã gán: {% for x in exams %}<span class="tag">{{ x.title }}</span>{% endfor %}</p>{% endif %}</div>
<div class="card"><h3>Thành viên ({{ members|length }})</h3>
<form id="rm" method="post" action="/admin/group/{{ gp.id }}/members">{{ csrf_field() }}<input type="hidden" name="act" value="remove"></form>
<table>{% for m in members %}<tr><td style="width:30px"><input type="checkbox" form="rm" name="uid" value="{{ m.id }}"></td><td>{{ m.name }}</td><td>{{ m.username }}</td></tr>{% else %}<tr><td class="mut">Chưa có thành viên.</td></tr>{% endfor %}</table>
<p><button form="rm" class="d">Xóa khỏi nhóm các HS đã chọn</button></p></div>
<div class="card"><h3>Thêm học sinh vào nhóm</h3>
<form method="post" action="/admin/group/{{ gp.id }}/members">{{ csrf_field() }}<input type="hidden" name="act" value="add">
<div class="row"><input id="flt" placeholder="Tìm học sinh..." oninput="flt()"><label><input type="checkbox" onchange="selall(this.checked)"> Chọn tất cả đang hiển thị</label></div>
<div style="max-height:300px;overflow:auto"><table id="tb">{% for u in others %}<tr data-s="{{ (u.name ~ ' ' ~ u.username)|lower }}"><td style="width:30px"><input type="checkbox" name="uid" value="{{ u.id }}"></td><td>{{ u.name }}</td><td>{{ u.username }}</td></tr>{% else %}<tr><td class="mut">Không còn học sinh nào để thêm.</td></tr>{% endfor %}</table></div>
<p><button>Thêm các HS đã chọn</button></p></form>
<hr><form method="post" action="/admin/group/{{ gp.id }}/members">{{ csrf_field() }}<input type="hidden" name="act" value="names">
<p class="mut" style="margin:4px 0">Hoặc dán danh sách tên đăng nhập (cách nhau bằng dấu cách, phẩy hoặc xuống dòng):</p><textarea name="names"></textarea><p><button class="s">Thêm theo danh sách</button></p></form>
<hr><div class="row"><form method="post" action="/admin/group/{{ gp.id }}/members" class="row">{{ csrf_field() }}<input type="hidden" name="act" value="import"><select name="src">{% for s in srcs %}<option value="{{ s.id }}">{{ 'Lớp' if s.kind=='class' else 'Kì thi' }}: {{ s.name }}</option>{% endfor %}</select><button class="s">Thêm toàn bộ thành viên từ nhóm này</button></form>
<form method="post" action="/admin/group/{{ gp.id }}/members" onsubmit="return confirm('Thêm TẤT CẢ học sinh vào nhóm?')">{{ csrf_field() }}<input type="hidden" name="act" value="all"><button class="s">Thêm tất cả học sinh</button></form></div></div>{% endblock %}
{% block js %}{% raw %}<script>function flt(){const v=document.getElementById('flt').value.toLowerCase();document.querySelectorAll('#tb tr[data-s]').forEach(r=>r.style.display=r.dataset.s.includes(v)?'':'none')}
function selall(c){document.querySelectorAll('#tb tr[data-s]').forEach(r=>{if(r.style.display!=='none')r.querySelector('input').checked=c})}</script>{% endraw %}{% endblock %}"""

T["a_admins.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Quản trị viên</h1>
<form method="post" class="card">{{ csrf_field() }}<h3>Thêm admin</h3><div class="row"><input name="name" placeholder="Họ tên"><input name="username" placeholder="Tên đăng nhập" required><input name="password" placeholder="Mật khẩu" required><button>Thêm</button></div></form>
<div class="card"><table><tr><th>Họ tên</th><th>Tên đăng nhập</th><th></th></tr>
{% for a in admins %}<tr><td>{{ a.name }}</td><td>{{ a.username }}</td><td>{% if a.id == user.id %}<span class="mut">(bạn)</span>{% else %}
<form method="post" action="/admin/admins/{{ a.id }}/delete" onsubmit="return confirm('Xóa admin này?')">{{ csrf_field() }}<button class="sm d">Xóa</button></form>{% endif %}</td></tr>{% endfor %}</table>
<p class="mut">Hệ thống luôn giữ tối thiểu 1 admin. Nhớ đổi mật khẩu mặc định của tài khoản admin gốc (admin/admin).</p></div>{% endblock %}"""

T["a_images.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Thư viện ảnh</h1>
<form method="post" action="/admin/images/upload" enctype="multipart/form-data" class="card row">{{ csrf_field() }}<input type="file" name="file" accept="image/*" multiple required><button>Tải ảnh lên</button>
<span class="mut">PNG, JPG, GIF, WEBP, SVG; tối đa 4MB/ảnh.</span></form>
<p class="mut">Dùng ảnh: bấm vào ô Markdown dưới ảnh để chép rồi dán vào nội dung câu hỏi. Muốn chỉnh cỡ ảnh, viết <code>&lt;img src="/img/ID" width="300"&gt;</code>. Trong trình soạn đề còn có thể dán thẳng ảnh bằng Ctrl+V.</p>
<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px">
{% for im in imgs %}<div class="card" style="margin:0"><a href="/img/{{ im.id }}" target="_blank"><img src="/img/{{ im.id }}" alt="" style="width:100%;height:120px;object-fit:contain;background:#f4f6fa"></a>
<div class="mut" style="font-size:12px">#{{ im.id }} {{ im.name }} · {{ (im.size / 1024)|round|int }} KB</div>
<input readonly value="![](/img/{{ im.id }})" style="width:100%;margin:4px 0" onclick="this.select();document.execCommand('copy')">
<form method="post" action="/admin/images/{{ im.id }}/delete" onsubmit="return confirm('Xóa ảnh? Câu hỏi đang dùng ảnh này sẽ mất hình.')">{{ csrf_field() }}<button class="sm d">Xóa</button></form></div>
{% else %}<p class="mut">Chưa có ảnh nào.</p>{% endfor %}</div>{% endblock %}"""

T["a_answers.html"] = r"""{% extends "base.html" %}{% block body %}<h1>Sửa đáp án: {{ e.title }}</h1>
<div class="card"><p>Bài thi đã có <b>{{ n }}</b> lượt làm{% if running %} ({{ running }} đang thi){% endif %}, nên <b>không sửa được nội dung đề</b>, chỉ sửa được <b>đáp án</b>. Sau khi lưu, điểm của tất cả bài đã nộp được chấm lại tự động; bài đang thi sẽ được chấm theo đáp án mới khi nộp.</p>
<div class="row"><button onclick="save()">Lưu đáp án &amp; chấm lại</button><a class="btn s" href="/admin/exams">Hủy</a></div></div>
{% set ns = namespace(sec=none) %}
{% for q in ex.questions %}{% set i = loop.index0 %}
{% if ex.sections and q.section != ns.sec %}{% set ns.sec = q.section %}<h2 class="sec">Phần {{ q.section }}{% for s in ex.sections if s.id == q.section %}{% if s.name %}: {{ s.name }}{% endif %}{% endfor %}</h2>{% endif %}
<div class="card q"><div><b>Câu {{ q.order }}.</b> <span class="mut">({{ q.points|g }} điểm)</span></div><div class="qc md">{{ q.content }}</div>
{% if q.type == 'tf' %}{% for o in q.options %}{% set j = loop.index0 %}<div class="tf"><div class="tft"><b>{{ 'abcd'[j] }})</b> <span class="md" data-inline="1">{{ o }}</span></div><div class="tfc">{% for v, t in [('Đ', 'Đúng'), ('S', 'Sai')] %}<label><input type="radio" name="a{{ i }}_{{ j }}" data-tf="{{ i }}" value="{{ v }}" {{ 'checked' if q.answer[j] == v }}> {{ t }}</label>{% endfor %}</div></div>{% endfor %}
<div class="row">Thang điểm:{% for x in q.scale %} đúng {{ loop.index }} ý <input type="number" step="any" min="0" style="width:75px" data-scale="{{ i }}" value="{{ x|g }}">{% endfor %}</div>
{% elif q.type == 'mcq' %}{% for o in q.options %}{% set L = letters[loop.index0] %}<label class="opt"><input type="radio" name="a{{ i }}" value="{{ L }}" {{ 'checked' if q.answer == L }}> <b>{{ L }}.</b> <span class="md" data-inline="1">{{ o }}</span></label>{% endfor %}
{% elif q.answer_type == 'text' %}<div class="mut">Các đáp án chấp nhận (mỗi dòng một đáp án):</div><textarea name="a{{ i }}">{{ q.answer|join('\n') }}</textarea>
{% else %}<div class="row">Đáp án ({{ 'số' if q.answer_type == 'number' else 'phân số a/b' }}): <input type="text" name="a{{ i }}" value="{{ q.answer }}"></div>{% endif %}</div>
{% endfor %}{% endblock %}
{% block js %}<script>const EID={{ e.id }},NQ={{ ex.questions|length }};</script>{% raw %}<script>
async function save(){const a={},sc={};
for(let i=0;i<NQ;i++){const inp=document.querySelectorAll('[data-scale="'+i+'"]');
if(inp.length){sc[i]=[...inp].map(x=>x.value);a[i]=[0,1,2,3].map(j=>(document.querySelector('input[name=a'+i+'_'+j+']:checked')||{}).value||'');continue}
const r=document.querySelector('input[type=radio][name=a'+i+']');
if(r){const c=document.querySelector('input[name=a'+i+']:checked');a[i]=c?c.value:''}
else{const t=document.querySelector('[name=a'+i+']');if(t)a[i]=t.value}}
const r=await fetch('/admin/api/exam/'+EID+'/answers',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF':CSRF},body:JSON.stringify({answers:a,scales:sc})});
const j=await r.json();if(j.ok)location='/admin/exam/'+EID+'/results';else alert(j.errors.join('\n'))}
</script>{% endraw %}{% endblock %}"""

T["a_editor.html"] = r"""{% extends "base.html" %}{% block body %}<h1>{{ 'Sửa bài thi' if eid else 'Tạo bài thi' }}</h1>
<p class="mut">Nội dung câu hỏi, phương án và đoạn văn hỗ trợ <b>Markdown</b> và công thức <b>MathJax</b>: <code>$x^2$</code> (trong dòng), <code>$$\frac{a}{b}$$</code> (riêng dòng).</p>
<div id="ed"></div><div class="row"><button onclick="save()">Lưu bài thi</button><a class="btn s" href="/admin/exams">Hủy</a></div>{% endblock %}
{% block js %}<script>const INIT={{ init|tojson }},EID={{ eid }};</script>{% raw %}<script>
const LET='ABCDEFGHIJKLMNOPQRSTUVWXYZ',S=INIT;
S.sections=S.sections||[];S.passages=S.passages||[];S.questions=S.questions||[];
S.questions.forEach(q=>{if(q.type!=='tf'&&Array.isArray(q.answer))q.answer=q.answer.join('\n');q.options=q.options||[];q.passage=q.passage||'';if(q.type==='fill'&&!q.answer_type)q.answer_type='number'});
const esc=s=>String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const nextOrder=sec=>{let m=0;S.questions.forEach(q=>{if(q.section==sec)m=Math.max(m,Number(q.order)||0)});return m+1};
async function upImg(file){const fd=new FormData();fd.append('file',file);const r=await fetch('/admin/api/image',{method:'POST',headers:{'X-CSRF':CSRF},body:fd});const j=await r.json();if(!j.ok){alert(j.error);return null}return j.url}
function insertAt(kind,i,text){const o=kind==='q'?S.questions[i]:S.passages[i],f=kind==='q'?'content':'text',ta=document.getElementById(kind+'t'+i);const pos=ta?ta.selectionStart:(o[f]||'').length;o[f]=(o[f]||'').slice(0,pos)+text+(o[f]||'').slice(pos);render()}
const imgFrom=e=>{const it=[...((e.clipboardData||{}).items||[])].find(x=>x.type.startsWith('image/'));return it?it.getAsFile():null};
async function pasteImg(e,kind,i){const f=imgFrom(e);if(!f)return;e.preventDefault();const u=await upImg(f);if(u)insertAt(kind,i,'\n![]('+u+')\n')}
async function pickImg(inp,kind,i){const f=inp.files[0];if(!f)return;const u=await upImg(f);if(u)insertAt(kind,i,'\n![]('+u+')\n')}
async function pasteOpt(e,i,j){const f=imgFrom(e);if(!f)return;e.preventDefault();const u=await upImg(f);if(u){S.questions[i].options[j]=(S.questions[i].options[j]||'')+' ![]('+u+')';render()}}
function preview(i){const el=document.getElementById('pv'+i),q=S.questions[i];el.innerHTML='<div class="md"></div>';
let t=q.content||'';if(q.type!=='fill')t+='\n\n'+q.options.map((o,j)=>'- **'+(q.type==='tf'?'abcd'[j]+')':LET[j]+'.')+'** '+o).join('\n');el.firstChild.textContent=t;renderMdAll(el)}
const imgBtn=(kind,i)=>`<div class="row"><label class="btn s sm">🖼 Chèn ảnh<input type="file" accept="image/*" hidden onchange="pickImg(this,'${kind}',${i})"></label><span class="mut">hoặc dán ảnh (Ctrl+V) vào ô nhập</span>${kind==='q'?` <button type="button" class="s sm" onclick="preview(${i})">Xem trước</button>`:''}</div>`;
function addQ(){const sec=S.sections.length?S.sections[S.sections.length-1].id:1;S.questions.push({section:sec,order:nextOrder(sec),type:'mcq',points:1,passage:'',content:'',options:['','','',''],answer:'A',answer_type:'number'});render()}
function delQ(i){if(confirm('Xóa câu này?')){S.questions.splice(i,1);render()}}
function mv(i,d){const j=i+d;if(j<0||j>=S.questions.length)return;[S.questions[i],S.questions[j]]=[S.questions[j],S.questions[i]];render()}
function chType(i,t){const q=S.questions[i];q.type=t;if(t==='tf'){q.options=[0,1,2,3].map(j=>q.options[j]||'');q.answer=['','','',''];q.scale=q.scale||[0.1,0.25,0.5,1]}else if(t==='mcq'){if(q.options.length<2)q.options=['','','',''];q.answer='A'}else{q.answer='';q.answer_type='number'}render()}
function addOpt(i){if(S.questions[i].options.length<26){S.questions[i].options.push('');render()}}
function delOpt(i,j){const q=S.questions[i];if(q.options.length<=2)return;q.options.splice(j,1);const k=LET.indexOf(q.answer);if(k===j)q.answer='';else if(k>j)q.answer=LET[k-1];render()}
function toggleSec(on){if(on){S.sections=[{id:1,name:''}];S.questions.forEach(q=>q.section=1)}else{if(S.sections.length>1&&!confirm('Gộp tất cả câu hỏi về một phần duy nhất?')){render();return}S.sections=[];S.questions.forEach(q=>q.section=1)}render()}
function addSec(){S.sections.push({id:S.sections.length+1,name:''});render()}
function delSec(i){if(!confirm('Xóa phần này và các câu hỏi trong phần?'))return;const id=S.sections[i].id;S.questions=S.questions.filter(q=>q.section!=id);S.questions.forEach(q=>{if(q.section>id)q.section--});S.sections.splice(i,1);S.sections.forEach((s,k)=>s.id=k+1);if(!S.sections.length)S.sections=[];render()}
function addPas(){let m=0;S.passages.forEach(p=>m=Math.max(m,Number(String(p.id).replace(/\D/g,''))||0));S.passages.push({id:'p'+(m+1),text:''});render()}
function delPas(i){const id=S.passages[i].id;S.questions.forEach(q=>{if(q.passage===id)q.passage=''});S.passages.splice(i,1);render()}
function qHtml(q,i){
let h=`<div class="card"><div class="row"><b>#${i+1}</b>`;
if(S.sections.length)h+=` Phần <select onchange="S.questions[${i}].section=Number(this.value)">`+S.sections.map(s=>`<option value="${s.id}" ${s.id==q.section?'selected':''}>${s.id}${s.name?': '+esc(s.name):''}</option>`).join('')+`</select>`;
h+=` Câu số <input type="number" style="width:70px" value="${esc(q.order)}" oninput="S.questions[${i}].order=this.value">`;
h+=` Loại <select onchange="chType(${i},this.value)"><option value="mcq" ${q.type=='mcq'?'selected':''}>Trắc nghiệm</option><option value="fill" ${q.type=='fill'?'selected':''}>Điền đáp án</option><option value="tf" ${q.type=='tf'?'selected':''}>Đúng/Sai (4 ý)</option></select>`;
if(q.type!=='tf')h+=` Điểm <input type="number" step="any" min="0" style="width:80px" value="${esc(q.points)}" oninput="S.questions[${i}].points=this.value">`;
if(S.passages.length)h+=` Đoạn văn <select onchange="S.questions[${i}].passage=this.value"><option value="">(không)</option>`+S.passages.map(p=>`<option value="${esc(p.id)}" ${p.id==q.passage?'selected':''}>${esc(p.id)}: ${esc(String(p.text||'').slice(0,25))}</option>`).join('')+`</select>`;
h+=` <span style="flex:1"></span><button type="button" class="s sm" onclick="mv(${i},-1)">↑</button><button type="button" class="s sm" onclick="mv(${i},1)">↓</button><button type="button" class="d sm" onclick="delQ(${i})">Xóa câu</button></div>`;
h+=`<textarea id="qt${i}" placeholder="Nội dung câu hỏi (Markdown, công thức $...$)" onpaste="pasteImg(event,'q',${i})" oninput="S.questions[${i}].content=this.value">${esc(q.content)}</textarea>`+imgBtn('q',i)+`<div id="pv${i}"></div>`;
if(q.type==='tf'){q.options.forEach((o,j)=>{h+=`<div class="row"><b>${'abcd'[j]})</b> <input type="text" style="flex:1" placeholder="Nhận định" value="${esc(o)}" onpaste="pasteOpt(event,${i},${j})" oninput="S.questions[${i}].options[${j}]=this.value"> <select onchange="S.questions[${i}].answer[${j}]=this.value">`+[['','— chọn —'],['Đ','Đúng'],['S','Sai']].map(x=>`<option value="${x[0]}" ${q.answer[j]===x[0]?'selected':''}>${x[1]}</option>`).join('')+`</select></div>`});
h+=`<div class="row">Thang điểm:`+q.scale.map((v,k)=>` đúng ${k+1} ý <input type="number" step="any" min="0" style="width:75px" value="${esc(v)}" oninput="S.questions[${i}].scale[${k}]=this.value">`).join('')+`</div>`}
else if(q.type==='mcq'){q.options.forEach((o,j)=>{h+=`<div class="row"><input type="radio" name="a${i}" ${q.answer===LET[j]?'checked':''} onchange="S.questions[${i}].answer='${LET[j]}'" title="Đáp án đúng"> <b>${LET[j]}.</b> <input type="text" style="flex:1" value="${esc(o)}" onpaste="pasteOpt(event,${i},${j})" oninput="S.questions[${i}].options[${j}]=this.value"> <button type="button" class="s sm" onclick="delOpt(${i},${j})">✕</button></div>`});
h+=`<button type="button" class="s sm" onclick="addOpt(${i})">+ Phương án</button> <span class="mut">Chọn nút tròn cạnh đáp án đúng.</span>`}
else{h+=`<div class="row">Kiểu đáp án <select onchange="S.questions[${i}].answer_type=this.value;render()">`+[['number','Số (nguyên / thập phân)'],['fraction','Phân số a/b'],['text','Chữ']].map(x=>`<option value="${x[0]}" ${q.answer_type==x[0]?'selected':''}>${x[1]}</option>`).join('')+`</select></div>`;
h+=q.answer_type==='text'?`<textarea placeholder="Các đáp án được chấp nhận, mỗi dòng một đáp án" oninput="S.questions[${i}].answer=this.value">${esc(q.answer)}</textarea>`:`<input type="text" placeholder="Đáp án đúng" value="${esc(q.answer)}" oninput="S.questions[${i}].answer=this.value">`}
return h+'</div>'}
function render(){let h=`<div class="card"><div class="row"><label>Tên bài thi</label><input style="flex:1;min-width:240px" value="${esc(S.title)}" oninput="S.title=this.value"><label>Thời gian (phút)</label><input type="number" min="1" style="width:90px" value="${esc(S.duration)}" oninput="S.duration=this.value"></div></div>`;
h+=`<div class="card"><h3>Phần</h3><label><input type="checkbox" ${S.sections.length?'checked':''} onchange="toggleSec(this.checked)"> Đề có nhiều phần</label>`;
S.sections.forEach((s,i)=>{h+=`<div class="row"><b>Phần ${s.id}:</b> <input style="flex:1" placeholder="Tên phần" value="${esc(s.name)}" oninput="S.sections[${i}].name=this.value"><button type="button" class="d sm" onclick="delSec(${i})">Xóa</button></div>`});
if(S.sections.length)h+=`<button type="button" class="s sm" onclick="addSec()">+ Thêm phần</button>`;h+=`</div>`;
h+=`<div class="card"><h3>Đoạn văn dùng chung (không bắt buộc)</h3>`;
S.passages.forEach((p,i)=>{h+=`<div class="row" style="align-items:flex-start"><b>${esc(p.id)}</b><div style="flex:1"><textarea id="pt${i}" onpaste="pasteImg(event,'p',${i})" oninput="S.passages[${i}].text=this.value">${esc(p.text)}</textarea>${imgBtn('p',i)}</div><button type="button" class="d sm" onclick="delPas(${i})">Xóa</button></div>`});
h+=`<button type="button" class="s sm" onclick="addPas()">+ Thêm đoạn văn</button></div><h3>Câu hỏi (${S.questions.length})</h3>`;
S.questions.forEach((q,i)=>h+=qHtml(q,i));h+=`<button type="button" class="s" onclick="addQ()">+ Thêm câu hỏi</button>`;
document.getElementById('ed').innerHTML=h}
async function save(){
const qs=S.questions.map(q=>{const o={section:S.sections.length?Number(q.section):1,order:Number(q.order),type:q.type,points:Number(q.points),content:q.content};
if(q.passage)o.passage=q.passage;
if(q.type==='tf'){o.options=q.options;o.answer=q.answer;o.scale=q.scale;delete o.points}else if(q.type==='mcq'){o.options=q.options;o.answer=q.answer}else{o.answer_type=q.answer_type;o.answer=q.answer_type==='text'?String(q.answer).split('\n').map(s=>s.trim()).filter(Boolean):String(q.answer).trim()}return o});
const exam={title:S.title,duration:Number(S.duration),sections:S.sections,passages:S.passages,questions:qs};
const r=await fetch('/admin/api/exam',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF':CSRF},body:JSON.stringify({id:EID,exam})});
const j=await r.json();if(j.ok)location='/admin/exams';else alert(j.errors.join('\n'))}
if(!S.questions.length)addQ();else render();
</script>{% endraw %}{% endblock %}"""

app.jinja_env.loader = DictLoader(T)
app.jinja_env.globals.update(letters=LET, hints=HINTS, answer_text=answer_text)

init_db()

if __name__ == "__main__":
    import socket
    try:  # lấy IP LAN của máy (không gửi gói tin thật)
        _s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        _s.connect(("10.255.255.255", 1))
        ip = _s.getsockname()[0]
        _s.close()
    except Exception:
        ip = "<IP>"
    resume_after_downtime()
    threading.Thread(target=heartbeat, daemon=True).start()
    print("Web thi online đang chạy:")
    print("* Admin:   http://0.0.0.0:%d" % PORT)
    print("* Student: http://%s:%d" % (ip, PORT), flush=True)
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=PORT, threads=16)
    except ImportError:
        app.run(host="0.0.0.0", port=PORT, threaded=True)