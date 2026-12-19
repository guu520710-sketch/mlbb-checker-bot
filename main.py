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
    print("❌ ERROR: BOT_TOKEN မထည့်ရသေးပါ။ Environment tab တွင် BOT_TOKEN ထည့်ပေးပါ။", flush=True)
    sys.exit(1)

if not OWNER_ID_RAW.isdigit():
    print("❌ ERROR: OWNER_ID မထည့်ရသေးပါ သို့မဟုတ် ဂဏန်းမဟုတ်ပါ။", flush=True)
    sys.exit(1)

OWNER_ID = int(OWNER_ID_RAW)

# ALU API Configuration (aluu.in)
ALU_API_KEY = os.getenv("ALU_API_KEY", "").strip()
ALU_API_URL = os.getenv("ALU_API_URL", "https://aluu.in/api/check/mlbb-check").strip()

# Myanmar Standard Time (UTC +06:30)
MMT_TZ = timezone(timedelta(hours=6, minutes=30))

# Telegram Premium Emoji IDs (/emojiid ဖြင့် ကိုယ်ကြိုက်တဲ့ ID ပြောင်းထည့်နိုင်သည်)
PREMIUM_EMOJIS = {
    "game": ("6231020866637930840", "🎮"),
    "id": ("6114057740252878668", "🆔"),
    "user": ("5373012449597335010", "👤"),
    "region": ("6084845507304229827", "🌎"),
    "time": ("6229025734069852395", "⏱"),
    "ok": ("6325498842796004580", "✅"),
    "no": ("6323142284435002525", "❎"),
    "search": ("5348055635885861226", "🔍"),
    "lock": ("6183476137016959315", "🔐"),
    "megaphone": ("5348262829403188108", "📢"),
}

# နိုင်ငံအတိုကုဒ် -> နိုင်ငံနာမည်အရှည်
COUNTRY_NAMES = {
    "MM": "Myanmar", "MY": "Malaysia", "ID": "Indonesia", "PH": "Philippines",
    "SG": "Singapore", "TH": "Thailand", "KH": "Cambodia", "LA": "Laos",
    "VN": "Vietnam", "BN": "Brunei", "TL": "Timor-Leste", "IN": "India",
    "BD": "Bangladesh", "NP": "Nepal", "PK": "Pakistan", "LK": "Sri Lanka",
    "CN": "China", "HK": "Hong Kong", "TW": "Taiwan", "MO": "Macau",
    "JP": "Japan", "KR": "South Korea", "MN": "Mongolia", "KZ": "Kazakhstan",
    "UZ": "Uzbekistan", "KG": "Kyrgyzstan", "TJ": "Tajikistan", "TM": "Turkmenistan",
    "RU": "Russia", "BY": "Belarus", "UA": "Ukraine", "TR": "Turkey",
    "AZ": "Azerbaijan", "GE": "Georgia", "AM": "Armenia", "SA": "Saudi Arabia",
    "AE": "United Arab Emirates", "QA": "Qatar", "KW": "Kuwait", "BH": "Bahrain",
    "OM": "Oman", "IQ": "Iraq", "IR": "Iran", "JO": "Jordan",
    "LB": "Lebanon", "EG": "Egypt", "MA": "Morocco", "DZ": "Algeria",
    "TN": "Tunisia", "NG": "Nigeria", "ZA": "South Africa", "KE": "Kenya",
    "BR": "Brazil", "US": "United States", "CA": "Canada", "MX": "Mexico",
    "AR": "Argentina", "PE": "Peru", "CL": "Chile", "CO": "Colombia",
    "EC": "Ecuador", "BO": "Bolivia", "VE": "Venezuela", "UY": "Uruguay",
    "PY": "Paraguay", "CR": "Costa Rica", "PA": "Panama", "DO": "Dominican Republic",
    "GT": "Guatemala", "HN": "Honduras", "SV": "El Salvador", "NI": "Nicaragua",
    "GB": "United Kingdom", "DE": "Germany", "FR": "France", "IT": "Italy",
    "ES": "Spain", "PT": "Portugal", "NL": "Netherlands", "BE": "Belgium",
    "PL": "Poland", "SE": "Sweden", "NO": "Norway", "FI": "Finland",
    "DK": "Denmark", "CH": "Switzerland", "AT": "Austria", "CZ": "Czechia",
    "RO": "Romania", "HU": "Hungary", "GR": "Greece", "BG": "Bulgaria",
    "RS": "Serbia", "HR": "Croatia", "SK": "Slovakia", "IE": "Ireland",
    "AU": "Australia", "NZ": "New Zealand", "PG": "Papua New Guinea", "FJ": "Fiji",
}

NAME_TO_CODE = {name.lower(): code for code, name in COUNTRY_NAMES.items()}
NAME_TO_CODE.update(
    {
        "burma": "MM",
        "usa": "US",
        "united states of america": "US",
        "uk": "GB",
        "england": "GB",
        "britain": "GB",
        "great britain": "GB",
        "uae": "AE",
        "korea": "KR",
        "republic of korea": "KR",
        "russian federation": "RU",
        "turkiye": "TR",
        "türkiye": "TR",
        "lao": "LA",
        "lao pdr": "LA",
        "brunei darussalam": "BN",
        "viet nam": "VN",
        "czech republic": "CZ",
        "east timor": "TL",
    }
)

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
    return datetime.now(MMT_TZ).strftime("%d-%m-%Y | %I:%M:%S %p (MMT)")


def code_to_flag(code: str) -> str:
    """ISO 2-letter နိုင်ငံကုဒ်မှ Flag Emoji (ဥပမာ MM -> 🇲🇲) ထုတ်ပေးသည်"""
    c = code.strip().upper()
    if len(c) == 2 and c.isascii() and c.isalpha():
        return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in c)
    return "🌍"


def format_region(raw_region: str) -> str:
    """Region ကို '🇲🇲 Myanmar (MM)' ပုံစံ (အလံ + အရှည် + အတို) ပြောင်းပေးသည်"""
    raw = str(raw_region or "").strip()
    if not raw or raw == "-":
        return "🌍 Unknown (-)"

    upper = raw.upper()
    lower = raw.lower()

    # ၁။ နိုင်ငံအတိုကုဒ် တိုက်ရိုက်ဖြစ်လျှင် (ဥပမာ MM, MY, ID)
    if upper in COUNTRY_NAMES:
        return f"{code_to_flag(upper)} {COUNTRY_NAMES[upper]} ({upper})"

    # ၂။ နိုင်ငံနာမည်အရှည် တိုက်ရိုက်ဖြစ်လျှင် (ဥပမာ Myanmar, Malaysia)
    if lower in NAME_TO_CODE:
        code = NAME_TO_CODE[lower]
        return f"{code_to_flag(code)} {COUNTRY_NAMES[code]} ({code})"

    # ၃။ 'Myanmar (MM)' သို့မဟုတ် 'MM - Myanmar' ပုံစံ ပါလာလျှင် ကုဒ်ဆွဲထုတ်မည်
    code_match = re.search(r"\b([A-Z]{2})\b", upper)
    if code_match:
        code = code_match.group(1)
        if code in COUNTRY_NAMES:
            return f"{code_to_flag(code)} {COUNTRY_NAMES[code]} ({code})"

    # ၄။ စာရင်းထဲမပါသော ISO 2-letter code ဖြစ်လျှင် အလံနှင့်ကုဒ်ပြမည်
    if len(upper) == 2 and upper.isascii() and upper.isalpha():
        return f"{code_to_flag(upper)} {upper} ({upper})"

    return f"🌍 {raw}"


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


def build_copy_markup(user_id: str, server_id: str):
    """User ID နှင့် ID (Server) ကို တစ်ချက်နှိပ်ပြီး Copy ကူးနိုင်သော Button များ"""
    if not hasattr(types, "CopyTextButton"):
        print("⚠️ pyTelegramBotAPI version အဟောင်းဖြစ်နေပါသည်။ Copy button ရရန် upgrade လုပ်ပါ။", flush=True)
        return None

    markup = types.InlineKeyboardMarkup()
    markup.row(
        types.InlineKeyboardButton(
            text="📋 Copy User ID",
            copy_text=types.CopyTextButton(text=str(user_id)),
        ),
        types.InlineKeyboardButton(
            text="📋 Copy ID (Server)",
            copy_text=types.CopyTextButton(text=f"{user_id} ({server_id})"),
        ),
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
    if not is_owner(message.from_user.id):
        return

    user_id, server_id = extract_id_server(message.text or "")
    if not user_id or not server_id:
        bot.reply_to(message, "ပုံစံ: <code>/debug 38893817 2064</code>")
        return

    wait_msg = bot.reply_to(message, "🔍 ALU API ကို စစ်ဆေးနေပါတယ်...")
    res = check_via_alu(user_id, server_id, caller_is_owner=True)
    summary = {
        "alu_api_key_set": bool(ALU_API_KEY),
        "endpoint": ALU_API_URL,
        "result": res.get("raw") or res.get("error"),
    }
    pretty = json.dumps(summary, indent=2, ensure_ascii=False)[:3500]
    bot.edit_message_text(
        f"<b>ALU API Debug Result:</b>\n<pre>{html.escape(pretty)}</pre>",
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
    alu_state = "✅ ချိတ်ထားပြီး" if ALU_API_KEY else "❌ ALU_API_KEY မထည့်ရသေး"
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
            "• <code>/debug ID SERVER</code> — ALU API Response စစ်ရန်"
        )

    bot.reply_to(message, text)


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
    result = check_via_alu(user_id, server_id, caller_is_owner=is_owner(uid))

    if not result["ok"]:
        bot.edit_message_text(
            f"⚠️ {html.escape(result['error'])}",
            chat_id=message.chat.id,
            message_id=wait_msg.message_id,
        )
        return

    checked_time = now_mmt_str()
    safe_nick = html.escape(result["nickname"])
    safe_region = html.escape(format_region(result["region"]))

    receipt_html = (
        f"{pe('game')} <b>MLBB Account Receipt</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{pe('id')} <b>User ID:</b> <code>{result['user_id']} ({result['server_id']})</code>\n"
        f"{pe('user')} <b>Nickname:</b> <code>{safe_nick}</code>\n"
        f"{pe('region')} <b>Region:</b> {safe_region}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{pe('time')} <b>Date &amp; Time:</b> <code>{checked_time}</code>"
    )

    bot.edit_message_text(
        receipt_html,
        chat_id=message.chat.id,
        message_id=wait_msg.message_id,
        reply_markup=build_copy_markup(result["user_id"], result["server_id"]),
    )


# ==========================================
# ENTRY POINT
# ==========================================
if __name__ == "__main__":
    db.init_db()
    print("✅ MLBB Checker Bot (ALU API Only) is running...", flush=True)
    bot.infinity_polling(timeout=20, long_polling_timeout=20, skip_pending=True)
