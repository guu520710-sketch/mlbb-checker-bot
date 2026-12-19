import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
import requests
import telebot
from telebot import types

import database as db

# ==========================================
# ENVIRONMENT VARIABLES (Bot-Hosting.net တွင် ထည့်ရန်)
# ==========================================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID_RAW = os.getenv("OWNER_ID", "").strip()

if not BOT_TOKEN:
    print("❌ ERROR: BOT_TOKEN မထည့်ရသေးပါ။ Bot-Hosting ၏ Environment tab တွင် BOT_TOKEN ထည့်ပေးပါ။", flush=True)
    sys.exit(1)

if not OWNER_ID_RAW.isdigit():
    print("❌ ERROR: OWNER_ID မထည့်ရသေးပါ သို့မဟုတ် ဂဏန်းမဟုတ်ပါ။ Environment tab တွင် OWNER_ID ထည့်ပေးပါ။", flush=True)
    sys.exit(1)

OWNER_ID = int(OWNER_ID_RAW)

# ALU API Configuration (aluu.in)
ALU_API_KEY = os.getenv("ALU_API_KEY", "").strip()
ALU_API_URL = os.getenv("ALU_API_URL", "https://aluu.in/api/check/mlbb-check").strip()

# Myanmar Standard Time (UTC +06:30)
MMT_TZ = timezone(timedelta(hours=6, minutes=30))

# Telegram Premium Emoji IDs
# Bot မှာ Premium Emoji ပါတဲ့ message ကို Reply ထောက်ပြီး /emojiid ရိုက်ကာ ကိုယ်ကြိုက်တဲ့ ID ပြောင်းထည့်နိုင်သည်
PREMIUM_EMOJIS = {
    "game": ("5368324170671202286", "🎮"),
    "id": ("5368324170671202286", "🆔"),
    "user": ("5368324170671202286", "👤"),
    "region": ("5368324170671202286", "🌍"),
    "time": ("5368324170671202286", "🕒"),
    "ok": ("5368324170671202286", "✅"),
    "no": ("5368324170671202286", "❌"),
    "search": ("5368324170671202286", "🔍"),
    "lock": ("5368324170671202286", "🔐"),
    "megaphone": ("5368324170671202286", "📢"),
}

telebot.apihelper.CONNECT_TIMEOUT = 15
telebot.apihelper.READ_TIMEOUT = 30

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

user_cooldown = {}
COOLDOWN_SECONDS = 3


# ==========================================
# HELPER FUNCTIONS
# ==========================================
def pe(key: str) -> str:
    """Telegram Premium Emoji HTML tag ထုတ်ပေးသည် (fallback emoji ပါပြီး)"""
    emoji_id, fallback = PREMIUM_EMOJIS.get(key, ("", "✨"))
    if emoji_id:
        return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'
    return fallback


def now_mmt_str() -> str:
    """မြန်မာစံတော်ချိန် ရက်စွဲနှင့် အချိန် ထုတ်ပေးသည်"""
    now = datetime.now(MMT_TZ)
    return now.strftime("%d-%m-%Y | %I:%M:%S %p (MMT)")


def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID


def is_allowed(user_id: int) -> bool:
    return is_owner(user_id) or db.get_user_status(user_id) == "approved"


def register_user(tg_user: types.User) -> None:
    full_name = " ".join(filter(None, [tg_user.first_name, tg_user.last_name]))
    db.upsert_user(tg_user.id, tg_user.username or "", full_name)


def extract_id_server(text: str):
    """'123456789 1234' သို့မဟုတ် '123456789(1234)' မှ ID နှင့် Server ခွဲထုတ်သည်"""
    match = re.search(r"(\d{6,12})\s*[\(\-\s,:/]+\s*(\d{3,6})\)?", text)
    if match:
        return match.group(1), match.group(2)
    return None, None


def build_copy_markup(plain_receipt: str):
    """ပြေစာကို တစ်ချက်နှိပ်ပြီး Copy ကူးနိုင်သော Inline Button တည်ဆောက်ပေးသည်"""
    # Telegram CopyTextButton သည် စာလုံးရေ 256 လုံးအထိသာ လက်ခံသည်
    safe_copy_text = plain_receipt.strip()[:256]
    if not safe_copy_text:
        return None

    if not hasattr(types, "CopyTextButton"):
        print("⚠️ pyTelegramBotAPI version အဟောင်းဖြစ်နေပါသည်။ Copy button ရရန် upgrade လုပ်ပါ။", flush=True)
        return None

    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton(
            text="📋 ပြေစာ Copy ကူးရန်",
            copy_text=types.CopyTextButton(text=safe_copy_text),
        )
    )
    return markup


def send_access_gate(message: types.Message) -> None:
    uid = message.from_user.id
    status = db.get_user_status(uid)

    if status == "pending":
        bot.reply_to(
            message,
            f"{pe('lock')} <b>ခွင့်ပြုချက် စောင့်ဆိုင်းနေဆဲ ဖြစ်ပါတယ်</b>\n\n"
            "Owner ဆီ ခွင့်ပြုချက်တောင်းထားပြီးပါပြီ။ အတည်ပြုပေးပြီးတာနဲ့ Bot က အကြောင်းကြားပေးပါမယ်။",
        )
        return

    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton(
            text="📩 Owner ဆီ ခွင့်ပြုချက်တောင်းမယ်",
            callback_data="req_access",
        )
    )

    extra = (
        "\n<i>(အရင်တောင်းဆိုမှု ငြင်းပယ်ခံထားရပါတယ်။ ထပ်မံတောင်းဆိုနိုင်ပါတယ်။)</i>"
        if status == "rejected"
        else ""
    )

    bot.reply_to(
        message,
        f"{pe('lock')} <b>ခွင့်ပြုချက် လိုအပ်ပါတယ်</b>\n\n"
        "ဒီ Bot ကို အသုံးပြုဖို့ Owner ဆီက ခွင့်ပြုချက် ရယူရပါမယ်။\n"
        f"အောက်ကခလုတ်ကို နှိပ်ပြီး ခွင့်ပြုချက်တောင်းနိုင်ပါတယ်။{extra}",
        reply_markup=markup,
    )


# ==========================================
# ALU API CHECKER
# ==========================================
def check_via_alu(user_id: str, server_id: str, caller_is_owner: bool = False) -> dict:
    """ALU API (aluu.in) မှတစ်ဆင့် MLBB Nickname နှင့် Region/Country စစ်ဆေးခြင်း"""
    if not ALU_API_KEY:
        err = (
            "ALU_API_KEY မထည့်ရသေးပါ။ Bot-Hosting Environment tab တွင် ALU_API_KEY ထည့်ပေးပါ။"
            if caller_is_owner
            else "API ပြင်ဆင်မှု မပြီးသေးပါ။ Owner ထံ ဆက်သွယ်ပေးပါ။"
        )
        return {"ok": False, "error": err}

    params = {"user_id": user_id, "server_id": server_id}
    headers = {
        "x-api-key": ALU_API_KEY,
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0",
    }

    try:
        resp = requests.get(ALU_API_URL, params=params, headers=headers, timeout=15)
        data = resp.json() if resp.content else {}
    except requests.exceptions.Timeout:
        return {"ok": False, "error": "ALU Server ချိတ်ဆက်မှု ကြာနေပါတယ် (Timeout)။ ခဏနေမှ ပြန်စမ်းပါ။"}
    except requests.exceptions.RequestException as e:
        return {"ok": False, "error": f"ALU API ချိတ်ဆက်မရပါ: {e}"}
    except ValueError:
        return {"ok": False, "error": "API မှ ပြန်လာသော data format မမှန်ပါ။"}

    if not isinstance(data, dict):
        return {"ok": False, "error": "API မှ မမှန်ကန်သော အချက်အလက် ပြန်လာပါသည်။"}

    # HTTP Error Status များ စစ်ဆေးခြင်း
    if resp.status_code == 401:
        err = "ALU_API_KEY မမှန်ပါ။ aluu.in Profile မှ Key ကို ပြန်စစ်ပါ။" if caller_is_owner else "API ချိတ်ဆက်မှု အမှားဖြစ်နေပါသည်။"
        return {"ok": False, "error": err, "raw": data}

    if resp.status_code == 403:
        seen_ip = data.get("ip", "")
        if caller_is_owner:
            ip_hint = f"\nWhitelist ထည့်ရမည့် IP: {seen_ip}" if seen_ip else ""
            err = f"ALU IP Whitelist မပါသေးပါ ({data.get('message', '403 Forbidden')})။{ip_hint}"
        else:
            err = "API ခွင့်ပြုချက် ပြဿနာဖြစ်နေပါသည်။ Owner ထံ အကြောင်းကြားပေးပါ။"
        return {"ok": False, "error": err, "raw": data}

    if resp.status_code == 429:
        return {
            "ok": False,
            "error": "ယနေ့အတွက် ALU API စစ်ဆေးခွင့် Limit ပြည့်သွားပါပြီ။ မနက်ဖြန်မှ ပြန်စမ်းပါ။",
            "raw": data,
        }

    if resp.status_code >= 400:
        msg = data.get("message") or f"API Error (HTTP {resp.status_code})"
        return {"ok": False, "error": str(msg), "raw": data}

    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    nickname = (
        payload.get("username")
        or payload.get("nickname")
        or payload.get("name")
        or payload.get("user_name")
        or payload.get("ign")
        or data.get("username")
        or data.get("nickname")
        or data.get("name")
    )

    if not nickname:
        msg = data.get("message") or "အကောင့်ရှာမတွေ့ပါ။ User ID နဲ့ Server ID ကို ပြန်စစ်ပေးပါ။"
        return {"ok": False, "error": str(msg), "raw": data}

    region = (
        payload.get("country")
        or payload.get("region")
        or payload.get("country_code")
        or payload.get("server_region")
        or data.get("country")
        or data.get("region")
        or "-"
    )

    return {
        "ok": True,
        "user_id": user_id,
        "server_id": server_id,
        "nickname": str(nickname).strip(),
        "region": str(region).strip(),
        "raw": data,
    }


# ==========================================
# APPROVAL CALLBACK HANDLERS
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data == "req_access")
def handle_request_access(call: types.CallbackQuery):
    tg_user = call.from_user
    uid = tg_user.id
    register_user(tg_user)

    if is_allowed(uid):
        bot.answer_callback_query(call.id, "သင်သည် အသုံးပြုခွင့် ရပြီးသားဖြစ်ပါတယ်။")
        return

    if db.get_user_status(uid) == "pending":
        bot.answer_callback_query(call.id, "ခွင့်ပြုချက် တောင်းထားပြီးသားပါ ⏳")
        return

    full_name = " ".join(filter(None, [tg_user.first_name, tg_user.last_name]))
    username = f"@{tg_user.username}" if tg_user.username else "မရှိပါ"
    db.set_user_status(uid, "pending", tg_user.username or "", full_name)

    bot.answer_callback_query(call.id, "Owner ဆီ တောင်းဆိုမှု ပို့လိုက်ပါပြီ ✅")
    try:
        bot.edit_message_text(
            f"{pe('ok')} <b>ခွင့်ပြုချက် တောင်းဆိုပြီးပါပြီ</b>\n\n"
            "Owner က အတည်ပြုပေးတာနဲ့ Bot ကနေ အကြောင်းကြားပေးပါမယ်။",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
        )
    except Exception:
        pass

    owner_markup = types.InlineKeyboardMarkup()
    owner_markup.row(
        types.InlineKeyboardButton("✅ ခွင့်ပြုမယ်", callback_data=f"approve:{uid}"),
        types.InlineKeyboardButton("❌ ငြင်းပယ်မယ်", callback_data=f"reject:{uid}"),
    )

    try:
        bot.send_message(
            OWNER_ID,
            f"{pe('lock')} <b>Bot အသုံးပြုခွင့် တောင်းဆိုမှုအသစ်</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"👤 <b>Name:</b> {html.escape(full_name)}\n"
            f"🔗 <b>Username:</b> {html.escape(username)}\n"
            f"🆔 <b>User ID:</b> <code>{uid}</code>\n"
            f"🕒 <b>Time:</b> <code>{now_mmt_str()}</code>",
            reply_markup=owner_markup,
        )
    except Exception as e:
        print(f"Failed to notify owner: {e}", flush=True)


@bot.callback_query_handler(
    func=lambda call: call.data.startswith("approve:") or call.data.startswith("reject:")
)
def handle_owner_decision(call: types.CallbackQuery):
    if not is_owner(call.from_user.id):
        bot.answer_callback_query(call.id, "Owner သာ လုပ်ဆောင်နိုင်ပါတယ်။", show_alert=True)
        return

    action, target_str = call.data.split(":", 1)
    target_id = int(target_str)

    if action == "approve":
        db.set_user_status(target_id, "approved")
        decision_text = f"\n\n{pe('ok')} <b>Status:</b> ခွင့်ပြုလိုက်ပါပြီ"
        user_notice = (
            f"{pe('ok')} <b>ခွင့်ပြုချက် ရရှိပါပြီ!</b>\n\n"
            "အခုပဲ MLBB ID နဲ့ Server ID ပို့ပြီး စတင်စစ်ဆေးနိုင်ပါပြီ။\n"
            "ဥပမာ - <code>123456789 1234</code>"
        )
        bot.answer_callback_query(call.id, "ခွင့်ပြုလိုက်ပါပြီ ✅")
    else:
        db.set_user_status(target_id, "rejected")
        decision_text = f"\n\n{pe('no')} <b>Status:</b> ငြင်းပယ်လိုက်ပါပြီ"
        user_notice = (
            f"{pe('no')} <b>ခွင့်ပြုချက် မရရှိပါ</b>\n\n"
            "သင့်ရဲ့ Bot အသုံးပြုခွင့် တောင်းဆိုမှုကို Owner မှ ငြင်းပယ်လိုက်ပါတယ်။"
        )
        bot.answer_callback_query(call.id, "ငြင်းပယ်လိုက်ပါပြီ ❌")

    base_text = getattr(call.message, "html_text", None) or html.escape(call.message.text or "")
    try:
        bot.edit_message_text(
            base_text + decision_text,
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
        )
    except Exception:
        pass

    try:
        bot.send_message(target_id, user_notice)
    except Exception:
        pass


# ==========================================
# OWNER COMMANDS
# ==========================================
@bot.message_handler(commands=["myip"])
def handle_myip(message: types.Message):
    """ALU API IP Whitelist ထည့်ရန် Bot Server ၏ Public IP ကို ကြည့်ပေးသည်"""
    if not is_owner(message.from_user.id):
        return
    try:
        ip = requests.get("https://api.ipify.org", timeout=10).text.strip()
        bot.reply_to(
            message,
            f"🌐 <b>Server Public IP:</b> <code>{html.escape(ip)}</code>\n\n"
            "<code>aluu.in</code> Profile ထဲက <b>IP Whitelist</b> မှာ ဒီ IP ကို ထည့်ထားပေးပါ။",
        )
    except Exception as e:
        bot.reply_to(message, f"IP ရှာမရပါ: <code>{html.escape(str(e))}</code>")


@bot.message_handler(commands=["debug"])
def handle_debug(message: types.Message):
    """Owner အတွက် ALU API ၏ Raw JSON စစ်ကြည့်ရန်"""
    if not is_owner(
