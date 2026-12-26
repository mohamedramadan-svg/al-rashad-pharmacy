import json, sqlite3, os, secrets, hmac, time, threading, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse
from http.cookies import SimpleCookie
from pathlib import Path
BASE=Path(__file__).resolve().parent
DB=BASE/'rashad.db'
ADMIN_PASSWORD=os.environ.get('ADMIN_PASSWORD','')
SESSIONS={}
ATTEMPTS={}
LOCK=threading.Lock()
PUBLIC_HOST=os.environ.get('PUBLIC_HOST','localhost').lower()
TRUSTED_ORIGIN=os.environ.get('PUBLIC_ORIGIN','http://localhost:8000').rstrip('/')
PRODUCTION=os.environ.get('PRODUCTION','0')=='1'

SEED=[('فيتامين سي', 'فيتامينات', 145, 15, '🍊'),('كريم مرطب', 'عناية بالبشرة', 220, 12, '🧴'),('جهاز قياس ضغط', 'مستلزمات طبية', 890, 5, '🩺'),('فرشاة أسنان', 'عناية شخصية', 65, 25, '🪥'),('ميزان حرارة رقمي', 'مستلزمات طبية', 135, 10, '🌡️')]
def conn():
 c=sqlite3.connect(DB,timeout=10);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
def init():
 with conn() as c:
  c.execute('CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, price REAL NOT NULL CHECK(price>=0), stock INTEGER NOT NULL CHECK(stock>=0), icon TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1)')
  c.execute('CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, customer TEXT NOT NULL, phone TEXT NOT NULL, address TEXT NOT NULL, notes TEXT, total REAL NOT NULL, status TEXT NOT NULL DEFAULT "جديد", created_at TEXT DEFAULT CURRENT_TIMESTAMP)')
  c.execute('CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES orders(id), product_id INTEGER, name TEXT NOT NULL, quantity INTEGER NOT NULL, price REAL NOT NULL)')
  if not c.execute('SELECT COUNT(*) FROM products').fetchone()[0]:c.executemany('INSERT INTO products(name,category,price,stock,icon) VALUES(?,?,?,?,?)',SEED)
class Handler(BaseHTTPRequestHandler):
 def send(self,code,obj,cookie=None):
  data=json.dumps(obj,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','strict-origin-when-cross-origin');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'");
  if cookie:self.send_header('Set-Cookie',cookie)
  self.end_headers();self.wfile.write(data)
 def body(self):
  n=int(self.headers.get('Content-Length','0'))
  if n>30000:raise ValueError('الطلب كبير جدًا')
  return json.loads(self.rfile.read(n))
 def admin(self):
  ck=SimpleCookie();ck.load(self.headers.get('Cookie',''));sid=ck.get('sid');return bool(sid and SESSIONS.get(sid.value,0)>time.time())
 def safe_host(self):
  return self.headers.get('Host','').split(':')[0].lower() in (PUBLIC_HOST,'localhost','127.0.0.1')
 def origin_ok(self):
  origin=self.headers.get('Origin','')
  return origin==TRUSTED_ORIGIN
 def limited(self,key,limit,seconds):
  now=time.time()
  with LOCK:
   arr=[x for x in ATTEMPTS.get(key,[]) if now-x<seconds]
   if len(arr)>=limit:return True
   arr.append(now);ATTEMPTS[key]=arr
   if len(ATTEMPTS)>5000:
    for k in list(ATTEMPTS)[:2500]:ATTEMPTS.pop(k,None)
  return False
 def do_GET(self):
  if not self.safe_host():return self.send(400,{'error':'Invalid host'})
  path=urlparse(self.path).path
  if path in ('/assets/logo.png','/assets/products.png'):
   data=(BASE/path.lstrip('/')).read_bytes();self.send_response(200);self.send_header('Content-Type','image/png');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','public, max-age=604800');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data);return
  if path=='/health':return self.send(200,{'status':'ok'})
  if path=='/':
   data=(BASE/'index.html').read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','strict-origin-when-cross-origin');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'");self.end_headers();self.wfile.write(data);return
  if path=='/api/products':
   with conn() as c:rows=[dict(r) for r in c.execute('SELECT * FROM products WHERE active=1 ORDER BY id DESC')]
   return self.send(200,rows)
  if path=='/api/admin/session':return self.send(200,{'loggedIn':self.admin()})
  if path=='/api/admin/orders':
   if not self.admin():return self.send(401,{'error':'غير مصرح'})
   with conn() as c:
    orders=[dict(r) for r in c.execute('SELECT * FROM orders ORDER BY id DESC LIMIT 200')]
    for o in orders:o['items']=[dict(r) for r in c.execute('SELECT name,quantity,price FROM order_items WHERE order_id=?',(o['id'],))]
   return self.send(200,orders)
  if path=='/api/admin/products':
   if not self.admin():return self.send(401,{'error':'غير مصرح'})
   with conn() as c:rows=[dict(r) for r in c.execute('SELECT * FROM products ORDER BY id DESC')]
   return self.send(200,rows)
  self.send(404,{'error':'غير موجود'})
 def do_POST(self):
  if not self.safe_host() or not self.origin_ok():return self.send(403,{'error':'Origin not allowed'})
  path=urlparse(self.path).path
  try:
   d=self.body()
   if not isinstance(d,dict):raise ValueError('بيانات غير صحيحة')
   if path=='/api/admin/login':
    if self.limited('login:'+self.client_address[0],8,900):return self.send(429,{'error':'محاولات دخول كثيرة، حاول لاحقًا'})
    if not ADMIN_PASSWORD:return self.send(503,{'error':'حدد ADMIN_PASSWORD على السيرفر أولاً'})
    if not hmac.compare_digest(str(d.get('password','')),ADMIN_PASSWORD):return self.send(401,{'error':'كلمة المرور غير صحيحة'})
    sid=secrets.token_urlsafe(32);SESSIONS[sid]=time.time()+8*3600
    return self.send(200,{'ok':True},'sid='+sid+'; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800'+('; Secure' if PRODUCTION else ''))
   if path=='/api/orders':
    if self.limited('order:'+self.client_address[0],12,3600):return self.send(429,{'error':'طلبات كثيرة، حاول لاحقًا'})
    customer=str(d.get('customer','')).strip()[:100];phone=str(d.get('phone','')).strip()[:30];address=str(d.get('address','')).strip()[:300];notes=str(d.get('notes','')).strip()[:500];items=d.get('items')
    if len(customer)<2 or len(address)<8 or not(phone.isdigit() and 10<=len(phone)<=11) or not isinstance(items,list) or not 1<=len(items)<=50:raise ValueError('راجع الاسم ورقم الموبايل والعنوان والمنتجات')
    quantities={}
    for i in items:
     pid=int(i['id']);q=int(i['quantity'])
     if q<1 or q>100:raise ValueError('كمية غير صحيحة')
     quantities[pid]=quantities.get(pid,0)+q
    with conn() as c:
     c.execute('BEGIN IMMEDIATE');rows=[];total=0
     for pid,q in quantities.items():
      p=c.execute('SELECT * FROM products WHERE id=? AND active=1',(pid,)).fetchone()
      if not p or p['stock']<q:raise ValueError('منتج غير متوفر أو الكمية غير كافية. حدّث السلة.')
      rows.append((p,q));total+=p['price']*q
     cur=c.execute('INSERT INTO orders(customer,phone,address,notes,total) VALUES(?,?,?,?,?)',(customer,phone,address,notes,total));oid=cur.lastrowid
     for p,q in rows:
      c.execute('INSERT INTO order_items(order_id,product_id,name,quantity,price) VALUES(?,?,?,?,?)',(oid,p['id'],p['name'],q,p['price']))
      c.execute('UPDATE products SET stock=stock-? WHERE id=?',(q,p['id']))
    return self.send(201,{'id':oid,'total':total,'message':'تم تسجيل طلبك. ستتواصل الصيدلية لتأكيده.'})
   if path.startswith('/api/admin/'):
    if not self.admin():return self.send(401,{'error':'غير مصرح'})
    if path=='/api/admin/products':
     name=str(d.get('name','')).strip()[:100];category=str(d.get('category','')).strip()[:60];icon=str(d.get('icon','💊'))[:8];price=float(d.get('price',-1));stock=int(d.get('stock',-1));pid=d.get('id')
     if not name or not category or not 0<=price<=1000000 or not 0<=stock<=100000:raise ValueError('بيانات المنتج غير صحيحة')
     with conn() as c:
      if pid:
       cur=c.execute('UPDATE products SET name=?,category=?,price=?,stock=?,icon=? WHERE id=?',(name,category,price,stock,icon,int(pid)))
       if not cur.rowcount:raise ValueError('المنتج غير موجود')
      else:c.execute('INSERT INTO products(name,category,price,stock,icon) VALUES(?,?,?,?,?)',(name,category,price,stock,icon))
     return self.send(200,{'ok':True})
    if path=='/api/admin/status':
     if d.get('status') not in ['جديد','قيد التجهيز','خرج للتوصيل','مكتمل','ملغي']:raise ValueError('حالة غير صحيحة')
     with conn() as c:c.execute('UPDATE orders SET status=? WHERE id=?',(d['status'],int(d['id'])))
     return self.send(200,{'ok':True})
   self.send(404,{'error':'غير موجود'})
  except (ValueError,KeyError,TypeError,OverflowError) as e:self.send(400,{'error':str(e)[:200]})
  except sqlite3.Error:self.send(500,{'error':'حدث خطأ في قاعدة البيانات'})
if __name__=='__main__':
 init();print('Al Rashad: http://localhost:8000');ThreadingHTTPServer(('127.0.0.1',int(os.environ.get('PORT','8000'))),Handler).serve_forever()
