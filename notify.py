"""Telegram notifications.

Needs two environment variables (on GitHub they come from repository Secrets):
    TELEGRAM_BOT_TOKEN   from @BotFather
    TELEGRAM_CHAT_ID     your chat with the bot (find it with:  python notify.py --chat-id)
                         several people/groups: separate ids with commas, e.g. 111111111,222222222,-1003333333

    python notify.py --chat-id    # after sending your bot any message, prints your chat id
    python notify.py --test       # sends a test message
"""
import argparse
import os
import sys

import requests

API = "https://api.telegram.org/bot{token}/{method}"


def _token() -> str | None:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() or None


def _chat_ids() -> list[str]:
    """TELEGRAM_CHAT_ID may hold several ids separated by commas, spaces or new lines."""
    raw = os.environ.get("TELEGRAM_CHAT_ID", "")
    return [c for c in raw.replace(",", " ").replace(";", " ").split() if c]


def enabled() -> bool:
    return bool(_token() and _chat_ids())


def send(text: str) -> bool:
    """Send a message to every chat id; True if at least one got it. Never raises."""
    if not enabled():
        return False
    ok_any = False
    for cid in _chat_ids():
        try:
            r = requests.post(API.format(token=_token(), method="sendMessage"), timeout=20,
                              data={"chat_id": cid, "text": text, "disable_web_page_preview": "true"})
            if r.ok:
                ok_any = True
            else:
                print(f"Telegram error for chat {cid}: {r.status_code} {r.text[:200]}", file=sys.stderr)
        except requests.RequestException as exc:
            print(f"Telegram unreachable (chat {cid}): {exc}", file=sys.stderr)
    return ok_any


def find_chat_id():
    if not _token():
        sys.exit("Set TELEGRAM_BOT_TOKEN first.")
    r = requests.get(API.format(token=_token(), method="getUpdates"), timeout=20).json()
    chats = {(u.get("message") or {}).get("chat", {}).get("id"): (u.get("message") or {}).get("chat", {})
             for u in r.get("result", [])}
    chats.pop(None, None)
    if not chats:
        sys.exit("No messages found. Open your bot in Telegram, press Start / send 'hi', then run this again.")
    for cid, chat in chats.items():
        print(f"TELEGRAM_CHAT_ID = {cid}   ({chat.get('first_name') or chat.get('title') or ''})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chat-id", action="store_true")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.chat_id:
        find_chat_id()
    elif a.test:
        print("sent" if send("✅ Gold signals bot: Telegram works.") else "NOT sent (check token / chat id)")
    else:
        ap.print_help()
