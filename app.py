#!/usr/bin/env python3
"""سريع SAREE — موقع توصيل مستقل، Python بالمكتبة القياسية فقط.

التشغيل:  python3 app.py
البيئة:   PORT (افتراضي 8000) ، OWNER_PASSWORD (كلمة مرور المالك)
          SAREE_DB (مسار قاعدة البيانات، افتراضي saree.db بجانب الملف)
"""
import hashlib
import hmac
import html
import json
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parent
DB_PATH = os.environ.get("SAREE_DB", str(BASE / "saree.db"))
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "saree123")
PORT = int(os.environ.get("PORT", "8000"))
SESSIONS = set()  # رموز جلسة المالك (في الذاكرة)

SEED = [
    ("شاورما النار", "شاورما ومشويات", "الرياض", 25, [
        ("شاورما دجاج", "ثومية ومخلل وبطاطس", 18),
        ("شاورما لحم", "طحينة وبقدونس وبصل", 22),
        ("بطاطس بالجبن", "جبن شيدر ذائب", 15),
        ("عصير برتقال طازج", "برتقال طبيعي 100%", 14),
    ]),
    ("برجر النار", "برجر وبطاطس", "الرياض", 30, [
        ("برجر لحم كلاسيك", "جبن وخس وطماطم وصوص خاص", 28),
        ("برجر دجاج مقرمش", "دجاج مقرمش وصوص حار", 24),
        ("ميلك شيك فانيلا", "آيس كريم فانيلا وحليب طازج", 18),
    ]),
    ("بيتزا روما", "بيتزا إيطالية", "جدة", 35, [
        ("بيتزا مارغريتا", "طماطم وموزاريلا وريحان", 32),
        ("بيتزا بيبروني", "بيبروني وموزاريلا", 42),
        ("تيراميسو", "حلوى إيطالية بالقهوة", 20),
    ]),
    ("مندي الأصالة", "مندي ومشويات", "الرياض", 40, [
        ("مندي لحم", "أرز بسمتي ولحم مدخن", 55),
        ("مندي دجاج", "نصف دجاجة وأرز متبل", 38),
        ("كنافة نابلسية", "جبن عكاوي وقطر", 16),
    ]),
]


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS restaurants(
            id INTEGER PRIMARY KEY, name TEXT, category TEXT, city TEXT, minutes INTEGER);
        CREATE TABLE IF NOT EXISTS menu_items(
            id INTEGER PRIMARY KEY, restaurant_id INTEGER, name TEXT, description TEXT, price REAL);
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, customer_name TEXT, phone TEXT,
            address TEXT, items_json TEXT, total REAL, status TEXT DEFAULT 'pending',
            created_at TEXT);
        """
    )
    if conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0] == 0:
        for name, category, city, minutes, items in SEED:
            cur = conn.execute(
                "INSERT INTO restaurants(name,category,city,minutes) VALUES(?,?,?,?)",
                (name, category, city, minutes),
            )
            conn.executemany(
                "INSERT INTO menu_items(restaurant_id,name,description,price) VALUES(?,?,?,?)",
                [(cur.lastrowid, n, d, p) for n, d, p in items],
            )
    conn.commit()
    conn.close()


CSS = """
*{box-sizing:border-box}body{margin:0;font-family:system-ui,'Segoe UI',Tahoma,sans-serif;background:#fff8f1;color:#141414}
header{background:#141414;color:#fff;padding:18px 20px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}
.logo{font-size:28px;font-weight:900}.logo b{color:#ff7a00}.tag{color:#ffb066;font-size:14px}
header a{color:#fff;background:#ff7a00;padding:9px 16px;border-radius:999px;text-decoration:none;font-weight:700}
.hero{background:#141414;color:#fff;padding:28px 20px}.hero h1{margin:0 0 8px;font-size:34px}.hero h1 span{color:#ff7a00}
main{max-width:1000px;margin:auto;padding:20px}
.card{background:#fff;border:1px solid #f3ddc8;border-radius:18px;padding:18px;margin:0 0 18px;box-shadow:0 4px 18px rgba(0,0,0,.05)}
.card h2{margin:0 0 4px}.muted{color:#777;font-size:14px}
.item{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 0;border-top:1px solid #f6e8da}
.price{color:#ff7a00;font-weight:900;white-space:nowrap}
button{background:#ff7a00;color:#fff;border:0;border-radius:999px;padding:10px 18px;font-weight:800;cursor:pointer;font-size:15px}
button.dark{background:#141414}button.grey{background:#888}
input,textarea{width:100%;padding:12px;border:1px solid #ddd;border-radius:12px;margin:6px 0 12px;font-size:16px}
.badge{display:inline-block;padding:3px 12px;border-radius:999px;background:#ffe8d2;color:#b35400;font-weight:700;font-size:13px}
.badge.accepted{background:#d9f5df;color:#137333}.badge.rejected{background:#fde0e0;color:#b3261e}
#msg{font-weight:800;color:#137333;min-height:24px}
table{width:100%;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #eee;text-align:right;vertical-align:top}
"""

JS = """
const cart={};
function add(id){const m=MENU[id];if(!m)return;cart[id]=cart[id]||{name:m.name,price:m.price,qty:0};cart[id].qty++;render();}
function render(){let t=0,h='';for(const id in cart){const i=cart[id];t+=i.price*i.qty;
h+=`<div class="item"><span>${i.name} × ${i.qty}</span><span class="price">${i.price*i.qty} ر.س</span></div>`;}
document.getElementById('cart').innerHTML=h||'<p class="muted">السلة فارغة، ضيف وجبة.</p>';
document.getElementById('total').textContent=t+' ر.س';}
async function checkout(){const msg=document.getElementById('msg');
const items=Object.entries(cart).map(([id,i])=>({id:+id,qty:i.qty}));
if(!items.length){msg.textContent='السلة فارغة';return;}
const body={name:document.getElementById('name').value,phone:document.getElementById('phone').value,
address:document.getElementById('address').value,items};
const r=await fetch('/api/order',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
const d=await r.json();
if(r.ok){msg.textContent='تم استلام طلبك! رقم الطلب '+d.code+' — بانتظار قبول المالك.';
for(const k in cart)delete cart[k];render();}
else msg.textContent=d.error||'صار خطأ، حاول مرة ثانية';}
render();
"""


def page(title, body):
    return f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>{CSS}</style></head><body>
<header><div><div class="logo">سريع <b>SAREE</b></div><div class="tag">طلبك يوصل بسرعة</div></div>
<a href="/owner">دخول المالك</a></header>{body}</body></html>""".encode("utf-8")


def home_page():
    conn = db()
    menu = {str(it["id"]): {"name": it["name"], "price": it["price"]}
            for it in conn.execute("SELECT * FROM menu_items ORDER BY id")}
    restaurants = conn.execute("SELECT * FROM restaurants ORDER BY id").fetchall()
    parts = ['<section class="hero"><h1>جوعان؟ طلبك يوصل <span>بسرعة</span></h1>'
             '<p>اختر مطعمًا ووجبة، واطلب. العميل يطلب فقط، والمالك يقبل الطلب.</p></section><main>']
    for r in restaurants:
        parts.append(f'<section class="card"><h2>{html.escape(r["name"])}</h2>'
                     f'<div class="muted">{html.escape(r["category"])} · {html.escape(r["city"])} · {r["minutes"]} دقيقة</div>')
        for it in conn.execute("SELECT * FROM menu_items WHERE restaurant_id=?", (r["id"],)):
            parts.append(
                f'<div class="item"><div><b>{html.escape(it["name"])}</b>'
                f'<div class="muted">{html.escape(it["description"])}</div></div>'
                f'<div><span class="price">{it["price"]:g} ر.س</span> '
                f'<button type="button" onclick="add({it["id"]})">أضف</button></div></div>')
        parts.append("</section>")
    conn.close()
    parts.append("""<section class="card"><h2>سلتك</h2><div id="cart"></div>
<div class="item"><b>الإجمالي</b><span class="price" id="total">0 ر.س</span></div>
<label>الاسم<input id="name" autocomplete="name"></label>
<label>رقم الجوال<input id="phone" inputmode="tel" autocomplete="tel"></label>
<label>العنوان<textarea id="address" rows="2"></textarea></label>
<button type="button" onclick="checkout()">إرسال الطلب</button><p id="msg"></p></section></main>
<script>const MENU=""" + json.dumps(menu, ensure_ascii=False).replace("<", "\\u003c") + ";" + JS + "</script>")
    return page("سريع SAREE", "".join(parts))


def owner_login_page(error=""):
    err = f'<p style="color:#b3261e;font-weight:800">{html.escape(error)}</p>' if error else ""
    return page("دخول المالك", f"""<main><section class="card"><h2>دخول المالك</h2>{err}
<form method="post" action="/owner/login">
<label>كلمة المرور<input type="password" name="password" required></label>
<button>دخول</button></form></section></main>""")


def owner_dashboard():
    conn = db()
    orders = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    conn.close()
    labels = {"pending": "بانتظار القبول", "accepted": "مقبول", "rejected": "مرفوض"}
    rows = []
    for o in orders:
        items = "<br>".join(
            f'{html.escape(i["name"])} × {i["qty"]}' for i in json.loads(o["items_json"]))
        actions = ""
        if o["status"] == "pending":
            actions = (f'<form method="post" action="/owner/order/{o["id"]}/accept" style="display:inline">'
                       f'<button>قبول</button></form> '
                       f'<form method="post" action="/owner/order/{o["id"]}/reject" style="display:inline">'
                       f'<button class="grey">رفض</button></form>')
        rows.append(
            f'<tr><td><b>{html.escape(o["code"])}</b><br><span class="muted">{html.escape(o["created_at"])}</span></td>'
            f'<td>{html.escape(o["customer_name"])}<br>{html.escape(o["phone"])}<br>{html.escape(o["address"])}</td>'
            f'<td>{items}</td><td class="price">{o["total"]:g} ر.س</td>'
            f'<td><span class="badge {o["status"]}">{labels.get(o["status"], o["status"])}</span><br><br>{actions}</td></tr>')
    body = f"""<main><section class="card"><h2>طلبات العملاء</h2>
<p class="muted">أنت المالك: اقبل أو ارفض كل طلب بنفسك.</p>
<table><tr><th>الطلب</th><th>العميل</th><th>الأصناف</th><th>الإجمالي</th><th>الحالة</th></tr>
{''.join(rows) or '<tr><td colspan="5">لا توجد طلبات بعد.</td></tr>'}</table>
<p><a href="/owner/logout">تسجيل الخروج</a> · <a href="/">صفحة العميل</a></p></section></main>"""
    return page("لوحة المالك — سريع", body)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_bytes(self, data, status=200, content_type="text/html; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, location, headers=None):
        self.send_bytes(b"", 303, headers={"Location": location, **(headers or {})})

    def is_owner(self):
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        token = jar.get("saree_owner")
        return bool(token and token.value in SESSIONS)

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self.send_bytes(home_page())
        elif path == "/health":
            self.send_bytes(b'{"ok":true}', content_type="application/json")
        elif path == "/owner":
            self.send_bytes(owner_dashboard() if self.is_owner() else owner_login_page())
        elif path == "/owner/logout":
            jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            if jar.get("saree_owner"):
                SESSIONS.discard(jar["saree_owner"].value)
            self.redirect("/owner", {"Set-Cookie": "saree_owner=; Path=/; Max-Age=0; HttpOnly"})
        else:
            self.send_bytes(page("غير موجود", "<main><section class='card'>الصفحة غير موجودة.</section></main>"), 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/order":
            self.create_order()
        elif path == "/owner/login":
            form = parse_qs(self.read_body().decode("utf-8"))
            password = form.get("password", [""])[0]
            if hmac.compare_digest(
                    hashlib.sha256(password.encode()).hexdigest(),
                    hashlib.sha256(OWNER_PASSWORD.encode()).hexdigest()):
                token = secrets.token_urlsafe(32)
                SESSIONS.add(token)
                self.redirect("/owner", {"Set-Cookie": f"saree_owner={token}; Path=/; HttpOnly; SameSite=Lax"})
            else:
                self.send_bytes(owner_login_page("كلمة المرور غلط."), 401)
        elif path.startswith("/owner/order/"):
            if not self.is_owner():
                self.redirect("/owner")
                return
            parts = path.strip("/").split("/")  # owner/order/<id>/<action>
            try:
                order_id, action = int(parts[2]), parts[3]
            except (IndexError, ValueError):
                self.send_bytes(b"bad request", 400)
                return
            status = {"accept": "accepted", "reject": "rejected"}.get(action)
            if not status:
                self.send_bytes(b"bad request", 400)
                return
            conn = db()
            conn.execute("UPDATE orders SET status=? WHERE id=? AND status='pending'", (status, order_id))
            conn.commit()
            conn.close()
            self.redirect("/owner")
        else:
            self.send_bytes(b"not found", 404)

    def create_order(self):
        try:
            data = json.loads(self.read_body() or b"{}")
        except json.JSONDecodeError:
            data = {}
        name = str(data.get("name", "")).strip()
        phone = str(data.get("phone", "")).strip()
        address = str(data.get("address", "")).strip()
        raw_items = data.get("items") or []
        if not (name and phone and address and raw_items):
            self.send_bytes(json.dumps({"error": "عبّ الاسم والجوال والعنوان واختر وجبة."},
                                       ensure_ascii=False).encode(), 400, "application/json; charset=utf-8")
            return
        conn = db()
        items, total = [], 0.0
        for entry in raw_items:
            try:
                item_id, qty = int(entry["id"]), max(1, min(50, int(entry["qty"])))
            except (KeyError, TypeError, ValueError):
                continue
            row = conn.execute("SELECT * FROM menu_items WHERE id=?", (item_id,)).fetchone()
            if row:
                items.append({"id": item_id, "name": row["name"], "price": row["price"], "qty": qty})
                total += row["price"] * qty  # السعر من قاعدة البيانات، لا من العميل
        if not items:
            conn.close()
            self.send_bytes(json.dumps({"error": "الأصناف غير صالحة."}, ensure_ascii=False).encode(),
                            400, "application/json; charset=utf-8")
            return
        code = "SR-" + secrets.token_hex(3).upper()
        conn.execute(
            "INSERT INTO orders(code,customer_name,phone,address,items_json,total,created_at) VALUES(?,?,?,?,?,?,?)",
            (code, name, phone, address, json.dumps(items, ensure_ascii=False), total,
             datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")))
        conn.commit()
        conn.close()
        self.send_bytes(json.dumps({"ok": True, "code": code, "total": total}).encode(),
                        201, "application/json; charset=utf-8")


if __name__ == "__main__":
    init_db()
    if OWNER_PASSWORD == "saree123":
        print("تنبيه: كلمة مرور المالك الافتراضية saree123 — غيّرها بمتغير OWNER_PASSWORD قبل النشر.")
    print(f"سريع SAREE يعمل على المنفذ {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
