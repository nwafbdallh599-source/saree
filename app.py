#!/usr/bin/env python3
"""سريع SAREE — موقع توصيل مستقل، Python بالمكتبة القياسية فقط.

التشغيل:  python3 app.py
البيئة:   PORT (افتراضي 8000) ، OWNER_PASSWORD (كلمة مرور المالك)
          SAREE_DB (مسار قاعدة البيانات، افتراضي saree.db بجانب الملف)

العميل يطلب فقط: بحث وتصنيفات وإضافات وكوبونات ومفضلة وتقييم ونقاط
ووضع ليلي ودفع عند الاستلام وتتبع طلب. قبول الطلب عند المالك وحده من /owner.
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
from urllib.parse import parse_qs, unquote, urlparse

BASE = Path(__file__).resolve().parent
DB_PATH = os.environ.get("SAREE_DB", str(BASE / "saree.db"))
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "saree123")
PORT = int(os.environ.get("PORT", "8000"))
SESSIONS = set()  # رموز جلسة المالك (في الذاكرة)
DELIVERY_FEE = 15.0
FREE_DELIVERY_OVER = 100.0

# إضافات لكل نوع صنف — الخادم يتحقق منها، فلا ثومية على العصير أبدًا
EXTRAS = {
    "juice": [("حجم كبير", 5), ("نعناع إضافي", 2), ("ثلج إضافي", 0), ("سكر أقل", 0), ("بدون سكر", 0)],
    "shake": [("حجم كبير", 6), ("كريمة مخفوقة", 4), ("صوص كراميل", 3), ("سكر أقل", 0)],
    "dessert": [("آيس كريم", 6), ("صوص شوكولاتة", 3), ("مكسرات", 5)],
    "coffee": [("حجم كبير", 4), ("شوت إسبريسو إضافي", 5), ("حليب إضافي", 2), ("سكر أقل", 0)],
    "bakery": [("جبن", 3), ("عسل", 3), ("تسخين", 0)],
    "shawarma": [("ثومية إضافية", 2), ("جبن إضافي", 3), ("بطاطس إضافي", 5), ("صوص حار", 1), ("مخلل إضافي", 2)],
    "burger": [("جبن إضافي", 3), ("بطاطس كبير", 6), ("صوص حار", 1), ("بيض", 3)],
    "pizza": [("جبن إضافي", 8), ("أطراف محشية بالجبن", 10), ("خضار إضافية", 5), ("صوص حار", 1)],
    "pasta": [("جبن بارميزان", 6), ("دجاج إضافي", 10), ("صوص حار", 1)],
    "rice": [("رز إضافي", 8), ("قطعة إضافية", 15), ("دقوس", 2), ("لبن", 3)],
    "salad": [("جبن فيتا", 5), ("صوص إضافي", 2)],
    "sushi": [("قطعتان إضافيتان", 12), ("صويا إضافية", 1), ("واسابي", 1), ("زنجبيل مخلل", 2)],
    "soup": [("بيض", 4), ("نودلز إضافية", 5), ("صوص حار", 1)],
    "noodles": [("دجاج إضافي", 10), ("خضار إضافية", 4), ("صوص حار", 1)],
    "sides": [("جبن إضافي", 3), ("صوص حار", 1), ("حجم كبير", 5)],
}

# كوبونات: نسبة خصم، حد أقصى للخصم، حد أدنى للطلب، توصيل مجاني؟
COUPONS = {
    "WELCOME10": {"pct": 10, "max": 20, "min": 50, "free_delivery": False, "label": "خصم 10% حتى 20 ر.س"},
    "SAREE15": {"pct": 15, "max": 30, "min": 100, "free_delivery": False, "label": "خصم 15% حتى 30 ر.س"},
    "FREEDEL": {"pct": 0, "max": 0, "min": 60, "free_delivery": True, "label": "توصيل مجاني"},
}

# 6 مطاعم × 5 أصناف = 30 صنفًا: (المطعم، التصنيف، المدينة، دقائق، تقييم بداية، الأصناف)
# الصنف: (الاسم، الوصف، السعر، النوع للإضافات)
SEED = [
    ("شاورما النار", "شاورما", "الرياض", 25, 4.8, [
        ("شاورما دجاج", "ثومية ومخلل وبطاطس", 18, "shawarma"),
        ("شاورما لحم", "طحينة وبقدونس وبصل", 22, "shawarma"),
        ("صحن شاورما دجاج", "شرائح دجاج وبطاطس وثومية وخبز", 35, "shawarma"),
        ("بطاطس بالجبن", "جبن شيدر ذائب", 15, "sides"),
        ("عصير برتقال طازج", "برتقال طبيعي 100%", 14, "juice"),
    ]),
    ("برجر النار", "برجر", "الرياض", 30, 4.7, [
        ("برجر لحم كلاسيك", "جبن وخس وطماطم وصوص خاص", 28, "burger"),
        ("برجر دجاج مقرمش", "دجاج مقرمش وصوص حار", 24, "burger"),
        ("برجر دبل", "قطعتا لحم وجبن مضاعف", 36, "burger"),
        ("بطاطس مقلية", "ذهبية ومقرمشة", 12, "sides"),
        ("ميلك شيك فانيلا", "آيس كريم فانيلا وحليب طازج", 18, "shake"),
    ]),
    ("بيتزا روما", "بيتزا", "جدة", 35, 4.6, [
        ("بيتزا مارغريتا", "طماطم وموزاريلا وريحان", 32, "pizza"),
        ("بيتزا بيبروني", "بيبروني وموزاريلا", 42, "pizza"),
        ("بيتزا خضار", "فلفل وزيتون وفطر وبصل", 36, "pizza"),
        ("باستا ألفريدو", "صوص كريمي ودجاج وبارميزان", 34, "pasta"),
        ("تيراميسو", "حلوى إيطالية بالقهوة", 20, "dessert"),
    ]),
    ("مندي الأصالة", "مندي ومشويات", "الرياض", 40, 4.9, [
        ("مندي لحم", "أرز بسمتي ولحم مدخن", 55, "rice"),
        ("مندي دجاج", "نصف دجاجة وأرز متبل", 38, "rice"),
        ("مضغوط دجاج", "أرز مضغوط بدجاج متبل", 36, "rice"),
        ("سلطة خضراء", "خضار طازجة وصوص ليمون", 10, "salad"),
        ("كنافة نابلسية", "جبن عكاوي وقطر", 16, "dessert"),
    ]),
    ("سوشي طوكيو", "آسيوي", "الرياض", 35, 4.7, [
        ("سوشي سلمون", "8 قطع سلمون طازج", 48, "sushi"),
        ("رامن دجاج", "مرق غني ونودلز ودجاج", 32, "soup"),
        ("نودلز خضار", "نودلز مقلية بخضار وصويا", 26, "noodles"),
        ("سبرينغ رول", "لفائف مقرمشة بالخضار", 18, "sides"),
        ("عصير ليمون بالنعناع", "ليمون طازج ونعناع", 13, "juice"),
    ]),
    ("قهوة وحلا", "قهوة وحلويات", "الدمام", 20, 4.8, [
        ("لاتيه", "إسبريسو وحليب مبخر", 16, "coffee"),
        ("كابتشينو", "رغوة حليب غنية", 15, "coffee"),
        ("قهوة عربية", "قهوة عربية بالهيل ودلة صغيرة", 12, "coffee"),
        ("تشيز كيك", "تشيز كيك بصوص الفراولة", 22, "dessert"),
        ("كروسان جبن", "كروسان زبدة محشو جبن", 10, "bakery"),
    ]),
]

STATUS_LABELS = {
    "pending": "بانتظار قبول المالك",
    "accepted": "مقبول — جارٍ التجهيز",
    "preparing": "يُجهَّز الآن",
    "on_way": "المندوب في الطريق",
    "delivered": "تم التوصيل",
    "rejected": "مرفوض",
}
STATUS_FLOW = ["pending", "accepted", "preparing", "on_way", "delivered"]


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS restaurants(
            id INTEGER PRIMARY KEY, name TEXT, category TEXT, city TEXT, minutes INTEGER,
            base_rating REAL DEFAULT 4.5);
        CREATE TABLE IF NOT EXISTS menu_items(
            id INTEGER PRIMARY KEY, restaurant_id INTEGER, name TEXT, description TEXT,
            price REAL, kind TEXT DEFAULT 'sides');
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, customer_name TEXT, phone TEXT,
            address TEXT, items_json TEXT, total REAL, status TEXT DEFAULT 'pending',
            created_at TEXT, subtotal REAL DEFAULT 0, discount REAL DEFAULT 0,
            delivery REAL DEFAULT 0, coupon TEXT DEFAULT '', points INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS ratings(
            id INTEGER PRIMARY KEY AUTOINCREMENT, restaurant_id INTEGER, stars INTEGER,
            created_at TEXT);
        """
    )
    # ترقية قواعد قديمة دون مسح الطلبات
    for table, col, ddl in [
        ("restaurants", "base_rating", "ALTER TABLE restaurants ADD COLUMN base_rating REAL DEFAULT 4.5"),
        ("menu_items", "kind", "ALTER TABLE menu_items ADD COLUMN kind TEXT DEFAULT 'sides'"),
        ("orders", "subtotal", "ALTER TABLE orders ADD COLUMN subtotal REAL DEFAULT 0"),
        ("orders", "discount", "ALTER TABLE orders ADD COLUMN discount REAL DEFAULT 0"),
        ("orders", "delivery", "ALTER TABLE orders ADD COLUMN delivery REAL DEFAULT 0"),
        ("orders", "coupon", "ALTER TABLE orders ADD COLUMN coupon TEXT DEFAULT ''"),
        ("orders", "points", "ALTER TABLE orders ADD COLUMN points INTEGER DEFAULT 0"),
    ]:
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        if col not in cols:
            conn.execute(ddl)
    # الكتالوج: 6 مطاعم و30 صنفًا — يُعاد زرعه إن كان ناقصًا، والطلبات تبقى
    n_rest = conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
    n_items = conn.execute("SELECT COUNT(*) FROM menu_items").fetchone()[0]
    if n_rest != len(SEED) or n_items != sum(len(s[5]) for s in SEED):
        conn.execute("DELETE FROM menu_items")
        conn.execute("DELETE FROM restaurants")
        for name, category, city, minutes, rating, items in SEED:
            cur = conn.execute(
                "INSERT INTO restaurants(name,category,city,minutes,base_rating) VALUES(?,?,?,?,?)",
                (name, category, city, minutes, rating),
            )
            conn.executemany(
                "INSERT INTO menu_items(restaurant_id,name,description,price,kind) VALUES(?,?,?,?,?)",
                [(cur.lastrowid, n, d, p, k) for n, d, p, k in items],
            )
    conn.commit()
    conn.close()


CSS = """
:root{--bg:#fff8f1;--card:#fff;--text:#141414;--muted:#777;--line:#f6e8da;--soft:#ffe8d2}
body.dark{--bg:#121212;--card:#1e1e1e;--text:#f5f5f5;--muted:#aaa;--line:#333;--soft:#3a2a1a}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,'Segoe UI',Tahoma,sans-serif;background:var(--bg);color:var(--text)}
header{background:#141414;color:#fff;padding:14px 20px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;position:sticky;top:0;z-index:5}
.logo{font-size:26px;font-weight:900}.logo b{color:#ff7a00}.tag{color:#ffb066;font-size:13px}
header a,header button{color:#fff;background:#ff7a00;padding:9px 16px;border-radius:999px;text-decoration:none;font-weight:700;border:0;cursor:pointer;font-size:14px}
header button.ghost{background:#2c2c2c}
.hero{background:#141414;color:#fff;padding:28px 20px}.hero h1{margin:0 0 8px;font-size:34px}.hero h1 span{color:#ff7a00}
main{max-width:1000px;margin:auto;padding:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px;margin:0 0 18px;box-shadow:0 4px 18px rgba(0,0,0,.05)}
.card h2{margin:0 0 4px}.muted{color:var(--muted);font-size:14px}
.item{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 0;border-top:1px solid var(--line)}
.price{color:#ff7a00;font-weight:900;white-space:nowrap}
button{background:#ff7a00;color:#fff;border:0;border-radius:999px;padding:10px 18px;font-weight:800;cursor:pointer;font-size:15px}
button.dark{background:#141414}button.grey{background:#888}button.small{padding:5px 12px;font-size:13px}
input,textarea,select{width:100%;padding:12px;border:1px solid #ccc;border-radius:12px;margin:6px 0 12px;font-size:16px;background:var(--card);color:var(--text)}
.badge{display:inline-block;padding:3px 12px;border-radius:999px;background:var(--soft);color:#b35400;font-weight:700;font-size:13px}
body.dark .badge{color:#ffb066}
.badge.accepted,.badge.delivered{background:#d9f5df;color:#137333}.badge.rejected{background:#fde0e0;color:#b3261e}
#msg{font-weight:800;color:#137333;min-height:24px}
table{width:100%;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid var(--line);text-align:right;vertical-align:top}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}
.chip{background:var(--card);color:var(--text);border:1px solid var(--line);padding:8px 16px}
.chip.on{background:#ff7a00;color:#fff;border-color:#ff7a00}
.tile{width:64px;height:64px;border-radius:16px;background:linear-gradient(135deg,#ff7a00,#ffb066);color:#fff;
display:flex;align-items:center;justify-content:center;font-size:28px;font-weight:900;flex:none}
.rhead{display:flex;gap:14px;align-items:center}
.fav{background:none;border:0;font-size:22px;cursor:pointer;color:#ccc;padding:4px}
.fav.on{color:#e0245e}
.stars button{background:none;border:0;font-size:22px;color:#ccc;cursor:pointer;padding:2px}
.stars button.on{color:#ffb400}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.55);display:none;align-items:flex-end;justify-content:center;z-index:9}
.modal.open{display:flex}
.sheet{background:var(--card);color:var(--text);width:100%;max-width:560px;max-height:88vh;overflow:auto;
border-radius:22px 22px 0 0;padding:20px 20px 96px}
.sheet .foot{position:fixed;bottom:0;left:0;right:0;padding:14px 20px;background:var(--card);border-top:1px solid var(--line)}
.sheet .foot button{width:100%;padding:15px;font-size:17px}
.extra{display:flex;justify-content:space-between;align-items:center;padding:10px 0;border-top:1px solid var(--line)}
.extra input{width:auto;margin:0;transform:scale(1.4)}
.qty{display:inline-flex;gap:10px;align-items:center;font-weight:900}
.steps{display:flex;gap:4px;margin:12px 0}
.steps div{flex:1;text-align:center;font-size:12px;color:var(--muted);padding-top:8px;border-top:4px solid var(--line)}
.steps div.done{color:#ff7a00;border-top-color:#ff7a00;font-weight:800}
.row{display:flex;gap:10px;flex-wrap:wrap}.row>*{flex:1}
"""

JS = """
const cart={};let coupon=null;
const $=id=>document.getElementById(id);
const favs=new Set(JSON.parse(localStorage.getItem('saree_favs')||'[]'));
function money(n){return (Math.round(n*100)/100)+' ر.س';}
function toggleDark(){document.body.classList.toggle('dark');
localStorage.setItem('saree_dark',document.body.classList.contains('dark')?'1':'');}
if(localStorage.getItem('saree_dark'))document.body.classList.add('dark');
function showPoints(){$('points').textContent=localStorage.getItem('saree_points')||'0';}
function toggleFav(id,btn){favs.has(id)?favs.delete(id):favs.add(id);
localStorage.setItem('saree_favs',JSON.stringify([...favs]));btn.classList.toggle('on',favs.has(id));filter();}
let curCat='الكل';
function setCat(c,btn){curCat=c;document.querySelectorAll('.chip').forEach(x=>x.classList.toggle('on',x===btn));filter();}
function filter(){const q=($('search').value||'').trim();const city=$('city').value;
document.querySelectorAll('.rest').forEach(r=>{let show=true;
if(curCat==='المفضلة'&&!favs.has(+r.dataset.id))show=false;
else if(curCat!=='الكل'&&curCat!=='المفضلة'&&r.dataset.cat!==curCat)show=false;
if(city&&r.dataset.city!==city)show=false;
let any=false;r.querySelectorAll('.dish').forEach(d=>{
const ok=!q||d.dataset.name.includes(q)||r.dataset.name.includes(q);
d.style.display=ok?'':'none';if(ok)any=true;});
r.style.display=(show&&any)?'':'none';});}
let curItem=null,curQty=1;
function openItem(id){curItem=MENU[id];curQty=1;$('mQty').textContent=1;
$('mName').textContent=curItem.name;$('mDesc').textContent=curItem.desc;
$('mPrice').textContent=money(curItem.price);
$('mExtras').innerHTML=curItem.extras.map((e,i)=>
`<label class="extra"><span>${e[0]} ${e[1]?'<span class="price">+'+e[1]+' ر.س</span>':'<span class="muted">مجانًا</span>'}</span>
<input type="checkbox" class="ex" value="${i}" onchange="mTotal()"></label>`).join('')||'<p class="muted">لا إضافات لهذا الصنف.</p>';
$('modal').classList.add('open');mTotal();}
function closeModal(){$('modal').classList.remove('open');}
function mQtyChange(d){curQty=Math.max(1,curQty+d);$('mQty').textContent=curQty;mTotal();}
function chosenExtras(){return [...document.querySelectorAll('.ex:checked')].map(x=>curItem.extras[+x.value]);}
function mTotal(){const ex=chosenExtras().reduce((s,e)=>s+e[1],0);
$('mAdd').textContent='إضافة إلى السلة — '+money((curItem.price+ex)*curQty);}
function addToCart(){const ex=chosenExtras();
const key=curItem.id+'|'+ex.map(e=>e[0]).join(',');
const unit=curItem.price+ex.reduce((s,e)=>s+e[1],0);
cart[key]=cart[key]||{id:curItem.id,name:curItem.name,extras:ex.map(e=>e[0]),unit,qty:0};
cart[key].qty+=curQty;closeModal();render();
$('msg').textContent='أُضيف '+curItem.name+' إلى السلة.';}
function cartQty(key,d){cart[key].qty+=d;if(cart[key].qty<=0)delete cart[key];render();}
function totals(){let sub=0;for(const k in cart)sub+=cart[k].unit*cart[k].qty;
let disc=0,del=sub?DELIVERY:0;
if(sub>=FREE_OVER)del=0;
if(coupon&&sub>=coupon.min){disc=Math.min(sub*coupon.pct/100,coupon.max||1e9);
if(coupon.free_delivery)del=0;}
return{sub,disc,del,total:sub-disc+del};}
async function applyCoupon(){const code=$('coupon').value.trim().toUpperCase();const m=$('couponMsg');
if(!code){coupon=null;m.textContent='';render();return;}
const r=await fetch('/api/coupon?code='+encodeURIComponent(code));const d=await r.json();
if(r.ok){coupon=d;m.textContent='الكوبون شغال: '+d.label+' (حد أدنى '+d.min+' ر.س)';}
else{coupon=null;m.textContent=d.error||'الكوبون غير صالح';}
render();}
function render(){let h='';for(const k in cart){const i=cart[k];
h+=`<div class="item"><div><b>${i.name}</b>${i.extras.length?'<div class="muted">'+i.extras.join('، ')+'</div>':''}
<div class="qty"><button type="button" class="small grey" onclick="cartQty('${k}',-1)">−</button>${i.qty}
<button type="button" class="small" onclick="cartQty('${k}',1)">+</button></div></div>
<span class="price">${money(i.unit*i.qty)}</span></div>`;}
$('cart').innerHTML=h||'<p class="muted">السلة فارغة، ضيف وجبة.</p>';
const t=totals();
$('subtotal').textContent=money(t.sub);$('discount').textContent='−'+money(t.disc);
$('delivery').textContent=t.del?money(t.del):'مجاني';$('total').textContent=money(t.total);}
async function checkout(){const msg=$('msg');
const items=Object.values(cart).map(i=>({id:i.id,qty:i.qty,extras:i.extras}));
if(!items.length){msg.textContent='السلة فارغة';return;}
const body={name:$('name').value,phone:$('phone').value,address:$('address').value,
coupon:$('coupon').value.trim().toUpperCase(),payment:'cod',items};
const r=await fetch('/api/order',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
const d=await r.json();
if(r.ok){msg.textContent='تم استلام طلبك! رقم الطلب '+d.code+' — الإجمالي '+money(d.total)+
' دفع عند الاستلام، وكسبت '+d.points+' نقطة. بانتظار قبول المالك.';
const pts=+(localStorage.getItem('saree_points')||0)+d.points;
localStorage.setItem('saree_points',pts);showPoints();
localStorage.setItem('saree_last_order',d.code);$('trackCode').value=d.code;track();
for(const k in cart)delete cart[k];coupon=null;$('coupon').value='';render();}
else msg.textContent=d.error||'صار خطأ، حاول مرة ثانية';}
async function track(){const code=$('trackCode').value.trim().toUpperCase();const box=$('trackBox');
if(!code){box.innerHTML='';return;}
const r=await fetch('/api/order/'+encodeURIComponent(code));const d=await r.json();
if(!r.ok){box.innerHTML='<p class="muted">ما لقينا طلبًا بهذا الرقم.</p>';return;}
const flow=['pending','accepted','preparing','on_way','delivered'];
const labels=['بانتظار القبول','مقبول','يُجهَّز','في الطريق','تم التوصيل'];
const idx=flow.indexOf(d.status);
box.innerHTML='<p><b>'+d.code+'</b> — <span class="badge '+d.status+'">'+d.status_label+'</span> '+
'<span class="price">'+money(d.total)+'</span> دفع عند الاستلام</p>'+
(d.status==='rejected'?'<p class="muted">اعتذر المالك عن هذا الطلب.</p>':
'<div class="steps">'+labels.map((l,i)=>'<div class="'+(i<=idx?'done':'')+'">'+l+'</div>').join('')+'</div>')+
'<p class="muted">'+d.items.map(i=>i.name+' × '+i.qty).join('، ')+'</p>';}
async function rate(restId,stars,btn){const r=await fetch('/api/rate',{method:'POST',
headers:{'Content-Type':'application/json'},body:JSON.stringify({restaurant_id:restId,stars})});
const d=await r.json();
if(r.ok){btn.parentElement.querySelectorAll('button').forEach((b,i)=>b.classList.toggle('on',i<stars));
$('rate-'+restId).textContent=d.rating+' ('+d.count+' تقييم)';}}
document.querySelectorAll('.fav').forEach(b=>b.classList.toggle('on',favs.has(+b.dataset.id)));
const last=localStorage.getItem('saree_last_order');if(last){$('trackCode').value=last;track();}
showPoints();render();
"""


def page(title, body):
    return f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>{CSS}</style></head><body>
<header><div><div class="logo">سريع <b>SAREE</b></div><div class="tag">طلبك يوصل بسرعة</div></div>
<div><button type="button" class="ghost" onclick="toggleDark()">الوضع الليلي</button>
<a href="/owner">دخول المالك</a></div></header>{body}
<script>if(localStorage.getItem('saree_dark'))document.body.classList.add('dark');
function toggleDark(){{document.body.classList.toggle('dark');
localStorage.setItem('saree_dark',document.body.classList.contains('dark')?'1':'');}}</script>
</body></html>""".encode("utf-8")


def restaurant_rating(conn, r):
    row = conn.execute(
        "SELECT AVG(stars) a, COUNT(*) c FROM ratings WHERE restaurant_id=?", (r["id"],)).fetchone()
    if row["c"]:
        return round(row["a"], 1), row["c"]
    return r["base_rating"], 0


def home_page():
    conn = db()
    menu = {}
    for it in conn.execute("SELECT * FROM menu_items ORDER BY id"):
        menu[str(it["id"])] = {
            "id": it["id"], "name": it["name"], "desc": it["description"], "price": it["price"],
            "extras": EXTRAS.get(it["kind"], []),
        }
    restaurants = conn.execute("SELECT * FROM restaurants ORDER BY id").fetchall()
    categories = ["الكل"] + sorted({r["category"] for r in restaurants}) + ["المفضلة"]
    cities = sorted({r["city"] for r in restaurants})
    parts = ["""<section class="hero"><h1>جوعان؟ طلبك يوصل <span>بسرعة</span></h1>
<p>اختر مطعمًا ووجبة وخصّص إضافاتها، واطلب. العميل يطلب فقط، والمالك يقبل الطلب.</p>
<p>نقاطي: <b id="points">0</b> نقطة · توصيل مجاني للطلبات فوق 100 ر.س</p></section><main>
<section class="card"><div class="row">
<label>ابحث<input id="search" placeholder="شاورما، عصير، بيتزا..." oninput="filter()"></label>
<label>المدينة<select id="city" onchange="filter()"><option value="">كل المدن</option>"""]
    parts += [f'<option>{html.escape(c)}</option>' for c in cities]
    parts.append('</select></label></div><div class="chips">')
    for i, c in enumerate(categories):
        parts.append(f'<button type="button" class="chip{" on" if i == 0 else ""}" '
                     f'onclick="setCat(\'{html.escape(c)}\',this)">{html.escape(c)}</button>')
    parts.append("</div></section>")
    for r in restaurants:
        rating, count = restaurant_rating(conn, r)
        count_label = f"{count} تقييم" if count else "جديد"
        parts.append(
            f'<section class="card rest" data-id="{r["id"]}" data-cat="{html.escape(r["category"])}" '
            f'data-city="{html.escape(r["city"])}" data-name="{html.escape(r["name"])}">'
            f'<div class="rhead"><div class="tile">{html.escape(r["name"][0])}</div><div style="flex:1">'
            f'<h2>{html.escape(r["name"])}</h2>'
            f'<div class="muted">{html.escape(r["category"])} · {html.escape(r["city"])} · {r["minutes"]} دقيقة · '
            f'★ <span id="rate-{r["id"]}">{rating} ({count_label})</span></div>'
            f'<div class="stars">' +
            "".join(f'<button type="button" onclick="rate({r["id"]},{s},this)">★</button>' for s in range(1, 6)) +
            f'</div></div><button type="button" class="fav" data-id="{r["id"]}" '
            f'onclick="toggleFav({r["id"]},this)" title="المفضلة">♥</button></div>')
        for it in conn.execute("SELECT * FROM menu_items WHERE restaurant_id=? ORDER BY id", (r["id"],)):
            parts.append(
                f'<div class="item dish" data-name="{html.escape(it["name"])}"><div><b>{html.escape(it["name"])}</b>'
                f'<div class="muted">{html.escape(it["description"])}</div></div>'
                f'<div><span class="price">{it["price"]:g} ر.س</span> '
                f'<button type="button" onclick="openItem({it["id"]})">أضف</button></div></div>')
        parts.append("</section>")
    conn.close()
    coupon_hint = " · ".join(f"{code}: {c['label']}" for code, c in COUPONS.items())
    parts.append(f"""<section class="card"><h2>سلتك</h2><div id="cart"></div>
<div class="item"><span>المجموع</span><span class="price" id="subtotal">0 ر.س</span></div>
<div class="item"><span>خصم الكوبون</span><span class="price" id="discount">−0 ر.س</span></div>
<div class="item"><span>التوصيل</span><span class="price" id="delivery">مجاني</span></div>
<div class="item"><b>الإجمالي</b><span class="price" id="total">0 ر.س</span></div>
<label>كوبون الخصم<input id="coupon" placeholder="WELCOME10" style="text-transform:uppercase"></label>
<button type="button" class="dark" onclick="applyCoupon()">تطبيق الكوبون</button>
<p class="muted" id="couponMsg"></p><p class="muted">كوبونات اليوم: {html.escape(coupon_hint)}</p>
<label>الاسم<input id="name" autocomplete="name"></label>
<label>رقم الجوال<input id="phone" inputmode="tel" autocomplete="tel"></label>
<label>العنوان<textarea id="address" rows="2"></textarea></label>
<p><span class="badge accepted">الدفع عند الاستلام</span></p>
<button type="button" onclick="checkout()">إرسال الطلب</button><p id="msg"></p></section>
<section class="card"><h2>تتبع طلبك</h2>
<label>رقم الطلب<input id="trackCode" placeholder="SR-XXXXXX" style="text-transform:uppercase"></label>
<button type="button" class="dark" onclick="track()">تتبع</button><div id="trackBox"></div></section></main>
<div class="modal" id="modal" onclick="if(event.target===this)closeModal()"><div class="sheet">
<h2 id="mName"></h2><p class="muted" id="mDesc"></p><p class="price" id="mPrice"></p>
<h3>الإضافات</h3><div id="mExtras"></div>
<div class="item"><b>الكمية</b><span class="qty">
<button type="button" class="small grey" onclick="mQtyChange(-1)">−</button><span id="mQty">1</span>
<button type="button" class="small" onclick="mQtyChange(1)">+</button></span></div>
<div class="foot"><button type="button" id="mAdd" onclick="addToCart()">إضافة إلى السلة</button></div>
</div></div>
<script>const MENU=""" + json.dumps(menu, ensure_ascii=False).replace("<", "\\u003c") +
                 f";const DELIVERY={DELIVERY_FEE:g};const FREE_OVER={FREE_DELIVERY_OVER:g};" + JS + "</script>")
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
    stats = conn.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(total),0) s FROM orders WHERE status!='rejected'").fetchone()
    pending = sum(1 for o in orders if o["status"] == "pending")
    conn.close()
    rows = []
    for o in orders:
        lines = []
        for i in json.loads(o["items_json"]):
            extra = f'<br><span class="muted">+ {"، ".join(map(html.escape, i.get("extras", [])))}</span>' \
                if i.get("extras") else ""
            lines.append(f'{html.escape(i["name"])} × {i["qty"]}{extra}')
        actions = ""
        if o["status"] == "pending":
            actions = (f'<form method="post" action="/owner/order/{o["id"]}/accept" style="display:inline">'
                       f'<button>قبول</button></form> '
                       f'<form method="post" action="/owner/order/{o["id"]}/reject" style="display:inline">'
                       f'<button class="grey">رفض</button></form>')
        elif o["status"] in STATUS_FLOW[:-1]:
            nxt = STATUS_FLOW[STATUS_FLOW.index(o["status"]) + 1]
            actions = (f'<form method="post" action="/owner/order/{o["id"]}/advance" style="display:inline">'
                       f'<button class="dark">{STATUS_LABELS[nxt]}</button></form>')
        coupon = f'<br><span class="muted">كوبون {html.escape(o["coupon"])}</span>' if o["coupon"] else ""
        rows.append(
            f'<tr><td><b>{html.escape(o["code"])}</b><br><span class="muted">{html.escape(o["created_at"])}</span></td>'
            f'<td>{html.escape(o["customer_name"])}<br>{html.escape(o["phone"])}<br>{html.escape(o["address"])}</td>'
            f'<td>{"<br>".join(lines)}</td>'
            f'<td class="price">{o["total"]:g} ر.س{coupon}<br><span class="muted">دفع عند الاستلام</span></td>'
            f'<td><span class="badge {o["status"]}">{STATUS_LABELS.get(o["status"], o["status"])}</span>'
            f'<br><br>{actions}</td></tr>')
    body = f"""<main><section class="card"><h2>طلبات العملاء</h2>
<p class="muted">أنت المالك: قبول الطلب وتقديم حالته عندك وحدك، والعميل يطلب ويتتبع فقط.</p>
<p><span class="badge">بانتظار القبول: {pending}</span> <span class="badge">كل الطلبات: {stats["n"]}</span>
<span class="badge">المبيعات: {stats["s"]:g} ر.س</span></p>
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

    def send_json(self, obj, status=200):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode(), status,
                        "application/json; charset=utf-8")

    def redirect(self, location, headers=None):
        self.send_bytes(b"", 303, headers={"Location": location, **(headers or {})})

    def is_owner(self):
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        token = jar.get("saree_owner")
        return bool(token and token.value in SESSIONS)

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def read_json(self):
        try:
            return json.loads(self.read_body() or b"{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            self.send_bytes(home_page())
        elif path == "/health":
            self.send_json({"ok": True})
        elif path == "/api/coupon":
            code = parse_qs(parsed.query).get("code", [""])[0].strip().upper()
            coupon = COUPONS.get(code)
            if coupon:
                self.send_json({"code": code, **coupon})
            else:
                self.send_json({"error": "الكوبون غير صالح."}, 404)
        elif path.startswith("/api/order/"):
            self.track_order(unquote(path[len("/api/order/"):]).strip().upper())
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
        elif path == "/api/rate":
            self.rate()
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
            self.owner_action(path)
        else:
            self.send_bytes(b"not found", 404)

    def owner_action(self, path):
        if not self.is_owner():  # قبول الطلب عند المالك وحده
            self.redirect("/owner")
            return
        parts = path.strip("/").split("/")  # owner/order/<id>/<action>
        try:
            order_id, action = int(parts[2]), parts[3]
        except (IndexError, ValueError):
            self.send_bytes(b"bad request", 400)
            return
        conn = db()
        row = conn.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()
        if row:
            status = row["status"]
            new = None
            if action == "accept" and status == "pending":
                new = "accepted"
            elif action == "reject" and status == "pending":
                new = "rejected"
            elif action == "advance" and status in STATUS_FLOW[:-1] and status != "pending":
                new = STATUS_FLOW[STATUS_FLOW.index(status) + 1]
            if new:
                conn.execute("UPDATE orders SET status=? WHERE id=?", (new, order_id))
                conn.commit()
        conn.close()
        self.redirect("/owner")

    def track_order(self, code):
        conn = db()
        o = conn.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
        conn.close()
        if not o:
            self.send_json({"error": "الطلب غير موجود."}, 404)
            return
        self.send_json({
            "code": o["code"], "status": o["status"],
            "status_label": STATUS_LABELS.get(o["status"], o["status"]),
            "total": o["total"], "payment": "cod",
            "items": [{"name": i["name"], "qty": i["qty"], "extras": i.get("extras", [])}
                      for i in json.loads(o["items_json"])],
        })

    def rate(self):
        data = self.read_json()
        try:
            rest_id, stars = int(data["restaurant_id"]), int(data["stars"])
        except (KeyError, TypeError, ValueError):
            self.send_json({"error": "تقييم غير صالح."}, 400)
            return
        if not 1 <= stars <= 5:
            self.send_json({"error": "التقييم من 1 إلى 5."}, 400)
            return
        conn = db()
        if not conn.execute("SELECT 1 FROM restaurants WHERE id=?", (rest_id,)).fetchone():
            conn.close()
            self.send_json({"error": "المطعم غير موجود."}, 404)
            return
        conn.execute("INSERT INTO ratings(restaurant_id,stars,created_at) VALUES(?,?,?)",
                     (rest_id, stars, datetime.now(timezone.utc).isoformat()))
        conn.commit()
        row = conn.execute("SELECT AVG(stars) a, COUNT(*) c FROM ratings WHERE restaurant_id=?",
                           (rest_id,)).fetchone()
        conn.close()
        self.send_json({"ok": True, "rating": round(row["a"], 1), "count": row["c"]})

    def create_order(self):
        data = self.read_json()
        name = str(data.get("name", "")).strip()
        phone = str(data.get("phone", "")).strip()
        address = str(data.get("address", "")).strip()
        coupon_code = str(data.get("coupon", "")).strip().upper()
        raw_items = data.get("items") or []
        if not (name and phone and address and raw_items):
            self.send_json({"error": "عبّ الاسم والجوال والعنوان واختر وجبة."}, 400)
            return
        conn = db()
        items, subtotal = [], 0.0
        for entry in raw_items:
            try:
                item_id, qty = int(entry["id"]), max(1, min(50, int(entry["qty"])))
            except (KeyError, TypeError, ValueError):
                continue
            row = conn.execute("SELECT * FROM menu_items WHERE id=?", (item_id,)).fetchone()
            if not row:
                continue
            # الإضافات المسموحة لهذا الصنف فقط، وبأسعار الخادم — العصير بلا ثومية
            allowed = dict(EXTRAS.get(row["kind"], []))
            extras = []
            for extra_name in entry.get("extras") or []:
                if extra_name in allowed and extra_name not in extras:
                    extras.append(extra_name)
            unit = row["price"] + sum(allowed[e] for e in extras)
            items.append({"id": item_id, "name": row["name"], "price": row["price"],
                          "extras": extras, "unit": unit, "qty": qty})
            subtotal += unit * qty
        if not items:
            conn.close()
            self.send_json({"error": "الأصناف غير صالحة."}, 400)
            return
        discount, delivery = 0.0, (0.0 if subtotal >= FREE_DELIVERY_OVER else DELIVERY_FEE)
        applied_coupon = ""
        coupon = COUPONS.get(coupon_code)
        if coupon_code and not coupon:
            conn.close()
            self.send_json({"error": "الكوبون غير صالح."}, 400)
            return
        if coupon:
            if subtotal < coupon["min"]:
                conn.close()
                self.send_json({"error": f"الكوبون يحتاج طلبًا لا يقل عن {coupon['min']:g} ر.س."}, 400)
                return
            discount = min(subtotal * coupon["pct"] / 100, coupon["max"] or subtotal)
            if coupon["free_delivery"]:
                delivery = 0.0
            applied_coupon = coupon_code
        total = round(subtotal - discount + delivery, 2)
        points = int(total // 10)  # نقطة لكل 10 ريالات
        code = "SR-" + secrets.token_hex(3).upper()
        conn.execute(
            "INSERT INTO orders(code,customer_name,phone,address,items_json,total,created_at,"
            "subtotal,discount,delivery,coupon,points) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (code, name, phone, address, json.dumps(items, ensure_ascii=False), total,
             datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
             subtotal, discount, delivery, applied_coupon, points))
        conn.commit()
        conn.close()
        self.send_json({"ok": True, "code": code, "subtotal": subtotal, "discount": discount,
                        "delivery": delivery, "total": total, "points": points,
                        "payment": "cod", "status": "pending"}, 201)


if __name__ == "__main__":
    init_db()
    if OWNER_PASSWORD == "saree123":
        print("تنبيه: كلمة مرور المالك الافتراضية saree123 — غيّرها بمتغير OWNER_PASSWORD قبل النشر.")
    print(f"سريع SAREE يعمل على المنفذ {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
