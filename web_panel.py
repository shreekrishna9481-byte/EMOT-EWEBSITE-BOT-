"""EMOTE BOT ওয়েব প্যানেল: বটের সাথে একই প্রসেসে চলে।"""
import asyncio, hashlib, hmac, json, os, secrets, shutil, sqlite3, time
from aiohttp import web
from Crypto.Cipher import AES

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
ROOT = os.path.dirname(BASE)
# Railway volume (বা DATA_DIR) থাকলে ডাটা সেখানে থাকে, তাই রি-ডিপ্লয়ে মুছে যায় না
DATA = os.environ.get("DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")

def data_path(name, default_dir):
    """ডাটা ফাইলের পথ। নতুন ভলিউমে প্রথমবার আগের ফাইলটা কপি হয়; থাকা ফাইলে হাত দেয় না।"""
    old = os.path.join(default_dir, name)
    if not DATA:
        return old
    os.makedirs(DATA, exist_ok=True)
    new = os.path.join(DATA, name)
    if not os.path.exists(new) and os.path.isfile(old):
        shutil.copy2(old, new)
    elif not os.path.exists(new) and os.path.isdir(old):
        shutil.copytree(old, new)
    return new

UP = data_path("uploads", BASE)
os.makedirs(UP, exist_ok=True)
db = sqlite3.connect(data_path("panel.db", BASE))
db.executescript("""
CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, pw BLOB, team TEXT DEFAULT '', uids TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS emotes(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, img TEXT);
""")
try:
    db.execute("ALTER TABLE emotes ADD COLUMN cat TEXT DEFAULT 'all'")
except sqlite3.OperationalError:
    pass
# শুধু অ্যাডমিন প্যানেল থেকে ছবি সহ যোগ করা ইমোটই থাকবে; আগের অটো-ভরা লিস্ট (ছবি ছাড়া) মুছে যায়
try:
    db.execute("ALTER TABLE users ADD COLUMN coins INTEGER DEFAULT 0")
except sqlite3.OperationalError:
    pass
db.executescript("""
CREATE TABLE IF NOT EXISTS userbots(name TEXT PRIMARY KEY, uid TEXT UNIQUE, pw BLOB);
CREATE TABLE IF NOT EXISTS coupons(code TEXT PRIMARY KEY, used_by TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS devices(did TEXT, fp TEXT, ip TEXT, name TEXT);
""")
try:
    db.execute("ALTER TABLE users ADD COLUMN server TEXT DEFAULT 'BD'")
except sqlite3.OperationalError:
    pass
try:
    db.execute("ALTER TABLE users ADD COLUMN created INTEGER")
except sqlite3.OperationalError:
    pass
# পুরনো অ্যাকাউন্টের তৈরির তারিখ জানা নেই, তাই আজ থেকে গণনা শুরু
db.execute("UPDATE users SET created=? WHERE created IS NULL", (int(time.time()),))
db.execute("DELETE FROM emotes WHERE img IS NULL OR img=''")
db.commit()

# Existing emote records and uploaded images are preserved on startup.
SECRET = secrets.token_bytes(32)          # রিস্টার্ট করলে আবার লগইন লাগবে
KEY_FILE = data_path("admin_key.txt", BASE)      # অ্যাডমিন লিংকের গোপন অংশ
if not os.path.exists(KEY_FILE):
    with open(KEY_FILE, "w") as k:
        k.write(secrets.token_urlsafe(12))
# Railway-তে ADMIN_KEY ভ্যারিয়েবল দিলে সেটাই চলবে, ফাইলের কী বাতিল
ADMIN_KEY = os.environ.get("ADMIN_KEY", "").strip() or open(KEY_FILE).read().strip()
MY_BOTS = {}                              # ওয়েবসাইট ইউজার -> তার নিজের বট
SHARED_UIDS = set()                       # accounts.json এর UID, main.py থেকে ভরা হয়
MAX_BOTS = 30                             # সার্ভারের ক্ষমতা অনুযায়ী বাড়ান/কমান
start_bot = stop_bot = None               # main.py থেকে বসানো হয়
PW_KEY_FILE = data_path("bot_pw.key", ROOT)     # ওয়েব ফোল্ডারের বাইরে
if not os.path.exists(PW_KEY_FILE):
    with open(PW_KEY_FILE, "wb") as k:
        k.write(secrets.token_bytes(32))
with open(PW_KEY_FILE, "rb") as k:
    PW_KEY = k.read()

try:
    db.execute("ALTER TABLE userbots ADD COLUMN owner TEXT DEFAULT ''")
    db.commit()
except sqlite3.OperationalError:
    pass

def seal(text):
    c = AES.new(PW_KEY, AES.MODE_GCM)
    data, tag = c.encrypt_and_digest(text.encode())
    return c.nonce + tag + data

def unseal(blob):
    c = AES.new(PW_KEY, AES.MODE_GCM, nonce=blob[:16])
    return c.decrypt_and_verify(blob[32:], blob[16:32]).decode()

def saved_bots():
    out = []
    for n, u, p, o in db.execute("SELECT name,uid,pw,owner FROM userbots").fetchall():
        try:
            out.append((n, u, unseal(p), o or ""))
        except Exception as e:
            print(f"[WEB] {n} এর বট পাসওয়ার্ড পড়া যায়নি, আবার সেভ করুন: {e!r}")
    return out

def bot_status(name):
    bot = MY_BOTS.get(name)
    if bot is None:
        return "none"
    return "online" if bot.online_writer is not None else getattr(bot, "status", "connecting")

async def my_bot(req):
    name = user_of(req)
    if not name:
        return err("Please log in", 401)
    row = db.execute("SELECT uid,owner FROM userbots WHERE name=?", (name,)).fetchone()
    return web.json_response({"uid": row[0] if row else "", "owner": (row[1] or "") if row else "", "status": bot_status(name), "days": age_days(name)})

async def save_bot(req):
    name = user_of(req)
    if not name:
        return err("Please log in", 401)
    d = await req.json()
    uid, pw = str(d.get("uid", "")).strip(), str(d.get("password", "")).strip()
    owner = str(d.get("owner", "")).strip()
    if not (owner.isascii() and owner.isdigit() and 5 <= len(owner) <= 12):
        return err("Enter your own game UID")
    key = "bot:" + name
    recent = [t for t in tries.get(key, []) if time.time() - t < 60]
    if len(recent) >= 5:
        return err("Try again in 1 minute", 429)
    tries[key] = recent + [time.time()]
    if not (uid.isascii() and uid.isdigit() and 5 <= len(uid) <= 20):
        return err("Enter a valid bot UID")
    if not 1 <= len(pw) <= 200:
        return err("Enter the bot password")
    if uid in SHARED_UIDS or db.execute("SELECT 1 FROM userbots WHERE uid=? AND name<>?", (uid, name)).fetchone():
        return err("This bot UID is already in use")
    if name not in MY_BOTS and len(MY_BOTS) >= MAX_BOTS:
        return err("Server is full, contact the admin", 503)
    try:
        db.execute("INSERT OR REPLACE INTO userbots(name,uid,pw,owner) VALUES(?,?,?,?)", (name, uid, seal(pw), owner))
        db.commit()
        await start_bot(name, uid, pw, owner=owner)
    except Exception as e:
        import traceback; traceback.print_exc()
        return err(f"Bot start failed: {type(e).__name__}: {e}"[:200], 500)
    return web.json_response({"ok": True})

async def remove_bot(req):
    name = user_of(req)
    if not name:
        return err("Please log in", 401)
    await stop_bot(name)
    db.execute("DELETE FROM userbots WHERE name=?", (name,))
    db.commit()
    return web.json_response({"ok": True})

locks = {}                                # বট -> লক (প্রতি বটে একবারে একজন)
JOIN_WAIT = 1.5     # জয়েনের পর ইমোট দেওয়ার আগে (সেকেন্ড)
LEAVE_WAIT = 1.5    # ইমোট দেওয়ার পর বের হওয়ার আগে (সেকেন্ড)

runners = []
tries = {}
CATS = ("all", "evo", "hot", "new")
COUPON_COINS = 20                         # একটা কুপনে কত কয়েন
SIGNUP_COINS = 20                         # নতুন অ্যাকাউন্টে কত কয়েন
JOIN_OFF = True                           # SEND (টিমে জয়েন করে ইমোট) আপাতত বন্ধ; চালু করতে False
JOIN_OFF_MSG = "এই ফিচার এখন বন্ধ আছে"

def err(msg, status=400):
    return web.json_response({"error": msg}, status=status)

def digest(pw, salt):
    return hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)

def sign(text):
    return hmac.new(SECRET, text.encode(), hashlib.sha256).hexdigest()

def user_of(req):
    try:
        name, exp, sig = req.cookies.get("s", "").split(".")
        if hmac.compare_digest(sig, sign(f"{name}.{exp}")) and int(exp) > time.time():
            return name
    except ValueError:
        pass
    return None

def logged(name):
    r = web.json_response({"ok": True})
    exp = int(time.time()) + 7 * 86400
    r.set_cookie("s", f"{name}.{exp}.{sign(f'{name}.{exp}')}", httponly=True, samesite="Strict", max_age=7 * 86400)
    return r

def client_ip(req):
    # Railway-র প্রক্সির পেছনে req.remote প্রক্সির IP, আসল IP থাকে X-Real-IP হেডারে
    if os.environ.get("RAILWAY_ENVIRONMENT_ID"):
        return req.headers.get("X-Real-IP") or req.remote
    return req.remote

def device_of(req, d):
    """(ব্রাউজারে সেভ করা আইডিগুলো, ফোনের বৈশিষ্ট্যের হ্যাশ)"""
    ids = {str(x)[:64] for x in (d.get("device"), req.cookies.get("d")) if x}
    raw = str(d.get("print", ""))[:2000]
    return ids, hashlib.sha256(raw.encode()).hexdigest() if raw else ""

ONE_ACCOUNT_PER_PHONE = False   # True দিলে আবার এক ফোনে একটাই অ্যাকাউন্ট

def device_used(req, ids, fp):
    if any(db.execute("SELECT 1 FROM devices WHERE did=?", (i,)).fetchone() for i in ids):
        return True
    # ডেটা মুছে ফেললেও একই ফোন + একই নেটওয়ার্ক হলে ধরা পড়বে
    return bool(db.execute("SELECT 1 FROM devices WHERE fp=? AND ip=?", (fp, client_ip(req))).fetchone())

def remember(req, ids, fp, name):
    for i in ids:
        if not db.execute("SELECT 1 FROM devices WHERE did=? AND fp=? AND ip=?", (i, fp, client_ip(req))).fetchone():
            db.execute("INSERT INTO devices VALUES(?,?,?,?)", (i, fp, client_ip(req), name))
    db.commit()

async def auth(req):
    d = await req.json()
    name, pw = str(d.get("name", "")).strip().lower(), str(d.get("password", ""))
    recent = [t for t in tries.get(client_ip(req), []) if time.time() - t < 60]
    if len(recent) >= 10:
        return err("Try again in 1 minute", 429)
    tries[client_ip(req)] = recent + [time.time()]
    if not (3 <= len(name) <= 20 and name.isascii() and name.isalnum()):
        return err("Username: 3-20 English letters or numbers")
    row = db.execute("SELECT salt,pw FROM users WHERE name=?", (name,)).fetchone()
    ids, fp = device_of(req, d)
    if d.get("register"):
        if row:
            return err("Username already taken")
        if len(pw) < 6:
            return err("Password must be at least 6 characters")
        if not (ids and fp):
            return err("Please refresh the page and try again")
        if ONE_ACCOUNT_PER_PHONE and device_used(req, ids, fp):
            return err("This phone already has an account. Please log in.", 403)
        salt = secrets.token_bytes(16)
        db.execute("INSERT INTO users(name,salt,pw,coins,created) VALUES(?,?,?,?,?)", (name, salt, digest(pw, salt), SIGNUP_COINS, int(time.time())))
        db.commit()
    elif not row or not hmac.compare_digest(row[1], digest(pw, row[0])):
        return err("Wrong username or password", 401)
    remember(req, ids, fp, name)
    r = logged(name)
    if ids:
        r.set_cookie("d", req.cookies.get("d") or next(iter(ids)), httponly=True, samesite="Strict", max_age=400 * 86400)
    return r

def coins_of(name):
    row = db.execute("SELECT coins FROM users WHERE name=?", (name,)).fetchone()
    return row[0] if row else 0

def age_days(name):
    row = db.execute("SELECT created FROM users WHERE name=?", (name,)).fetchone()
    return int((time.time() - row[0]) // 86400) if row and row[0] else 0

def code_link():
    row = db.execute("SELECT value FROM settings WHERE key='link'").fetchone()
    return row[0] if row else ""

async def redeem(req):
    name = user_of(req)
    if not name:
        return err("Please log in", 401)
    key = "redeem:" + name
    recent = [t for t in tries.get(key, []) if time.time() - t < 60]
    if len(recent) >= 10:
        return err("Try again in 1 minute", 429)
    tries[key] = recent + [time.time()]
    code = str((await req.json()).get("code", "")).strip().upper()
    if db.execute("UPDATE coupons SET used_by=? WHERE code=? AND used_by IS NULL", (name, code)).rowcount != 1:
        return err("Invalid or already used code")
    db.execute("UPDATE users SET coins=coins+? WHERE name=?", (COUPON_COINS, name))
    db.commit()
    return web.json_response({"coins": coins_of(name), "added": COUPON_COINS})

def setting(key):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else ""

def menu_links():
    return {"free": setting("link_free"), "money": setting("link_money")}

async def save_menu_links(req):
    d = await req.json()
    links = {k: str(d.get(k, "")).strip() for k in ("free", "money")}
    if any(v and not v.startswith(("https://", "http://")) for v in links.values()):
        return err("Link must start with https://")
    for k, v in links.items():
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", ("link_" + k, v))
    db.commit()
    return admin_data()

def admin_data():
    codes = [r[0] for r in db.execute("SELECT code FROM coupons WHERE used_by IS NULL ORDER BY rowid DESC")]
    return web.json_response({"codes": codes, "link": code_link(), "menu": menu_links()})

async def get_coupons(req):
    return admin_data()

async def make_coupons(req):
    n = (await req.json()).get("count")
    if not (isinstance(n, int) and 1 <= n <= 100):
        return err("Enter a number from 1 to 100")
    for _ in range(n):
        db.execute("INSERT INTO coupons(code) VALUES(?)", ("EB-" + secrets.token_hex(5).upper(),))
    db.commit()
    return admin_data()

async def save_link(req):
    link = str((await req.json()).get("link", "")).strip()
    if link and not link.startswith(("https://", "http://")):
        return err("Link must start with https://")
    db.execute("INSERT OR REPLACE INTO settings VALUES('link',?)", (link,))
    db.commit()
    return admin_data()

async def get_key(req):
    raise web.HTTPFound(code_link() or "/key-generator")

async def make_key(req):
    """পাসওয়ার্ড ছাড়াই নতুন রিডিম কোড; স্ক্রিপ্ট দিয়ে ঢালাও বানানো ঠেকাতে মিনিটে ৫টা।"""
    key = "key:" + client_ip(req)
    recent = [t for t in tries.get(key, []) if time.time() - t < 60]
    if len(recent) >= 5:
        return err("Try again in 1 minute", 429)
    tries[key] = recent + [time.time()]
    code = "EB-" + secrets.token_hex(5).upper()
    db.execute("INSERT INTO coupons(code) VALUES(?)", (code,))
    db.commit()
    return web.json_response({"code": code})

def emote_list():
    return [dict(zip(("id", "code", "name", "img", "cat"), e)) for e in db.execute("SELECT id,code,name,img,cat FROM emotes ORDER BY id")]

async def state(req):
    name = user_of(req)
    if not name:
        return err("Please log in", 401)
    row = db.execute("SELECT team,uids FROM users WHERE name=?", (name,)).fetchone() or ("", "")
    return web.json_response({"name": name, "team": row[0], "uids": row[1].split(),
                              "online": bot_status(name) == "online",
                              "coins": coins_of(name), "link": code_link(), "menu": menu_links(), "emotes": emote_list()})

async def play(req):
    name = user_of(req)
    if not name:
        return err("Please log in", 401)
    if JOIN_OFF:
        return err(JOIN_OFF_MSG, 503)
    d = await req.json()
    team = str(d.get("team", "")).strip()
    uids = [str(u).strip() for u in d.get("uids", []) if str(u).strip()][:4]
    code = str(d.get("code", ""))
    if not team.isdigit():
        return err("Enter a valid team code")
    if not (uids and all(u.isdigit() and 5 <= len(u) <= 12 for u in uids) and code.isdigit()):
        return err("Enter at least one valid UID")
    bot = MY_BOTS.get(name)
    if bot is None:
        return err("Add your bot in ALL SERVER ACCOUNT first", 503)
    if bot.online_writer is None:
        return err("Your bot is offline", 503)
    if locks.setdefault(bot, asyncio.Lock()).locked():
        return err("Bot is busy, try again", 429)
    async with locks[bot]:
        if coins_of(name) < 1:
            return err("No coins left. Redeem a code to continue.", 402)
        try:
            # ১) টিমে ঢোকা
            bot._auto_bundle_squad = None
            bot.reset_squad()
            pkt = await bot.JoinSq_original(team, bot.KEY, bot.IV)
            await bot.SEndPacKeT(None, bot.online_writer, "OnLine", pkt)
            print(f"[EMOTE] টিম {team} এ জয়েন পাঠানো হলো")
            try:
                await asyncio.sleep(JOIN_WAIT)
                # ২) ইমোট দেওয়া
                for u in uids:
                    # অ্যাকাউন্টের রিজিয়নের হেডার এবং 0515 (যেটায় জয়েন কাজ করে), দুটোতেই পাঠানো
                    for r in (bot.region, "OTHER"):
                        pkt = await bot.Emote_k(int(u), int(code), bot.KEY, bot.IV, r)
                        await bot.SEndPacKeT(None, bot.online_writer, "OnLine", pkt)
                        print(f"[EMOTE] UID={u} কোড={code} হেডার={pkt[:2].hex()}")
                        await asyncio.sleep(0.3)
                await asyncio.sleep(LEAVE_WAIT)
            finally:
                # ৩) টিম থেকে বের হওয়া
                pkt = await bot.ExiT(int(bot.bot_uid), bot.KEY, bot.IV)
                await bot.SEndPacKeT(None, bot.online_writer, "OnLine", pkt)
                print("[EMOTE] টিম থেকে বের হওয়া পাঠানো হলো")
        except Exception as e:
            print(f"[WEB] {e}")
            return err("Could not send to bot", 500)
        db.execute("UPDATE users SET coins=coins-1 WHERE name=? AND coins>0", (name,))
        db.commit()
    db.execute("UPDATE users SET team=?,uids=? WHERE name=?", (team, " ".join(uids), name))
    db.commit()
    return web.json_response({"ok": True, "coins": coins_of(name)})

def remove_image(fn):
    try:
        os.remove(os.path.join(UP, os.path.basename(fn)))
    except OSError:
        pass

async def add_emote(req):
    d = await req.post()
    code, label, f = str(d.get("code", "")).strip(), str(d.get("name", "")).strip()[:30], d.get("img")
    cat = str(d.get("cat", "all"))
    if not (code.isascii() and code.isdigit() and len(code) == 9):
        return err("Enter a 9-digit emote code")
    if cat not in CATS:
        return err("Choose a category")
    old = db.execute("SELECT img FROM emotes WHERE code=?", (code,)).fetchone()
    if hasattr(f, "file"):
        raw = f.file.read()
        ext = "png" if raw.startswith(b"\x89PNG") else "jpg" if raw.startswith(b"\xff\xd8") else "webp" if raw[8:12] == b"WEBP" else None
        if not ext:
            return err("Only PNG, JPG or WEBP images")
        fn = f"{code}-{secrets.token_hex(3)}.{ext}"       # নতুন নাম, যাতে ব্রাউজার পুরনো ছবি না দেখায়
        with open(os.path.join(UP, fn), "wb") as out:
            out.write(raw)
        if old:
            remove_image(old[0])
    elif old:
        fn = old[0]                                        # এডিটের সময় ছবি না দিলে আগেরটাই থাকবে
    else:
        return err("Choose an image")
    db.execute("INSERT INTO emotes(code,name,img,cat) VALUES(?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name,img=excluded.img,cat=excluded.cat", (code, label, fn, cat))
    db.commit()
    return web.json_response({"ok": True})

async def delete_emote(req):
    row = db.execute("SELECT img FROM emotes WHERE id=?", (int(req.match_info["id"]),)).fetchone()
    if row:
        remove_image(row[0])
    db.execute("DELETE FROM emotes WHERE id=?", (int(req.match_info["id"]),))
    db.commit()
    return web.json_response({"ok": True})

async def delete_all(req):
    for (fn,) in db.execute("SELECT img FROM emotes").fetchall():
        remove_image(fn)
    db.execute("DELETE FROM emotes")
    db.commit()
    return web.json_response({"ok": True})

async def admin_list(req):
    return web.json_response({"emotes": emote_list()})

@web.middleware
async def guard(req, handler):
    if req.method == "POST" and req.headers.get("X-Panel") != "1":
        return err("Not allowed", 403)
    try:
        return await handler(req)
    except web.HTTPRequestEntityTooLarge:
        return err("Image is too big (max 8 MB)", 413)
    except web.HTTPException:
        raise
    except Exception as e:
        print(f"[WEB] {e}")
        return err("Server error, try again", 500)

def page(f):
    async def handler(req):
        return web.FileResponse(os.path.join(BASE, f))
    return handler

async def cache_images(req, res):
    if res.status == 200 and req.path.startswith(("/uploads/", "/logo.png", "/banner.jpg")):
        res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif res.content_type in ("text/html", "application/javascript", "text/javascript"):
        res.headers["Cache-Control"] = "no-cache"

def base_app(prefix, html):
    app = web.Application(middlewares=[guard], client_max_size=8 * 1024 * 1024)
    app.on_response_prepare.append(cache_images)
    app.router.add_get(prefix + "/", page(html))
    app.router.add_get("/logo.png", page("logo.png"))
    app.router.add_get("/banner.jpg", page("banner.jpg"))
    app.router.add_get("/style.css", page("style.css"))
    app.router.add_get("/app.js", page("app.js"))
    app.router.add_static("/uploads", UP)
    return app

def redirect(to):
    async def handler(req):
        raise web.HTTPFound(to)
    return handler

ADMIN_SESSION = 12 * 3600      # অ্যাডমিন লগইন কতক্ষণ থাকবে (সেকেন্ড)

def admin_sign(exp):
    # ':' ইউজারনেমে থাকতে পারে না, তাই ইউজার কুকি দিয়ে অ্যাডমিন কুকি বানানো যায় না
    return sign(f"admin:{exp}:{ADMIN_KEY}")

def is_admin(req):
    if is_local(req):
        return True
    try:
        exp, sig = req.cookies.get("a", "").split(".")
        return hmac.compare_digest(sig, admin_sign(exp)) and int(exp) > time.time()
    except (ValueError, TypeError):
        return False

def is_local(req):
    if os.environ.get("RAILWAY_ENVIRONMENT_ID"):
        return False
    return req.remote == "127.0.0.1" and req.host.split(":")[0] in ("127.0.0.1", "localhost")

async def admin_page(req):
    # এই ফোন থেকে সরাসরি প্যানেল; বাইরে থেকে আগে পাসওয়ার্ড দিয়ে লগইন
    r = web.FileResponse(os.path.join(BASE, "admin.html" if is_admin(req) else "admin-login.html"))
    r.headers["Cache-Control"] = "no-store"
    return r

async def check_admin_key(req):
    """অনুরোধের অ্যাডমিন কী যাচাই; ভুল হলে error রেসপন্স, ঠিক হলে None।"""
    key = "admin:" + client_ip(req)
    recent = [t for t in tries.get(key, []) if time.time() - t < 60]
    if len(recent) >= 5:
        return err("Try again in 1 minute", 429)
    tries[key] = recent + [time.time()]
    given = str((await req.json()).get("key", "")).strip()
    if not hmac.compare_digest(given.encode(), ADMIN_KEY.encode()):
        return err("Wrong admin key", 401)
    return None

async def admin_login(req):
    bad = await check_admin_key(req)
    if bad:
        return bad
    r = web.json_response({"url": "/admin-panel"})
    exp = int(time.time()) + ADMIN_SESSION
    r.set_cookie("a", f"{exp}.{admin_sign(exp)}", httponly=True, samesite="Strict", max_age=ADMIN_SESSION,
                 secure=bool(os.environ.get("RAILWAY_ENVIRONMENT_ID")))
    return r

def admin_only(handler):
    # অ্যাডমিন API: লগইন করা অ্যাডমিন বা এই ফোন (127.0.0.1) ছাড়া চলবে না
    async def check(req):
        if not is_admin(req):
            return err("Please log in", 401)
        return await handler(req)
    return check

def add_admin_api(app, p, wrap=lambda h: h):
    for method, path, handler in (
        ("GET", "/api/coupons", get_coupons), ("POST", "/api/coupons", make_coupons),
        ("POST", "/api/link", save_link), ("POST", "/api/menu-links", save_menu_links),
        ("GET", "/api/emotes", admin_list), ("POST", "/api/emotes", add_emote),
        ("POST", "/api/emotes/{id:\\d+}/delete", delete_emote),
        ("POST", "/api/emotes/delete-all", delete_all)):
        app.router.add_route(method, p + path, wrap(handler))

def add_key_admin(app, p):
    """গোপন কী দেওয়া লিংকের অ্যাডমিন: /<কী>/"""
    app.router.add_get(p, redirect(p + "/"))
    add_admin_api(app, p)

def make_app():
    app = base_app("", "key.html")
    app.router.add_get("/user-panel", page("index.html"))
    app.router.add_get("/account-panel", page("account.html"))
    app.router.add_get("/admin-panel", admin_page)
    app.router.add_post("/api/admin-login", admin_login)
    add_admin_api(app, "/admin-panel", admin_only)
    # শেষে / দিলে বা পুরনো লিংকে গেলে নতুন লিংকে পাঠানো
    for old, new in (("/user-panel/", "/user-panel"), ("/account-panel/", "/account-panel"),
                     ("/admin-panel/", "/admin-panel"), ("/index.html", "/"),
                     ("/account", "/account-panel"), ("/account/", "/account-panel"), ("/account.html", "/account-panel"),
                     ("/admin", "/admin-panel"), ("/admin/", "/admin-panel"), ("/admin.html", "/admin-panel"),
                     ("/key", "/key-generator"), ("/key/", "/key-generator"), ("/key.html", "/key-generator"),
                     ("/key-generator/", "/key-generator"), ("/favicon.ico", "/logo.png")):
        app.router.add_get(old, redirect(new))
    app.router.add_get("/key-generator", page("key.html"))
    app.router.add_get("/get-key", get_key)
    app.router.add_post("/api/key", make_key)
    app.router.add_get("/api/state", state)
    app.router.add_post("/api/auth", auth)
    app.router.add_post("/api/play", play)
    app.router.add_post("/api/redeem", redeem)
    app.router.add_get("/api/mybot", my_bot)
    app.router.add_post("/api/mybot", save_bot)
    app.router.add_post("/api/mybot/delete", remove_bot)
    return app

def make_admin_app():
    p = "/" + ADMIN_KEY
    app = base_app(p, "admin.html")

    async def local_root(req):
        # শুধু এই ফোন থেকে (127.0.0.1) খুললে কী ছাড়াই প্যানেলে যাবে; বাইরে থেকে 404
        host = req.host.split(":")[0]
        if req.remote == "127.0.0.1" and host in ("127.0.0.1", "localhost"):
            raise web.HTTPFound(p + "/")
        raise web.HTTPNotFound()

    app.router.add_get("/", local_root)
    add_key_admin(app, p)
    return app

async def start():
    if runners:
        return
    port = int(os.environ.get("PORT", 8080))
    admin_port = int(os.environ.get("ADMIN_PORT", 8081))
    servers = [(make_app(), port)]
    # Railway-তে একটাই পাবলিক পোর্ট, অ্যাডমিনও মেইন সার্ভারে; আলাদা সার্ভার শুধু নিজের ফোন/PC-তে
    if admin_port != port and not os.environ.get("RAILWAY_ENVIRONMENT_ID"):
        servers.append((make_admin_app(), admin_port))
    for app, p in servers:
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", p).start()
        runners.append(runner)
    print(f"🌐 ইউজার সাইট:  http://সার্ভার-IP:{port}/user-panel")
    print(f"👤 অ্যাকাউন্ট:  http://127.0.0.1:{port}/account-panel")
    print(f"📱 এই ফোনে অ্যাডমিন: http://127.0.0.1:{port}/admin-panel")
    print("🛠 অ্যাডমিন লিংক:  /admin-panel (পাসওয়ার্ড লাগবে)")
