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
import asyncio
from collections import defaultdict

from openai import AsyncOpenAI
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
    print(
        f"FATAL: Missing: {', '.join(_missing)}\n"
        "Set them in Railway → Variables tab."
    )
    import sys
    sys.exit(1)

log.info(
    "Bot starting | model=%s | base_url=%s | allowed_users=%s",
    DEFAULT_MODEL, OPENAI_BASE_URL, list(ALLOWED_USER_IDS) or "EVERYONE",
)
if not ALLOWED_USER_IDS:
    log.warning("⚠️ ALLOWED_USER_IDS is empty — bot will respond to EVERYONE!")
else:
    log.info("Allowed user IDs: %s", list(ALLOWED_USER_IDS))

MAX_HISTORY = 20
MAX_FILE_SIZE_MB = 20
MAX_FILE_CONTENT_CHARS = 8000

# ─── OpenAI client (async) ────────────────────────────────────────────────────
ai = AsyncOpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)

# ─── Per-user conversation context ────────────────────────────────────────────
contexts: dict[int, list[dict]] = defaultdict(list)


# ─── Authorization ─────────────────────────────────────────────────────────────
def is_allowed(user_id: int) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    return user_id in ALLOWED_USER_IDS


def get_context(user_id: int) -> list[dict]:
    return contexts[user_id]


def reset_context(user_id: int) -> None:
    contexts[user_id] = []


# ─── File extraction ──────────────────────────────────────────────────────────
TEXT_EXTS = frozenset({
    "txt", "md", "py", "js", "json", "csv", "xml", "yaml", "yml",
    "toml", "ini", "cfg", "conf", "sh", "bash", "log", "html", "css",
    "sql", "env", "rst", "tex", "java", "c", "cpp", "h", "hpp",
    "go", "rs", "rb", "php", "ts", "tsx", "jsx", "vue", "svelte",
})


def extract_text_from_file(file_data: bytes, filename: str) -> str:
    """Extract readable text from various document formats."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    # Plain text files — decode directly
    if ext in TEXT_EXTS or ext == "":
        for encoding in ("utf-8", "latin-1", "cp1252"):
            try:
                return file_data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return file_data.decode("utf-8", errors="replace")

    # CSV — structured output
    if ext == "csv":
        try:
            text = file_data.decode("utf-8", errors="replace")
            import csv
            reader = csv.reader(io.StringIO(text))
            return "\n".join(" | ".join(row) for row in reader)
        except Exception:
            return file_data.decode("utf-8", errors="replace")

    # JSON — pretty-print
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
            return ("⚠️ فایل .docx دریافت شد اما python-docx نصب نیست.\n"
                    "به requirements.txt اضافه کنید: python-docx")
        except Exception as e:
            return f"⚠️ خطا در خواندن docx: {e}"

    # PDF
    if ext == "pdf":
        try:
            import fitz
            doc = fitz.open(stream=file_data, filetype="pdf")
            parts = []
            for page in doc:
                text = page.get_text(sort=True)
                if text.strip():
                    parts.append(text)
            doc.close()
            return "\n\n".join(parts) if parts else "(PDF بدون متن قابل استخراج)"
        except ImportError:
            return ("⚠️ فایل PDF دریافت شد اما PyMuPDF نصب نیست.\n"
                    "به requirements.txt اضافه کنید: PyMuPDF")
        except Exception as e:
            return f"⚠️ خطا در خواندن PDF: {e}"

    # Fallback: try decode
    try:
        return file_data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return file_data.decode("latin-1")
    except Exception:
        pass
    return "[متن فایل قابل خواندن نبود]"


# ─── API call helper (native async) ───────────────────────────────────────────
async def call_ai(messages: list[dict]) -> str:
    """Call OpenAI API — fully async, no blocking."""
    response = await ai.chat.completions.create(
        model=DEFAULT_MODEL,
        messages=messages,
        temperature=0.7,
    )
    return response.choices[0].message.content


# ─── Reply helper ─────────────────────────────────────────────────────────────
async def _reply_long(update: Update, reply: str) -> None:
    """Send reply, splitting if > 4096 chars."""
    if not reply or not reply.strip():
        await update.message.reply_text("(پاسخ خالی بود)")
        return
    if len(reply) <= 4096:
        await update.message.reply_text(reply)
    else:
        for i in range(0, len(reply), 4000):
            await update.message.reply_text(reply[i:i + 4000])


# ─── Handlers ─────────────────────────────────────────────────────────────────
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
        log.warning("Unauthorized user %s (%s) — ignored", user.id, user.username)
        await update.message.reply_text(
            f"⛔ شما اجازه استفاده ندارید.\n"
            f"Telegram ID شما: `{user.id}`"
        )
        return

    text = update.message.text
    if not text:
        return

    log.info("Chat message from %s: %s", user.id, text[:50])
    await update.message.chat.send_action("typing")

    messages = get_context(user.id)
    messages.append({"role": "user", "content": text})

    # Trim history
    if len(messages) > MAX_HISTORY:
        contexts[user.id] = messages[-MAX_HISTORY:]
        messages = contexts[user.id]

    try:
        reply = await call_ai(messages)
        messages.append({"role": "assistant", "content": reply})
        await _reply_long(update, reply)
    except Exception as e:
        log.error("API error: %s", e, exc_info=True)
        await update.message.reply_text(
            "❌ خطا در ارتباط با سرور هوش مصنوعی.\n"
            f"جزئیات: {e}"
        )


async def handle_document(update: Update, _ctx: ContextTypes.DEFAULT_TYPE):
    """Handle uploaded documents: txt, pdf, docx, csv, json, code, ..."""
    user = update.effective_user
    if not is_allowed(user.id):
        log.warning("Unauthorized file from %s — ignored", user.id)
        await update.message.reply_text(
            f"⛔ شما اجازه استفاده ندارید.\n"
            f"Telegram ID شما: `{user.id}`"
        )
        return

    doc = update.message.document
    if not doc:
        return

    filename = doc.file_name or "unnamed"
    caption = update.message.caption or ""

    # Size check
    if doc.file_size and doc.file_size > MAX_FILE_SIZE_MB * 1024 * 1024:
        await update.message.reply_text(
            f"⚠️ حجم فایل ({doc.file_size / 1024 / 1024:.1f} MB) "
            f"بیشتر از حد مجاز {MAX_FILE_SIZE_MB}MB است."
        )
        return

    await update.message.chat.send_action("typing")

    # Download file to memory
    try:
        tg_file = await doc.get_file()
        file_bytes = await tg_file.download_as_bytearray()
        file_data = bytes(file_bytes)
    except Exception as exc:
        log.error("Download failed for %s: %s", filename, exc, exc_info=True)
        await update.message.reply_text(
            f"❌ دانلود فایل ناموفق بود.\nجزئیات: {exc}"
        )
        return

    log.info("File received: %s (%.1f KB)", filename, len(file_data) / 1024)

    # Extract text (run in thread for large files)
    try:
        extracted = await asyncio.to_thread(
            extract_text_from_file, file_data, filename
        )
    except Exception as exc:
        log.error("Extraction failed: %s", exc, exc_info=True)
        await update.message.reply_text(f"❌ خطا در استخراج متن فایل:\n{exc}")
        return

    if not extracted.strip():
        await update.message.reply_text("⚠️ متنی از این فایل استخراج نشد.")
        return

    file_size_kb = len(file_data) / 1024

    # Build prompt
    content = extracted[:MAX_FILE_CONTENT_CHARS]
    if len(extracted) > MAX_FILE_CONTENT_CHARS:
        content += "\n[... محتوای فایل کوتاه شد ...]"

    prompt = f"[کاربر فایل آپلود کرد: {filename} ({file_size_kb:.0f} KB)]\n\n{content}"
    if caption:
        prompt += f"\n\n[سوال کاربر درباره این فایل: {caption}]"

    messages = get_context(user.id)
    messages.append({"role": "user", "content": prompt})

    # Trim history
    if len(messages) > MAX_HISTORY:
        contexts[user.id] = messages[-MAX_HISTORY:]
        messages = contexts[user.id]

    # Call API
    try:
        reply = await call_ai(messages)
        messages.append({"role": "assistant", "content": reply})

        header = f"📄 {filename} ({file_size_kb:.0f} KB)\n"
        if caption:
            header += f"سوال: {caption}\n"
        header += "\n"

        await _reply_long(update, header + reply)

    except Exception as es:
        log.error("API error (file): %s", es, exc_info=True)
        await update.message.reply_text(f"❌ خطا هنگام پردازش فایل:\n{es}")


# ─── Main ────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("clear", clear))

    # Documents (files) — must be BEFORE the catch-all text handler
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))

    # Text messages (catch-all, no commands)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))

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
