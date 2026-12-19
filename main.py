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

# API Configuration
ALU_API_KEY = os.getenv("ALU_API_KEY", "").strip()
ALU_API_URL = os.getenv("ALU_API_URL", "https://aluu.in/api/check/mlbb-check").strip()
ISAN_API_URL = "https://api.isan.eu.org/nickname/ml"

# Web Checker Button Links
SYNN_CHECKER_URL = "https://synnmlbb.com/ml-checker"
REDX_CHECKER_URL = "https://redxgame.com/tools/mobile-legends-id-checker"

# Myanmar Standard Time (UTC +06:30)
MMT_TZ = timezone(timedelta(hours=6, minutes=30))

# Telegram Premium Emoji IDs
# Bot မှာ Premium Emoji ပါတဲ့ message ကို Reply ထောက်ပြီး /emojiid ရိုက်ကာ ကိုယ်ကြိုက်တဲ့ ID ပြောင်းထည့်နိုင်သည်
PREMIUM_EMOJIS = {
    "game": ("5368324170671202286", "🎮"),
    "id": ("5368324170671202286", "🆔"),
    "user": ("5368324170671202286", "👤"),
    "region": ("5368324170671202286", "🌍"),
    "bonus": ("5368324170671202286", "💎"),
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


def build_web_checker_markup() -> types.InlineKeyboardMarkup:
    """Weekly Pass Limit နှင့် Region စစ်ရန် Web Checker ခလုတ်များ"""
    markup = types.InlineKeyboardMarkup()
    markup.row(
        types.InlineKeyboardButton("🎫 Weekly Pass & 2x စစ်ရန်", url=SYNN_CHECKER_URL),
        types.InlineKeyboardButton("🌍 Region စစ်ရန်", url=REDX_CHECKER_URL),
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
# MLBB API CHECKERS (ALU API + ISAN BACKUP)
# ==========================================
def format_bonus_info(raw_bonus) -> str:
    """ALU API မှ ပြန်လာသော First Top-up / Bonus အချက်အလက်ကို ဖတ်ရလွယ်အောင် ပြင်ပေးသည်"""
    if not raw_bonus:
        return ""
    if isinstance(raw_bonus, str):
        return raw_bonus
    if isinstance(raw_bonus, dict):
        parts = []
        for k, v in raw_bonus.items():
            if isinstance(v, bool):
                parts.append(f"{k}: {'✅' if v else '❌'}")
            else:
                parts.append(f"{k}: {v}")
        return ", ".join(parts[:6])
    if isinstance(raw_bonus, list):
        parts = []
        for item in raw_bonus[:6]:
            if isinstance(item, dict):
                label = item.get("title") or item.get("name") or item.get("pack") or item.get("diamonds")
                avail = item.get("available")
                if avail is None:
                    avail = item.get("status")
                if label is not None:
                    mark = "✅" if avail in (True, "available", "ok", 1) else ("❌" if avail in (False, "used", 0) else str(avail or ""))
                    parts.append(f"{label} {mark}".strip())
            else:
                parts.append(str(item))
        return ", ".join(parts)
    return str(raw_bonus)


def check_via_alu(user_id: str, server_id: str) -> dict:
    """Primary: ALU API (Nickname + Region + First Top-up Bonus)"""
    if not ALU_API_KEY:
        return {"ok": False, "fallback": True, "reason": "ALU_API_KEY မထည့်ရသေးပါ"}

    params = {"user_id": user_id, "server_id": server_id}
    headers = {
        "x-api-key": ALU_API_KEY,
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0",
    }

    try:
        resp = requests.get(ALU_API_URL, params=params, headers=headers, timeout=12)
        data = resp.json() if resp.content else {}
    except Exception as e:
        return {"ok": False, "fallback": True, "reason": f"ALU connection error: {e}"}

    if not isinstance(data, dict):
        return {"ok": False, "fallback": True, "reason": "ALU invalid JSON"}

    # Quota ပြည့်ခြင်း၊ IP Whitelist မပါခြင်း သို့မဟုတ် Auth error ဖြစ်လျှင် Backup ကို ပြောင်းမည်
    if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
        msg = data.get("message") or f"HTTP {resp.status_code}"
        seen_ip = data.get("ip")
        reason = f"{msg} (IP: {seen_ip})" if seen_ip else msg
        return {"ok": False, "fallback": True, "reason": reason, "raw": data}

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
        # အကောင့်မတွေ့ခြင်း ဟုတ်/မဟုတ် စစ်ပြီး Backup ဖြင့် တစ်ချက်ထပ်တိုက်စစ်မည်
        return {
            "ok": False,
            "fallback": True,
            "reason": data.get("message") or "ALU တွင် အကောင့်မတွေ့ပါ",
            "raw": data,
        }

    region = (
        payload.get("region")
        or payload.get("country")
        or payload.get("country_code")
        or payload.get("server_region")
        or data.get("region")
        or data.get("country")
        or ""
    )

    bonus_raw = (
        payload.get("bonus")
        or payload.get("first_recharge")
        or payload.get("first_topup")
        or payload.get("double_diamond")
        or payload.get("bonuses")
        or data.get("bonus")
    )
    bonus_str = format_bonus_info(bonus_raw)

    return {
        "ok": True,
        "source": "ALU API",
        "user_id": user_id,
        "server_id": server_id,
        "nickname": str(nickname).strip(),
        "region": str(region).strip() if region else "",
        "bonus": bonus_str,
        "raw": data,
    }


def check_via_isan(user_id: str, server_id: str) -> dict:
    """Backup: Isan API (100% Free, API Key မလို - Nickname)"""
    params = {"id": user_id, "server": server_id}
    headers = {
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0",
    }

    try:
        resp = requests.get(ISAN_API_URL, params=params, headers=headers, timeout=12)
        data = resp.json() if resp.content else {}
    except requests.exceptions.Timeout:
        return {"ok": False, "error": "Server ချိတ်ဆက်မှု ကြာနေပါတယ် (Timeout)။ ခဏနေမှ ပြန်စမ်းပါ။"}
    except Exception as e:
        return {"ok": False, "error": f"Backup API ချိတ်ဆက်မရပါ: {e}"}

    if not isinstance(data, dict):
        return {"ok": False, "error": "API မှ ပြန်လာသော data format မမှန်ပါ။"}

    nickname = data.get("name") or data.get("nickname")
    if not data.get("success") or not nickname:
        err = data.get("message") or "အကောင့်ရှာမတွေ့ပါ။ User ID နဲ့ Server ID ကို ပြန်စစ်ပေးပါ။"
        return {"ok": False, "error": str(err), "raw": data}

    return {
        "ok": True,
        "source": "Isan API (Backup)",
        "user_id": user_id,
        "server_id": server_id,
        "nickname": str(nickname).strip(),
        "region": "",
        "bonus": "",
        "raw": data,
    }


def check_mlbb_account(user_id: str, server_id: str) -> dict:
    """ALU API ကို အရင်စစ်ပြီး မရပါက Isan API (Backup) ဖြင့် အလိုအလျောက် စစ်ပေးသည်"""
    alu_res = check_via_alu(user_id, server_id)
    if alu_res.get("ok"):
        return alu_res

    isan_res = check_via_isan(user_id, server_id)
    if isan_res.get("ok"):
        isan_res["alu_note"] = alu_res.get("reason", "")
        return isan_res

    return {
        "ok": False,
        "error": isan_res.get("error") or "အကောင့်ရှာမတွေ့ပါ။ User ID နဲ့ Server ID ကို ပြန်စစ်ပေးပါ။",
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
            "ALU API (<code>aluu.in</code>) Profile ထဲက <b>IP Whitelist</b> မှာ ဒီ IP ကို ထည့်ထားပေးပါ။",
        )
    except Exception as e:
        bot.reply_to(message, f"IP ရှာမရပါ: <code>{html.escape(str(e))}</code>")


@bot.message_handler(commands=["debug"])
def handle_debug(message: types.Message):
    """Owner အတွက် ALU API နှင့် Isan API နှစ်ခုလုံး၏ Raw JSON စစ်ကြည့်ရန်"""
    if not is_owner(message.from_user.id):
        return

    user_id, server_id = extract_id_server(message.text or "")
    if not user_id or not server_id:
        bot.reply_to(message, "ပုံစံ: <code>/debug 38893817 2064</code>")
        return

    wait_msg = bot.reply_to(message, "🔍 ALU API & Isan API နှစ်ခုလုံး စစ်ဆေးနေပါတယ်...")
    alu_res = check_via_alu(user_id, server_id)
    isan_res = check_via_isan(user_id, server_id)

    summary = {
        "alu_api_key_set": bool(ALU_API_KEY),
        "alu": alu_res.get("raw") or alu_res.get("reason"),
        "isan": isan_res.get("raw") or isan_res.get("error"),
    }
    pretty = json.dumps(summary, indent=2, ensure_ascii=False)[:3500]
    bot.edit_message_text(
        f"<b>API Debug Result:</b>\n<pre>{html.escape(pretty)}</pre>",
        chat_id=message.chat.id,
        message_id=wait_msg.message_id,
    )


@bot.message_handler(commands=["broadcast"])
def handle_broadcast(message: types.Message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, f"{pe('no')} ဒီ command ကို Owner ပဲ သုံးလို့ရပါတယ်။")
        return

    user_ids = db.get_all_user_ids()
    if not user_ids:
        bot.reply_to(message, "Database ထဲမှာ User မရှိသေးပါ။")
        return

    reply_msg = message.reply_to_message
    text_body = None
    adjusted_entities = None

    if not reply_msg:
        match = re.match(r"^/broadcast(?:@\w+)?\s+", message.text or "")
        if not match:
            bot.reply_to(
                message,
                f"{pe('megaphone')} <b>Broadcast အသုံးပြုနည်း (Owner Only)</b>\n\n"
                "၁။ ပုံ/ဗီဒီယို/Premium Emoji ပါတဲ့ မည်သည့် Message ကိုမဆို <b>Reply</b> ထောက်ပြီး <code>/broadcast</code> ရိုက်ပါ။\n"
                "၂။ သို့မဟုတ် <code>/broadcast မင်္ဂလာပါ</code> လို့ တိုက်ရိုက်ရိုက်ပို့ပါ။",
            )
            return

        prefix_len = len(match.group(0))
        text_body = message.text[prefix_len:]
        if message.entities:
            adjusted_entities = []
            for ent in message.entities:
                if ent.offset >= prefix_len:
                    adjusted_entities.append(
                        types.MessageEntity(
                            type=ent.type,
                            offset=ent.offset - prefix_len,
                            length=ent.length,
                            url=ent.url,
                            user=ent.user,
                            language=ent.language,
                            custom_emoji_id=ent.custom_emoji_id,
                        )
                    )

    status_msg = bot.reply_to(
        message,
        f"{pe('megaphone')} User <b>{len(user_ids)}</b> ယောက်ဆီ Broadcast စတင်ပို့နေပါပြီ...",
    )

    success = 0
    failed = 0

    for uid in user_ids:
        try:
            if reply_msg:
                bot.copy_message(
                    chat_id=uid,
                    from_chat_id=message.chat.id,
                    message_id=reply_msg.message_id,
                )
            else:
                bot.send_message(
                    chat_id=uid,
                    text=text_body,
                    entities=adjusted_entities,
                    parse_mode=None,
                )
            success += 1
        except Exception:
            failed += 1
        time.sleep(0.05)

    bot.edit_message_text(
        f"{pe('megaphone')} <b>Broadcast ပြီးဆုံးပါပြီ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>စုစုပေါင်း:</b> {len(user_ids)}\n"
        f"{pe('ok')} <b>အောင်မြင်:</b> {success}\n"
        f"{pe('no')} <b>မအောင်မြင်/Blocked:</b> {failed}\n"
        f"{pe('time')} <b>Time:</b> <code>{now_mmt_str()}</code>",
        chat_id=message.chat.id,
        message_id=status_msg.message_id,
    )


@bot.message_handler(commands=["stats"])
def handle_stats(message: types.Message):
    if not is_owner(message.from_user.id):
        return
    s = db.get_stats()
    alu_state = "✅ ချိတ်ထားပြီး" if ALU_API_KEY else "⚪ မထည့်ရသေး (Isan Backup သုံးနေ)"
    bot.reply_to(
        message,
        f"{pe('game')} <b>Bot User စာရင်း</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 စုစုပေါင်း: <b>{s['total']}</b>\n"
        f"{pe('ok')} ခွင့်ပြုပြီး (Approved): <b>{s['approved']}</b>\n"
        f"⏳ စောင့်ဆိုင်းဆဲ (Pending): <b>{s['pending']}</b>\n"
        f"{pe('no')} ငြင်းပယ်ပြီး (Rejected): <b>{s['rejected']}</b>\n"
        f"🔑 <b>ALU API:</b> {alu_state}",
    )


@bot.message_handler(commands=["pending"])
def handle_pending(message: types.Message):
    if not is_owner(message.from_user.id):
        return
    rows = db.get_users_by_status("pending")
    if not rows:
        bot.reply_to(message, "ခွင့်ပြုချက်စောင့်နေသူ မရှိပါ။")
        return

    lines = ["<b>⏳ ခွင့်ပြုချက် စောင့်ဆိုင်းနေသူများ</b>\n"]
    for uid, uname, fname in rows[:30]:
        u_str = f"@{uname}" if uname else "-"
        lines.append(f"• {html.escape(fname)} ({html.escape(u_str)}) — <code>{uid}</code>")
    lines.append("\nခွင့်ပြုရန်: <code>/approve USER_ID</code>")
    bot.reply_to(message, "\n".join(lines))


@bot.message_handler(commands=["approve", "revoke"])
def handle_manual_access(message: types.Message):
    if not is_owner(message.from_user.id):
        return

    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(
            message,
            "ပုံစံ: <code>/approve 123456789</code> သို့မဟုတ် <code>/revoke 123456789</code>",
        )
        return

    target_id = int(parts[1])
    cmd = parts[0].lstrip("/").split("@")[0]

    if cmd == "approve":
        db.set_user_status(target_id, "approved")
        bot.reply_to(message, f"{pe('ok')} User <code>{target_id}</code> ကို အသုံးပြုခွင့် ပေးလိုက်ပါပြီ။")
        try:
            bot.send_message(target_id, f"{pe('ok')} Owner က သင့်ကို Bot အသုံးပြုခွင့် ပေးလိုက်ပါပြီ။")
        except Exception:
            pass
    else:
        db.set_user_status(target_id, "rejected")
        bot.reply_to(message, f"{pe('no')} User <code>{target_id}</code> ၏ အသုံးပြုခွင့်ကို ရုပ်သိမ်းလိုက်ပါပြီ။")


@bot.message_handler(commands=["emojiid"])
def handle_emoji_id(message: types.Message):
    """Premium Emoji ပါတဲ့ message ကို Reply ထောက်ပြီး /emojiid ရိုက်ရင် ID ထုတ်ပေးသည်"""
    if not is_owner(message.from_user.id):
        return

    target = message.reply_to_message or message
    entities = target.entities or target.caption_entities or []
    found = [e.custom_emoji_id for e in entities if e.type == "custom_emoji" and e.custom_emoji_id]

    if not found:
        bot.reply_to(
            message,
            "Premium Emoji ပါတဲ့ message ကို Reply ထောက်ပြီး <code>/emojiid</code> လို့ ရိုက်ပါ။",
        )
        return

    lines = ["<b>✨ တွေ့ရှိသော Premium Emoji IDs:</b>"]
    for eid in found:
        lines.append(f"• <code>{eid}</code>")
    bot.reply_to(message, "\n".join(lines))


# ==========================================
# USER COMMANDS & MLBB CHECKER
# ==========================================
@bot.message_handler(commands=["start", "help"])
def handle_start(message: types.Message):
    register_user(message.from_user)

    if not is_allowed(message.from_user.id):
        send_access_gate(message)
        return

    text = (
        f"{pe('game')} <b>MLBB ID Checker Bot</b>\n\n"
        "စစ်ဆေးရန် User ID နဲ့ Server ID ကို အောက်ပါပုံစံအတိုင်း ပို့ပေးပါ:\n"
        "• <code>/check 123456789 1234</code>\n"
        "• <code>123456789 (1234)</code>\n"
        "• <code>123456789 1234</code>"
    )

    if is_owner(message.from_user.id):
        text += (
            "\n\n<b>👑 Owner Commands:</b>\n"
            "• <code>/broadcast</code> — User အားလုံးဆီ စာ/မီဒီယာ ပို့ရန်\n"
            "• <code>/stats</code> — User စာရင်းနှင့် API Status ကြည့်ရန်\n"
            "• <code>/pending</code> — ခွင့်ပြုချက်စောင့်နေသူများ ကြည့်ရန်\n"
            "• <code>/approve ID</code> / <code>/revoke ID</code>\n"
            "• <code>/emojiid</code> — Premium Emoji ID ရှာရန်\n"
            "• <code>/myip</code> — ALU IP Whitelist အတွက် Server IP ကြည့်ရန်\n"
            "• <code>/debug ID SERVER</code> — API Response စစ်ရန်"
        )

    bot.reply_to(message, text, reply_markup=build_web_checker_markup())


@bot.message_handler(commands=["check"])
def handle_check_command(message: types.Message):
    process_check(message)


@bot.message_handler(func=lambda m: m.text is not None and not m.text.startswith("/"))
def handle_plain_text(message: types.Message):
    register_user(message.from_user)
    user_id, server_id = extract_id_server(message.text)
    if user_id and server_id:
        process_check(message)


def process_check(message: types.Message):
    uid = message.from_user.id
    register_user(message.from_user)

    if not is_allowed(uid):
        send_access_gate(message)
        return

    if not is_owner(uid):
        now = time.time()
        if now - user_cooldown.get(uid, 0) < COOLDOWN_SECONDS:
            bot.reply_to(message, "ခဏစောင့်ပြီးမှ ထပ်စစ်ပေးပါ ⏳")
            return
        user_cooldown[uid] = now

    user_id, server_id = extract_id_server(message.text or "")
    if not user_id or not server_id:
        bot.reply_to(
            message,
            "ပုံစံမမှန်ပါ။ ဥပမာ: <code>/check 123456789 1234</code> လို့ ရိုက်ထည့်ပါ။",
        )
        return

    wait_msg = bot.reply_to(message, f"{pe('search')} စစ်ဆေးနေပါတယ်...")
    result = check_mlbb_account(user_id, server_id)

    if not result["ok"]:
        bot.edit_message_text(
            f"⚠️ {html.escape(result['error'])}",
            chat_id=message.chat.id,
            message_id=wait_msg.message_id,
            reply_markup=build_web_checker_markup(),
        )
        return

    safe_nick = html.escape(str(result["nickname"]))
    region_val = (
        f"<code>{html.escape(result['region'])}</code>"
        if result.get("region")
        else "<i>အောက်က Region ခလုတ်တွင် စစ်ပါ</i>"
    )

    lines = [
        f"{pe('game')} <b>MLBB Account Receipt</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"{pe('id')} <b>User ID:</b> <code>{result['user_id']} ({result['server_id']})</code>",
        f"{pe('user')} <b>Nickname:</b> <code>{safe_nick}</code>",
        f"{pe('region')} <b>Region:</b> {region_val}",
    ]

    if result.get("bonus"):
        lines.append(f"{pe('bonus')} <b>2x Bonus:</b> <code>{html.escape(result['bonus'])}</code>")

    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━",
            f"{pe('time')} <b>Date &amp; Time:</b> <code>{now_mmt_str()}</code>",
            f"⚡ <b>Source:</b> <code>{html.escape(result['source'])}</code>",
        ]
    )

    bot.edit_message_text(
        "\n".join(lines),
        chat_id=message.chat.id,
        message_id=wait_msg.message_id,
        reply_markup=build_web_checker_markup(),
    )


# ==========================================
# ENTRY POINT
# ==========================================
if __name__ == "__main__":
    db.init_db()
    print("✅ MLBB Checker Bot (ALU + Isan Backup) is running...", flush=True)
    bot.infinity_polling(timeout=20, long_polling_timeout=20, skip_pending=True)
