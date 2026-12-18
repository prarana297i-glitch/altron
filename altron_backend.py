"""ALTRON backend.  Start: python altron_backend.py"""
import ctypes
import datetime
import json
import os
import random
import re
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

import requests
from flask import Flask, abort, jsonify, request, send_from_directory

HERE = Path(__file__).resolve().parent
HOST, PORT = "127.0.0.1", 5000
WINDOWS = sys.platform == "win32"
KEY_FILE = HERE / "gemini_key"
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
if KEY_FILE.exists():
    GEMINI_KEY = KEY_FILE.read_text(encoding="utf-8-sig").strip().strip('"')
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
app = Flask(__name__)
chat = []

SITES = {"youtube": "https://youtube.com", "google": "https://google.com",
         "gmail": "https://mail.google.com", "github": "https://github.com",
         "instagram": "https://instagram.com", "facebook": "https://facebook.com",
         "chatgpt": "https://chatgpt.com", "whatsapp web": "https://web.whatsapp.com"}

# Hindi speech recognition writes English app names in Devanagari. Add your own here.
HINDI_NAMES = {"यूट्यूब": "youtube", "गूगल": "google", "जीमेल": "gmail", "क्रोम": "chrome",
               "नोटपैड": "notepad", "कैलकुलेटर": "calculator", "पेंट": "paint",
               "व्हाट्सएप": "whatsapp", "व्हाट्सऐप": "whatsapp", "इंस्टाग्राम": "instagram",
               "फेसबुक": "facebook", "सेटिंग": "settings", "सेटिंग्स": "settings",
               "कैमरा": "camera", "वर्ड": "word", "एक्सेल": "excel", "स्पॉटिफाई": "spotify"}

HINDI_NAMES.update({
    "कैलेंडर": "calendar", "घड़ी": "clock", "क्लॉक": "clock", "अलार्म": "clock", "फोटो": "photos",
    "फोटोज": "photos", "स्टोर": "microsoft store", "टास्क मैनेजर": "task manager",
    "फाइल एक्सप्लोरर": "file explorer", "फाइल": "file explorer", "एज": "edge",
    "पावरपॉइंट": "powerpoint", "टेलीग्राम": "telegram", "ज़ूम": "zoom", "जूम": "zoom",
    "वीएस कोड": "visual studio code", "कंट्रोल पैनल": "control panel", "टर्मिनल": "terminal",
    "मैप": "maps", "मैप्स": "maps", "आउटलुक": "outlook", "वीएलसी": "vlc"})

# Built into Windows: used when the Start menu search finds nothing.
BUILTIN = {"notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe",
           "file explorer": "explorer.exe", "task manager": "taskmgr.exe",
           "control panel": "control.exe", "settings": "ms-settings:", "clock": "ms-clock:",
           "camera": "microsoft.windows.camera:", "photos": "ms-photos:",
           "calendar": "https://calendar.google.com", "maps": "https://maps.google.com"}

# Windows virtual keys: action -> (key, presses)
KEYS = {"playpause": (0xB3, 1), "next": (0xB0, 1), "prev": (0xB1, 1),
        "volup": (0xAF, 5), "voldown": (0xAE, 5), "mute": (0xAD, 1)}
KEY_PHRASES = {
    "playpause": ["pause", "resume", "pause music", "रोको", "रुको", "गाना रोको", "चालू करो", "roko"],
    "next": ["next", "next song", "अगला गाना", "अगला", "agla gana"],
    "prev": ["previous", "previous song", "पिछला गाना", "pichla gana"],
    "volup": ["volume up", "आवाज़ बढ़ाओ", "आवाज बढ़ाओ", "वॉल्यूम बढ़ाओ", "awaaz badhao", "volume badhao"],
    "voldown": ["volume down", "आवाज़ कम करो", "आवाज कम करो", "वॉल्यूम कम करो", "awaaz kam karo", "volume kam karo"],
    "mute": ["mute", "म्यूट", "म्यूट करो", "mute karo"],
}

_apps = None


def installed_apps():
    """Every app in the Windows Start menu: {name: AppID}."""
    global _apps
    if _apps is None:
        _apps = {}
        if WINDOWS:
            script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json"
            out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                                 capture_output=True, text=True, encoding="utf-8", timeout=40).stdout
            items = json.loads(out or "[]")
            for item in items if isinstance(items, list) else [items]:
                _apps[item["Name"].lower()] = item["AppID"]
    return _apps


def find_app(name):
    apps = installed_apps()
    if name in apps:
        return name
    pattern = re.compile(r"\b" + re.escape(name) + r"\b")
    matches = [a for a in apps if pattern.search(a) and "uninstall" not in a]
    return min(matches, key=len) if matches else None


def press(action):
    if not WINDOWS:
        return False
    key, times = KEYS[action]
    for _ in range(times):
        ctypes.windll.user32.keybd_event(key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(key, 0, 2, 0)
    return True


VERBS = {
    "search": r"search for|search karo|search kar do|search|google karo|सर्च करो|सर्च कर दो|सर्च करें|सर्च कीजिए|सर्च|खोजो|ढूंढो|ढूँढो",
    "play": r"play karo|play kar do|play|chalao|chala do|bajao|baja do|sunao|प्ले करो|प्ले कर दो|प्ले|चलाओ|चला दो|चलाइए|बजाओ|बजा दो|सुनाओ",
    "open": r"open karo|open kar do|open|launch|start|kholo|khol do|ओपन करो|ओपन कर दो|ओपन|खोलो|खोल दो|खोल दीजिए|खोलिए|खोलिये|खोलें|खोल|ओपन कीजिए|ओपन करें|open करो|चालू करो",
}
FILLER = r"please|can you|could you|zara|प्लीज़|प्लीज|ना|ज़रा|जरा|मेरे लिए|mere liye"


def parse(cmd):
    """Find the action word at the start or end; the rest is the target."""
    text = re.sub(rf"(?<!\S)(?:{FILLER})(?!\S)", " ", cmd)
    text = " ".join(text.split())
    for kind, words in VERBS.items():
        m = re.fullmatch(rf"(?:{words})(?: (.*))?", text) or re.fullmatch(rf"(?:(.*) )?(?:{words})", text)
        if not m:
            continue
        target = (m.group(1) or "").strip()
        target = re.sub(r"^(?:youtube|यूट्यूब|google|गूगल) (?:पर|पे|par|pe|में|mein) ?", "", target)
        target = re.sub(r" ?(?:on|in) (?:youtube|google)$| ?(?:यूट्यूब|गूगल) (?:पर|पे)$| ?(?:youtube|google) (?:par|pe)$", "", target)
        target = re.sub(r" (?:को|ko|app|ऐप|एप)$", "", target).strip()
        return kind, target
    return None, ""


def play_youtube(query):
    """Play the first video; show the results page if that fails."""
    url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    try:
        page = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10).text
        found = re.search(r'"videoId":"([\w-]{11})"', page)
        if found:
            url = "https://www.youtube.com/watch?v=" + found.group(1)
    except requests.RequestException:
        pass
    webbrowser.open(url)


def my_names():
    """Your own nicknames from my_apps.txt, one per line: spoken name = app name"""
    path = HERE / "my_apps.txt"
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    return {k.strip().lower(): v.strip().lower() for k, sep, v in (x.partition("=") for x in lines) if sep}


def open_target(name, say):
    name = {**HINDI_NAMES, **my_names()}.get(name, name)
    yes = random.choice(["यस सर", "ओके बॉस"]) if say("en", "hi") == "hi" else random.choice(["Yes sir", "OK boss"])
    done = say(f"{yes}, opening {name}.", f"{yes}, {name} खोल रहा हूँ।")
    if name in SITES:
        webbrowser.open(SITES[name])
        return done
    found = find_app(name)
    if found:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + installed_apps()[found]])
    elif name in BUILTIN:
        target = BUILTIN[name]
        if target.startswith("https:"):
            webbrowser.open(target)
        elif WINDOWS:
            os.startfile(target)
        else:
            return "Apps only open on Windows."
    else:
        return say(f"Sorry sir, I couldn't find {name}.", f"माफ़ कीजिए सर, मुझे {name} नहीं मिला।")
    return done


def ask_ai(text, lang):
    """Conversation only: the AI's answer is spoken, never executed."""
    language = "Hindi (Devanagari)" if lang.startswith("hi") else "English"
    chat.append({"role": "user", "parts": [{"text": text}]})
    body = {"system_instruction": {"parts": [{"text":
            f"You are ALTRON, a witty, loyal desktop assistant. Address the user as sir or boss. Reply in {language}, "
            "in at most three short spoken sentences, no markdown. You cannot control the computer from chat."}]},
            "contents": chat[-12:]}
    try:
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                          headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=30)
        r.raise_for_status()
        reply = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (requests.RequestException, KeyError, IndexError, ValueError):
        chat.pop()
        return "AI service is not responding. Check your key and internet."
    chat.append({"role": "model", "parts": [{"text": reply}]})
    return reply


def run_command(text, lang="en-IN"):
    cmd = text.lower().strip(" .?!।")
    hindi = lang.startswith("hi")

    def say(en, hi):
        return hi if hindi else en

    for action, phrases in KEY_PHRASES.items():
        if cmd in phrases:
            ok = press(action)
            return say("OK boss, done.", "ओके बॉस, हो गया।") if ok else "Media keys only work on Windows."

    kind, target = parse(cmd)
    if kind == "open" and target:
        return open_target(target, say)
    if kind == "play":
        play_youtube(target or "latest hindi songs")
        return say("Yes sir, playing.", "यस सर, चला रहा हूँ।")
    if kind == "search" and target:
        site = "https://www.google.com/search?q="
        if re.search(r"youtube|यूट्यूब", cmd):
            site = "https://www.youtube.com/results?search_query="
        webbrowser.open(site + quote_plus(target))
        return say(f"OK boss, searching for {target}.", f"ओके बॉस, {target} सर्च कर रहा हूँ।")

    now = datetime.datetime.now()
    if cmd in ("time", "what is the time", "what's the time", "what time is it",
               "समय क्या है", "समय क्या हुआ है", "टाइम क्या हुआ है", "कितने बजे हैं", "time kya hua hai"):
        return say(f"It is {now:%I:%M %p}.", f"अभी {now:%I:%M} बजे हैं।")
    if cmd in ("date", "what is the date", "what's the date", "आज की तारीख क्या है", "आज क्या तारीख है"):
        return say(f"Today is {now:%d %B %Y}.", f"आज की तारीख {now:%d-%m-%Y} है।")
    if cmd in ("lock computer", "lock my computer", "कंप्यूटर लॉक करो") and WINDOWS:
        ctypes.windll.user32.LockWorkStation()
        return say("Locking.", "लॉक कर रहा हूँ।")

    if GEMINI_KEY:
        return ask_ai(text, lang)
    webbrowser.open("https://www.google.com/search?q=" + quote_plus(cmd))
    return say("Yes sir.", "यस सर।")


@app.before_request
def local_only():
    # Blocks other websites from sending commands to your PC.
    if request.host not in (f"{HOST}:{PORT}", f"localhost:{PORT}"):
        abort(403)
    if request.method == "POST" and request.headers.get("X-Altron") != "1":
        abort(403)


@app.get("/")
def dashboard():
    return send_from_directory(HERE, "altron.html")


@app.get("/status")
def status():
    return jsonify(ai=bool(GEMINI_KEY), apps=len(installed_apps()))


@app.post("/command")
def command():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text", "")).strip()
    if not text:
        return jsonify(error="Empty command"), 400
    try:
        return jsonify(reply=run_command(text, str(data.get("lang", "en-IN"))))
    except OSError as err:
        return jsonify(reply=f"That failed: {err}")


@app.post("/gesture")
def gesture():
    action = str((request.get_json(silent=True) or {}).get("action", ""))
    if action not in KEYS:
        return jsonify(error="Unknown action"), 400
    return jsonify(ok=press(action))


if __name__ == "__main__":
    print("Scanning installed apps...", len(installed_apps()), "found")
    if not os.environ.get("ALTRON_NO_BROWSER"):
        webbrowser.open(f"http://localhost:{PORT}")
    app.run(host=HOST, port=PORT)
