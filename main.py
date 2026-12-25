import aiohttp
from xP import CrEaTe_ProTo
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from core import DEFAULT_HEADERS as core_headers

import asyncio
import json
import time
import sys
import os
from cfonts import render

import core
import web_panel
import importlib.util

import random

def get_random_color():
    colors = [
        "FF0000",
        "00FF00",
        "0000FF",
        "FFFF00",
        "FF00FF",
        "00FFFF",
        "FF66CC",
        "FFD700"
    ]
    return random.choice(colors)


BOT_BIO = """[B][C][00FFFF]╭─╮
︱ ꚠ ︱тιктσк ┆Zᴇɴɪx 2.0
╰─╯"""


async def set_bot_bio(base_url, token):
    """লগইনের পর বটের নিজের বায়ো সেট করে।"""
    try:
        body = CrEaTe_ProTo({2: 17, 5: b"", 6: b"", 8: BOT_BIO, 9: 1, 11: b"", 12: b""})
        data = AES.new(b"Yg&tc%DEuh6%Zc^8", AES.MODE_CBC, b"6oyZDr22E3ychjM%").encrypt(pad(bytes(body), 16))
        headers = dict(core_headers, Authorization=f"Bearer {token}")
        url = base_url.rstrip("/") + "/UpdateSocialBasicInfo"
        async with aiohttp.ClientSession() as s:
            async with s.post(url, data=data, headers=headers, ssl=False) as r:
                print(f"[BIO] status {r.status}")
    except Exception as e:
        print(f"[BIO] error: {e}")


# বট অ্যাকাউন্টগুলো accounts.json থেকে নেওয়া হয়
ACCOUNTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "accounts.json")
LOGIN_GAP = 10          # পরপর দুই অ্যাকাউন্টের লগইনের মাঝে কত সেকেন্ড


def load_accounts():
    """accounts.json থেকে সব অ্যাকাউন্ট পড়ে। ভুল বা ডুপ্লিকেট এন্ট্রি বাদ যায়।"""
    try:
        with open(ACCOUNTS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        log("ERROR", f"accounts.json পড়া যায়নি: {e}")
        return []
    if not isinstance(data, list):
        log("ERROR", "accounts.json একটা তালিকা [ ... ] হতে হবে")
        return []
    accounts, seen = [], set()
    for i, a in enumerate(data, 1):
        a = a if isinstance(a, dict) else {}
        uid, pw = str(a.get("uid") or "").strip(), str(a.get("password") or "").strip()
        region = str(a.get("region") or "BD").strip().upper()
        if not uid or not pw or region != "BD":
            log("WARN", f"accounts.json এর {i} নম্বর এন্ট্রি বাদ (uid/password/region ঠিক নেই)")
        elif uid not in seen:
            seen.add(uid)
            accounts.append({"uid": uid, "password": pw, "region": region,
                             "owner": str(a.get("owner") or "").strip()})
    return accounts


def load_bot(code):
    """প্রতিটা সার্ভারের জন্য bot_core-এর আলাদা কপি, যাতে কানেকশন মিশে না যায়।"""
    base = os.path.dirname(os.path.abspath(__file__))
    sys.modules.pop("music_player", None)
    spec = importlib.util.spec_from_file_location("bot_core_" + code.lower(), os.path.join(base, "bot_core.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod.KEY = mod.IV = None
    return mod


async def session(acc, bot):
    """একটা বট লগইন করে, চ্যাট ও অনলাইন সার্ভারে যুক্ত থাকে।"""
    uid, pw, region = acc["uid"], acc["password"], acc["region"]
    code = f"{region} {uid}"
    log("INFO", f"[{code}] লগইন শুরু হচ্ছে ...")
    try:
        result = await core.do_login(uid, pw, region)
    except Exception as e:
        bot.status = "failed"
        log("ERROR", f"[{code}] লগইন সমস্যা: {e!r}")
        await asyncio.sleep(60)
        return
    if not result:
        bot.status = "failed"
        log("ERROR", f"[{code}] লগইন ব্যর্থ। ৫ মিনিট পর আবার চেষ্টা হবে।")
        await asyncio.sleep(300)
        return

    bot.bot_uid, bot.ToKen, bot.region = result["bot_uid"], result["token"], result["region"]
    key, iv = bot.KEY, bot.IV = result["key"], result["iv"]
    if bot.region.upper() != region:
        log("WARN", f"[{code}] এই অ্যাকাউন্টের আসল সার্ভার {bot.region}")
    if acc.get("owner"):
        bot.OWNER_UID = acc["owner"]
    await set_bot_bio(result["server_url"], result["token"])

    args = (int(result["bot_uid"]), result["token"], int(result["timestamp"]), key, iv)
    chat_auth = bot.create_auth_token_chat(*args, region=bot.region)
    online_auth, _ = bot.build_ob56_online_auth(*args, region=bot.region)

    ready = asyncio.Event()
    tasks = [asyncio.create_task(bot.TcPChaT(
        result["chat_ip"], result["chat_port"], chat_auth, key, iv, ready, bot.region,
        clan_id=result.get("clan_id"), clan_data=result.get("clan_data")))]
    try:
        await asyncio.wait_for(ready.wait(), timeout=60)
        await asyncio.sleep(1)
        tasks.append(asyncio.create_task(bot.TcPOnLine(
            result["online_ip"], result["online_port"], key, iv, online_auth)))
        log("OK", f"[{code}] বট অনলাইন: {result['account_name']} ({result['bot_uid']})")
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        for w in (bot.online_writer, bot.whisper_writer):
            if w:
                w.close()
        bot.online_writer = bot.whisper_writer = None


async def keep_online(acc, bot, delay):
    """বন্ধ হলে বা ৭ ঘণ্টা পর আবার লগইন করে। একটার সমস্যা অন্যগুলোকে থামায় না।"""
    code = f"{acc['region']} {acc['uid']}"
    await asyncio.sleep(delay)    # সব অ্যাকাউন্ট একই মুহূর্তে লগইন না করুক
    while True:
        try:
            if await asyncio.wait_for(session(acc, bot), timeout=7 * 60 * 60):
                return          # ব্যান হওয়া অ্যাকাউন্টে আর চেষ্টা নয়
        except asyncio.TimeoutError:
            log("WARN", f"[{code}] সেশন রিস্টার্ট হচ্ছে ...")
        except Exception as e:
            log("ERROR", f"[{code}] সমস্যা: {e!r}")
        await asyncio.sleep(10)


USER_TASKS = {}          # ওয়েবসাইট ইউজার -> তার বটের আলাদা টাস্ক


async def stop_user_bot(name):
    task = USER_TASKS.pop(name, None)
    web_panel.MY_BOTS.pop(name, None)
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def start_user_bot(name, uid, pw, delay=0, owner=""):
    """প্রতিটা ওয়েবসাইট অ্যাকাউন্টের জন্য bot_core-এর আলাদা কপি চালায়।"""
    await stop_user_bot(name)
    bot = web_panel.MY_BOTS[name] = load_bot("u_" + name)
    bot.status = "connecting"
    bot.OWNER_UID = owner
    acc = {"uid": uid, "password": pw, "region": "BD"}
    USER_TASKS[name] = asyncio.create_task(keep_online(acc, bot, delay))


def log(level, message):
    icons = {
        "INFO": ("\033[1;36m", "ℹ"),
        "OK": ("\033[1;32m", "✔"),
        "WAIT": ("\033[1;33m", "⏳"),
        "WARN": ("\033[1;33m", "⚠"),
        "ERROR": ("\033[1;31m", "✘"),
        "BOT": ("\033[1;35m", "★"),
    }

    color, icon = icons.get(level, ("\033[1;37m", "•"))
    reset = "\033[0m"
    ts = time.strftime("%H:%M:%S")

    print(f"\033[1;90m[{ts}]{reset} {color}{icon} {level:<5}{reset} │ {message}")



def print_banner():
    color = get_random_color()

    print(f"\033[1;35m{'═' * 60}\033[0m")
    print(render("💎 SAMI-Tᴄᴩ 💎", colors=["red", "white"], align="center"))
    print(render("PREMIUM TCP BOT", colors=["red", "white"], align="center"))
    print(f"\033[1;35m{'═' * 60}\033[0m")
    print(render("★ EVO • TEAM • MATCH ★", colors=["cyan", "white"], align="center"))
    print(render("© SAMI BOT PREMIUM", colors=["yellow", "white"], align="center"))
    print(f"\033[1;35m{'═' * 60}\033[0m")

def print_box(title, lines, color="\033[1;35m"):
    width = 60
    reset = "\033[0m"

    print(f"\n{color}┌{'─' * width}┐{reset}")
    print(f"{color}│{reset} {title.center(width - 1)}{color}│{reset}")
    print(f"{color}├{'─' * width}┤{reset}")

    for line in lines:
        print(f"{color}│{reset} {line:<{width - 1}}{color}│{reset}")

    print(f"{color}└{'─' * width}┘{reset}")


def print_line(title, value, icon="➤"):
    print(
        f"  {icon} \033[1;36m{title:<14}\033[0m : "
        f"\033[1;33m{value}\033[0m"
    )



async def StarTinG():
    print_banner()
    accounts = load_accounts()
    log("INFO", f"accounts.json এ {len(accounts)}টা অ্যাকাউন্ট")
    web_panel.start_bot, web_panel.stop_bot = start_user_bot, stop_user_bot
    web_panel.SHARED_UIDS.update(a["uid"] for a in accounts)
    await web_panel.start()
    for i, (name, uid, pw, owner) in enumerate(web_panel.saved_bots()):
        await start_user_bot(name, uid, pw, i * LOGIN_GAP, owner)
    for i, a in enumerate(accounts):
        USER_TASKS["shared " + a["uid"]] = asyncio.create_task(keep_online(a, load_bot(a["uid"]), i * LOGIN_GAP))
    await asyncio.Event().wait()


if __name__ == '__main__':
    try:
        asyncio.run(StarTinG())
    except KeyboardInterrupt:
        print("\nবট বন্ধ করা হয়েছে।")
