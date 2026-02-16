from __future__ import annotations

from decimal import Decimal
from typing import Final, Optional
from datetime import datetime
from dotenv import load_dotenv
import csv
import os
import io

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

load_dotenv()

# =========================
# CONFIG
# =========================
TOKEN: Final = os.getenv("BOT_TOKEN")
BOT_USERNAME: Final = os.getenv("BOT_USERNAME")

ADMIN_CHAT_ID: Final = int(os.getenv("ADMIN_CHAT_ID"))
TREASURER_CHAT_ID: Final = int(os.getenv("TREASURER_CHAT_ID"))

CSV_PATH: Final = os.getenv("CSV_PATH")

PAYNOW_QR_PATH: Final = os.getenv("PAYNOW_QR_PATH")
PAYNOW_QR_2_PATH: Final = os.getenv("PAYNOW_QR_2_PATH")
PAYNOW_QR_5_PATH: Final = os.getenv("PAYNOW_QR_5_PATH")
PAYNOW_QR_10_PATH: Final = os.getenv("PAYNOW_QR_10_PATH")
PAYNOW_QR_20_PATH: Final = os.getenv("PAYNOW_QR_20_PATH")
PAYNOW_QR_50_PATH: Final = os.getenv("PAYNOW_QR_50_PATH")

if not TOKEN:
    raise ValueError("BOT_TOKEN is not set in environment variables")

WELCOME_MESSAGE = '''
Assalamualaikum wr wb!🤍 

Thank you for your intention to contribute to the Iftar of others! May Allah reward this intention of yours. 
To foster the spirit of #onems, let's come together and promote the beautiful act of helping one another break our fasts. 

The Prophet ﷺ said,
“Whoever gives food for a fasting person to break his fast will have a reward like his, without that detracting from the fasting person’s reward in the slightest.”
(Reported by al-Tirmidhi)

The collections will go towards any NUSMS and Adhocs iftarawih events to contribute to their iftar. Any remaining amounts will be channeled to Masjid Tentera as sadaqah.

This is just an avenue for those who would like to share in the reward. There are no obligations on anyone and there's no minimum amount! 🤍 May Allah accept this effort from all of us and put barakah in whatever we give 🤲🌙

Do choose an amount below to contribute:
'''

REPEAT_DONATION_MESSAGE = '''
Assalamualaikum wr wb! Thank you for your intention to contribute to the Iftar of others once again! May Allah reward this intention of yours.

Please choose an amount to contribute:
'''  
      
PAYNOW_DETAILS_TEXT: Final = (
    "🕌 *PayNow Donation Details*\n"
    "• UEN / Mobile: `81299984`\n"
    "• Name: `GIFofRamadhan`\n"
    "• Reference: `IFTAR`\n\n"
    "After you transfer, press *I have transferred the amount* below.\n"
)

MESSAGE_A: Final = (
    "✅ JazakAllahu khairan! We’ve recorded your contribution.\n"
    "May Allah accept your charity and multiply your rewards آمين.\n"
)

MESSAGE_B: Final = (
    "🤍 No worries at all. JazakAllahu khairan for your intention.\n"
    "May Allah make it easy for you to contribute whenever you’re able آمين.\n"
)

AMT_PREFIX: Final = "AMT:"
CONFIRM: Final = "CONFIRM_TRANSFER"
LATER: Final = "CONTRIBUTE_LATER"
DONATE_AGAIN: Final = "DONATE_AGAIN"
KEY_SESSION_LOCKED: Final = "session_locked"

# user_data keys
KEY_SELECTED_AMOUNT: Final = "selected_amount"
KEY_AWAITING_CUSTOM: Final = "awaiting_custom"
KEY_ALREADY_COUNTED: Final = "already_counted"

# =========================
# CSV HELPERS
# =========================
CSV_HEADERS = ["timestamp", "telegram_id", "username", "full_name", "amount"]


def ensure_csv_exists() -> None:
    if not os.path.exists(CSV_PATH):
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CSV_HEADERS)


def append_donation_row(telegram_id: int, username: str, full_name: str, amount: Decimal) -> None:
    ensure_csv_exists()
    timestamp = datetime.now().isoformat(timespec="seconds")
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([timestamp, telegram_id, username, full_name, str(amount)])


def compute_totals_from_csv() -> tuple[int, Decimal]:
    ensure_csv_exists()
    donor_ids: set[str] = set()
    total = Decimal("0")

    with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            donor_ids.add(row["telegram_id"])
            try:
                total += Decimal(row["amount"])
            except Exception:
                continue

    return len(donor_ids), total.quantize(Decimal("0.01"))


async def notify_admin_csv(context: ContextTypes.DEFAULT_TYPE, caption: str = "") -> None:
    with open(CSV_PATH, "rb") as f:
        data = f.read()

    if not data:
        raise RuntimeError("CSV is empty")

    bio = io.BytesIO(data)
    bio.name = "donations.csv"

    await context.bot.send_document(
        chat_id=ADMIN_CHAT_ID,
        document=bio,
        caption=caption[:1024],
    )

    bio.seek(0)

    await context.bot.send_document(
        chat_id=TREASURER_CHAT_ID,
        document=bio,
        caption=caption[:1024],
    )



# =========================
# UI HELPERS
# =========================
def _amount_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("$2", callback_data=f"{AMT_PREFIX}2"),
            InlineKeyboardButton("$5", callback_data=f"{AMT_PREFIX}5"),
            InlineKeyboardButton("$10", callback_data=f"{AMT_PREFIX}10"),
        ],
        [
            InlineKeyboardButton("$20", callback_data=f"{AMT_PREFIX}20"),
            InlineKeyboardButton("$50", callback_data=f"{AMT_PREFIX}50"),
            InlineKeyboardButton("Any amount", callback_data=f"{AMT_PREFIX}ANY"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def _after_qr_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [InlineKeyboardButton("✅ I have transferred the amount", callback_data=CONFIRM)],
        [InlineKeyboardButton("🤍 I will contribute another time inshaAllah", callback_data=LATER)],
    ]
    return InlineKeyboardMarkup(keyboard)


from decimal import Decimal, InvalidOperation, ROUND_DOWN

def _parse_money_amount(text: str) -> Optional[Decimal]:

    cleaned = text.strip().replace("$", "").replace(",", "")

    if not cleaned:
        return None

    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None

    # Must be positive
    if value <= 0:
        return None

    # Check decimal places (max 2)
    if value.as_tuple().exponent < -2:
        return None

    # Normalize to 2 decimal places
    return value.quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def _get_qr_path_for_amount(amount: Optional[Decimal]) -> str:
    """
    Returns the correct QR image path for the selected amount.
    If amount is one of the fixed options, return that QR.
    Otherwise (custom amount), return the generic QR.
    """
    if amount is None:
        return PAYNOW_QR_PATH  # fallback

    # Compare as whole dollars for fixed buttons
    fixed = int(amount) if amount == amount.to_integral_value() else None

    if fixed == 2:
        return PAYNOW_QR_2_PATH
    if fixed == 5:
        return PAYNOW_QR_5_PATH
    if fixed == 10:
        return PAYNOW_QR_10_PATH
    if fixed == 20:
        return PAYNOW_QR_20_PATH
    if fixed == 50:
        return PAYNOW_QR_50_PATH

    # Anything else is custom -> use default/custom QR
    return PAYNOW_QR_PATH


async def _send_qr_and_details(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if not chat:
        return

    # Send QR image
    amount: Optional[Decimal] = context.user_data.get(KEY_SELECTED_AMOUNT)
    qr_path = _get_qr_path_for_amount(amount)

    try:
        with open(qr_path, "rb") as f:
            await context.bot.send_photo(
                chat_id=chat.id,
                photo=f,
                caption=f"📲 Scan this PayNow QR to donate ${amount}.",
            )
    except FileNotFoundError:
        await context.bot.send_message(
            chat_id=chat.id,
            text=f"⚠️ QR image not found: {qr_path}",
        )

    amount_line = f"\n💰 *Selected amount:* `${amount}`\n" if amount else "\n💰 *Selected amount:* (not set)\n"

    await context.bot.send_message(
        chat_id=chat.id,
        text=PAYNOW_DETAILS_TEXT + amount_line,
        parse_mode="Markdown",
        reply_markup=_after_qr_keyboard(),
    )


# =========================
# COMMANDS
# =========================
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    unlock_session(context)
    context.user_data[KEY_SELECTED_AMOUNT] = None
    context.user_data[KEY_AWAITING_CUSTOM] = False

    await update.message.reply_text(
        WELCOME_MESSAGE,
        reply_markup=_amount_keyboard(),
    )


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    donors, total = compute_totals_from_csv()
    await update.message.reply_text(
        f"📊 Confirmed totals (from CSV):\n"
        f"• Unique donors: {donors}\n"
        f"• Total amount: ${total:.2f}\n"
    )


# =========================
# CALLBACKS
# =========================
async def handle_amount_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    # Answer immediately, but don't crash if it's already expired
    try:
        await query.answer()
    except Exception:
        pass

    if context.user_data.get(KEY_SESSION_LOCKED, False):
        await query.message.reply_text(
            "This session has ended. Please tap **Donate again!** to start a new session.",
            parse_mode="Markdown",
            reply_markup=_donate_again_keyboard(),
        )
        return

    if not query.data.startswith(AMT_PREFIX):
        return

    choice = query.data[len(AMT_PREFIX):]

    if choice == "ANY":
        context.user_data[KEY_AWAITING_CUSTOM] = True
        context.user_data[KEY_SELECTED_AMOUNT] = None
        await query.message.reply_text(
            "How much would you like to donate? Please type an amount (up to 2 decimal places), e.g. 15, 4.00, 5.50, 6.45.",
            parse_mode="Markdown",
        )
        return

    context.user_data[KEY_AWAITING_CUSTOM] = False
    context.user_data[KEY_SELECTED_AMOUNT] = Decimal(choice).quantize(Decimal("0.01"))

    await query.message.reply_text(f"✅ You selected ${context.user_data[KEY_SELECTED_AMOUNT]}. Please wait for the QR code to be generated.")
    await _send_qr_and_details(update, context)



async def handle_confirm_or_later(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    # Answer immediately, but don't crash if it's already expired
    try:
        await query.answer()
    except Exception:
        pass

    # If session is locked, only allow Donate Again
    if context.user_data.get(KEY_SESSION_LOCKED, False):
        await query.message.reply_text(
            "This session has ended. Please tap **Donate again!** to start a new session.",
            parse_mode="Markdown",
            reply_markup=_donate_again_keyboard(),
        )
        return

    if query.data == LATER:
        await query.message.reply_text(MESSAGE_B, reply_markup=_donate_again_keyboard())
        lock_session(context)
        return

    if query.data != CONFIRM:
        return

    amount: Optional[Decimal] = context.user_data.get(KEY_SELECTED_AMOUNT)
    if amount is None:
        await query.message.reply_text(
            "I don’t have an amount recorded yet.\nPlease choose an amount first:",
            reply_markup=_amount_keyboard(),
        )
        return

    # Prevent double counting for the same user (within one bot run/session)
    if context.user_data.get(KEY_ALREADY_COUNTED, False):
        donors, total = compute_totals_from_csv()
        await query.message.reply_text(
            "✅ You already confirmed earlier. Thank you again!\n\n"
            f"📊 Current totals:\n"
            f"• Unique donors: {donors}\n"
            f"• Total amount: ${total:.2f}\n"
        )
        return

    user = update.effective_user
    telegram_id = user.id
    username = f"@{user.username}" if user.username else "(no username)"
    full_name = user.full_name or "(no name)"

    # Write to CSV + notify admin
    try:
        append_donation_row(telegram_id, username, full_name, amount)
        donors, total = compute_totals_from_csv()

        caption = (
            f"New donation recorded ✅\n"
            f"User: {full_name} ({username})\n"
            f"Amount: ${amount}\n"
            f"Totals: {donors} donors, ${total:.2f}"
        )
        await notify_admin_csv(context, caption=caption)

    except Exception as e:
        await query.message.reply_text(
            "⚠️ I couldn’t record your donation due to a technical issue.\n"
            "Please try again.\n"
            f"(Error: {e})"
        )
        return

    context.user_data[KEY_ALREADY_COUNTED] = True

    await query.message.reply_text(MESSAGE_A, parse_mode="Markdown")
    await query.message.reply_text(
        "Session ended. Tap below to start a new donation:",
        reply_markup=_donate_again_keyboard(),
    )

    lock_session(context)


# =========================
# TEXT HANDLER (custom integer amount)
# =========================
async def handle_text_amount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.user_data.get(KEY_SESSION_LOCKED, False):
        await update.message.reply_text(
            "This session has ended. Tap **Donate again!** to start a new session.",
            parse_mode="Markdown",
            reply_markup=_donate_again_keyboard(),
        )
        return

    if not context.user_data.get(KEY_AWAITING_CUSTOM):
        return

    text = update.message.text if update.message else ""
    amount = _parse_money_amount(text)

    if amount is None:
        await update.message.reply_text(
            "Sorry, please type something like: 15, 4.00, 5.50, 6.45 etc.",
            parse_mode="Markdown",
        )
        return

    context.user_data[KEY_SELECTED_AMOUNT] = amount
    context.user_data[KEY_AWAITING_CUSTOM] = False

    await update.message.reply_text(f"✅ You selected ${amount}.")
    await _send_qr_and_details(update, context)


# =========================
# END SESSION
# =========================

def _donate_again_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("💚 Donate again!", callback_data=DONATE_AGAIN)]]
    )


def lock_session(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[KEY_SESSION_LOCKED] = True
    context.user_data.pop(KEY_SELECTED_AMOUNT, None)
    context.user_data.pop(KEY_AWAITING_CUSTOM, None)
    context.user_data.pop(KEY_ALREADY_COUNTED, None)


def unlock_session(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data[KEY_SESSION_LOCKED] = False
    context.user_data[KEY_SELECTED_AMOUNT] = None
    context.user_data[KEY_AWAITING_CUSTOM] = False


async def handle_donate_again(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()

    unlock_session(context)

    await query.message.reply_text(
        REPEAT_DONATION_MESSAGE,
        reply_markup=_amount_keyboard(),
    )


# =========================
# MAIN
# =========================
def main() -> None:
    ensure_csv_exists()

    app = Application.builder().token(TOKEN).build()
    
    app.add_handler(CallbackQueryHandler(handle_donate_again, pattern=f"^{DONATE_AGAIN}$"))

    app.add_handler(CommandHandler("start", start_command))
    #app.add_handler(CommandHandler("stats", stats_command))

    app.add_handler(CallbackQueryHandler(handle_amount_choice, pattern=f"^{AMT_PREFIX}"))
    app.add_handler(CallbackQueryHandler(handle_confirm_or_later, pattern=f"^({CONFIRM}|{LATER})$"))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_amount))

    print(f"Bot running as {BOT_USERNAME} ...")
    app.run_polling()


if __name__ == "__main__":
    main()
