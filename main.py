import html
import json
import os
import re
import sys
import time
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

# MLBB Checker API (Default: MobaPay Internal API)
API_URL = os.getenv("CHECKER_API_URL", "https://api.mobapay.com/api/app_shop").strip()
API_KEY = os.getenv("CHECKER_API_KEY", "").strip()
ENV_COUNTRY = os.getenv("CHECKER_COUNTRY", "").strip().upper()
ENV_SHOP_ID = os.getenv("CHECKER_SHOP_ID", "").strip()

# MobaPay တွင် ဖွင့်နေသော ဆိုင်ကို Auto ရှာမည့် စာရင်း
SHOP_CANDIDATES = [
    ("ID", ""),
    ("ID", "1001"),
    ("SG", ""),
    ("SG", "1001"),
    ("PH", ""),
    ("PH", "1001"),
    ("MY", ""),
    ("BR", ""),
    ("BR", "1001"),
    ("RU", ""),
    ("RU", "1001"),
    ("US", ""),
    ("US", "1001"),
    ("TH", ""),
    ("TH", "1001"),
]
WORKING_SHOP = None  # အလုပ်လုပ်သော (country, shop_id) ကို မှတ်ထားရန်

# Telegram Premium Emoji IDs
PREMIUM_EMOJIS = {
    "game": ("5368324170671202286", "🎮"),
    "id": ("5368324170671202286", "🆔"),
    "user": ("5368324170671202286", "👤"),
    "pass": ("5368324170671202286", "🎫"),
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


def fetch_mobapay_once(user_id: str, server_id: str, country: str, shop_id: str) -> dict:
    """MobaPay API သို့ region/shop တစ်ခုချင်းစီအလိုက် request ပို့သည်"""
    params = {
        "app_id": "100000",
        "game_userkey": user_id,
        "game_serverkey": server_id,
        "user_id": user_id,
        "server_id": server_id,
        "country": country,
        "language": "en",
    }
    if shop_id:
        params["shop_id"] = shop_id

    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.mobapay.com",
        "Referer": "https://www.mobapay.com/",
    }
    if API_KEY:
        headers["x-api-key"] = API_KEY

    resp = requests.get(API_URL, params=params, headers=headers, timeout=8)
    resp.raise_for_status()
    return resp.json()


def fetch_mobapay_auto(user_id: str, server_id: str) -> dict:
    """ဖွင့်နေသော MobaPay shop ကို အလိုအလျောက် ရှာဖွေပြီး data ပြန်ပေးသည်"""
    global WORKING_SHOP

    candidates = []
    if WORKING_SHOP:
        candidates.append(WORKING_SHOP)
    if ENV_COUNTRY:
        candidates.append((ENV_COUNTRY, ENV_SHOP_ID))
    for pair in SHOP_CANDIDATES:
        if pair not in candidates:
            candidates.append(pair)

    attempts = []
    last_data = {}
    last_pair = candidates[0]

    for country, shop_id in candidates:
        last_pair = (country, shop_id)
        try:
            raw = fetch_mobapay_once(user_id, server_id, country, shop_id)
        except Exception as e:
            attempts.append(f"{country}/{shop_id or 'none'}: ERR {type(e).__name__}")
            continue

        last_data = raw if isinstance(raw, dict) else {}
        code = last_data.get("code")
        msg = str(last_data.get("message") or "")
        attempts.append(f"{country}/{shop_id or 'none'}: {code} {msg}")

        # Shop ပိတ်နေခြင်း (130201) မဟုတ်ပါက ဤ shop ကို အတည်ယူပြီး ရပ်မည်
        if code != 130201 and "closed" not in msg.lower():
            WORKING_SHOP = (country, shop_id)
            return {
                "raw": last_data,
                "country": country,
                "shop_id": shop_id,
                "attempts": attempts,
            }

    return {
        "raw": last_data,
        "country": last_pair[0],
        "shop_id": last_pair[1],
        "attempts": attempts,
    }


def collect_shop_items(shop_info: dict) -> list:
    """good_list နှင့် shelf_location အောက်ရှိ item အားလုံးကို စုစည်းပေးသည်"""
    items = []
    if not isinstance(shop_info, dict):
        return items

    good_list = shop_info.get("good_list")
    if isinstance(good_list, list):
        items.extend(good_list)

    shelf_list = shop_info.get("shelf_location")
    if isinstance(shelf_list, list):
        for shelf in shelf_list:
            if isinstance(shelf, dict) and isinstance(shelf.get("goods"), list):
                items.extend(shelf["goods"])

    return items


def check_mlbb_account(user_id: str, server_id: str) -> dict:
    """MLBB Nickname နှင့် Weekly Diamond Pass အခြေအနေ စစ်ဆေးခြင်း"""
    try:
        res = fetch_mobapay_auto(user_id, server_id)
        data = res["raw"]
    except requests.exceptions.Timeout:
        return {"ok": False, "error": "API Server ချိတ်ဆက်မှု ကြာနေပါတယ် (Timeout)။"}
    except requests.exceptions.RequestException as e:
        return {"ok": False, "error": f"API ချိတ်ဆက်မရပါ: {e}"}
    except ValueError:
        return {"ok": False, "error": "API မှ ပြန်လာသော data format မမှန်ပါ။"}

    if not isinstance(data, dict) or not data:
        return {"ok": False, "error": "API မှ အချက်အလက် ပြန်မလာပါ။"}

    payload = data.get("data") or {}
    user_info = payload.get("user_info") or {}
    nickname = (
        user_info.get("user_name")
        or user_info.get("nickname")
        or user_info.get("name")
    )

    if not nickname:
        err_msg = user_info.get("message") or data.get("message") or ""
        detail = f"\n({err_msg})" if err_msg and err_msg.lower() != "ok" else ""
        return {
            "ok": False,
            "error": f"အကောင့်ရှာမတွေ့ပါ။ User ID နဲ့ Server ID ကို ပြန်စစ်ပေးပါ။{detail}",
        }

    wdp_status = "အချက်အလက် မတွေ့ပါ"
    shop_info = payload.get("shop_info") or {}
    all_items = collect_shop_items(shop_info)

    for item in all_items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or "").lower()
        if "weekly diamond pass" in title or "weekly pass" in title:
            goods_limit = item.get("goods_limit") or {}
            reached = (
                goods_limit.get("reached_limit")
                if isinstance(goods_limit, dict)
                else None
            )
            is_limit = item.get("is_limit") or item.get("limit_reached")
            max_buy = item.get("max_buy_num")
            bought = item.get("bought_num")

            if reached is True or is_limit or (
                max_buy is not None and bought is not None and bought >= max_buy
            ):
                wdp_status = f"{pe('no')} Limit ပြည့်နေပါပြီ (ထပ်ဝယ်လို့မရသေးပါ)"
            else:
                wdp_status = f"{pe('ok')} ဝယ်လို့ရပါသေးတယ်"
            break

    return {
        "ok": True,
        "user_id": user_id,
        "server_id": server_id,
        "nickname": nickname,
        "wdp_status": wdp_status,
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
            f"🆔 <b>User ID:</b> <code>{uid}</code>",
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
@bot.message_handler(commands=["debug"])
def handle_debug(message: types.Message):
    """Owner အတွက် API မှ ပြန်လာသော JSON အစစ်ကို စစ်ကြည့်ရန်"""
    if not is_owner(message.from_user.id):
        return

    user_id, server_id = extract_id_server(message.text or "")
    if not user_id or not server_id:
        bot.reply_to(message, "ပုံစံ: <code>/debug 38893817 2064</code>")
        return

    wait_msg = bot.reply_to(message, "🔍 API Region များ စစ်ဆေးနေပါတယ်...")
    try:
        res = fetch_mobapay_auto(user_id, server_id)
        raw = res["raw"]
        payload = raw.get("data") or {}
        shop_info = payload.get("shop_info") or {}
        items = collect_shop_items(shop_info)
        wdp_items = [
            it for it in items
            if isinstance(it, dict) and "weekly" in str(it.get("title") or it.get("name") or "").lower()
        ]
        summary = {
            "used": f"{res['country']}/{res['shop_id'] or 'none'}",
            "code": raw.get("code"),
            "message": raw.get("message"),
            "user_info": payload.get("user_info"),
            "wdp_items": wdp_items[:2],
            "attempts": res["attempts"][:10],
        }
        pretty = json.dumps(summary, indent=2, ensure_ascii=False)[:3500]
        bot.edit_message_text(
            f"<b>API Debug Result:</b>\n<pre>{html.escape(pretty)}</pre>",
            chat_id=message.chat.id,
            message_id=wait_msg.message_id,
        )
    except Exception as e:
        bot.edit_message_text(
            f"Debug Error: <code>{html.escape(str(e))}</code>",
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
        f"{pe('no')} <b>မအောင်မြင်/Blocked:</b> {failed}",
        chat_id=message.chat.id,
        message_id=status_msg.message_id,
    )


@bot.message_handler(commands=["stats"])
def handle_stats(message: types.Message):
    if not is_owner(message.from_user.id):
        return
    s = db.get_stats()
    bot.reply_to(
        message,
        f"{pe('game')} <b>Bot User စာရင်း</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 စုစုပေါင်း: <b>{s['total']}</b>\n"
        f"{pe('ok')} ခွင့်ပြုပြီး (Approved): <b>{s['approved']}</b>\n"
        f"⏳ စောင့်ဆိုင်းဆဲ (Pending): <b>{s['pending']}</b>\n"
        f"{pe('no')} ငြင်းပယ်ပြီး (Rejected): <b>{s['rejected']}</b>",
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
        f"{pe('game')} <b>MLBB ID & Weekly Pass Checker Bot</b>\n\n"
        "စစ်ဆေးရန် User ID နဲ့ Server ID ကို အောက်ပါပုံစံအတိုင်း ပို့ပေးပါ:\n"
        "• <code>/check 123456789 1234</code>\n"
        "• <code>123456789 (1234)</code>\n"
        "• <code>123456789 1234</code>"
    )

    if is_owner(message.from_user.id):
        text += (
            "\n\n<b>👑 Owner Commands:</b>\n"
            "• <code>/broadcast</code> — User အားလုံးဆီ စာ/မီဒီယာ ပို့ရန်\n"
            "• <code>/stats</code> — User အရေအတွက် ကြည့်ရန်\n"
            "• <code>/pending</code> — ခွင့်ပြုချက်စောင့်နေသူများ ကြည့်ရန်\n"
            "• <code>/approve ID</code> / <code>/revoke ID</code>\n"
            "• <code>/emojiid</code> — Premium Emoji ID ရှာရန်\n"
            "• <code>/debug ID SERVER</code> — API Response စစ်ရန်"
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
    result = check_mlbb_account(user_id, server_id)

    if not result["ok"]:
        bot.edit_message_text(
            f"⚠️ {html.escape(result['error'])}",
            chat_id=message.chat.id,
            message_id=wait_msg.message_id,
        )
        return

    safe_nick = html.escape(str(result["nickname"]))
    reply_text = (
        f"{pe('game')} <b>MLBB Account Info</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{pe('id')} <b>ID:</b> <code>{result['user_id']} ({result['server_id']})</code>\n"
        f"{pe('user')} <b>Nickname:</b> <code>{safe_nick}</code>\n"
        f"{pe('pass')} <b>Weekly Pass:</b> {result['wdp_status']}"
    )

    bot.edit_message_text(
        reply_text,
        chat_id=message.chat.id,
        message_id=wait_msg.message_id,
    )


# ==========================================
# ENTRY POINT
# ==========================================
if __name__ == "__main__":
    db.init_db()
    print("✅ MLBB Checker Bot is running...", flush=True)
    bot.infinity_polling(timeout=20, long_polling_timeout=20, skip_pending=True)
