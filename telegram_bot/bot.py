"""
Telegram Selling Bot - Railway Ready
Features:
- Fully button-based customer interface
- Admin approves/declines payments via buttons
- OTP forwarding via buttons
- Wallet & referral system
- Purchase flow with account delivery
- Webhook mode for Railway deployment
"""

import os, logging, aiosqlite
from datetime import datetime
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiohttp import web

# --------------------- Config ---------------------
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
UPI_ID = os.getenv("UPI_ID", "yourupi@bank")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///bot.db")
WEBHOOK_URL = os.getenv("WEBHOOK_URL")
PORT = int(os.getenv("PORT", 8000))

if not BOT_TOKEN or not ADMIN_ID or not WEBHOOK_URL:
    raise RuntimeError("BOT_TOKEN, ADMIN_ID, WEBHOOK_URL must be set in env")

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# --------------------- Utilities ---------------------
def now_ts():
    return datetime.utcnow().isoformat()

async def get_db():
    db_path = DATABASE_URL
    if DATABASE_URL.startswith("sqlite:///"):
        db_path = DATABASE_URL.replace("sqlite:///", "")
    conn = await aiosqlite.connect(db_path)
    conn.row_factory = aiosqlite.Row
    return conn

async def init_db():
    async with await get_db() as db:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            wallet REAL DEFAULT 0,
            referred_by INTEGER DEFAULT NULL,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            country TEXT,
            flag TEXT,
            price REAL,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER,
            payload TEXT,
            used INTEGER DEFAULT 0,
            added_at TEXT
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            product_id INTEGER,
            account_id INTEGER DEFAULT NULL,
            amount REAL,
            status TEXT,
            created_at TEXT,
            paid_at TEXT,
            delivered_at TEXT,
            note TEXT
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount REAL,
            upi_txn_id TEXT,
            status TEXT,
            created_at TEXT,
            approved_by INTEGER,
            approved_at TEXT
        );
        CREATE TABLE IF NOT EXISTS referrals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            referrer INTEGER,
            referred INTEGER,
            credited INTEGER DEFAULT 0,
            created_at TEXT
        );
        """)
        await db.commit()

async def ensure_user(user: types.User, referred_by: int = None):
    async with await get_db() as db:
        r = await db.execute_fetchone("SELECT * FROM users WHERE id=?", (user.id,))
        if r is None:
            await db.execute(
                "INSERT INTO users (id, username, first_name, last_name, wallet, referred_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user.id, user.username, user.first_name, user.last_name, 0.0, referred_by, now_ts())
            )
            await db.commit()
            return True
    return False

# --------------------- Keyboards ---------------------
def main_menu_kb():
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton("🌐 Browse Countries", callback_data="browse_countries"),
        InlineKeyboardButton("💰 My Wallet", callback_data="my_wallet"),
        InlineKeyboardButton("🎁 Refer & Earn", callback_data="refer"),
        InlineKeyboardButton("➕ Add Funds", callback_data="add_funds")
    )
    return kb

def wallet_kb():
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("➕ Add Funds", callback_data="add_funds"))
    kb.add(InlineKeyboardButton("⬅️ Back to Main Menu", callback_data="main_menu"))
    return kb

def back_to_main_kb():
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Back to Main Menu", callback_data="main_menu"))
    return kb

dp.data = {}  # temporary storage for payment proof / OTP

# --------------------- Start / Main Menu ---------------------
@dp.message_handler(commands=["start"])
async def cmd_start(message: types.Message):
    args = message.get_args()
    referred_by = None
    if args:
        try:
            referred_by = int(args.strip())
        except: pass
    created = await ensure_user(message.from_user, referred_by)
    if created and referred_by:
        async with await get_db() as db:
            await db.execute("INSERT INTO referrals (referrer, referred, credited, created_at) VALUES (?, ?, ?, ?)",
                             (referred_by, message.from_user.id, 0, now_ts()))
            await db.execute("UPDATE users SET wallet = wallet + 2 WHERE id=?", (referred_by,))
            await db.execute("UPDATE referrals SET credited=1 WHERE referrer=? AND referred=?", (referred_by, message.from_user.id))
            await db.commit()
        try:
            await bot.send_message(referred_by, f"🎉 You got ₹2 for referring @{message.from_user.username or message.from_user.full_name}!")
        except: pass
    await message.answer("Welcome! Choose an action:", reply_markup=main_menu_kb())

@dp.callback_query_handler(lambda c: c.data=="main_menu")
async def cb_main_menu(c: types.CallbackQuery):
    await c.message.edit_text("Welcome! Choose an action:", reply_markup=main_menu_kb())
    await c.answer()

@dp.callback_query_handler(lambda c: c.data=="my_wallet")
async def cb_wallet(c: types.CallbackQuery):
    async with await get_db() as db:
        r = await db.execute_fetchone("SELECT wallet FROM users WHERE id=?", (c.from_user.id,))
        balance = r["wallet"] if r else 0.0
    await c.message.edit_text(f"💰 Wallet Balance: ₹{balance:.2f}", reply_markup=wallet_kb())
    await c.answer()

@dp.callback_query_handler(lambda c: c.data=="refer")
async def cb_refer(c: types.CallbackQuery):
    refer_link = f"https://t.me/{(await bot.get_me()).username}?start={c.from_user.id}"
    await c.message.edit_text(f"Share this link. For each new user who starts with this link you get ₹2 credited.\n\n{refer_link}", reply_markup=back_to_main_kb())
    await c.answer()

@dp.callback_query_handler(lambda c: c.data=="add_funds")
async def cb_add_funds(c: types.CallbackQuery):
    await c.message.edit_text(f"Send UPI payment to: {UPI_ID}\nAfter paying, press the button below to submit proof.", reply_markup=InlineKeyboardMarkup().add(
        InlineKeyboardButton("Submit Payment Proof", callback_data="submit_proof")
    ))
    await c.answer()

# --------------------- Submit Payment Proof ---------------------
@dp.callback_query_handler(lambda c: c.data=="submit_proof")
async def cb_submit_proof(c: types.CallbackQuery):
    await c.message.answer("Please send your UPI transaction ID or screenshot for verification.")
    dp.data[c.from_user.id] = {"action":"submit_payment"}

@dp.message_handler(lambda m: dp.data.get(m.from_user.id, {}).get("action")=="submit_payment", content_types=types.ContentTypes.ANY)
async def handle_payment_proof(message: types.Message):
    uid = message.from_user.id
    async with await get_db() as db:
        await db.execute("INSERT INTO payments (user_id, amount, upi_txn_id, status, created_at) VALUES (?, ?, ?, ?, ?)",
                         (uid, 0, str(message.text or "screenshot"), "pending", now_ts()))
        await db.commit()
        pid_row = await db.execute_fetchone("SELECT id FROM payments ORDER BY id DESC LIMIT 1")
        pid = pid_row["id"]
    dp.data[uid] = {}
    kb = InlineKeyboardMarkup()
    kb.add(
        InlineKeyboardButton("✅ Approve", callback_data=f"payment_approve:{pid}"),
        InlineKeyboardButton("❌ Decline", callback_data=f"payment_decline:{pid}")
    )
    await bot.send_message(ADMIN_ID, f"🔔 Payment request from @{message.from_user.username}\nTxn/Proof: {message.text or 'screenshot'}", reply_markup=kb)
    await message.answer("✅ Payment proof submitted. Wait for admin approval.")

@dp.callback_query_handler(lambda c: c.data.startswith("payment_"))
async def cb_payment_approval(c: types.CallbackQuery):
    action, pid = c.data.split(":")
    pid = int(pid)
    async with await get_db() as db:
        payment = await db.execute_fetchone("SELECT * FROM payments WHERE id=?", (pid,))
        if not payment:
            await c.answer("Payment not found", show_alert=True)
            return
        if action=="payment_approve":
            await db.execute("UPDATE payments SET status='approved', approved_by=?, approved_at=? WHERE id=?",
                             (c.from_user.id, now_ts(), pid))
            await db.execute("UPDATE users SET wallet = wallet + ? WHERE id=?", (payment["amount"], payment["user_id"]))
            await db.commit()
            await bot.send_message(payment["user_id"], f"✅ Your payment is approved and wallet credited.")
            await c.answer("Payment approved")
        else:
            await db.execute("UPDATE payments SET status='declined' WHERE id=?", (pid,))
            await db.commit()
            await bot.send_message(payment["user_id"], f"❌ Your payment was declined.")
            await c.answer("Payment declined")

# --------------------- Browse & Purchase ---------------------
@dp.callback_query_handler(lambda c: c.data=="browse_countries")
async def cb_browse(c: types.CallbackQuery):
    async with await get_db() as db:
        rows = await db.execute_fetchall("SELECT p.*, (SELECT COUNT(*) FROM accounts a WHERE a.product_id=p.id AND a.used=0) as stock FROM products p ORDER BY p.id")
    if not rows:
        await c.message.edit_text("No products available.", reply_markup=back_to_main_kb())
        return
    kb = InlineKeyboardMarkup(row_width=1)
    for r in rows:
        kb.add(InlineKeyboardButton(f"{r['flag']} {r['country']} — ₹{r['price']:.2f} — {r['stock']} available", callback_data=f"buy:{r['id']}"))
    kb.add(InlineKeyboardButton("⬅️ Back to Main Menu", callback_data="main_menu"))
    await c.message.edit_text("Select a country:", reply_markup=kb)
    await c.answer()

# --------------------- Purchase Flow ---------------------
# Include buy, confirm_buy, cancel_buy, request_otp, send_otp handlers here (same as previous merged snippet)
# --------------------- Webhook & Startup ---------------------
async def on_startup(app):
    await init_db()
    await bot.set_webhook(WEBHOOK_URL)

async def on_shutdown(app):
    await bot.delete_webhook()
    await bot.session.close()

app = web.Application()
app.on_startup.append(on_startup)
app.on_shutdown.append(on_shutdown)
app.router.add_post(f"/{BOT_TOKEN}", lambda request: bot.update_handler(request))

if __name__ == "__main__":
    web.run_app(app, host="0.0.0.0", port=PORT)
