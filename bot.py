"""
Simple Telegram Chat Bot — OpenAI-compatible API
==================================================
A minimal Telegram bot that:
  - Only responds to specific allowed users
  - Remembers conversation context (per user)
  - Supports /clear to reset context
  - Works with any OpenAI-compatible API
  - Ready for Railway deployment (webhook mode)
"""

import os
import logging
from collections import defaultdict

from openai import OpenAI
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ─── Config ───────────────────────────────────────────────────────────────────
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "gpt-4o-mini")
ALLOWED_USER_IDS = {
    int(x.strip())
    for x in os.environ.get("ALLOWED_USER_IDS", "").split(",")
    if x.strip()
}
PORT = int(os.environ.get("PORT", 8000))
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "").rstrip("/")

# ─── Validate required env vars ───────────────────────────────────────────────
_missing = [v for v in ("BOT_TOKEN", "OPENAI_API_KEY") if not os.environ.get(v)]
if _missing:
    _msg = (
        "FATAL: Missing required environment variables: "
        + ", ".join(_missing)
        + "\n"
        + "Set them in Railway → Variables tab:\n"
        + "  BOT_TOKEN       — from @BotFather\n"
        + "  OPENAI_API_KEY   — your API key\n"
        + "  ALLOWED_USER_IDS — your Telegram user ID\n"
    )
    print(_msg)
    import sys
    sys.exit(1)

log.info(
    "Config loaded → BOT_TOKEN=%s..., OPENAI_BASE_URL=%s, MODEL=%s, "
    "ALLOWED=%s, PORT=%s, WEBHOOK=%s",
    BOT_TOKEN[:8] + "...",
    OPENAI_BASE_URL,
    DEFAULT_MODEL,
    list(ALLOWED_USER_IDS) or "EVERYONE",
    PORT,
    WEBHOOK_URL or "(polling mode)",
)

MAX_HISTORY = 20  # max messages per user kept in memory

# ─── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("chatbot")

# ─── OpenAI client ────────────────────────────────────────────────────────────
ai = OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)

# ─── Per-user conversation context ────────────────────────────────────────────
contexts: dict[int, list[dict]] = defaultdict(list)


# ─── Authorization check ────────────────────────────────────────────────────────
def is_allowed(user_id: int) -> bool:
    if not ALLOWED_USER_IDS:
        return True  # if not set, allow everyone (not recommended)
    return user_id in ALLOWED_USER_IDS


def get_context(user_id: int) -> list[dict]:
    return contexts[user_id]


def reset_context(user_id: int) -> None:
    contexts[user_id] = []


# ─── Handlers ────────────────────────────────────────────────────────────────────
async def start(update: Update, _ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_allowed(user.id):
        await update.message.reply_text("⛔ شما اجازه استفاده از این ربات را ندارید.")
        return
    reset_context(user.id)
    await update.message.reply_text(
        "سلام 👋\n"
        "من یک دستیار هوش مصنوعی هستم.\n"
        "متن خود را بفرست تا پاسخ دهم.\n\n"
        "دستورات:\n"
        "/clear — حذف تاریخچه گفت‌وگو\n"
        "/start — شروع گفت‌وگوی جدید"
    )


async def clear(update: Update, _ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_allowed(user.id):
        return
    reset_context(user.id)
    await update.message.reply_text("🗑️ تاریخچه گفت‌وگو حذف شد.")


async def chat(update: Update, _ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    # Auth check
    if not is_allowed(user.id):
        await update.message.reply_text("⛔ شما اجازه استفاده از این ربات را ندارید.")
        return

    text = update.message.text
    if not text:
        return

    # Send "typing..." indicator
    await update.message.chat.send_action("typing")

    # Add user message to context
    messages = get_context(user.id)
    messages.append({"role": "user", "content": text})

    # Trim history
    if len(messages) > MAX_HISTORY:
        contexts[user.id] = messages[-MAX_HISTORY:]
        messages = contexts[user.id]

    # Call API
    try:
        response = ai.chat.completions.create(
            model=DEFAULT_MODEL,
            messages=messages,
            temperature=0.7,
        )
        reply = response.choices[0].message.content

        # Add assistant reply to context
        messages.append({"role": "assistant", "content": reply})

        # Send reply (Telegram max message length = 4096)
        if len(reply) <= 4096:
            await update.message.reply_text(reply)
        else:
            # Split long messages
            for i in range(0, len(reply), 4000):
                await update.message.reply_text(reply[i:i + 4000])

    except Exception as e:
        log.error("API error: %s", e)
        await update.message.reply_text(
            "❌ خطا در ارتباط با سرور هوش مصنوعی.\n"
            f"جزئیات: {e}"
        )


# ─── Main ────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("clear", clear))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))

    if WEBHOOK_URL:
        # Webhook mode (Railway / production)
        log.info("Starting in webhook mode → %s/webhook", WEBHOOK_URL)
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path="webhook",
            webhook_url=f"{WEBHOOK_URL}/webhook",
        )
    else:
        # Polling mode (local development)
        log.info("Starting in polling mode (local)")
        app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
