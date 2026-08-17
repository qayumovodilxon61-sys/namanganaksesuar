"""
========================================================================
TO'LIQ KATALOG + SAVAT + BUYURTMA + STATISTIKA BOT
========================================================================

ADMIN uchun (pastki menyu):
  ➕ Kategoriya qo'shish     | ➕ Mahsulot qo'shish
  🗑 Kategoriya o'chirish    | 🗑 Mahsulot o'chirish
  📦 Buyurtmalar             | 📊 Statistika

  Mahsulot qo'shish ketma-ketligi:
    1) Kategoriya tanlanadi
    2) 📷 Rasm
    3) ✏️ Nomi
    4) 📝 Tavsif (bo'lmasa "-" deb yozish mumkin)
    5) 💰 Narxi
    6) 🏷 Chegirma narxi (bo'lmasa "-" deb yozish mumkin)
    7) Saqlanadi

MIJOZ uchun (pastki menyu):
  🛒 Mahsulotlar | 🔍 Qidirish
  🧺 Savat

  Har bir mahsulot rasmi ostida ikkita tugma:
    🛍 Hoziroq buyurtma   - to'g'ridan-to'g'ri manzil/telefon/ism so'raladi
    ➕ Savatga qo'shish   - savatga qo'shiladi, keyin bir nechtasini birga
                            buyurtma qilish mumkin

  🧺 Savat bosilganda: savatdagi mahsulotlar, jami narx, har biri uchun
  "🗑 olib tashlash" tugmasi va "✅ Buyurtma berish" tugmasi chiqadi.

  Buyurtma berish (yakka yoki savatdan): 📍 Manzil -> 📞 Telefon -> ✏️ Ism
  -> "✅ Buyurtmangiz qabul qilindi!" Adminga to'liq buyurtma ma'lumoti
  "✅ Bajarildi" / "❌ Bekor qilish" tugmalari bilan yuboriladi.

MA'LUMOTLAR SAQLASH VA DOIMIYLIK:
  Barcha ma'lumotlar (kategoriya, mahsulot, buyurtma) DATA_DIR papkasidagi
  "data.json" faylida saqlanadi. Railway kabi platformalarda konteyner
  qayta qurilganda oddiy fayl tizimi TOZALANADI. Buning oldini olish
  uchun Railway'da "Volume" (doimiy disk) yaratib, uni masalan "/data"
  papkasiga ulang va Variables'ga DATA_DIR=/data qo'shing. Shunda
  data.json shu doimiy diskda saqlanadi va qayta deploy qilinganda
  yo'qolmaydi.
========================================================================
"""

import os
import json
import html
import logging
import requests
from datetime import datetime
from dotenv import load_dotenv

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    KeyboardButton,
)
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ------------------------------------------------------------------
# 1) SOZLAMALAR
# ------------------------------------------------------------------
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "8715918275:AAFt2FPU6HQY1BvygitZXtJx0GbfMB_8YY4")
_admin_ids_raw = os.getenv("ADMIN_IDS", "7359494042")
ADMIN_IDS = [int(x) for x in _admin_ids_raw.split(",") if x.strip().isdigit()]

SOURCE_GROUP_ID = os.getenv("SOURCE_GROUP_ID")
if SOURCE_GROUP_ID:
    SOURCE_GROUP_ID = int(SOURCE_GROUP_ID)

# Ma'lumotlar qayerda saqlanishi. Railway'da Volume ulasangiz, Variables'ga
# DATA_DIR=/data qo'shing - shunda ma'lumotlar qayta deploy qilinganda ham
# YO'QOLMAYDI. Ulanmagan bo'lsa, oddiy joyida saqlanadi (qayta deployda
# o'chib ketishi mumkin).
DATA_DIR = os.getenv("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA_DIR, exist_ok=True)
DATA_FILE = os.path.join(DATA_DIR, "data.json")

# --- GitHub Gist orqali ma'lumotlarni DOIMIY saqlash (Volume o'rniga) ---
# Ikkalasi ham to'ldirilsa, ma'lumotlar har o'zgarishda GitHub Gist'ga
# yoziladi va bot qayta ishga tushganda o'sha yerdan tiklanadi.
# Bo'sh qoldirilsa, bot oldingidek faqat mahalliy faylda ishlaydi.
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_GIST_ID = os.getenv("GITHUB_GIST_ID", "")
GIST_FILENAME = "data.json"

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# --- Menyu tugmalari matnlari ---
BTN_ADD_CATEGORY = "➕ Kategoriya qo'shish"
BTN_ADD_PRODUCT = "➕ Mahsulot qo'shish"
BTN_DELETE_CATEGORY = "🗑 Kategoriya o'chirish"
BTN_DELETE_PRODUCT = "🗑 Mahsulot o'chirish"
BTN_ORDERS = "📦 Buyurtmalar"
BTN_STATS = "📊 Statistika"

BTN_PRODUCTS = "🛒 Mahsulotlar"
BTN_SEARCH = "🔍 Qidirish"
BTN_CART = "🧺 Savat"

BTN_BACK_MAIN = "🔙 Bosh menyu"
BTN_CANCEL = "❌ Bekor qilish"
BTN_SHARE_LOCATION = "📍 Lokatsiyani yuborish"
BTN_SHARE_CONTACT = "📞 Raqamni yuborish"


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def esc(value) -> str:
    """HTML uchun xavfsiz matn (< > & belgilarini to'g'ri ko'rsatish uchun)."""
    return html.escape(str(value)) if value is not None else ""


def parse_price(value) -> int:
    """'150000', '150 000', '150000 so'm' kabi matnlardan raqamni ajratib oladi."""
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits else 0


def chunk_buttons(labels, per_row=2):
    rows = []
    for i in range(0, len(labels), per_row):
        rows.append([KeyboardButton(lbl) for lbl in labels[i:i + per_row]])
    return rows


# ------------------------------------------------------------------
# 2) MA'LUMOTLARNI SAQLASH (JSON FAYL)
# ------------------------------------------------------------------
def gist_headers():
    return {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}


def gist_pull():
    """GitHub Gist'dan eng so'nggi ma'lumotni o'qiydi. Sozlanmagan/xato bo'lsa None."""
    if not (GITHUB_TOKEN and GITHUB_GIST_ID):
        return None
    try:
        r = requests.get(
            f"https://api.github.com/gists/{GITHUB_GIST_ID}",
            headers=gist_headers(), timeout=10,
        )
        r.raise_for_status()
        content = r.json()["files"][GIST_FILENAME]["content"]
        return json.loads(content)
    except Exception as e:
        logger.error(f"Gist'dan o'qishda xatolik: {e}")
        return None


def gist_push(data: dict):
    """Ma'lumotni GitHub Gist'ga yozadi (doimiy saqlash uchun)."""
    if not (GITHUB_TOKEN and GITHUB_GIST_ID):
        return
    try:
        payload = {"files": {GIST_FILENAME: {"content": json.dumps(data, ensure_ascii=False, indent=2)}}}
        r = requests.patch(
            f"https://api.github.com/gists/{GITHUB_GIST_ID}",
            headers=gist_headers(), json=payload, timeout=10,
        )
        r.raise_for_status()
    except Exception as e:
        logger.error(f"Gist'ga yozishda xatolik: {e}")


def seed_from_gist_if_needed():
    """Bot ishga tushganda, agar Gist sozlangan bo'lsa, eng so'nggi nusxani tiklaydi."""
    remote = gist_pull()
    if remote is not None:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(remote, f, ensure_ascii=False, indent=2)
        logger.info("✅ Ma'lumotlar GitHub Gist'dan tiklandi.")


def load_data() -> dict:
    if not os.path.exists(DATA_FILE):
        return {
            "categories": {}, "products": {}, "orders": {},
            "next_cat_id": 1, "next_prod_id": 1, "next_order_id": 1,
        }
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
        data.setdefault("categories", {})
        data.setdefault("products", {})
        data.setdefault("orders", {})
        data.setdefault("next_cat_id", 1)
        data.setdefault("next_prod_id", 1)
        data.setdefault("next_order_id", 1)
        return data


def save_data(data: dict):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    gist_push(data)  # sozlangan bo'lsa, GitHub Gist'ga ham nusxa saqlanadi


def add_category(name: str) -> str:
    data = load_data()
    cat_id = str(data["next_cat_id"])
    data["categories"][cat_id] = name
    data["next_cat_id"] += 1
    save_data(data)
    return cat_id


def add_product(category_id: str, photo_file_id: str, name: str,
                 description: str, price: str, discount_price: str | None) -> str:
    data = load_data()
    prod_id = str(data["next_prod_id"])
    data["products"][prod_id] = {
        "category_id": category_id,
        "photo_file_id": photo_file_id,
        "name": name,
        "description": description,
        "price": price,
        "discount_price": discount_price,
    }
    data["next_prod_id"] += 1
    save_data(data)
    return prod_id


def add_order(items: list, client_id: int, client_username: str,
              address: str, phone: str, full_name: str) -> str:
    data = load_data()
    order_id = str(data["next_order_id"])
    data["orders"][order_id] = {
        "items": items,
        "client_id": client_id,
        "client_username": client_username,
        "address": address,
        "phone": phone,
        "full_name": full_name,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "yangi",
    }
    data["next_order_id"] += 1
    save_data(data)
    return order_id


def set_order_status(order_id: str, status: str):
    data = load_data()
    if order_id in data["orders"]:
        data["orders"][order_id]["status"] = status
        save_data(data)


def get_categories() -> dict:
    """Har chaqirilganda data.json'dan qayta o'qiydi - HAR DOIM JONLI."""
    return load_data()["categories"]


def get_products_by_category(category_id: str) -> list:
    data = load_data()
    return [
        (pid, p) for pid, p in data["products"].items()
        if p.get("category_id") == category_id
    ]


def get_product(product_id: str):
    data = load_data()
    return data["products"].get(product_id)


def search_products(query: str) -> list:
    q = query.strip().lower()
    if not q:
        return []
    data = load_data()
    return [
        (pid, p) for pid, p in data["products"].items()
        if q in p.get("name", "").lower()
    ]


def find_category_id_by_name(name: str):
    for cid, cname in get_categories().items():
        if cname == name:
            return cid
    return None


def delete_category(category_id: str):
    data = load_data()
    data["categories"].pop(category_id, None)
    data["products"] = {
        pid: p for pid, p in data["products"].items()
        if p.get("category_id") != category_id
    }
    save_data(data)


def delete_product(product_id: str):
    data = load_data()
    data["products"].pop(product_id, None)
    save_data(data)


def get_pending_orders() -> list:
    data = load_data()
    return [
        (oid, o) for oid, o in data["orders"].items()
        if o.get("status", "yangi") == "yangi"
    ]


def compute_stats() -> dict:
    data = load_data()
    orders = data["orders"]
    counts = {}
    revenue = 0
    for o in orders.values():
        for item in o.get("items", []):
            pid = item.get("product_id")
            counts[pid] = counts.get(pid, 0) + item.get("qty", 1)
        if o.get("status") == "bajarildi":
            for item in o.get("items", []):
                p = data["products"].get(item.get("product_id"))
                if p:
                    price = parse_price(p.get("discount_price") or p.get("price"))
                    revenue += price * item.get("qty", 1)

    top_line = "—"
    if counts:
        top_pid = max(counts, key=counts.get)
        p = data["products"].get(top_pid)
        if p:
            top_line = f"{p.get('name', '?')} ({counts[top_pid]} marta)"

    return {
        "total_categories": len(data["categories"]),
        "total_products": len(data["products"]),
        "total_orders": len(orders),
        "pending_orders": sum(1 for o in orders.values() if o.get("status", "yangi") == "yangi"),
        "done_orders": sum(1 for o in orders.values() if o.get("status") == "bajarildi"),
        "cancelled_orders": sum(1 for o in orders.values() if o.get("status") == "bekor_qilindi"),
        "top_product_line": top_line,
        "revenue": revenue,
    }


PENDING_MESSAGES: dict[int, tuple[int, str]] = {}


# ------------------------------------------------------------------
# 3) KEYBOARDLAR VA KICHIK YORDAMCHI FUNKSIYALAR
# ------------------------------------------------------------------
def admin_main_keyboard():
    return ReplyKeyboardMarkup(
        chunk_buttons(
            [BTN_ADD_CATEGORY, BTN_ADD_PRODUCT, BTN_DELETE_CATEGORY,
             BTN_DELETE_PRODUCT, BTN_ORDERS, BTN_STATS],
            per_row=2,
        ),
        resize_keyboard=True,
    )


def client_main_keyboard():
    return ReplyKeyboardMarkup(
        chunk_buttons([BTN_PRODUCTS, BTN_SEARCH, BTN_CART], per_row=2),
        resize_keyboard=True,
    )


def categories_keyboard(extra_back_label=BTN_BACK_MAIN):
    names = list(get_categories().values())
    rows = chunk_buttons(names, per_row=2)
    rows.append([KeyboardButton(extra_back_label)])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def cancel_keyboard():
    return ReplyKeyboardMarkup([[KeyboardButton(BTN_CANCEL)]], resize_keyboard=True)


def location_request_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton(BTN_SHARE_LOCATION, request_location=True)],
         [KeyboardButton(BTN_CANCEL)]],
        resize_keyboard=True,
    )


def contact_request_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton(BTN_SHARE_CONTACT, request_contact=True)],
         [KeyboardButton(BTN_CANCEL)]],
        resize_keyboard=True,
    )


def product_caption(p: dict) -> str:
    lines = [f"🛍 <b>{esc(p.get('name', ''))}</b>"]
    desc = p.get("description")
    if desc and desc != "-":
        lines.append(esc(desc))
    discount = p.get("discount_price")
    price = p.get("price")
    if discount and discount != "-":
        lines.append(f"💵 <s>{esc(price)}</s> ➡️ <b>{esc(discount)} so'm</b>")
    else:
        lines.append(f"💰 Narxi: {esc(price)} so'm")
    return "\n".join(lines)


def product_order_buttons(product_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🛍 Hoziroq buyurtma", callback_data=f"order:{product_id}"),
            InlineKeyboardButton("➕ Savatga qo'shish", callback_data=f"cartadd:{product_id}"),
        ]
    ])


def order_items_summary(items: list):
    """Har bir band uchun matn qatorlari va umumiy summani qaytaradi."""
    lines = []
    total = 0
    for it in items:
        p = get_product(it.get("product_id")) or {}
        name = p.get("name", "(o'chirilgan mahsulot)")
        qty = it.get("qty", 1)
        price = parse_price(p.get("discount_price") or p.get("price"))
        line_total = price * qty
        total += line_total
        lines.append(f"— {esc(name)} x{qty} = {line_total} so'm")
    return lines, total


def order_status_keyboard(order_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Bajarildi", callback_data=f"orderdone:{order_id}"),
        InlineKeyboardButton("❌ Bekor qilish", callback_data=f"ordercancel:{order_id}"),
    ]])


def format_admin_order_text(order_id: str, order: dict) -> str:
    lines, total = order_items_summary(order.get("items", []))
    status = order.get("status", "yangi")
    status_label = {
        "yangi": "🆕 Holati: Yangi",
        "bajarildi": "✅ Holati: Bajarildi",
        "bekor_qilindi": "❌ Holati: Bekor qilindi",
    }.get(status, status)
    return (
        f"📦 <b>Buyurtma #{order_id}</b>\n"
        f"🗓 {esc(order.get('created_at', ''))}\n"
        f"— — — — — — — — —\n"
        + "\n".join(lines) +
        f"\n💰 Jami: {total} so'm\n"
        f"— — — — — — — — —\n"
        f"👤 Ism: {esc(order.get('full_name', ''))}\n"
        f"📞 Telefon: {esc(order.get('phone', ''))}\n"
        f"📍 Manzil: {esc(order.get('address', ''))}\n"
        f"🔗 {esc(order.get('client_username', ''))}\n"
        f"🆔 <code>{order.get('client_id', '')}</code>\n"
        f"{status_label}"
    )


def build_cart_view(cart: dict):
    """Savat matni va tugmalarini quradi. Savat bo'sh bo'lsa (text, None) qaytaradi."""
    if not cart:
        return "🧺 Savatingiz bo'sh.", None

    data = load_data()
    lines = ["🧺 <b>Savatingiz:</b>", ""]
    total = 0
    buttons = []
    for pid, qty in cart.items():
        p = data["products"].get(pid)
        if not p:
            continue
        price = parse_price(p.get("discount_price") or p.get("price"))
        line_total = price * qty
        total += line_total
        lines.append(f"🛍 {esc(p.get('name', ''))} x{qty} — {line_total} so'm")
        buttons.append([InlineKeyboardButton(f"🗑 {p.get('name', '')}", callback_data=f"cartrm:{pid}")])

    if not buttons:
        return "🧺 Savatingiz bo'sh.", None

    lines.append("")
    lines.append(f"💰 <b>Jami: {total} so'm</b>")
    buttons.append([InlineKeyboardButton("🧹 Savatni tozalash", callback_data="cartclear")])
    buttons.append([InlineKeyboardButton("✅ Buyurtma berish", callback_data="cartcheckout")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


# ------------------------------------------------------------------
# 4) /start
# ------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    context.user_data.clear()

    if is_admin(user.id):
        await update.message.reply_text(
            "👑 Salom, Admin!\n\nQuyidagi menyudan foydalaning:",
            reply_markup=admin_main_keyboard(),
        )
    else:
        await update.message.reply_text(
            "👋 Assalomu alaykum!\n\n"
            "🛒 Mahsulotlarni ko'rish, 🔍 qidirish yoki 🧺 savatni ko'rish uchun "
            "pastdagi tugmalardan foydalaning.\nSavolingiz bo'lsa, shunchaki shu yerga yozing.",
            reply_markup=client_main_keyboard(),
        )
    logger.info(f"chat_id: {update.effective_chat.id}")


# ------------------------------------------------------------------
# 5) ADMIN: KATEGORIYA QO'SHISH
# ------------------------------------------------------------------
async def admin_start_add_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    context.user_data["state"] = "awaiting_category_name"
    await update.message.reply_text(
        "✏️ Yangi kategoriya nomini yozing (masalan: Krossovkalar):",
        reply_markup=cancel_keyboard(),
    )


async def admin_save_category_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    add_category(name)
    context.user_data.clear()
    await update.message.reply_text(
        f"✅ '{name}' kategoriyasi qo'shildi!",
        reply_markup=admin_main_keyboard(),
    )


# ------------------------------------------------------------------
# 6) ADMIN: MAHSULOT QO'SHISH (rasm -> nomi -> tavsif -> narx -> chegirma)
# ------------------------------------------------------------------
async def admin_start_add_product(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    categories = get_categories()
    if not categories:
        await update.message.reply_text(
            "⚠️ Hozircha kategoriya yo'q. Avval kategoriya qo'shing.",
            reply_markup=admin_main_keyboard(),
        )
        return
    context.user_data["adding_product"] = {"stage": "choose_category"}
    await update.message.reply_text(
        "📂 Mahsulot qaysi kategoriyaga tegishli? Ro'yxatdan tanlang:",
        reply_markup=categories_keyboard(extra_back_label=BTN_CANCEL),
    )


async def admin_pick_category_for_product(update: Update, context: ContextTypes.DEFAULT_TYPE, category_id: str):
    context.user_data["adding_product"] = {"category_id": category_id, "stage": "photo"}
    await update.message.reply_text("📷 Mahsulot rasmini yuboring:", reply_markup=cancel_keyboard())


async def admin_save_product_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    photo_file_id = update.message.photo[-1].file_id
    context.user_data["adding_product"]["photo_file_id"] = photo_file_id
    context.user_data["adding_product"]["stage"] = "name"
    await update.message.reply_text(
        "✏️ Endi mahsulot nomini kiriting (masalan: Nike Air Max):",
        reply_markup=cancel_keyboard(),
    )


async def admin_save_product_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    context.user_data["adding_product"]["name"] = name
    context.user_data["adding_product"]["stage"] = "description"
    await update.message.reply_text(
        "📝 Mahsulot haqida qisqacha tavsif yozing (kerak bo'lmasa \"-\" deb yozing):",
        reply_markup=cancel_keyboard(),
    )


async def admin_save_product_description(update: Update, context: ContextTypes.DEFAULT_TYPE):
    description = update.message.text.strip()
    context.user_data["adding_product"]["description"] = description
    context.user_data["adding_product"]["stage"] = "price"
    await update.message.reply_text(
        "💰 Endi narxini kiriting (masalan: 150000):",
        reply_markup=cancel_keyboard(),
    )


async def admin_save_product_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    price = update.message.text.strip()
    context.user_data["adding_product"]["price"] = price
    context.user_data["adding_product"]["stage"] = "discount"
    await update.message.reply_text(
        "🏷 Chegirma narxi bormi? Bo'lsa YANGI (pastroq) narxni yozing, "
        "bo'lmasa \"-\" deb yozing:",
        reply_markup=cancel_keyboard(),
    )


async def admin_save_product_discount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    discount = update.message.text.strip()
    info = context.user_data["adding_product"]
    add_product(
        info["category_id"], info["photo_file_id"], info["name"],
        info["description"], info["price"], discount,
    )
    context.user_data.clear()
    await update.message.reply_text("✅ Mahsulot qo'shildi!", reply_markup=admin_main_keyboard())


# ------------------------------------------------------------------
# 6b) ADMIN: KATEGORIYA O'CHIRISH
# ------------------------------------------------------------------
async def admin_start_delete_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    categories = get_categories()
    if not categories:
        await update.message.reply_text("⚠️ Hozircha kategoriya yo'q.", reply_markup=admin_main_keyboard())
        return
    context.user_data["state"] = "awaiting_delete_category"
    await update.message.reply_text(
        "🗑 Qaysi kategoriyani o'chirmoqchisiz? (Diqqat: shu kategoriyadagi "
        "barcha mahsulotlar ham o'chib ketadi)",
        reply_markup=categories_keyboard(extra_back_label=BTN_CANCEL),
    )


async def admin_do_delete_category(update: Update, context: ContextTypes.DEFAULT_TYPE, category_id: str, name: str):
    delete_category(category_id)
    context.user_data.clear()
    await update.message.reply_text(
        f"✅ '{name}' kategoriyasi va unga tegishli mahsulotlar o'chirildi.",
        reply_markup=admin_main_keyboard(),
    )


# ------------------------------------------------------------------
# 6c) ADMIN: MAHSULOT O'CHIRISH
# ------------------------------------------------------------------
async def admin_start_delete_product(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    categories = get_categories()
    if not categories:
        await update.message.reply_text("⚠️ Hozircha kategoriya yo'q.", reply_markup=admin_main_keyboard())
        return
    context.user_data["state"] = "awaiting_delete_product_category"
    await update.message.reply_text(
        "📂 Qaysi kategoriyadagi mahsulotni o'chirmoqchisiz?",
        reply_markup=categories_keyboard(extra_back_label=BTN_CANCEL),
    )


async def admin_show_products_for_deletion(update: Update, context: ContextTypes.DEFAULT_TYPE, category_id: str):
    products = get_products_by_category(category_id)
    context.user_data.clear()
    chat_id = update.effective_chat.id

    if not products:
        await update.message.reply_text("😔 Bu kategoriyada mahsulot yo'q.", reply_markup=admin_main_keyboard())
        return

    await update.message.reply_text(
        "🗑 O'chirmoqchi bo'lgan mahsulot ostidagi tugmani bosing:",
        reply_markup=admin_main_keyboard(),
    )
    for prod_id, product in products:
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🗑 O'chirish", callback_data=f"delprod:{prod_id}")]]
        )
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=product["photo_file_id"],
            caption=product_caption(product),
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


# ------------------------------------------------------------------
# 6d) ADMIN: BUYURTMALAR RO'YXATI
# ------------------------------------------------------------------
async def admin_show_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pending = get_pending_orders()
    if not pending:
        await update.message.reply_text("✅ Hozircha faol (yangi) buyurtmalar yo'q.", reply_markup=admin_main_keyboard())
        return

    await update.message.reply_text(f"📦 Faol buyurtmalar ({len(pending)} ta):", reply_markup=admin_main_keyboard())
    for order_id, order in pending:
        await update.message.reply_text(
            format_admin_order_text(order_id, order),
            parse_mode=ParseMode.HTML,
            reply_markup=order_status_keyboard(order_id),
        )


# ------------------------------------------------------------------
# 6e) ADMIN: STATISTIKA
# ------------------------------------------------------------------
async def admin_show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s = compute_stats()
    text = (
        "📊 <b>Statistika</b>\n"
        "— — — — — — — — —\n"
        f"📂 Kategoriyalar: {s['total_categories']}\n"
        f"📦 Mahsulotlar: {s['total_products']}\n"
        f"🧾 Jami buyurtmalar: {s['total_orders']}\n"
        f"🆕 Faol (yangi): {s['pending_orders']}\n"
        f"✅ Bajarilgan: {s['done_orders']}\n"
        f"❌ Bekor qilingan: {s['cancelled_orders']}\n"
        f"🏆 Eng ko'p buyurtma qilingan: {s['top_product_line']}\n"
        f"💰 Bajarilgan buyurtmalar summasi: {s['revenue']} so'm"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=admin_main_keyboard())


# ------------------------------------------------------------------
# 7) MIJOZ: MAHSULOTLAR (kategoriya -> mahsulotlar)
# ------------------------------------------------------------------
async def client_open_products(update: Update, context: ContextTypes.DEFAULT_TYPE):
    categories = get_categories()
    if not categories:
        await update.message.reply_text("😔 Hozircha kategoriyalar mavjud emas.", reply_markup=client_main_keyboard())
        return
    context.user_data["client_state"] = "browsing_categories"
    await update.message.reply_text("📂 Kategoriyani tanlang:", reply_markup=categories_keyboard(extra_back_label=BTN_BACK_MAIN))


async def client_show_products(update: Update, context: ContextTypes.DEFAULT_TYPE, category_id: str, cat_name: str):
    products = get_products_by_category(category_id)
    chat_id = update.effective_chat.id

    if not products:
        await update.message.reply_text(f"😔 '{cat_name}' kategoriyasida hozircha mahsulot yo'q.")
        return

    await update.message.reply_text(f"📦 '{cat_name}' kategoriyasidagi mahsulotlar:")
    for prod_id, product in products:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=product["photo_file_id"],
            caption=product_caption(product),
            parse_mode=ParseMode.HTML,
            reply_markup=product_order_buttons(prod_id),
        )
    await context.bot.send_message(
        chat_id=chat_id,
        text="Boshqa kategoriyani tanlashingiz mumkin 👆",
        reply_markup=categories_keyboard(extra_back_label=BTN_BACK_MAIN),
    )


# ------------------------------------------------------------------
# 7b) MIJOZ: QIDIRUV
# ------------------------------------------------------------------
async def client_run_search(update: Update, context: ContextTypes.DEFAULT_TYPE, query_text: str):
    results = search_products(query_text)
    chat_id = update.effective_chat.id

    if not results:
        await update.message.reply_text(
            f"😔 '{query_text}' bo'yicha hech narsa topilmadi.",
            reply_markup=client_main_keyboard(),
        )
        return

    await update.message.reply_text(f"🔍 '{query_text}' bo'yicha topilgan natijalar:")
    for prod_id, product in results:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=product["photo_file_id"],
            caption=product_caption(product),
            parse_mode=ParseMode.HTML,
            reply_markup=product_order_buttons(prod_id),
        )
    await context.bot.send_message(chat_id=chat_id, text="Yana biror narsa qidirmoqchimisiz?", reply_markup=client_main_keyboard())


# ------------------------------------------------------------------
# 7c) MIJOZ: SAVAT
# ------------------------------------------------------------------
async def client_show_cart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cart = context.user_data.get("cart", {})
    text, kb = build_cart_view(cart)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    if not kb:
        await update.message.reply_text("👆 Savatga mahsulot qo'shish uchun mahsulot ostidagi tugmadan foydalaning.", reply_markup=client_main_keyboard())


# ------------------------------------------------------------------
# 7d) MIJOZ: BUYURTMA JARAYONI (manzil -> telefon -> ism)
# ------------------------------------------------------------------
async def start_ordering(context: ContextTypes.DEFAULT_TYPE, chat_id: int, items: list):
    context.user_data["ordering"] = {"items": items, "stage": "address"}
    await context.bot.send_message(
        chat_id=chat_id,
        text="📍 Manzilingizni yuboring (pastdagi tugma orqali lokatsiya yuborishingiz "
             "yoki oddiy matn qilib yozib qo'yishingiz ham mumkin):",
        reply_markup=location_request_keyboard(),
    )


async def client_save_address_and_ask_phone(update: Update, context: ContextTypes.DEFAULT_TYPE, address_value: str):
    context.user_data["ordering"]["address"] = address_value
    context.user_data["ordering"]["stage"] = "phone"
    await update.message.reply_text(
        "📞 Telefon raqamingizni yuboring (pastdagi tugma orqali yoki oddiy yozib ham yuborishingiz mumkin):",
        reply_markup=contact_request_keyboard(),
    )


async def client_save_phone_and_ask_name(update: Update, context: ContextTypes.DEFAULT_TYPE, phone_value: str):
    context.user_data["ordering"]["phone"] = phone_value
    context.user_data["ordering"]["stage"] = "name"
    await update.message.reply_text("✏️ Ismingizni yozing:", reply_markup=cancel_keyboard())


async def client_finish_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    full_name = update.message.text.strip()
    order_info = context.user_data["ordering"]
    user = update.effective_user

    username_part = f"@{user.username}" if user.username else "username yo'q"
    order_id = add_order(
        items=order_info["items"],
        client_id=user.id,
        client_username=username_part,
        address=order_info["address"],
        phone=order_info["phone"],
        full_name=full_name,
    )

    context.user_data.clear()
    await update.message.reply_text(
        "✅ Buyurtmangiz qabul qilindi! Tez orada siz bilan bog'lanamiz.",
        reply_markup=client_main_keyboard(),
    )

    data = load_data()
    order = data["orders"][order_id]
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=admin_id,
                text=format_admin_order_text(order_id, order),
                parse_mode=ParseMode.HTML,
                reply_markup=order_status_keyboard(order_id),
            )
        except Exception as e:
            logger.error(f"Adminga buyurtma yuborishda xatolik ({admin_id}): {e}")


# ------------------------------------------------------------------
# 8) MIJOZDAN ADMINGA ODDIY XABAR (savol-javob, inline tugma bilan)
# ------------------------------------------------------------------
async def forward_client_message_to_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    user = update.effective_user

    sender_name = user.full_name
    username_part = f"@{user.username}" if user.username else "username yo'q"
    caption_header = (
        f"🆕 <b>Mijoz yozdi!</b>\n"
        f"👤 Ism: {esc(sender_name)}\n"
        f"🔗 Username: {esc(username_part)}\n"
        f"🆔 ID: <code>{user.id}</code>\n"
        f"— — — — — — — — —\n"
    )
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("✍️ Javob yozish", callback_data=f"reply:{user.id}")]]
    )

    sent_message = None
    for admin_id in ADMIN_IDS:
        try:
            if message.photo:
                caption = caption_header + esc(message.caption or "(izohsiz rasm)")
                sent_message = await context.bot.send_photo(
                    chat_id=admin_id, photo=message.photo[-1].file_id,
                    caption=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard,
                )
            elif message.text:
                text = caption_header + esc(message.text)
                sent_message = await context.bot.send_message(
                    chat_id=admin_id, text=text, parse_mode=ParseMode.HTML, reply_markup=keyboard,
                )
            else:
                forwarded = await message.forward(chat_id=admin_id)
                sent_message = await context.bot.send_message(
                    chat_id=admin_id,
                    text=caption_header + "(yuqoridagi fayl mijozdan)",
                    parse_mode=ParseMode.HTML, reply_markup=keyboard,
                    reply_to_message_id=forwarded.message_id,
                )
            if sent_message:
                PENDING_MESSAGES[sent_message.message_id] = (user.id, sender_name)
        except Exception as e:
            logger.error(f"Adminga yuborishda xatolik ({admin_id}): {e}")

    await message.reply_text("✅ Xabaringiz qabul qilindi, tez orada javob beramiz.")


async def handle_group_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not SOURCE_GROUP_ID or update.effective_chat.id != SOURCE_GROUP_ID:
        return
    await forward_client_message_to_admin(update, context)


# ------------------------------------------------------------------
# 9) ADMIN XABARLARINI YO'NALTIRISH
# ------------------------------------------------------------------
async def route_admin_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    text = message.text.strip() if message.text else None

    if text == BTN_CANCEL:
        context.user_data.clear()
        await message.reply_text("❌ Bekor qilindi.", reply_markup=admin_main_keyboard())
        return

    state = context.user_data.get("state")
    adding_product = context.user_data.get("adding_product")

    if state == "awaiting_category_name" and text:
        await admin_save_category_name(update, context)
        return

    if adding_product:
        stage = adding_product["stage"]

        if stage == "choose_category":
            if text:
                cat_id = find_category_id_by_name(text)
                if cat_id:
                    await admin_pick_category_for_product(update, context, cat_id)
                else:
                    await message.reply_text("⚠️ Iltimos, ro'yxatdagi kategoriyalardan birini tanlang.")
            return

        if stage == "photo":
            if message.photo:
                await admin_save_product_photo(update, context)
            else:
                await message.reply_text("⚠️ Iltimos, rasm yuboring.")
            return

        if stage == "name":
            if text:
                await admin_save_product_name(update, context)
            else:
                await message.reply_text("⚠️ Iltimos, nomini matn ko'rinishida yuboring.")
            return

        if stage == "description":
            if text:
                await admin_save_product_description(update, context)
            else:
                await message.reply_text("⚠️ Iltimos, tavsifni matn ko'rinishida yuboring (yoki \"-\").")
            return

        if stage == "price":
            if text:
                await admin_save_product_price(update, context)
            else:
                await message.reply_text("⚠️ Iltimos, narxni matn ko'rinishida yuboring.")
            return

        if stage == "discount":
            if text:
                await admin_save_product_discount(update, context)
            else:
                await message.reply_text("⚠️ Iltimos, matn ko'rinishida yuboring (yoki \"-\").")
            return

    if state == "awaiting_delete_category" and text:
        cat_id = find_category_id_by_name(text)
        if cat_id:
            await admin_do_delete_category(update, context, cat_id, text)
        else:
            await message.reply_text("⚠️ Iltimos, ro'yxatdagi kategoriyalardan birini tanlang.")
        return

    if state == "awaiting_delete_product_category" and text:
        cat_id = find_category_id_by_name(text)
        if cat_id:
            await admin_show_products_for_deletion(update, context, cat_id)
        else:
            await message.reply_text("⚠️ Iltimos, ro'yxatdagi kategoriyalardan birini tanlang.")
        return

    awaiting_client_id = context.user_data.get("awaiting_reply_to")
    if awaiting_client_id:
        try:
            if message.photo:
                await context.bot.send_photo(
                    chat_id=awaiting_client_id, photo=message.photo[-1].file_id,
                    caption=message.caption or "",
                )
            elif message.text:
                await context.bot.send_message(chat_id=awaiting_client_id, text=message.text)
            else:
                await message.copy(chat_id=awaiting_client_id)
            await message.reply_text("✅ Javobingiz mijozga yuborildi.", reply_markup=admin_main_keyboard())
        except Exception as e:
            logger.error(f"Mijozga yuborishda xatolik: {e}")
            await message.reply_text("❌ Xatolik yuz berdi. Ehtimol mijoz botni bloklagan.")
        finally:
            context.user_data.pop("awaiting_reply_to", None)
        return

    if text == BTN_ADD_CATEGORY:
        await admin_start_add_category(update, context); return
    if text == BTN_ADD_PRODUCT:
        await admin_start_add_product(update, context); return
    if text == BTN_DELETE_CATEGORY:
        await admin_start_delete_category(update, context); return
    if text == BTN_DELETE_PRODUCT:
        await admin_start_delete_product(update, context); return
    if text == BTN_ORDERS:
        await admin_show_orders(update, context); return
    if text == BTN_STATS:
        await admin_show_stats(update, context); return

    await message.reply_text("👑 Admin menyu:", reply_markup=admin_main_keyboard())


# ------------------------------------------------------------------
# 10) MIJOZ XABARLARINI YO'NALTIRISH
# ------------------------------------------------------------------
async def route_client_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    text = message.text.strip() if message.text else None

    if text == BTN_CANCEL:
        context.user_data.clear()
        await message.reply_text("❌ Bekor qilindi.", reply_markup=client_main_keyboard())
        return

    ordering = context.user_data.get("ordering")

    if ordering and ordering["stage"] == "address":
        if message.location:
            lat, lon = message.location.latitude, message.location.longitude
            address_value = f"📍 Lokatsiya: https://maps.google.com/?q={lat},{lon}"
            await client_save_address_and_ask_phone(update, context, address_value)
        elif text:
            await client_save_address_and_ask_phone(update, context, text)
        else:
            await message.reply_text("⚠️ Iltimos, lokatsiya yuboring yoki manzilni yozing.")
        return

    if ordering and ordering["stage"] == "phone":
        if message.contact:
            await client_save_phone_and_ask_name(update, context, message.contact.phone_number)
        elif text:
            await client_save_phone_and_ask_name(update, context, text)
        else:
            await message.reply_text("⚠️ Iltimos, raqamni yuboring yoki yozing.")
        return

    if ordering and ordering["stage"] == "name":
        if text:
            await client_finish_order(update, context)
        else:
            await message.reply_text("⚠️ Iltimos, ismingizni matn ko'rinishida yozing.")
        return

    if context.user_data.get("client_state") == "awaiting_search" and text:
        context.user_data.pop("client_state", None)
        await client_run_search(update, context, text)
        return

    if text == BTN_BACK_MAIN:
        context.user_data.pop("client_state", None)
        await message.reply_text("🏠 Bosh menyu:", reply_markup=client_main_keyboard())
        return

    if text == BTN_PRODUCTS:
        await client_open_products(update, context); return

    if text == BTN_SEARCH:
        context.user_data["client_state"] = "awaiting_search"
        await message.reply_text("🔍 Nima qidiryapsiz? Mahsulot nomini yozing:", reply_markup=cancel_keyboard())
        return

    if text == BTN_CART:
        await client_show_cart(update, context); return

    if context.user_data.get("client_state") == "browsing_categories" and text:
        cat_id = find_category_id_by_name(text)
        if cat_id:
            await client_show_products(update, context, cat_id, text)
            return

    await forward_client_message_to_admin(update, context)


# ------------------------------------------------------------------
# 11) INLINE TUGMALAR
# ------------------------------------------------------------------
async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    chat_id = query.message.chat_id
    data = query.data

    # --- Mijoz: bitta mahsulotni hoziroq buyurtma qilish ---
    if data.startswith("order:"):
        await query.answer()
        product_id = data.split(":")[1]
        await start_ordering(context, chat_id, [{"product_id": product_id, "qty": 1}])
        return

    # --- Mijoz: savatga qo'shish ---
    if data.startswith("cartadd:"):
        product_id = data.split(":")[1]
        cart = context.user_data.setdefault("cart", {})
        cart[product_id] = cart.get(product_id, 0) + 1
        await query.answer("✅ Savatga qo'shildi!")
        return

    # --- Mijoz: savatdan olib tashlash ---
    if data.startswith("cartrm:"):
        product_id = data.split(":")[1]
        cart = context.user_data.get("cart", {})
        cart.pop(product_id, None)
        await query.answer("🗑 Olib tashlandi.")
        text, kb = build_cart_view(cart)
        try:
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except Exception:
            pass
        return

    # --- Mijoz: savatni tozalash ---
    if data == "cartclear":
        context.user_data["cart"] = {}
        await query.answer("🧹 Savat tozalandi.")
        try:
            await query.edit_message_text("🧺 Savatingiz bo'sh.")
        except Exception:
            pass
        return

    # --- Mijoz: savatdan buyurtma berish ---
    if data == "cartcheckout":
        cart = context.user_data.get("cart", {})
        if not cart:
            await query.answer("🧺 Savat bo'sh.", show_alert=True)
            return
        await query.answer()
        items = [{"product_id": pid, "qty": qty} for pid, qty in cart.items()]
        context.user_data["cart"] = {}
        try:
            await query.edit_message_text("🧺 Buyurtma jarayoni boshlandi...")
        except Exception:
            pass
        await start_ordering(context, chat_id, items)
        return

    # --- Admin: mijoz xabariga javob yozish ---
    if data.startswith("reply:"):
        if not is_admin(user_id):
            await query.answer("⛔ Sizda ruxsat yo'q.", show_alert=True)
            return
        await query.answer()
        client_id = int(data.split(":")[1])
        context.user_data.clear()
        context.user_data["awaiting_reply_to"] = client_id
        await context.bot.send_message(
            chat_id=user_id,
            text="✏️ Mijozga nima deb javob yozmoqchisiz? Xabaringizni shu yerga yozing:",
            reply_markup=cancel_keyboard(),
        )
        return

    # --- Admin: mahsulotni o'chirish ---
    if data.startswith("delprod:"):
        if not is_admin(user_id):
            await query.answer("⛔ Sizda ruxsat yo'q.", show_alert=True)
            return
        await query.answer()
        product_id = data.split(":")[1]
        delete_product(product_id)
        try:
            await query.edit_message_caption(caption="❌ O'chirildi.")
        except Exception:
            pass
        return

    # --- Admin: buyurtma holatini belgilash ---
    if data.startswith("orderdone:") or data.startswith("ordercancel:"):
        if not is_admin(user_id):
            await query.answer("⛔ Sizda ruxsat yo'q.", show_alert=True)
            return
        order_id = data.split(":")[1]
        status = "bajarildi" if data.startswith("orderdone:") else "bekor_qilindi"
        set_order_status(order_id, status)
        await query.answer("✅ Yangilandi.")
        data_all = load_data()
        order = data_all["orders"].get(order_id)
        if order:
            try:
                await query.edit_message_text(
                    format_admin_order_text(order_id, order),
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                pass
        return

    await query.answer()


# ------------------------------------------------------------------
# 12) UMUMIY ROUTER
# ------------------------------------------------------------------
async def private_message_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_admin(update.effective_user.id):
        await route_admin_message(update, context)
    else:
        await route_client_message(update, context)


# ------------------------------------------------------------------
# 13) ISHGA TUSHIRISH
# ------------------------------------------------------------------
def main():
    if not BOT_TOKEN or BOT_TOKEN == "BU_YERGA_TOKENINGIZNI_QOYING":
        raise SystemExit("❌ BOT_TOKEN kiritilmagan!")
    if not ADMIN_IDS:
        logger.warning("⚠️  ADMIN_IDS bo'sh! Hech kim admin sifatida ishlay olmaydi.")

    seed_from_gist_if_needed()

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(callback_router))

    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & (filters.TEXT | filters.PHOTO) & ~filters.COMMAND,
            handle_group_message,
        )
    )
    app.add_handler(
        MessageHandler(
            filters.ChatType.PRIVATE
            & (filters.TEXT | filters.PHOTO | filters.Document.ALL
               | filters.LOCATION | filters.CONTACT)
            & ~filters.COMMAND,
            private_message_router,
        )
    )

    logger.info("🤖 Bot ishga tushdi...")
    app.run_polling()


if __name__ == "__main__":
    main()
