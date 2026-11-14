"""Set up and test Telegram alerts. Free: no LLM calls. Never prints your bot token.

Usage (from the project folder, with .venv active):
    python scripts/check_telegram.py

1. With only TELEGRAM_BOT_TOKEN in .env it lists the chats that have messaged your bot,
   so you can copy your chat id into TELEGRAM_CHAT_ID.
2. With both set it sends a test message.
"""

import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent_desk.alerts import TelegramNotifier  # noqa: E402
from agent_desk.config import load_settings  # noqa: E402

OK, FAIL = "[ OK ]", "[FAIL]"


def find_chats(token: str) -> int:
    try:
        resp = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=10)
    except requests.RequestException as exc:
        print(f"{FAIL} Could not reach Telegram: {type(exc).__name__}")
        return 1
    if resp.status_code == 401:
        print(f"{FAIL} Telegram rejected the token. Copy it again from @BotFather.")
        return 1
    if resp.status_code >= 400:
        print(f"{FAIL} Telegram answered {resp.status_code}.")
        return 1
    chats = {}
    for update in resp.json().get("result", []):
        chat = (update.get("message") or update.get("channel_post") or {}).get("chat")
        if chat:
            chats[chat["id"]] = chat.get("username") or chat.get("title") or chat.get("first_name") or ""
    if not chats:
        print("No messages yet. Open your bot in Telegram, press Start (or send it any message), then run this again.")
        return 1
    print(f"{OK} Token works. Chats that have messaged the bot:")
    for chat_id, name in chats.items():
        print(f"       TELEGRAM_CHAT_ID={chat_id}    ({name})")
    print("Put your own chat id in .env, then run this script again to send a test message.")
    return 0


def main() -> int:
    secrets = load_settings().secrets
    if not secrets.telegram_bot_token:
        print("TELEGRAM_BOT_TOKEN is empty in .env, so alerts are off. See the README for how to create a bot.")
        return 1
    if not secrets.telegram_chat_id:
        return find_chats(secrets.telegram_bot_token)
    notifier = TelegramNotifier(secrets.telegram_bot_token, secrets.telegram_chat_id)
    if notifier.send("agent-trading-desk: test alert. Telegram alerts are working."):
        print(f"{OK} Test message sent. Check Telegram.")
        return 0
    print(f"{FAIL} Could not send: {notifier.last_error}. Check TELEGRAM_CHAT_ID, and that you pressed Start on the bot.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
