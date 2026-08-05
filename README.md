# 🤖 ربات چت تلگرام — ساده و سبک

رباتی ساده برای چت با هر API سازگار با OpenAI. فقط به یوزرهای مجاز پاسخ می‌دهد، کانتکست گفت‌وگو را حفظ می‌کند، و با دستور `/clear` قابل ریست است.

## ✨ امکانات

- 🎯 **فقط یوزر مجاز** — فقط کاربران با ID مشخص شده می‌توانند استفاده کنند
- 🧠 **حفظ کانتکست** — تاریخچه گفت‌وگو (حداکثر ۲۰ پیام) در حافظه نگه‌داری می‌شود
- 🗑️ **ریست کانتکست** — با `/clear` تاریخچه پاک می‌شود
- 🔌 **هر API سازگار با OpenAI** — OpenAI، OpenRouter، DeepSeek، Groq، Ollama، vLLM و...
- 🚀 **آماده برای Railway** — Docker و webhook دارد

## 📁 ساختار پروژه

```
tg-simple-chatbot/
├── bot.py             # کل کد ربات (یک فایل)
├── requirements.txt   # وابستگی‌ها
├── Dockerfile         # کانتینر Docker
├── railway.json       # تنظیمات Railway
├── .env.example       # نمونه متغیرهای محیطی
└── README.md
```

## ⚙️ متغیرهای محیطی

| متغیر | توضیح | نمونه |
|---|---|---|
| `BOT_TOKEN` | توکن ربات از @BotFather | `123456:ABC...` |
| `OPENAI_API_KEY` | کلید API | `sk-xxxx` |
| `OPENAI_BASE_URL` | آدرس API | `https://api.openai.com/v1` |
| `DEFAULT_MODEL` | نام مدل | `gpt-4o-mini` |
| `ALLOWED_USER_IDS` | ID یوزرهای مجاز (با کاما) | `123456789` |
| `PORT` | پورت سرور (Railway خودش ست می‌کند) | `8000` |
| `WEBHOOK_URL` | آدرس عمومی ربات روی Railway | `https://your-app.up.railway.app` |

> **نکته:** برای پیدا کردن Telegram User ID خود، به [@userinfobot](https://t.me/userinfobot) پیام بدهید.

## 🚀 راه‌اندازی روی Railway

### ۱. کلون و Push
```bash
git init && git add . && git commit -m "init"
git remote add origin https://github.com/YOUR_USERNAME/tg-simple-chatbot.git
git push -u origin main
```

### ۲. ساخت پروژه Railway
1. به [railway.app](https://railway.app) بروید
2. **New Project → Deploy from GitHub repo**
3. ریپو را انتخاب کنید
4. Railway خودش `Dockerfile` را شناسایی می‌کند

### ۳. تنظیم متغیرها
در تب **Variables** اضافه کنید:
```
BOT_TOKEN=123456789:ABCdef...
OPENAI_API_KEY=sk-xxxx
OPENAI_BASE_URL=https://api.openai.com/v1
DEFAULT_MODEL=gpt-4o-mini
ALLOWED_USER_IDS=123456789
WEBHOOK_URL=
```

> `WEBHOOK_URL` را بعد از اولین دیپلوی پر کنید — Railway یک دامنه عمومی می‌دهد مثل `https://tg-simple-chatbot-production.up.railway.app`. سپس آن را در `WEBHOOK_URL` بگذارید و ری‌دپلوی کنید.

### ۴. دیپلوی
Railway خودش build و deploy می‌کند. لگ‌ها را در تب **Deployments** ببینید.

## 💻 اجرای محلی (برای تست)

```bash
cp .env.example .env
# متغیرها را در .env پر کنید
pip install -r requirements.txt
python bot.py
```

بدون `WEBHOOK_URL` ربات در حالت **polling** اجرا می‌شود — مناسب تست محلی.

## 📋 دستورات

| دستور | کارایی |
|---|---|
| `/start` | شروع گفت‌وگوی جدید + ریست کانتکست |
| `/clear` | حذف تاریخچه گفت‌وگو |

## 🔀 نمونه‌های API سازگار با OpenAI

### OpenRouter
```
OPENAI_BASE_URL=https://openrouter.ai/api/v1
DEFAULT_MODEL=anthropic/claude-3.5-sonnet
```

### DeepSeek
```
OPENAI_BASE_URL=https://api.deepseek.com/v1
DEFAULT_MODEL=deepseek-chat
```

### Groq
```
OPENAI_BASE_URL=https://api.groq.com/openai/v1
DEFAULT_MODEL=llama-3.3-70b-versatile
```

### Ollama (محلی)
```
OPENAI_BASE_URL=http://localhost:11434/v1
DEFAULT_MODEL=llama3
OPENAI_API_KEY=ollama
```
