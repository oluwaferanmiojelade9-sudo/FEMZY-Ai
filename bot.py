import os
import logging
import asyncio
import sqlite3
import requests

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.request import HTTPXRequest
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

load_dotenv(".env")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

DB = "femzy_ai.db"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "openai/gpt-oss-20b"

logging.basicConfig(level=logging.INFO)

SYSTEM_PROMPT = """
You are FEMZY AI, a helpful AI assistant.
Help with Python, JavaScript, website development,
debugging, programming and educational questions.
Explain clearly and provide useful code examples.
Promote safe and responsible technology use.
"""


# DATABASE

def connect_db():
    return sqlite3.connect(DB)


def setup_database():
    with connect_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_seen TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                role TEXT,
                content TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                name TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        db.execute("""
            INSERT OR IGNORE INTO settings (name, value)
            VALUES ('auto_reply', 'on')
        """)


def save_user(user):
    with connect_db() as db:
        db.execute(
            "INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)",
            (user.id, user.username or "")
        )
        db.execute(
            "UPDATE users SET username=? WHERE user_id=?",
            (user.username or "", user.id)
        )


def save_message(user_id, role, content):
    with connect_db() as db:
        db.execute(
            "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
            (user_id, role, content)
        )


def get_history(user_id):
    with connect_db() as db:
        rows = db.execute(
            """
            SELECT role, content FROM messages
            WHERE user_id=?
            ORDER BY id DESC LIMIT 20
            """,
            (user_id,)
        ).fetchall()

    return [
        {"role": role, "content": content}
        for role, content in reversed(rows)
    ]


def clear_history(user_id):
    with connect_db() as db:
        db.execute("DELETE FROM messages WHERE user_id=?", (user_id,))


def get_setting(name):
    with connect_db() as db:
        row = db.execute(
            "SELECT value FROM settings WHERE name=?",
            (name,)
        ).fetchone()

    return row[0] if row else None


def set_setting(name, value):
    with connect_db() as db:
        db.execute(
            "INSERT OR REPLACE INTO settings (name, value) VALUES (?, ?)",
            (name, value)
        )


def get_stats():
    with connect_db() as db:
        users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        messages = db.execute(
            "SELECT COUNT(*) FROM messages WHERE role='user'"
        ).fetchone()[0]

    return users, messages


# GROQ AI

def ask_groq(messages):
    response = requests.post(
        GROQ_URL,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json"
        },
        json={
            "model": MODEL,
            "messages": messages,
            "max_completion_tokens": 1500,
            "temperature": 0.7
        },
        timeout=90
    )

    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


# TELEGRAM COMMANDS

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    save_user(update.effective_user)

    await update.message.reply_text(
        "🤖 WELCOME TO FEMZY AI!\n\n"
        "Your AI assistant is ready.\n\n"
        "💻 Programming and coding\n"
        "🌐 Website development\n"
        "🐍 Python development\n"
        "🛠️ Debugging\n"
        "📚 Learning technology\n\n"
        "I can remember your recent conversations.\n\n"
        "Powered by FEMZY AI."
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "FEMZY AI COMMANDS\n\n"
        "/start - Start the bot\n"
        "/help - Show help\n"
        "/reset - Clear your conversation memory\n"
        "/admin - Open admin panel (admin only)\n"
        "/stats - View statistics (admin only)"
    )


async def reset_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    clear_history(update.effective_user.id)
    await update.message.reply_text(
        "🧠 Your saved conversation history has been cleared!"
    )


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Admin access denied.")
        return

    status = get_setting("auto_reply")
    keyboard = [
        [
            InlineKeyboardButton("🟢 Turn ON", callback_data="auto_on"),
            InlineKeyboardButton("🔴 Turn OFF", callback_data="auto_off")
        ],
        [
            InlineKeyboardButton("📊 Statistics", callback_data="show_stats")
        ]
    ]

    await update.message.reply_text(
        "👑 FEMZY AI ADMIN PANEL\n\n"
        f"Automatic replies: {status.upper()}\n\n"
        "Choose an action:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def admin_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    if query.from_user.id != ADMIN_ID:
        await query.answer("Admin access denied.", show_alert=True)
        return

    await query.answer()

    if query.data == "auto_on":
        set_setting("auto_reply", "on")
        await query.edit_message_text("🟢 Automatic replies are ON.")

    elif query.data == "auto_off":
        set_setting("auto_reply", "off")
        await query.edit_message_text("🔴 Automatic replies are OFF.")

    elif query.data == "show_stats":
        users, messages = get_stats()
        await query.edit_message_text(
            "📊 FEMZY AI STATISTICS\n\n"
            f"Registered users: {users}\n"
            f"Messages received: {messages}\n"
            f"Automatic replies: {get_setting('auto_reply').upper()}"
        )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Admin access denied.")
        return

    users, messages = get_stats()

    await update.message.reply_text(
        "📊 FEMZY AI STATISTICS\n\n"
        f"Registered users: {users}\n"
        f"Messages received: {messages}\n"
        f"Automatic replies: {get_setting('auto_reply').upper()}"
    )


# BROADCAST

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Admin access denied.")
        return

    announcement = " ".join(context.args).strip()

    if not announcement:
        await update.message.reply_text(
            "Usage:\n/broadcast Your announcement here"
        )
        return

    with connect_db() as db:
        users = db.execute("SELECT user_id FROM users").fetchall()

    sent = 0

    for (user_id,) in users:
        try:
            await context.bot.send_message(
                chat_id=user_id,
                text="📢 FEMZY AI ANNOUNCEMENT\n\n" + announcement
            )
            sent += 1
        except Exception:
            logging.warning("Could not deliver broadcast to user %s", user_id)

    await update.message.reply_text(
        f"Broadcast completed. Delivered to {sent} users."
    )


# AI MESSAGE HANDLER

async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_user(user)

    if get_setting("auto_reply") != "on":
        return

    if not GROQ_API_KEY:
        await update.message.reply_text("Groq API key is missing.")
        return

    user_text = update.message.text.strip()

    if not user_text:
        return

    save_message(user.id, "user", user_text)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT}
    ] + get_history(user.id)

    await update.message.chat.send_action("typing")

    try:
        answer = await asyncio.to_thread(ask_groq, messages)

        if not answer:
            answer = "I couldn't generate a response. Please try again."

        save_message(user.id, "assistant", answer)

        for i in range(0, len(answer), 4000):
            await update.message.reply_text(answer[i:i + 4000])

    except requests.exceptions.HTTPError as error:
        logging.error("Groq HTTP error: %s", error.response.status_code)
        await update.message.reply_text(
            "AI service error. Please check your API access."
        )

    except requests.exceptions.RequestException:
        logging.exception("Groq connection error")
        await update.message.reply_text(
            "Connection problem. Please try again."
        )

    except Exception:
        logging.exception("Unexpected error")
        await update.message.reply_text(
            "Something went wrong. Please try again."
        )


def main():
    if not TOKEN or not GROQ_API_KEY or ADMIN_ID <= 0:
        raise ValueError("Check TELEGRAM_BOT_TOKEN, GROQ_API_KEY and ADMIN_ID in .env")

    setup_database()

    telegram_request = HTTPXRequest(
        connection_pool_size=8,
        connect_timeout=60,
        read_timeout=60,
        write_timeout=60,
        pool_timeout=60,
    )

    updates_request = HTTPXRequest(
        connection_pool_size=8,
        connect_timeout=60,
        read_timeout=60,
        write_timeout=60,
        pool_timeout=60,
    )

    app = (
        Application.builder()
        .token(TOKEN)
        .request(telegram_request)
        .get_updates_request(updates_request)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("reset", reset_command))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CallbackQueryHandler(admin_buttons))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, reply)
    )

    print("FEMZY AI with permanent SQLite storage is running!")
    app.run_polling(bootstrap_retries=5, timeout=30, poll_interval=1)


if __name__ == "__main__":
    main()
