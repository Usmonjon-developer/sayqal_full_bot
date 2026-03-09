import logging
import os
import threading
import time
from datetime import datetime, timedelta
import django
from dotenv import load_dotenv
from telegram.ext import Updater, CommandHandler, CallbackQueryHandler, MessageHandler, Filters
from telegram import InlineKeyboardMarkup, InlineKeyboardButton

import methods
from database import Database
from register import check
from messages import message_handler
from inlines import inline_handler
import globals

# Django sozlamalarini yuklash
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

# Ma'lumotlar bazasi
db = Database("db-evos.db")

# Logger sozlamalari
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Token va admin ID
load_dotenv()
TOKEN = os.getenv("TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

# ---------------- HANDLERLAR ----------------

def start_handler(update, context):
    """Boshlanish komandasi"""
    context.user_data["carts"] = {}
    check(update, context)
    logger.info(f"{update.effective_user.full_name} botdan foydalanishni boshladi!")


def contact_handler(update, context):
    """Foydalanuvchi kontakt yuborganda"""
    message = update.message.contact.phone_number
    user = update.message.from_user

    db.update_user_data(user.id, "phone_number", message)
    check(update, context)

    logger.info(f"{update.effective_user.full_name} botga kontaktini kiritdi: {message}")


def location_handler(update, context):
    """Buyurtmani yakunlash uchun joylashuvni qayta ishlash"""
    db_user = db.get_user_by_chat_id(update.message.from_user.id)
    location = update.message.location
    payment_type = context.user_data.get("payment_type", None)
    carts = context.user_data.get("carts", {})

    if not carts:
        update.message.reply_text("❌ Savatcha bo‘sh, buyurtma berish uchun mahsulot tanlang.")
        return

    # 🛒 Buyurtmani yaratish🍽
    order_id = db.create_order(db_user['id'], carts, payment_type, location)
    lang_code = globals.LANGUAGE_CODE[db_user["lang_id"]]

    total_price = 0
    text = "\n📥 Buyurtma:\n"

    for idx, (cart, val) in enumerate(carts.items(), start=1):
        product = db.get_product_for_cart(int(cart))
        product_type = product.get("type", "").lower()
        product_name = product[f'name_{lang_code}']
        val_str = str(int(val)) if float(val).is_integer() else str(val)
        amount_str = f"{val_str} {product_type}" if product_type else f"{val_str}x"

        text += f"{idx}) {amount_str} {product_name}\n"
        total_price += product['price'] * val

    text += f"\n<b>Jami:</b> {total_price} so'm"

    # To‘lov turi
    if payment_type == 1:
        payment_name = "Naqd pul"
    elif payment_type == 2:
        payment_name = "Karta"
    else:
        payment_name = "Noma’lum"

    # 🔘 Admin uchun tugmalar
    buttons = [
        [
            InlineKeyboardButton("✅ Qabul qilish", callback_data=f"accept_order_{order_id}"),
            InlineKeyboardButton("🍳 Tayyorlanyapti", callback_data=f"cooking_order_{order_id}")
        ],
        [
            InlineKeyboardButton("🚗 Yetkazilmoqda", callback_data=f"delivering_order_{order_id}"),
            InlineKeyboardButton("📦 Yetkazildi", callback_data=f"delivered_order_{order_id}")
        ],
        [
            InlineKeyboardButton("❌ Bekor qilish", callback_data=f"cancel_order_{order_id}")
        ]
    ]

    admin_text = (
        f"🆕 <b>Yangi buyurtma:</b>\n\n"
        f"👤 <b>Ism-familiya:</b> {db_user['first_name']}\n"
        f"👤 <b>Username:</b> @{update.effective_user.username or 'yo‘q'}\n"
        f"📞 <b>Telefon raqam:</b> {db_user['phone_number']}\n\n"
        f"📥 <b>To'lov turi:</b> {payment_name}\n\n"
        f"{text}\n\n"
        f"🆔 <b>Buyurtma ID:</b> {order_id}"
    )

    # 📨 Admin xabar
    context.bot.send_message(
        chat_id=ADMIN_ID,
        text=admin_text,
        parse_mode='HTML',
        reply_markup=InlineKeyboardMarkup(buttons)
    )

    # 📍 Joylashuv yuborish
    context.bot.send_location(
        chat_id=ADMIN_ID,
        latitude=float(location.latitude),
        longitude=float(location.longitude)
    )

    # 🔄 Statusni “pending” deb belgilash
    db.update_order_status(order_id, "pending")

    # ✅ Foydalanuvchiga tasdiq
    update.message.reply_text(globals.BOGLANISH[db_user["lang_id"]], parse_mode="HTML")
    methods.send_main_menu(context, update.message.from_user.id, db_user['lang_id'])

    context.user_data["carts"] = {}

    logger.info(f"{update.effective_user.full_name} buyurtma berdi: {text}")

def cook_time_handler(update, context):
    user_id = update.message.from_user.id
    text = update.message.text.strip().lower()

    cook_times = context.bot_data.get("cook_times", {})
    if user_id not in cook_times:
        return  # admin hozir cooking rejimda emas

    order_id = cook_times[user_id]["order_id"]
    user_chat_id = cook_times[user_id]["user_chat_id"]

    # --- Tahlil qilish ---
    if "h" in text or "soat" in text:
        # Soat kiritilgan
        time_str = text.replace("h", " soat").strip()
        user_msg = f"🍽 Buyurtmangiz taxminan {time_str}da tayyor bo‘ladi!"
    else:
        # Daqiqa kiritilgan (faqat raqam bo‘lsa)
        try:
            minutes = int(text)
            time_str = f"{minutes} min"
            user_msg = f"🍽 Buyurtmangiz taxminan {minutes} daqiqada tayyor bo‘ladi!"
        except ValueError:
            # Noto‘g‘ri formatda yozilgan bo‘lsa
            update.message.reply_text("❌ Iltimos, vaqtni to‘g‘ri kiriting (masalan: 30 yoki 1h)")
            return

    # Foydalanuvchiga yuborish
    context.bot.send_message(
        chat_id=user_chat_id,
        text=user_msg
    )

    # Admin uchun tasdiq
    update.message.reply_text(f"✅ Buyurtma #{order_id} uchun vaqt ({time_str}) yuborildi.")

    # Ma’lumotni tozalash
    del context.bot_data["cook_times"][user_id]

def callback_handler(update, context):
    query = update.callback_query
    query.answer()  # majburiy!
    data = query.data
    db_user = db.get_user_by_chat_id(query.message.chat_id)

    if data == "clear_orders":
        db_user = db.get_user_by_chat_id(query.from_user.id)
        db.clear_user_orders(db_user["id"])
        query.edit_message_text("Sizning buyurtmalaringiz tozalandi.")
        return

    elif data.startswith("ready_now_"):
        order_id = int(data.split("_")[-1])
        order = db.get_order_by_id(order_id)

        if not order:
            query.answer("❌ Buyurtma topilmadi.", show_alert=True)
            return

        user = db.get_user_by_id(order["user_id"])

        # Foydalanuvchiga xabar
        if user:
            context.bot.send_message(
                chat_id=user["chat_id"],
                text=globals.ORDER_READY[db_user["lang_id"]]
            )

        # Admin uchun
        query.edit_message_reply_markup(reply_markup=None)
        query.message.reply_text(f"✅ Buyurtma #{order_id} allaqachon tayyor deb belgilandi.")

        # DB status
        db.update_order_status(order_id, "ready")
        return


    elif data.startswith("reply_") and query.from_user.id == ADMIN_ID:
        target_chat_id = int(data.split("_")[1])
        context.user_data["state"] = "admin_reply"
        context.user_data["reply_to_chat_id"] = target_chat_id
        query.message.reply_text("✍️ Iltimos, javobingizni yozing:")

def pending_order_checker(bot, admin_id):
    while True:
        try:
            orders = db.get_pending_orders_without_reminder()
            now = datetime.now()

            for order in orders:
                created_at = datetime.strptime(order["created_at"], "%Y-%m-%d %H:%M:%S.%f")

                if now - created_at >= timedelta(minutes=5):
                    bot.send_message(
                        chat_id=admin_id,
                        text=(
                            f"⏰ <b>Eslatma!</b>\n\n"
                            f"🆔 Buyurtma #{order['id']}\n"
                            f"🕓 5 daqiqadan beri <b>kutilmoqda</b> holatida.\n\n"
                            f"Iltimos, statusni yangilang."
                        ),
                        parse_mode="HTML"
                    )

                    db.mark_order_reminder_sent(order["id"])

        except Exception as e:
            print("Reminder error:", e)

        time.sleep(60)  # har 1 daqiqada tekshiradi

# ---------------- MAIN FUNKSIYA ----------------

def main():
    updater = Updater(TOKEN)
    dispatcher = updater.dispatcher

    reminder_thread = threading.Thread(
        target=pending_order_checker,
        args=(updater.bot, ADMIN_ID),
        daemon=True
    )
    reminder_thread.start()

    # ---------------- BAZA HANDLERLARI ----------------

    # /start komandasi
    dispatcher.add_handler(CommandHandler('start', start_handler))

    # Foydalanuvchi kontakt yuborsa
    dispatcher.add_handler(MessageHandler(Filters.contact, contact_handler))

    # Joylashuv yuborilganda (buyurtma uchun)
    dispatcher.add_handler(MessageHandler(Filters.location, location_handler))

    # ---------------- INLINE TUGMALAR ----------------

    # 1️⃣ Foydalanuvchi uchun category/cart/product/order tugmalari
    dispatcher.add_handler(
        CallbackQueryHandler(
            inline_handler,
            pattern='^(category|cart|product|order)'
        )
    )

    # 2️⃣ Buyurtma statuslari (admin tugmalari)
    dispatcher.add_handler(
        CallbackQueryHandler(
            inline_handler,
            pattern='^(accept_order_|cooking_order_|delivering_order_|delivered_order_|cancel_order_)'
        )
    )

    dispatcher.add_handler(CallbackQueryHandler(callback_handler, pattern=r'^reply_'))

    # ---------------- ADMIN XABARLARI ----------------

    # Admin “tayyorlanyapti” yozishi
    dispatcher.add_handler(
        MessageHandler(
            Filters.text & Filters.regex(r'^\d+\s*(h|soat|m|min)?$') & Filters.user(ADMIN_ID),
            cook_time_handler
        )
    )

    # ---------------- UMUMIY TEXT HANDLER ----------------

    # Oxirida barcha boshqa matnlar uchun
    dispatcher.add_handler(MessageHandler(Filters.text, message_handler))

    # ---------------- BOTNI ISHLATISH ----------------
    updater.start_polling()
    updater.idle()


if __name__ == '__main__':
    main()