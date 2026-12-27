#!/usr/bin/env python3
"""JaaduStore type Telegram shop bot - catalog, UPI payment, instant key delivery."""
import io
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

import config
import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")

API = f"https://api.telegram.org/bot{config.BOT_TOKEN}"
_session = requests.Session()


# ---------------- telegram api ----------------
def api(method, **params):
    for k, v in list(params.items()):
        if isinstance(v, bool):
            params[k] = str(v).lower()
    r = _session.post(f"{API}/{method}", data=params, timeout=60)
    j = r.json()
    if not j.get("ok"):
        log.warning("%s failed: %s", method, j.get("description"))
    return j


def send(chat_id, text, reply_markup=None, parse_mode=None, photo=None):
    p = {"chat_id": chat_id, "text": text}
    if reply_markup:
        p["reply_markup"] = json.dumps(reply_markup)
    if parse_mode:
        p["parse_mode"] = parse_mode
    if photo:
        return api("sendPhoto", photo=photo, **p)
    return api("sendMessage", **p)


def edit(msg, text, reply_markup=None):
    p = {
        "chat_id": msg["chat"]["id"],
        "message_id": msg["message_id"],
        "text": text,
    }
    if reply_markup:
        p["reply_markup"] = json.dumps(reply_markup)
    return api("editMessageText", **p)


def kb(*rows):
    return {"inline_keyboard": [list(r) for r in rows]}


def btn(text, data):
    return [{"text": text, "callback_data": data}]


def is_admin(uid):
    if uid in config.ADMIN_IDS:
        return True
    row = db.conn().execute("SELECT value FROM settings WHERE key='admin_id'").fetchone()
    return bool(row) and row[0] == str(uid)


def set_admin(uid):
    c = db.conn()
    c.execute(
        "INSERT INTO settings(key,value) VALUES('admin_id',?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(uid),),
    )
    c.commit()


def admin_ids():
    ids = set(config.ADMIN_IDS)
    row = db.conn().execute("SELECT value FROM settings WHERE key='admin_id'").fetchone()
    if row:
        ids.add(int(row[0]))
    return ids


def notify_admins(text, reply_markup=None):
    for a in admin_ids():
        send(a, text, reply_markup=reply_markup)


def money(n):
    return f"₹{n}"


# ---------------- messages ----------------
WELCOME = (
    "👋 *{shop}*\n\n"
    "🔥 Premium products with *instant delivery*\n"
    "Payment complete → key turant aapke paas.\n\n"
    "Neeche se kuch chuniye 👇"
)

HELP = (
    "📖 *Help*\n\n"
    "🛍 /shop — saare products dekho\n"
    "🛒 /orders — apne orders ka status\n"
    "💳 Payment UPI se hoti hai, screenshot ya UTR bhejo\n"
    "✅ Admin approve karte hi key deliver ho jati hai\n"
    "🆘 Support: {support}"
)


def shop_text():
    prods = db.list_products()
    if not prods:
        return "Abhi koi product available nahi hai, jaldi aa raha hai! 🔜"
    lines = ["🛍 *Products*\n"]
    for p in prods:
        st = db.stock_count(p["id"])
        badge = "✅" if st else "❌"
        lines.append(
            f"{badge} *{p['id']}. {p['name']}* — {money(p['price'])}  `[{st} keys]`"
        )
    return "\n".join(lines)


def shop_keyboard():
    rows = []
    for p in db.list_products():
        rows.append([{"text": f"{p['name']} — {money(p['price'])}", "callback_data": f"p:{p['id']}"}])
    rows.append([{"text": "📞 Support", "callback_data": "help"}])
    return kb(*rows)


def product_text(p):
    st = db.stock_count(p["id"])
    d = p["description"] or "No description."
    return (
        f"📦 *{p['name']}*\n\n"
        f"💲 Price: *{money(p['price'])}*\n"
        f"🔑 Stock: *{st} keys*\n\n"
        f"{d}"
    )


def product_keyboard(p):
    st = db.stock_count(p["id"])
    rows = []
    if st:
        rows.append([{"text": f"🛒 Buy — {money(p['price'])}", "callback_data": f"b:{p['id']}"}])
    else:
        rows.append([{"text": "❌ Out of stock", "callback_data": "noop"}])
    rows.append([{"text": "⬅️ Back to Shop", "callback_data": "shop"}])
    return kb(*rows)


def qty_keyboard(pid):
    return kb(
        [{"text": f"{n} piece{'s' if n > 1 else ''} — {money(n * db.get_product(pid)['price'])}",
          "callback_data": f"q:{pid}:{n}"} for n in (1, 2, 5, 10)],
        [{"text": "⬅️ Back", "callback_data": f"p:{pid}"}],
    )


def payment_text(order, p):
    return (
        f"🧾 *Payment for Order #{order['id']}*\n\n"
        f"📦 {p['name']} × {order['qty']}\n"
        f"💰 Amount: *{money(order['amount'])}*\n\n"
        f"📲 UPI ID: `{config.UPI_ID}`\n\n"
        f"*Steps:*\n"
        f"1. UPI se exactly {money(order['amount'])} pay karo\n"
        f"2. *Screenshot* ya *12-digit UTR number* yahan bhejo\n"
        f"3. Approve hote hi key turant deliver ho jayegi ✅"
    )


def orders_text(uid):
    rows = db.user_orders(uid)
    if not rows:
        return "Aapka koi order nahi hai abhi. 🛍 /shop se shuru karo."
    icons = {"pending": "⏳", "completed": "✅", "declined": "❌", "approved": "✅"}
    lines = ["🛒 *My Orders*\n"]
    for o in rows:
        p = db.get_product(o["product_id"])
        lines.append(
            f"{icons.get(o['status'], '•')} #{o['id']} — {p['name'] if p else '?'} × {o['qty']} "
            f"— {money(o['amount'])} — `{o['status']}`"
        )
    return "\n".join(lines)


def admin_order_text(o):
    p = db.get_product(o["product_id"])
    u = db.conn().execute("SELECT * FROM users WHERE user_id=?", (o["user_id"],)).fetchone()
    uname = f"@{u['username']}" if u and u["username"] else str(o["user_id"])
    txt = (
        f"🔔 *New/Pending Order #{o['id']}*\n\n"
        f"👤 {uname} (`{o['user_id']}`)\n"
        f"📦 {p['name'] if p else '?'} × {o['qty']}\n"
        f"💰 {money(o['amount'])}\n"
        f"📝 UTR: {o['utr'] or '—'}\n"
        f"📅 {time.strftime('%Y-%m-%d %H:%M', time.localtime(o['created_at']))}"
    )
    return txt


def order_buttons(o):
    return kb(
        [
            {"text": "✅ Approve & Deliver Key", "callback_data": f"ap:{o['id']}"},
            {"text": "❌ Decline", "callback_data": f"dc:{o['id']}"},
        ],
        [{"text": "📋 Pending Orders", "callback_data": "pend"}],
    )


# ---------------- command handlers ----------------
def h_start(msg):
    u = msg["from"]
    db.save_user(u["id"], u.get("username"), u.get("first_name", ""))
    send(
        u["id"],
        WELCOME.format(shop=config.SHOP_NAME),
        reply_markup=kb(
            [{"text": "🛍 Shop", "callback_data": "shop"}],
            [{"text": "🛒 My Orders", "callback_data": "orders"}],
            [{"text": "📖 Help", "callback_data": "help"}],
        ),
        parse_mode="Markdown",
    )


def h_shop(msg):
    uid = msg["from"]["id"]
    send(uid, shop_text(), reply_markup=shop_keyboard(), parse_mode="Markdown")


def h_orders(msg):
    uid = msg["from"]["id"]
    send(uid, orders_text(uid), parse_mode="Markdown")


def h_help(msg):
    uid = msg["from"]["id"]
    send(uid, HELP.format(support=config.SUPPORT_USERNAME), parse_mode="Markdown")


def h_claim(msg):
    uid = msg["from"]["id"]
    row = db.conn().execute("SELECT value FROM settings WHERE key='admin_id'").fetchone()
    if row or config.ADMIN_IDS:
        send(uid, "Admin already set. ⛔")
        return
    set_admin(uid)
    send(uid, f"✅ Aap ab bot ke admin hain (`{uid}`).\nCommands: /addproduct /addkeys /pending /stats /broadcast", parse_mode="Markdown")


def parse_args(text):
    # /cmd a|b|c   -> list
    parts = text.split(None, 1)
    if len(parts) < 2:
        return []
    return [x.strip() for x in parts[1].split("|")]


def h_addproduct(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    args = parse_args(msg["text"])
    if len(args) < 2:
        return send(uid, "Usage: `/addproduct Name|Price|Description(optional)`\nExample: `/addproduct VIP Pass|299|1 month premium`", parse_mode="Markdown")
    name, price = args[0], args[1]
    desc = args[2] if len(args) > 2 else ""
    try:
        price = int(price)
    except ValueError:
        return send(uid, "Price number hona chahiye.")
    pid = db.add_product(name, price, desc)
    send(uid, f"✅ Product #{pid} added: {name} — {money(price)}")


def h_setprice(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    args = parse_args(msg["text"])
    if len(args) < 2:
        return send(uid, "Usage: `/setprice product_id|new_price`", parse_mode="Markdown")
    p = db.get_product(int(args[0]))
    if not p:
        return send(uid, "Product nahi mila.")
    db.set_product(p["id"], price=int(args[1]))
    send(uid, f"✅ {p['name']} price = {money(int(args[1]))}")


def h_delproduct(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    args = parse_args(msg["text"])
    if not args:
        return send(uid, "Usage: `/delproduct product_id`", parse_mode="Markdown")
    p = db.get_product(int(args[0]))
    if not p:
        return send(uid, "Product nahi mila.")
    db.set_product(p["id"], active=0)
    send(uid, f"🗑 {p['name']} hide ho gaya.")


def h_addkeys(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    args = parse_args(msg["text"])
    if len(args) < 2:
        return send(uid, "Usage: `/addkeys product_id|key1,key2,key3...`\nYa reply ke saath: `/addkeys product_id` + keys ek line me", parse_mode="Markdown")
    pid = int(args[0])
    p = db.get_product(pid)
    if not p:
        return send(uid, "Product nahi mila.")
    keys = args[1].replace(",", "\n").split("\n")
    n = db.add_keys(pid, keys)
    send(uid, f"✅ {n} keys added to {p['name']} | Stock: {db.stock_count(pid)}")


def h_stock(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    lines = ["🔑 *Stock*\n"]
    for p in db.list_products(active_only=False):
        lines.append(f"• {p['name']} (#{p['id']}): {db.stock_count(p['id'])} available")
    send(uid, "\n".join(lines), parse_mode="Markdown")


def h_pending(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    rows = db.pending_orders()
    if not rows:
        return send(uid, "✅ Koi pending order nahi.")
    for o in rows:
        send(uid, admin_order_text(o), reply_markup=order_buttons(o), parse_mode="Markdown")


def h_stats(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    s = db.stats()
    send(
        uid,
        "📊 *Stats*\n\n"
        f"Users: {s['users']}\nProducts: {s['products']}\nKeys in stock: {s['keys']}\n"
        f"Pending orders: {s['pending']}\nCompleted orders: {s['done']}\n"
        f"Revenue: {money(s['revenue'])}",
        parse_mode="Markdown",
    )


def h_broadcast(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    args = parse_args(msg["text"])
    if not args:
        return send(uid, "Usage: `/broadcast Your message`", parse_mode="Markdown")
    text = msg["text"].split(None, 1)[1]
    ids = db.all_user_ids()
    ok = 0
    for tgt in ids:
        if api("sendMessage", chat_id=tgt, text=text).get("ok"):
            ok += 1
    send(uid, f"📣 Broadcast sent to {ok}/{len(ids)} users.")


def h_upi(msg):
    uid = msg["from"]["id"]
    if not is_admin(uid):
        return send(uid, "⛔ Admin only.")
    args = parse_args(msg["text"])
    if not args:
        return send(uid, f"Current UPI: `{config.UPI_ID}`\nUsage: `/upi newid@upi`", parse_mode="Markdown")
    config.UPI_ID = args[0]
    send(uid, f"✅ UPI ID set: `{config.UPI_ID}`", parse_mode="Markdown")


# ---------------- callback handlers ----------------
def on_callback(cb):
    uid = cb["from"]["id"]
    data = cb["data"]
    msg = cb["message"]
    parts = data.split(":")
    action = parts[0]

    if action == "shop":
        return edit(msg, shop_text(), shop_keyboard())
    if action == "help":
        return edit(msg, HELP.format(support=config.SUPPORT_USERNAME),
                    kb([{"text": "⬅️ Back", "callback_data": "shop"}]))
    if action == "orders":
        return edit(msg, orders_text(uid), kb([{"text": "⬅️ Back", "callback_data": "shop"}]))
    if action == "noop":
        return api("answerCallbackQuery", callback_query_id=cb["id"], text="Out of stock ❌")

    if action == "p":
        p = db.get_product(int(parts[1]))
        if not p:
            return edit(msg, "Product nahi mila.")
        return edit(msg, product_text(p), product_keyboard(p))

    if action == "b":
        p = db.get_product(int(parts[1]))
        if not p:
            return edit(msg, "Product nahi mila.")
        return edit(msg, f"📦 *{p['name']}*\nKitne pieces chahiye?", qty_keyboard(p["id"]))

    if action == "q":
        p = db.get_product(int(parts[1]))
        qty = int(parts[2])
        if not p:
            return edit(msg, "Product nahi mila.")
        if db.stock_count(p["id"]) < qty:
            return edit(msg, "❌ Stock kam hai, kam quantity try karo.",
                        kb([{"text": "⬅️ Back", "callback_data": f"p:{p['id']}"}]))
        oid = db.create_order(uid, p["id"], qty, p["price"] * qty)
        o = db.get_order(oid)
        notify_admins(f"🆕 Order #{oid} created (awaiting payment) — {money(o['amount'])}")
        send(uid, payment_text(o, p), parse_mode="Markdown",
             reply_markup=kb([{"text": "🛒 My Orders", "callback_data": "orders"}]))
        return edit(msg, f"✅ Order #{oid} ban gaya. Payment screenshot/UTR yahan bhejo 👇",
                    kb([{"text": "🛒 My Orders", "callback_data": "orders"}]))

    # admin actions
    if action == "ap":
        if not is_admin(uid):
            return api("answerCallbackQuery", callback_query_id=cb["id"], text="⛔")
        return approve_order(int(parts[1]), msg)
    if action == "dc":
        if not is_admin(uid):
            return api("answerCallbackQuery", callback_query_id=cb["id"], text="⛔")
        o = db.get_order(int(parts[1]))
        if not o or o["status"] != "pending":
            return edit(msg, "Already decided. ✅")
        db.set_order(o["id"], status="declined", decided_at=int(time.time()))
        send(o["user_id"], f"❌ Order #{o['id']} decline ho gaya. Koi issue ho to {config.SUPPORT_USERNAME} contact karo.", parse_mode="Markdown")
        return edit(msg, f"❌ Order #{o['id']} declined.")
    if action == "pend":
        if not is_admin(uid):
            return api("answerCallbackQuery", callback_query_id=cb["id"], text="⛔")
        rows = db.pending_orders()
        if not rows:
            return edit(msg, "✅ Koi pending order nahi.")
        return edit(msg, f"⏳ {len(rows)} pending order. /pending likh kar dekho.")


def approve_order(oid, msg=None):
    o = db.get_order(oid)
    if not o or o["status"] != "pending":
        if msg:
            return edit(msg, "Already decided. ✅")
        return
    keys = db.take_keys(o["product_id"], o["id"], o["qty"])
    if keys is None:
        p = db.get_product(o["product_id"])
        notify_admins(f"⚠️ Order #{oid} approve nahi ho saka — stock kam hai for {p['name'] if p else '?'}. /addkeys se stock badhao.")
        if msg:
            return edit(msg, "❌ Stock kam hai — pehle /addkeys se keys add karo.")
        return
    db.set_order(o["id"], status="completed", decided_at=int(time.time()))
    p = db.get_product(o["product_id"])
    key_lines = "\n".join(f"`{i+1}. {k}`" for i, k in enumerate(keys))
    send(
        o["user_id"],
        f"✅ *Payment Approved!*\n\n🧾 Order #{o['id']}\n📦 {p['name'] if p else '?'} × {o['qty']}\n\n"
        f"🔑 *Your Keys:*\n{key_lines}\n\n"
        f"Copy karo aur use karo. Enjoy! 🚀\nSupport: {config.SUPPORT_USERNAME}",
        parse_mode="Markdown",
    )
    if msg:
        return edit(msg, f"✅ Order #{oid} delivered — {len(keys)} key(s) sent.")


# ---------------- payment proof (text/photo) ----------------
def handle_proof(msg):
    uid = msg["from"]["id"]
    o = db.latest_pending(uid)
    if not o:
        return False
    if msg.get("photo"):
        file_id = msg["photo"][-1]["file_id"]
        db.set_order(o["id"], screenshot=file_id)
        detail = "📷 Screenshot received"
    else:
        text = msg.get("text", "").strip()
        if len(text) < 4:
            return False
        db.set_order(o["id"], utr=text)
        detail = f"📝 UTR/Ref: {text}"
    p = db.get_product(o["product_id"])
    try:
        api(
            "forwardMessage",
            chat_id=msg["chat"]["id"],
            from_chat_id=msg["chat"]["id"],
            message_id=msg["message_id"],
        )
    except Exception:
        pass
    notify_admins(
        f"💰 Payment proof for Order #{o['id']} ({money(o['amount'])})\n"
        f"📦 {p['name'] if p else '?'} × {o['qty']}\n{detail}\n👤 {uid}",
        reply_markup=order_buttons(db.get_order(o["id"])),
    )
    send(
        uid,
        f"✅ Payment proof mil gaya for Order #{o['id']}. Admin approve karte hi key deliver ho jayegi ⏳",
        reply_markup=kb([{"text": "🛒 My Orders", "callback_data": "orders"}]),
    )
    return True


# ---------------- update loop ----------------
COMMANDS = {
    "/start": h_start,
    "/shop": h_shop,
    "/orders": h_orders,
    "/help": h_help,
    "/claim": h_claim,
    "/addproduct": h_addproduct,
    "/setprice": h_setprice,
    "/delproduct": h_delproduct,
    "/addkeys": h_addkeys,
    "/stock": h_stock,
    "/pending": h_pending,
    "/stats": h_stats,
    "/broadcast": h_broadcast,
    "/upi": h_upi,
}


def handle_update(u):
    if "callback_query" in u:
        try:
            on_callback(u["callback_query"])
        except Exception:
            log.exception("callback failed")
        return
    msg = u.get("message") or u.get("edited_message")
    if not msg or not msg.get("from") or msg["from"].get("is_bot"):
        return
    text = msg.get("text", "")
    uid = msg["from"]["id"]
    db.save_user(uid, msg["from"].get("username"), msg["from"].get("first_name", ""))
    cmd = text.split()[0].split("@")[0].lower() if text else ""
    if cmd in COMMANDS:
        try:
            COMMANDS[cmd](msg)
        except Exception:
            log.exception("cmd %s failed", cmd)
            send(uid, "⚠️ Kuch error hua, dobara try karo.")
        return
    if cmd.startswith("/"):
        return  # unknown command
    try:
        handle_proof(msg)
    except Exception:
        log.exception("proof failed")


def poll():
    offset = 0
    while True:
        try:
            r = api("getUpdates", offset=offset, timeout=30, allowed_updates=["message", "callback_query"])
            if not r.get("ok"):
                time.sleep(3)
                continue
            for u in r["result"]:
                offset = u["update_id"] + 1
                handle_update(u)
        except requests.RequestException as e:
            log.warning("network: %s", e)
            time.sleep(5)
        except Exception:
            log.exception("poll error")
            time.sleep(3)


# ---------------- health server (for Render) ----------------
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"JaaduStore bot is running 24/7"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def serve_health():
    ThreadingHTTPServer(("0.0.0.0", config.PORT), Health).serve_forever()


def main():
    db.init()
    c = db.conn()
    c.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")
    c.commit()
    if not c.execute("SELECT value FROM settings WHERE key='seeded'").fetchone():
        db.seed_demo()
        c.execute("INSERT INTO settings(key,value) VALUES('seeded','1')")
        c.commit()
    threading.Thread(target=serve_health, daemon=True).start()
    log.info("bot starting, health on :%s", config.PORT)
    # clear webhook, then long-poll forever
    api("deleteWebhook")
    poll()


if __name__ == "__main__":
    main()
