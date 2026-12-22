import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, request
import requests
import telebot
from telebot import types

# Root directory မှ database.py ကို Import လုပ်နိုင်ရန် Path ချိတ်ဆက်ခြင်း
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import database as db

# ==========================================
# ENVIRONMENT VARIABLES (Vercel Settings တွင် ထည့်ရန်)
# ==========================================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID_RAW = os.getenv("OWNER_ID", "").strip()
OWNER_ID = int(OWNER_ID_RAW) if OWNER_ID_RAW.isdigit() else 0

ALU_API_KEY = os.getenv("ALU_API_KEY", "").strip()
ALU_API_URL = os.getenv(
    "ALU_API_URL", "https://aluu.in/api/check/mlbb-check"
).strip(" ()\"'")
ALU_BONUS_URL = os.getenv(
    "ALU_BONUS_URL", "https://aluu.in/api/check/mlbb-bonus-check"
).strip(" ()\"'")

# Optional Cron Secret (မထည့်ထားလျှင် /cron ကို တိုက်ရိုက်ခေါ်သုံးနိုင်သည်)
CRON_SECRET = os.getenv("CRON_SECRET", "").strip()

# တစ်ကြိမ်တည်း ပို့နိုင်သော ID အများဆုံးအရေအတွက် (Vercel Timeout မတက်စေရန်)
MAX_BATCH_IDS = 5

# Myanmar Standard Time (UTC +06:30)
MMT_TZ = timezone(timedelta(hours=6, minutes=30))

# Telegram Premium Emoji IDs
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

app = Flask(__name__)

# Vercel Serverless တွင် Response မပြန်ခင် အပြီးလုပ်ဆောင်ရန် threaded=False ထားရမည်
bot = telebot.TeleBot(BOT_TOKEN or "0:DUMMY", parse_mode="HTML", threaded=False)


# ==========================================
# HELPER FUNCTIONS
# ==========================================
def pe(key: str) -> str:
    emoji_id, fallback = PREMIUM_EMOJIS.get(key, ("", "✨"))
    if emoji_id:
        return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'
    return fallback


def now_mmt_str() -> str:
    return datetime.now(MMT_TZ).strftime("%d-%m-%Y | %I:%M:%S %p (MMT)")


def code_to_flag(code: str) -> str:
    c = code.strip().upper()
    if len(c) == 2 and c.isascii() and c.isalpha():
        return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in c)
    return "🌎"


def format_region(raw_region: str) -> str:
    raw = str(raw_region or "").strip()
    if not raw or raw == "-":
        return "🌎 Unknown (-)"

    upper = raw.upper()
    lower = raw.lower()

    if upper in COUNTRY_NAMES:
        return f"{code_to_flag(upper)} {COUNTRY_NAMES[upper]} ({upper})"

    if lower in NAME_TO_CODE:
        code = NAME_TO_CODE[lower]
        return f"{code_to_flag(code)} {COUNTRY_NAMES[code]} ({code})"

    code_match = re.search(r"\b([A-Z]{2})\b", upper)
    if code_match:
        code = code_match.group(1)
        if code in COUNTRY_NAMES:
            return f"{code_to_flag(code)} {COUNTRY_NAMES[code]} ({code})"

    if len(upper) == 2 and upper.isascii() and upper.isalpha():
        return f"{code_to_flag(upper)} {upper} ({upper})"

    return f"🌎 {raw}"


def is_owner(user_id: int) -> bool:
    return OWNER_ID != 0 and user_id == OWNER_ID


def is_allowed(user_id: int) -> bool:
    return is_owner(user_id) or db.get_user_status(user_id) == "approved"


def register_user(tg_user: types.User) -> None:
    full_name = " ".join(filter(None, [tg_user.first_name, tg_user.last_name]))
    db.upsert_user(tg_user.id, tg_user.username or "", full_name)


def extract_all_id_servers(text: str):
    """Message တစ်ခုထဲမှ MLBB ID + Server အတွဲအားလုံးကို အစဉ်လိုက် ဆွဲထုတ်ပေးသည်"""
    pairs = []
    seen = set()
    pattern = r"(?<!\d)(\d{6,12})\s*[\(\-\s,:/]+\s*(\d{3,6})(?!\d)\)?"
    for match in re.finditer(pattern, text or ""):
        pair = (match.group(1), match.group(2))
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)
    return pairs


def build_copy_markup(user_id: str, server_id: str):
    if not hasattr(types, "CopyTextButton"):
        return None
    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton(
            text="📋 Copy ID (Server)",
            copy_text=types.CopyTextButton(text=f"{user_id} ({server_id})"),
        )
    )
    return markup


def check_maintenance_gate(message: types.Message) -> bool:
    """Maintenance Mode ဖွင့်ထားလျှင် Owner မဟုတ်သူများကို တားပြီး True ပြန်ပေးသည်"""
    if is_owner(message.from_user.id):
        return False
    if not db.is_maintenance_on():
        return False

    reason = db.get_maintenance_reason()
    extra = f"\n\n📝 <b>အကြောင်းအရာ:</b> {html.escape(reason)}" if reason else ""
    bot.reply_to(
        message,
        f"🛠 <b>ပြုပြင်ထိန်းသိမ်းမှု Mode (Maintenance)</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "လက်ရှိတွင် Bot ကို ပြုပြင်ထိန်းသိမ်းနေပါသဖြင့် ခေတ္တအသုံးပြု၍ မရသေးပါ။\n"
        f"ပြင်ဆင်ပြီးပါက ပြန်လည်အသုံးပြုနိုင်ပါမည်။{extra}",
    )
    return True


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
# SCHEDULE HELPERS (/mnmsg & /gnmsg)
# ==========================================
def parse_schedule_time(text_after_cmd: str):
    m = re.match(
        r"^(\d{1,2}):(\d{2})(?:\s*(AM|PM))?(?:\s+|$)",
        text_after_cmd,
        re.IGNORECASE,
    )
    if not m:
        return None, "", 0

    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = m.group(3).upper() if m.group(3) else None

    if minute < 0 or minute > 59:
        return None, "", 0

    if ampm:
        if hour < 1 or hour > 12:
            return None, "", 0
        if ampm == "AM":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    else:
        if hour < 0 or hour > 23:
            return None, "", 0

    hhmm = f"{hour:02d}:{minute:02d}"
    consumed_len = len(m.group(0))
    return hhmm, text_after_cmd[consumed_len:], consumed_len


def format_12h(hhmm: str) -> str:
    try:
        dt = datetime.strptime(hhmm, "%H:%M")
        return f"{dt.strftime('%I:%M %p')} ({hhmm})"
    except ValueError:
        return hhmm


def serialize_entities(entities, offset_shift: int):
    if not entities:
        return None
    out = []
    for ent in entities:
        if ent.offset >= offset_shift:
            out.append(
                {
                    "type": ent.type,
                    "offset": ent.offset - offset_shift,
                    "length": ent.length,
                    "url": ent.url,
                    "language": ent.language,
                    "custom_emoji_id": ent.custom_emoji_id,
                }
            )
    return json.dumps(out) if out else None


def deserialize_entities(entities_json: str):
    if not entities_json:
        return None
    try:
        raw_list = json.loads(entities_json)
        return [
            types.MessageEntity(
                type=e["type"],
                offset=e["offset"],
                length=e["length"],
                url=e.get("url"),
                language=e.get("language"),
                custom_emoji_id=e.get("custom_emoji_id"),
            )
            for e in raw_list
        ]
    except Exception:
        return None


def send_scheduled_broadcast(sched: dict) -> dict:
    user_ids = db.get_all_user_ids()
    if not user_ids:
        return {"total": 0, "success": 0, "failed": 0}

    slot_label = (
        "🌅 မနက်ခင်း Message (/mnmsg)"
        if sched["slot"] == "morning"
        else "🌙 ညဘက် Message (/gnmsg)"
    )
    entities = deserialize_entities(sched.get("entities_json"))
    from_chat_id = sched.get("from_chat_id")
    reply_msg_id = sched.get("reply_message_id")
    text_body = sched.get("text_body")

    success = 0
    failed = 0

    for uid in user_ids:
        try:
            if from_chat_id and reply_msg_id:
                bot.copy_message(
                    chat_id=uid,
                    from_chat_id=from_chat_id,
                    message_id=reply_msg_id,
                )
            elif text_body:
                bot.send_message(
                    chat_id=uid,
                    text=text_body,
                    entities=entities,
                    parse_mode=None,
                )
            success += 1
        except Exception:
            failed += 1
        time.sleep(0.04)

    if OWNER_ID:
        try:
            bot.send_message(
                OWNER_ID,
                f"{pe('megaphone')} <b>Auto Broadcast ပြီးဆုံးပါပြီ</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"📌 <b>Type:</b> {slot_label}\n"
                f"{pe('time')} <b>Time:</b> <code>{now_mmt_str()}</code>\n"
                f"👥 <b>စုစုပေါင်း:</b> {len(user_ids)}\n"
                f"{pe('ok')} <b>အောင်မြင်:</b> {success}\n"
                f"{pe('no')} <b>မအောင်မြင်/Blocked:</b> {failed}",
            )
        except Exception:
            pass

    return {"total": len(user_ids), "success": success, "failed": failed}


# ==========================================
# FIRST TOP-UP BONUS (DOUBLE DIAMOND) PARSER
# ==========================================
def format_bonus_status(val, invert: bool = False) -> str:
    if isinstance(val, bool):
        available = (not val) if invert else val
        return f"{pe('ok')} ရနိုင်သေးသည်" if available else f"{pe('no')} ဝယ်ပြီးပြီ"

    if isinstance(val, (int, float)) and val in (0, 1):
        available = (val == 0) if invert else (val == 1)
        return f"{pe('ok')} ရနိုင်သေးသည်" if available else f"{pe('no')} ဝယ်ပြီးပြီ"

    s = str(val or "").strip()
    low = s.lower()

    if low in ("true", "1", "yes", "available", "unused", "eligible", "ok", "active", "not_used", "can_buy", "2x", "double"):
        available = not invert
        return f"{pe('ok')} ရနိုင်သေးသည်" if available else f"{pe('no')} ဝယ်ပြီးပြီ"

    if low in ("false", "0", "no", "used", "claimed", "unavailable", "sold_out", "bought", "reached", "limit", "expired", "inactive", "normal"):
        available = invert
        return f"{pe('ok')} ရနိုင်သေးသည်" if available else f"{pe('no')} ဝယ်ပြီးပြီ"

    return f"<code>{html.escape(s)}</code>" if s else "-"


def format_bonus_item_dict(item: dict) -> str:
    label = (
        item.get("title")
        or item.get("name")
        or item.get("pack")
        or item.get("package")
        or item.get("tier")
        or item.get("diamonds")
        or item.get("diamond")
        or item.get("amount")
        or item.get("label")
    )
    if label is None:
        return ""

    for neg_key in ("reached_limit", "limit_reached", "is_limit", "used", "is_used", "claimed", "is_claimed", "bought"):
        if neg_key in item and item[neg_key] is not None:
            return f"• <b>{html.escape(str(label))}:</b> {format_bonus_status(item[neg_key], invert=True)}"

    for pos_key in ("available", "is_available", "eligible", "has_bonus", "bonus", "double", "can_buy", "status", "active"):
        if pos_key in item and item[pos_key] is not None:
            return f"• <b>{html.escape(str(label))}:</b> {format_bonus_status(item[pos_key], invert=False)}"

    return f"• <b>{html.escape(str(label))}</b>"


def extract_bonus_lines(data: dict) -> list:
    if not isinstance(data, dict):
        return []

    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    sources = [payload]
    if payload is not data:
        sources.append(data)

    bonus_keys = (
        "bonus_limit",
        "double_diamond",
        "double_diamonds",
        "first_topup",
        "first_top_up",
        "first_recharge",
        "first_recharge_bonus",
        "recharge_bonus",
        "double_bonus",
        "bonus",
        "bonuses",
        "packages",
        "packs",
        "tiers",
        "items",
        "goods",
        "products",
    )

    raw_bonus = None
    for src in sources:
        if not isinstance(src, dict):
            continue
        for key in bonus_keys:
            val = src.get(key)
            if val is not None and val != "" and val != [] and val != {}:
                raw_bonus = val
                break
        if raw_bonus is not None:
            break

    if raw_bonus is None:
        return []

    lines = []
    if isinstance(raw_bonus, (bool, str)):
        lines.append(f"• <b>2x Bonus:</b> {format_bonus_status(raw_bonus)}")
    elif isinstance(raw_bonus, dict):
        for k, v in raw_bonus.items():
            if isinstance(v, dict):
                line = format_bonus_item_dict({"title": k, **v})
                if line:
                    lines.append(line)
            elif isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        line = format_bonus_item_dict(item)
                        if line:
                            lines.append(line)
                    else:
                        lines.append(f"• <code>{html.escape(str(item))}</code>")
            else:
                invert = any(w in str(k).lower() for w in ("used", "claimed", "limit"))
                lines.append(f"• <b>{html.escape(str(k))}:</b> {format_bonus_status(v, invert=invert)}")
    elif isinstance(raw_bonus, list):
        for item in raw_bonus:
            if isinstance(item, dict):
                line = format_bonus_item_dict(item)
                if line:
                    lines.append(line)
            else:
                lines.append(f"• <code>{html.escape(str(item))}</code>")

    return lines[:10]


# ==========================================
# ALU API CHECKER
# ==========================================
def check_via_alu(user_id: str, server_id: str, caller_is_owner: bool = False) -> dict:
    if not ALU_API_KEY:
        err = (
            "ALU_API_KEY မထည့်ရသေးပါ။ Vercel Environment Variables တွင် ALU_API_KEY ထည့်ပေးပါ။"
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
        resp = requests.get(ALU_API_URL, params=params, headers=headers, timeout=12)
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

    bonus_lines = extract_bonus_lines(data)
    bonus_raw = None

    if not bonus_lines and ALU_BONUS_URL and ALU_BONUS_URL != ALU_API_URL:
        try:
            b_resp = requests.get(ALU_BONUS_URL, params=params, headers=headers, timeout=12)
            bonus_raw = b_resp.json() if b_resp.content else {}
            if b_resp.status_code < 400 and isinstance(bonus_raw, dict):
                bonus_lines = extract_bonus_lines(bonus_raw)
                b_payload = bonus_raw.get("data") if isinstance(bonus_raw.get("data"), dict) else bonus_raw
                clean_nick = b_payload.get("username") or bonus_raw.get("username")
                if clean_nick and "+" in str(nickname) and "+" not in str(clean_nick):
                    nickname = clean_nick
        except Exception as e:
            bonus_raw = {"error": str(e)}

    return {
        "ok": True,
        "user_id": user_id,
        "server_id": server_id,
        "nickname": str(nickname).strip(),
        "region": str(region).strip(),
        "bonus_lines": bonus_lines,
        "raw": data,
        "bonus_raw": bonus_raw,
    }


def build_receipt_html(result: dict, index_label: str = "") -> str:
    checked_time = now_mmt_str()
    safe_nick = html.escape(result["nickname"])
    safe_region = html.escape(format_region(result["region"]))
    title_suffix = f" ({index_label})" if index_label else ""

    receipt_lines = [
        f"{pe('game')} <b>MLBB Account Receipt{title_suffix}</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"{pe('id')} <b>User ID:</b> <code>{result['user_id']} ({result['server_id']})</code>",
        f"{pe('user')} <b>Nickname:</b> <code>{safe_nick}</code>",
        f"{pe('region')} <b>Region:</b> {safe_region}",
        "━━━━━━━━━━━━━━━━━━",
        "💎 <b>First Top-up (2x Bonus):</b>",
    ]

    if result.get("bonus_lines"):
        receipt_lines.extend(result["bonus_lines"])
    else:
        receipt_lines.append("• <i>အချက်အလက် မတွေ့ပါ</i>")

    receipt_lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━",
            f"{pe('time')} <b>Date &amp; Time:</b> <code>{checked_time}</code>",
        ]
    )
    return "\n".join(receipt_lines)


def render_batch_queue(pairs: list, states: list) -> str:
    lines = [
        f"{pe('search')} <b>MLBB ID အစဉ်လိုက် စစ်ဆေးမှု ({len(pairs)} ခု)</b>",
        "━━━━━━━━━━━━━━━━━━",
    ]
    for i, ((uid_s, srv_s), st) in enumerate(zip(pairs, states), start=1):
        lines.append(f"{i}. <code>{uid_s} ({srv_s})</code> — {st}")
    return "\n".join(lines)


# ==========================================
# APPROVAL CALLBACK HANDLERS
# ==========================================
@bot.callback_query_handler(func=lambda call: call.data == "req_access")
def handle_request_access(call: types.CallbackQuery):
    tg_user = call.from_user
    uid = tg_user.id
    register_user(tg_user)

    if not is_owner(uid) and db.is_maintenance_on():
        bot.answer_callback_query(
            call.id,
            "🛠 လက်ရှိတွင် Maintenance Mode ဖွင့်ထားပါသည်။ ခဏနေမှ ပြန်စမ်းပါ။",
            show_alert=True,
        )
        return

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

    if OWNER_ID:
        try:
            bot.send_message(
                OWNER_ID,
                f"{pe('lock')} <b>Bot အသုံးပြုခွင့် တောင်းဆိုမှုအသစ်</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"{pe('user')} <b>Name:</b> {html.escape(full_name)}\n"
                f"🔗 <b>Username:</b> {html.escape(username)}\n"
                f"{pe('id')} <b>User ID:</b> <code>{uid}</code>\n"
                f"{pe('time')} <b>Time:</b> <code>{now_mmt_str()}</code>",
                reply_markup=owner_markup,
            )
        except Exception:
            pass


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
# OWNER COMMANDS (/maintenance, /mnmsg, /gnmsg, /broadcast, ...)
# ==========================================
@bot.message_handler(commands=["maintenance"])
def handle_maintenance(message: types.Message):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, f"{pe('no')} ဒီ command ကို Owner ပဲ သုံးလို့ရပါတယ်။")
        return

    full_text = message.text or ""
    match = re.match(r"^/maintenance(?:@\w+)?(?:\s+(.*))?$", full_text, re.DOTALL)
    args = (match.group(1) or "").strip() if match else ""

    if not args:
        is_on = db.is_maintenance_on()
        reason = db.get_maintenance_reason()
        status_str = "🛠 ဖွင့်ထားသည် (ON)" if is_on else f"{pe('ok')} ပိတ်ထားသည် (OFF)"
        reason_line = f"\n📝 <b>အကြောင်းအရာ:</b> <code>{html.escape(reason)}</code>" if reason else ""
        bot.reply_to(
            message,
            f"🛠 <b>Maintenance Mode Setting</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"📌 <b>Status:</b> {status_str}{reason_line}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>အသုံးပြုနည်း:</b>\n"
            "• <code>/maintenance on</code> — ပြုပြင်ထိန်းသိမ်းမှု Mode ဖွင့်ရန်\n"
            "• <code>/maintenance on ခဏပြင်နေပါတယ်</code> — စာသားနှင့်တကွ ဖွင့်ရန်\n"
            "• <code>/maintenance off</code> — ပုံမှန်အတိုင်း ပြန်ဖွင့်ရန်",
        )
        return

    parts = args.split(None, 1)
    mode = parts[0].lower()
    reason = parts[1].strip() if len(parts) > 1 else ""

    if mode == "on":
        db.set_maintenance(True, reason)
        extra = f"\n📝 <b>စာသား:</b> <code>{html.escape(reason)}</code>" if reason else ""
        bot.reply_to(
            message,
            f"🛠 <b>Maintenance Mode ဖွင့်လိုက်ပါပြီ (ON)</b>{extra}\n\n"
            "Owner မှလွဲ၍ တခြား User များ Bot အသုံးပြုမှုကို ခေတ္တပိတ်ထားပါပြီ။",
        )
    elif mode == "off":
        db.set_maintenance(False)
        bot.reply_to(
            message,
            f"{pe('ok')} <b>Maintenance Mode ပိတ်လိုက်ပါပြီ (OFF)</b>\n\n"
            "User များ ပုံမှန်အတိုင်း ပြန်လည်အသုံးပြုနိုင်ပါပြီ။",
        )
    else:
        bot.reply_to(
            message,
            "ပုံစံ: <code>/maintenance on</code> သို့မဟုတ် <code>/maintenance off</code>",
        )


def handle_daily_schedule_cmd(
    message: types.Message, slot: str, cmd_name: str, title: str, sample_time: str
):
    if not is_owner(message.from_user.id):
        bot.reply_to(message, f"{pe('no')} ဒီ command ကို Owner ပဲ သုံးလို့ရပါတယ်။")
        return

    full_text = message.text or ""
    cmd_match = re.match(rf"^/{cmd_name}(?:@\w+)?(?:\s+|$)", full_text, re.IGNORECASE)
    prefix_len = len(cmd_match.group(0)) if cmd_match else len(cmd_name) + 1
    args = full_text[prefix_len:]
    args_stripped = args.strip()
    reply_msg = message.reply_to_message

    if not args_stripped:
        cur = db.get_schedule(slot)
        if cur and cur["enabled"]:
            preview = (
                "<i>(Reply လုပ်ထားသော Message / Media)</i>"
                if cur.get("reply_message_id")
                else f"<code>{html.escape((cur.get('text_body') or '')[:120])}</code>"
            )
            status_block = (
                f"{pe('ok')} <b>Status:</b> ဖွင့်ထားသည်\n"
                f"{pe('time')} <b>Time (MMT):</b> <code>{format_12h(cur['send_time'])}</code>\n"
                f"📝 <b>Message:</b> {preview}\n"
            )
        else:
            status_block = f"{pe('no')} <b>Status:</b> ပိတ်ထားသည်\n"

        bot.reply_to(
            message,
            f"{pe('megaphone')} <b>{title} Setting</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{status_block}"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>သတ်မှတ်နည်း (မြန်မာစံတော်ချိန် MMT):</b>\n"
            f"၁။ <code>/{cmd_name} {sample_time} မင်္ဂလာပါ</code>\n"
            f"၂။ ပုံ/ဗီဒီယို/Premium Emoji ကို <b>Reply</b> ထောက်ပြီး <code>/{cmd_name} {sample_time}</code>\n"
            f"၃။ ပိတ်ရန်: <code>/{cmd_name} off</code>",
        )
        return

    if args_stripped.lower() in ("off", "stop", "disable", "cancel"):
        db.disable_schedule(slot)
        bot.reply_to(message, f"{pe('ok')} <b>{title}</b> Auto ပို့ခြင်းကို ပိတ်လိုက်ပါပြီ။")
        return

    hhmm, body_text, time_consumed = parse_schedule_time(args)
    if not hhmm:
        bot.reply_to(
            message,
            f"{pe('no')} အချိန်ပုံစံ မမှန်ပါ။\n"
            f"ဥပမာ - <code>/{cmd_name} {sample_time} မင်္ဂလာပါ</code> သို့မဟုတ် <code>/{cmd_name} 7:30 AM မင်္ဂလာပါ</code>",
        )
        return

    if reply_msg:
        db.save_schedule(
            slot=slot,
            send_time=hhmm,
            from_chat_id=message.chat.id,
            reply_message_id=reply_msg.message_id,
        )
        bot.reply_to(
            message,
            f"{pe('ok')} <b>{title} ကို သတ်မှတ်ပြီးပါပြီ!</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{pe('time')} <b>နေ့စဉ်ပို့မည့်အချိန်:</b> <code>{format_12h(hhmm)} MMT</code>\n"
            "📌 <b>Message:</b> Reply ထောက်ထားသော Message / Media ကို Auto ပို့ပေးပါမယ်။",
        )
        return

    if not body_text.strip():
        bot.reply_to(
            message,
            f"{pe('no')} ပို့မယ့်စာသား ထည့်ပေးပါ (သို့မဟုတ် Message ကို Reply ထောက်ပြီး <code>/{cmd_name} {hhmm}</code> ရိုက်ပါ)။",
        )
        return

    total_shift = prefix_len + time_consumed
    ent_json = serialize_entities(message.entities, total_shift)
    db.save_schedule(
        slot=slot,
        send_time=hhmm,
        text_body=body_text,
        entities_json=ent_json,
    )

    bot.reply_to(
        message,
        f"{pe('ok')} <b>{title} ကို သတ်မှတ်ပြီးပါပြီ!</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{pe('time')} <b>နေ့စဉ်ပို့မည့်အချိန်:</b> <code>{format_12h(hhmm)} MMT</code>\n"
        f"📝 <b>Message:</b> <code>{html.escape(body_text[:200])}</code>",
    )


@bot.message_handler(commands=["mnmsg"])
def handle_mnmsg(message: types.Message):
    handle_daily_schedule_cmd(
        message,
        slot="morning",
        cmd_name="mnmsg",
        title="🌅 မနက်ခင်း Auto Message",
        sample_time="08:00",
    )


@bot.message_handler(commands=["gnmsg"])
def handle_gnmsg(message: types.Message):
    handle_daily_schedule_cmd(
        message,
        slot="night",
        cmd_name="gnmsg",
        title="🌙 ညဘက် Auto Message",
        sample_time="22:00",
    )


@bot.message_handler(commands=["myip"])
def handle_myip(message: types.Message):
    if not is_owner(message.from_user.id):
        return
    try:
        ip = requests.get("https://api.ipify.org", timeout=10).text.strip()
        bot.reply_to(
            message,
            f"{pe('region')} <b>Current Vercel IP:</b> <code>{html.escape(ip)}</code>\n\n"
            "<i>မှတ်ချက်: Vercel Server IP သည် အခါအားလျော်စွာ ပြောင်းလဲနိုင်ပါသည်။</i>",
        )
    except Exception as e:
        bot.reply_to(message, f"IP ရှာမရပါ: <code>{html.escape(str(e))}</code>")


@bot.message_handler(commands=["debug"])
def handle_debug(message: types.Message):
    if not is_owner(message.from_user.id):
        return

    pairs = extract_all_id_servers(message.text or "")
    if not pairs:
        bot.reply_to(message, "ပုံစံ: <code>/debug 38893817 2064</code>")
        return

    user_id, server_id = pairs[0]
    wait_msg = bot.reply_to(message, f"{pe('search')} ALU API ကို စစ်ဆေးနေပါတယ်...")
    res = check_via_alu(user_id, server_id, caller_is_owner=True)
    summary = {
        "db_mode": db.get_db_mode(),
        "alu_api_key_set": bool(ALU_API_KEY),
        "endpoint": ALU_API_URL,
        "bonus_endpoint": ALU_BONUS_URL,
        "result": res.get("raw") or res.get("error"),
        "bonus_raw": res.get("bonus_raw"),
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
                "၁။ ပုံ/ဗီဒီယို/Premium Emoji ပါတဲ့ Message ကို <b>Reply</b> ထောက်ပြီး <code>/broadcast</code> ရိုက်ပါ။\n"
                "၂။ သို့မဟုတ် <code>/broadcast မင်္ဂလာပါ</code> လို့ တိုက်ရိုက်ပို့ပါ။",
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
        time.sleep(0.04)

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
    alu_state = f"{pe('ok')} ချိတ်ထားပြီး" if ALU_API_KEY else f"{pe('no')} ALU_API_KEY မထည့်ရသေး"
    maint_state = "🛠 ON" if db.is_maintenance_on() else f"{pe('ok')} OFF"
    mn = db.get_schedule("morning")
    gn = db.get_schedule("night")
    mn_state = format_12h(mn["send_time"]) if (mn and mn["enabled"]) else "OFF"
    gn_state = format_12h(gn["send_time"]) if (gn and gn["enabled"]) else "OFF"

    bot.reply_to(
        message,
        f"{pe('game')} <b>Bot Status &amp; User စာရင်း</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 စုစုပေါင်း: <b>{s['total']}</b>\n"
        f"{pe('ok')} ခွင့်ပြုပြီး (Approved): <b>{s['approved']}</b>\n"
        f"⏳ စောင့်ဆိုင်းဆဲ (Pending): <b>{s['pending']}</b>\n"
        f"{pe('no')} ငြင်းပယ်ပြီး (Rejected): <b>{s['rejected']}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🗄 <b>Database:</b> <code>{db.get_db_mode()}</code>\n"
        f"🔑 <b>ALU API:</b> {alu_state}\n"
        f"🛠 <b>Maintenance:</b> {maint_state}\n"
        f"🌅 <b>Morning Msg:</b> <code>{mn_state}</code>\n"
        f"🌙 <b>Night Msg:</b> <code>{gn_state}</code>",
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
# USER COMMANDS & MULTI-ID PENDING CHECKER
# ==========================================
@bot.message_handler(commands=["start", "help"])
def handle_start(message: types.Message):
    register_user(message.from_user)

    if check_maintenance_gate(message):
        return

    if not is_allowed(message.from_user.id):
        send_access_gate(message)
        return

    text = (
        f"{pe('game')} <b>MLBB ID &amp; 2x Bonus Checker Bot</b>\n\n"
        "စစ်ဆေးရန် User ID နဲ့ Server ID ကို အောက်ပါပုံစံအတိုင်း ပို့ပေးပါ:\n"
        "• <code>/check 123456789 1234</code>\n"
        "• <code>123456789 (1234)</code>\n"
        "• ID ၂ ခု (သို့) အများကြီး တွဲပို့လည်း အစဉ်လိုက် စစ်ပေးပါတယ် (တစ်ကြိမ် အများဆုံး ၅ ခု)"
    )

    if is_owner(message.from_user.id):
        text += (
            "\n\n<b>👑 Owner Commands:</b>\n"
            "• <code>/maintenance on/off</code> — ပြုပြင်ထိန်းသိမ်းမှု Mode ဖွင့်/ပိတ်\n"
            "• <code>/broadcast</code> — User အားလုံးဆီ စာ/မီဒီယာ ပို့ရန်\n"
            "• <code>/mnmsg</code> — မနက်ခင်း Auto Message သတ်မှတ်ရန်\n"
            "• <code>/gnmsg</code> — ညဘက် Auto Message သတ်မှတ်ရန်\n"
            "• <code>/stats</code> — Bot Status နှင့် User စာရင်း ကြည့်ရန်\n"
            "• <code>/pending</code> — ခွင့်ပြုချက်စောင့်နေသူများ ကြည့်ရန်\n"
            "• <code>/approve ID</code> / <code>/revoke ID</code>\n"
            "• <code>/emojiid</code> — Premium Emoji ID ရှာရန်\n"
            "• <code>/myip</code> — Server IP ကြည့်ရန်\n"
            "• <code>/debug ID SERVER</code> — ALU API Response စစ်ရန်"
        )

    bot.reply_to(message, text)


@bot.message_handler(commands=["check"])
def handle_check_command(message: types.Message):
    process_check(message)


@bot.message_handler(func=lambda m: m.text is not None and not m.text.startswith("/"))
def handle_plain_text(message: types.Message):
    register_user(message.from_user)
    if extract_all_id_servers(message.text):
        process_check(message)


def process_check(message: types.Message):
    uid = message.from_user.id
    register_user(message.from_user)

    if check_maintenance_gate(message):
        return

    if not is_allowed(uid):
        send_access_gate(message)
        return

    pairs = extract_all_id_servers(message.text or "")
    if not pairs:
        bot.reply_to(
            message,
            "ပုံစံမမှန်ပါ။ ဥပမာ: <code>/check 123456789 1234</code> လို့ ရိုက်ထည့်ပါ။",
        )
        return

    trimmed_note = ""
    if len(pairs) > MAX_BATCH_IDS:
        pairs = pairs[:MAX_BATCH_IDS]
        trimmed_note = f"\n<i>(တစ်ကြိမ်လျှင် အများဆုံး {MAX_BATCH_IDS} ခုအထိသာ စစ်ပေးနိုင်ပါသည်)</i>"

    # ရှေ့က Message တစ်ခု စစ်ဆေးနေဆဲဖြစ်ပါက Pending စောင့်ပြီးမှ အလှည့်ကျ စစ်မည်
    wait_msg = None
    acquired = db.try_acquire_user_lock(uid, ttl_seconds=25)
    if not acquired:
        wait_msg = bot.reply_to(
            message,
            "⏳ <b>Pending...</b> ရှေ့က ID စစ်ဆေးမှု ပြီးဆုံးအောင် ခဏစောင့်ဆိုင်းနေပါတယ်။",
        )
        deadline = time.time() + 15
        while time.time() < deadline:
            time.sleep(0.8)
            if db.try_acquire_user_lock(uid, ttl_seconds=25):
                acquired = True
                break

    try:
        # ------------------------------------------
        # CASE 1: ID ၁ ခုတည်း ပို့လာသောအခါ
        # ------------------------------------------
        if len(pairs) == 1:
            user_id, server_id = pairs[0]
            if wait_msg:
                try:
                    bot.edit_message_text(
                        f"{pe('search')} စစ်ဆေးနေပါတယ်...",
                        chat_id=message.chat.id,
                        message_id=wait_msg.message_id,
                    )
                except Exception:
                    pass
            else:
                wait_msg = bot.reply_to(message, f"{pe('search')} စစ်ဆေးနေပါတယ်...")

            result = check_via_alu(user_id, server_id, caller_is_owner=is_owner(uid))
            if not result["ok"]:
                bot.edit_message_text(
                    f"⚠️ {html.escape(result['error'])}",
                    chat_id=message.chat.id,
                    message_id=wait_msg.message_id,
                )
                return

            bot.edit_message_text(
                build_receipt_html(result),
                chat_id=message.chat.id,
                message_id=wait_msg.message_id,
                reply_markup=build_copy_markup(result["user_id"], result["server_id"]),
            )
            return

        # ------------------------------------------
        # CASE 2: ID ၂ ခုနှင့်အထက် တစ်ချိန်တည်း ပို့လာသောအခါ (Pending Queue)
        # ------------------------------------------
        states = ["⏳ Pending (စောင့်ဆိုင်းနေသည်)" for _ in pairs]
        states[0] = f"{pe('search')} စစ်ဆေးနေပါတယ်..."

        queue_text = render_batch_queue(pairs, states) + trimmed_note
        if wait_msg:
            try:
                bot.edit_message_text(
                    queue_text,
                    chat_id=message.chat.id,
                    message_id=wait_msg.message_id,
                )
            except Exception:
                pass
        else:
            wait_msg = bot.reply_to(message, queue_text)

        for idx, (user_id, server_id) in enumerate(pairs):
            if idx > 0:
                states[idx] = f"{pe('search')} စစ်ဆေးနေပါတယ်..."
                try:
                    bot.edit_message_text(
                        render_batch_queue(pairs, states) + trimmed_note,
                        chat_id=message.chat.id,
                        message_id=wait_msg.message_id,
                    )
                except Exception:
                    pass

            result = check_via_alu(user_id, server_id, caller_is_owner=is_owner(uid))

            if result["ok"]:
                states[idx] = f"{pe('ok')} ပြီးပါပြီ"
                bot.reply_to(
                    message,
                    build_receipt_html(result, index_label=f"{idx + 1}/{len(pairs)}"),
                    reply_markup=build_copy_markup(result["user_id"], result["server_id"]),
                )
            else:
                states[idx] = f"{pe('no')} မအောင်မြင်ပါ"
                bot.reply_to(
                    message,
                    f"⚠️ <b>({idx + 1}/{len(pairs)}) <code>{user_id} ({server_id})</code></b>\n"
                    f"{html.escape(result['error'])}",
                )

        # အားလုံးပြီးဆုံးကြောင်း Queue Message ကို Update လုပ်ခြင်း
        try:
            bot.edit_message_text(
                render_batch_queue(pairs, states)
                + f"\n━━━━━━━━━━━━━━━━━━\n{pe('ok')} <b>အားလုံး စစ်ဆေးပြီးပါပြီ</b>"
                + trimmed_note,
                chat_id=message.chat.id,
                message_id=wait_msg.message_id,
            )
        except Exception:
            pass
    finally:
        if acquired:
            db.release_user_lock(uid)


# ==========================================
# FLASK ROUTES (VERCEL WEBHOOK & CRON)
# ==========================================
@app.route("/", methods=["GET"])
def home():
    try:
        db.init_db()
        db_status = db.get_db_mode()
        maint = "ON" if db.is_maintenance_on() else "OFF"
    except Exception as e:
        db_status = f"Error: {e}"
        maint = "UNKNOWN"

    return jsonify(
        {
            "ok": True,
            "service": "MLBB ID & 2x Bonus Checker Bot (Vercel)",
            "database": db_status,
            "maintenance_mode": maint,
            "time_mmt": now_mmt_str(),
            "set_webhook_url": f"https://{request.host}/set_webhook",
        }
    )


@app.route("/set_webhook", methods=["GET"])
def set_webhook():
    if not BOT_TOKEN:
        return jsonify({"ok": False, "error": "BOT_TOKEN မထည့်ရသေးပါ"}), 500
    webhook_url = f"https://{request.host}/webhook"
    try:
        bot.remove_webhook()
        time.sleep(0.3)
        ok = bot.set_webhook(url=webhook_url, drop_pending_updates=True)
        return jsonify({"ok": ok, "webhook_url": webhook_url})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/webhook", methods=["POST"])
def telegram_webhook():
    if request.headers.get("content-type", "").startswith("application/json"):
        json_str = request.get_data().decode("utf-8")
        update = types.Update.de_json(json_str)
        bot.process_new_updates([update])
        return "OK", 200
    return "Invalid content-type", 403


@app.route("/cron", methods=["GET"])
def run_daily_cron():
    """cron-job.org မှ ၁ မိနစ်တစ်ခါ ခေါ်ပေးလျှင် /mnmsg နှင့် /gnmsg ကို Auto ပို့ပေးသည်"""
    if CRON_SECRET:
        token = request.args.get("secret", "") or request.headers.get("Authorization", "").replace("Bearer ", "")
        if token != CRON_SECRET:
            return jsonify({"ok": False, "error": "Unauthorized"}), 401

    now = datetime.now(MMT_TZ)
    today_str = now.strftime("%Y-%m-%d")
    now_minutes = now.hour * 60 + now.minute

    sent_slots = []
    for sched in db.get_enabled_schedules():
        if sched.get("last_sent_date") == today_str:
            continue
        send_time = sched.get("send_time", "")
        if ":" not in send_time:
            continue
        try:
            sh, sm = map(int, send_time.split(":"))
        except ValueError:
            continue

        sched_minutes = sh * 60 + sm
        diff = now_minutes - sched_minutes

        # သတ်မှတ်ချိန်မှ ၀ မှ ၅ မိနစ်အတွင်း ရောက်နေလျှင် ပို့မည်
        if 0 <= diff <= 5:
            db.mark_schedule_sent(sched["slot"], today_str)
            report = send_scheduled_broadcast(sched)
            sent_slots.append({"slot": sched["slot"], "report": report})

    return jsonify({"ok": True, "time_mmt": now_mmt_str(), "sent": sent_slots})
