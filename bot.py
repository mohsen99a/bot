"""
Simple Telegram Chat Bot — OpenAI-compatible API
==================================================
A minimal Telegram bot that:
  - Only responds to specific allowed users
  - Remembers conversation context (per user)
  - Supports /clear to reset context
  - Handles document files (txt, pdf, docx, csv, json, md, py, ...)
  - Works with any OpenAI-compatible API
  - Ready for Railway deployment (webhook mode)
"""

import os
import io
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

# ─── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("chatbot")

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
MAX_FILE_SIZE_MB = 20  # max file size allowed

# ─── OpenAI client ────────────────────────────────────────────────────────────
ai = OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)

# ─── Per-user conversation context ────────────────────────────────────────────
contexts: dict[int, list[dict]] = defaultdict(list)


# ─── File extraction ──────────────────────────────────────────────────────────
def extract_text_from_file(file_data: bytes, filename: str) -> str:
    """Extract readable text from various document formats."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    # Plain text files — decode directly
    if ext in ("txt", "md", "py", "js", "json", "csv", "xml", "yaml", "yml",
               "toml", "ini", "cfg", "sh", "bash", "log", "html", "css", "sql",
               "env", "cfg", "conf", "rst", "tex", ""):
        for encoding in ("utf-8", "latin-1", "cp1252"):
            try:
                return file_data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return file_data.decode("utf-8", errors="replace")

    # CSV — handle through stdlib
    if ext == "csv":
        try:
            text = file_data.decode("utf-8", errors="replace")
            import csv
            reader = csv.reader(io.StringIO(text))
            return "\n".join(" | ".join(row) for row in reader)
        except Exception:
            return text

    # JSON — try to parse and pretty-print
    if ext == "json":
        try:
            import json
            parsed = json.loads(file_data.decode("utf-8"))
            return json.dumps(parsed, indent=2, ensure_ascii=False)
        except Exception:
            return file_data.decode("utf-8", errors="replace")

    # docx
    if ext == "docx":
        try:
            from docx import Document
            doc = Document(io.BytesIO(file_data))
            return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
        except ImportError:
            return ("📎 فایل .docx دریافت شد اما کتابخانه python-docx نصب نیست.\n"
                    "برای پشتیبانی، در requirements.txt اضافه کنید: python-docx")

    #  PDF
    if ext == "pdf":
        try:
            import fitz  # PyMuPDF
            doc = fitz.open(stream=file_data, filetype="pdf")
            parts = []
            for page in doc:
                text = page.get_text(sort=True)
                if text.strip():
                    parts.append(text)
            doc.close()
            return "\n\n".join(parts) if parts else "(PDF بدون متن قابل استخراج)"
        except ImportError:
            return ("⚠️ فایل PDF دریافت شد اما کتابخانه PyMuPDF نصب نیست.\n"
                                "در requirements.txt اضافه کنید: PyMuPDF")

    # Fallback: try plain utf-8
    try:
        return file_data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return file_data.decode("latin-1")
    except Exception:
        pass
    return "[متن فایل قابل خواندن نبود]"


# ─── Authorization check ────────────────────────────────────────────────────────
def is_allowed(user_id: int) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    return user_id in ALLOWED_USER_IDS


def get_context(user_id: int) -> list[dict]:
    return contexts[user_id]


def reset_context(user_id: int) -> None:
    contexts[user_id] = []


# ─── Helpers ────────────────────────────────────────────────────────────────────
async def _reply_long(update: Update, reply: str) -> None:
    """Send reply, splitting if > 4096 chars."""
    if len(reply) <= 4096:
        await update.message.reply_text(reply)
    else:
        for i in range(0, len(reply), 4000):
            await update.message.reply_text(reply[i:i + 4000])


def _format_file_message(filename: str, content: str) -> str:
    """Wrap extracted content into a user message for the API."""
    return f"[USER UPLOADED FILE: {filename}]\n{content}"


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
        "می‌توانید متن بفرستید یا فایل آپلود کنید.\n\n"
        "دستورات:\n"
        "/clear — حذف تاریخچه گفت‌وگو\n"
        "/start — شروع گفت‌وگوی جدید\n\n"
        "فرمت‌های فایل پشتیبانی‌شده:\n"
        "txt, pdf, docx, csv, json, md, py, js, html, xml, log, ..."
    )


async def clear(update: Update, _ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_allowed(user.id):
        return
    reset_context(user.id)
    await update.message.reply_text("🗑️ تاریخچه گفت‌وگو حذف شد.")


async def chat(update: Update, _ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_allowed(user.id):
        await update.message.reply_text("⛔ شما اجازه استفاده از این ربات را ندارید.")
        return

    text = update.message.text
    if not text:
        return

    await update.message.chat.send_action("typing")

    messages = get_context(user.id)
    messages.append({"role": "user", "content": text})

    if len(messages) > MAX_HISTORY:
        contexts[user.id] = messages[-MAX_HISTORY:]
        messages = contexts[user.id]

    try:
        response = ai.chat.completions.create(
            model=DEFAULT_MODEL,
            messages=messages,
            temperature=0.7,
        )
        reply = response.choices[0].message.content
        messages.append({"role": "assistant", "content": reply})
        await _reply_long(update, reply)

    except Exception as e:
        log.error("API error: %s", e)
        await update.message.reply_text(
            "❌ خطا در ارتباط با سرور هوش مصنوعی.\n"
            f"جزئیات: {e}"
        )


async def handle_document(update: Update, _ctx: ContextTypes.DEFAULT_TYPE):
    """Handle uploaded documents: txt, pdf, docx, csv, json, code, ..."""
    user = update.effective_user
    if not is_allowed(user.id):
        await update.message.reply_text("⛔ شما اجازه استفاده از این ربات را ندارید.")
        return

    doc = update.message.document
    filename = doc.file_name or "unnamed"

    # Size check
    if doc.file_size and doc.file_size > MAX_FILE_SIZE_MB * 1024 * 1024:
        await update.message.reply_text(
            f"⚠️ حجم فایل ({doc.file_size / 1024 / 1024:.1f} MB) "
            f"بیشتر از حد مجاز {MAX_FILE_SIZE_MB}MB است."
        )
        return

    # Any caption? treat as question about the file
    caption = update.message.caption or ""

    await update.message.chat.send_action("typing")

    # Download file
    try:
        file_bytes = io.BytesIO()
        tg_file = await doc.get_file()
        await tg_file.download_to_memory(file_bytes)
        file_data = file_bytes.getvalue()
    except Exception as exc:
        log.error("Download failed for %s: %s", filename, exc)
        await update.message.reply_text("❌ دانلود فایل ناموفق بود. دوباره تلاش کنید.")
        return

    file_size_mb = len(file_data) / 1024 / 1024
    extracted = extract_text_from_file(file_data, filename)

    if not extracted.strip():
        await update.message.reply_text("⚠️ متنی از این فایل استخراج نشد.")
        return

    log.info("File processed: %s (%.1f KB)", filename, len(file_data) / 1024)

    messages = get_context(user.id)

    # Add file content to context
    prompt = (
        f"[User uploaded a file: {filename} ({file_size_mb:.1f}MB)]\n\n"
        f"{extracted[:8000]}"
        + ("\n[... content truncated (file too large) ...]" if len(extracted) > 8000 else "")
    )
    if caption:
        prompt += f"\n\n[User's question about this file: {caption}]"

    messages.append({"role": "user", "content": prompt})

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
        messages.append({"role": "assistant", "content": reply})

        status = (
            f"📄 *{filename}* ({file_size_mb:.1f}MB)\n"
            + (f"کپشن: {caption}\n\n" if caption else "")
            + reply
        )
        await _reply_long(update, status)

    except Exception as es:
        log.error("API error (file): %s", es)
        await update.message.reply_text(f"❌ خطا هنگام پردازش فایل:\n{es}")


# ─── Main ────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("clear", clear))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))

    if WEBHOOK_URL:
        log.info("Starting in Webhook mode → %s/webhook", WEBHOOK_URL)
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path="webhook",
            webhook_url=f"{WEBHOOK_URL}/webhook",
        )
    else:
        log.info("Starting in polling mode (local)")
        app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()