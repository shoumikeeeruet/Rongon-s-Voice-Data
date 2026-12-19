"""
Builds training data for Jarvis's command LLM.

Input  = what Whisper writes from the user's speech (Bangla script, Banglish or English, often mixed).
Output = one command per line, from the fixed list in COMMANDS.md. Anything that is not a request -> NONE.
"""
import json
import random
import sys

R = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 7)

# ---------------------------------------------------------------- vocab
# canonical id: (bangla script forms, banglish/english forms)
APPS = {
    "chrome": (["ক্রোম", "গুগল ক্রোম"], ["chrome", "google chrome", "crome"]),
    "whatsapp": (["হোয়াটসঅ্যাপ", "হোয়াটস অ্যাপ"], ["whatsapp", "whats app"]),
    "claude": (["ক্লড", "ক্লড অ্যাপ"], ["claude", "claude app"]),
    "word": (["ওয়ার্ড", "এমএস ওয়ার্ড"], ["word", "ms word", "microsoft word"]),
    "excel": (["এক্সেল"], ["excel", "ms excel"]),
    "powerpoint": (["পাওয়ারপয়েন্ট"], ["powerpoint", "power point"]),
    "vscode": (["ভিএস কোড", "ভিএসকোড"], ["vs code", "vscode", "visual studio code"]),
    "explorer": (["ফাইল এক্সপ্লোরার"], ["file explorer", "explorer"]),
    "calculator": (["ক্যালকুলেটর"], ["calculator"]),
    "notepad": (["নোটপ্যাড"], ["notepad"]),
    "matlab": (["ম্যাটল্যাব"], ["matlab"]),
    "telegram": (["টেলিগ্রাম"], ["telegram"]),
    "settings": (["সেটিংস"], ["settings"]),
    "spotify": (["স্পটিফাই"], ["spotify"]),
}
SITES = {
    "youtube": (["ইউটিউব"], ["youtube", "you tube"]),
    "facebook": (["ফেসবুক"], ["facebook", "fb"]),
    "gmail": (["জিমেইল"], ["gmail"]),
    "deepseek": (["ডিপসিক"], ["deepseek", "deep seek"]),
    "gemini": (["জেমিনি"], ["gemini"]),
    "chatgpt": (["চ্যাটজিপিটি"], ["chatgpt", "chat gpt"]),
    "claude": (["ক্লড"], ["claude"]),
    "github": (["গিটহাব"], ["github", "git hub"]),
    "drive": (["গুগল ড্রাইভ", "ড্রাইভ"], ["google drive", "drive"]),
    "kaggle": (["ক্যাগল"], ["kaggle"]),
    "google": (["গুগল"], ["google"]),
    "linkedin": (["লিংকডইন"], ["linkedin"]),
}
AIS = {"claude": SITES["claude"], "gemini": SITES["gemini"], "chatgpt": (["জিপিটি", "চ্যাটজিপিটি"], ["gpt", "chatgpt"]),
       "deepseek": SITES["deepseek"]}
CONTACTS = ["Sudipto", "Rishi vai", "Mim", "Tanvir", "Nafis", "Sakib", "Ammu", "Abbu", "Rafi", "Nusrat", "Arif sir", "Mahin"]
CONTACTS_BN = {"Sudipto": "সুদীপ্ত", "Rishi vai": "ঋষি ভাই", "Mim": "মিম", "Tanvir": "তানভীর", "Nafis": "নাফিস",
               "Sakib": "সাকিব", "Ammu": "আম্মু", "Abbu": "আব্বু", "Rafi": "রাফি", "Nusrat": "নুসরাত",
               "Arif sir": "আরিফ স্যার", "Mahin": "মাহিন"}
FOLDERS = {
    "downloads": (["ডাউনলোডস", "ডাউনলোড"], ["downloads", "download"]),
    "desktop": (["ডেস্কটপ"], ["desktop"]),
    "documents": (["ডকুমেন্টস"], ["documents"]),
    "communication folder": (["কমিউনিকেশন ফোল্ডার", "কমিউনিকেশনের ফোল্ডার"], ["communication folder", "communication er folder"]),
    "power electronics folder": (["পাওয়ার ইলেকট্রনিক্স ফোল্ডার"], ["power electronics folder"]),
    "mim job folder": (["মিম জব ফোল্ডার"], ["mim job folder"]),
    "lab report folder": (["ল্যাব রিপোর্ট ফোল্ডার"], ["lab report folder"]),
    "pictures": (["পিকচার্স", "ছবির ফোল্ডার"], ["pictures"]),
}
MEMORIES = [("ঋষি ভাইয়ের ড্রাইভ লিংক", "rishi vai er drive link"), ("রুটিনের লিংক", "routine er link"),
            ("ক্লাস টেস্টের শিট", "class test er sheet"), ("অফিসের নোটিশ", "office er notice"),
            ("প্রজেক্টের রিপো", "project er repo"), ("রোভার টিমের ড্রাইভ", "rover team er drive")]
TYPE_MEMS = [("আমার রোল নম্বর", "amar roll number"), ("আমার ইমেইল", "amar email"), ("আমার ঠিকানা", "amar address"),
             ("আমার ফোন নম্বর", "amar phone number"), ("অফিসের ঠিকানা", "office er address")]
FILES = [("অ্যাসাইনমেন্ট", "assignment"), ("ল্যাব রিপোর্ট", "lab report"), ("রেজাল্টের পিডিএফ", "result er pdf"),
         ("সিভি", "cv"), ("নোটগুলো", "notes"), ("প্রেজেন্টেশন", "presentation"), ("ছবিগুলো", "chobi gulo")]
QUERIES_BN = ["বাক কনভার্টার কীভাবে কাজ করে", "নতুন বাংলা গান", "আজকের আবহাওয়া", "ফুরিয়ার ট্রান্সফর্ম বাংলায়", "রাজশাহীর ট্রেনের সময়",
              "পাইথন টিউটোরিয়াল", "সহজ বিরিয়ানি রেসিপি", "ইএসপি থার্টি টু প্রজেক্ট", "পাওয়ার ইলেকট্রনিক্স লেকচার", "ক্রিকেট খেলার স্কোর"]
QUERIES_EN = ["buck converter working principle", "lofi study music", "arduino servo tutorial", "best laptop under 80k",
              "how to write a lab report", "fourier transform explained", "esp32 bluetooth example", "taylor swift new song",
              "matlab plot tutorial", "rajshahi weather today", "tasnim lofi bangla", "python list comprehension"]
QUESTIONS_BN = ["বাক কনভার্টারের ডিউটি সাইকেল কী", "আজকে কী রান্না করা যায়", "একটা ছুটির আবেদন লিখে দাও", "পাওয়ার ফ্যাক্টর কেন গুরুত্বপূর্ণ",
                "ভাইভার জন্য কী পড়ব", "এই কোডে ভুল কোথায়", "মডুলেশন কত প্রকার"]
QUESTIONS_EN = ["what is the duty cycle of a buck converter", "explain amplitude modulation simply", "write a leave application",
                "why is my esp32 not connecting", "give me three viva questions on transformers", "summarize ohm's law",
                "how do i fix a python import error"]
MESSAGES_BN = ["নোটটা রেডি করেছ কিনা", "আমি দশ মিনিটে আসছি", "আজকে ক্লাস হবে না", "ফাইলটা পাঠিয়ে দাও", "রাতে কল দিও",
               "কালকে ল্যাবে দেখা হবে", "টাকাটা পেয়েছি"]
MESSAGES_EN = ["note ta ready korecho kina", "ami dosh minute e ashchi", "ajke class hobe na", "file ta pathiye dao",
               "call me tonight", "see you in the lab tomorrow", "did you finish the report"]


def pick(d, key, script):
    bn, en = d[key]
    return R.choice(bn if script == "bn" else en)


def q(s):
    return '"' + s + '"'


# ---------------------------------------------------------------- single commands
# each maker returns (spoken text, [commands]) for the chosen script: bn = Bangla script, ml = banglish, en = english
def mk_open_app(sc):
    a = R.choice(list(APPS))
    n = pick(APPS, a, "bn" if sc == "bn" else "en")
    t = {"bn": [f"{n} খোলো", f"{n} ওপেন করো", f"{n} টা খোলো তো", f"একটু {n} চালু করো", f"{n} খুলে দাও"],
         "ml": [f"{n} khulo", f"{n} open koro", f"{n} ta khulo to", f"ektu {n} chalu koro", f"{n} khule dao"],
         "en": [f"open {n}", f"launch {n}", f"start {n}", f"open up {n} please", f"can you open {n}"]}[sc]
    return R.choice(t), [f"OPEN_APP {a}"]


def mk_new_tab(sc):
    if R.random() < 0.3:
        t = {"bn": ["একটা নতুন ট্যাব খোলো", "নতুন ট্যাব দাও", "একটা ট্যাব খুলো"],
             "ml": ["ekta notun tab kholo", "new tab dao", "ekta tab khulo"],
             "en": ["open a new tab", "new tab", "open a tab"]}[sc]
        return R.choice(t), ["NEW_TAB"]
    s = R.choice(list(SITES))
    n = pick(SITES, s, "bn" if sc == "bn" else "en")
    t = {"bn": [f"{n} খোলো", f"নতুন ট্যাবে {n} খোলো", f"{n} এ যাও", f"{n} ওপেন করো"],
         "ml": [f"{n} khulo", f"notun tab e {n} kholo", f"{n} e jao", f"{n} open koro"],
         "en": [f"open {n}", f"go to {n}", f"open {n} in a new tab", f"take me to {n}"]}[sc]
    return R.choice(t), [f"NEW_TAB {s}"]


def mk_close_tab(sc):
    t = {"bn": ["এই ট্যাবটা বন্ধ করো", "ট্যাবটা কেটে দাও"], "ml": ["ei tab ta bondho koro", "tab ta kete dao"],
         "en": ["close this tab", "close the tab"]}[sc]
    return R.choice(t), ["CLOSE_TAB"]


def mk_search(sc):
    eng = R.choice(["youtube", "google"])
    qry = R.choice(QUERIES_BN if sc == "bn" else QUERIES_EN)
    n = pick(SITES, eng, "bn" if sc == "bn" else "en")
    t = {"bn": [f"{n} এ {qry} সার্চ করো", f"{n} এ {qry} খোঁজো", f"{qry} {n} এ সার্চ দাও"],
         "ml": [f"{n} e {qry} search koro", f"{n} e {qry} likhe search dao", f"{qry} {n} e khojo"],
         "en": [f"search {qry} on {n}", f"{n} search {qry}", f"look up {qry} on {n}"]}[sc]
    return R.choice(t), [f"SEARCH {eng} {q(qry)}"]


def mk_ask_ai(sc):
    ai = R.choice(list(AIS))
    n = pick(AIS, ai, "bn" if sc == "bn" else "en")
    qu = R.choice(QUESTIONS_BN if sc == "bn" else QUESTIONS_EN)
    t = {"bn": [f"{n} কে জিজ্ঞেস করো {qu}", f"{n} কে প্রশ্ন করো যে {qu}", f"{qu}, এটা {n} কে জিজ্ঞেস করো"],
         "ml": [f"{n} ke jiggesh koro {qu}", f"{n} ke proshno koro je {qu}", f"{qu}, eta {n} ke jiggesh koro"],
         "en": [f"ask {n} {qu}", f"ask {n} this: {qu}", f"{qu}, ask {n}"]}[sc]
    return R.choice(t), [f"ASK_AI {ai} {q(qu)}"]


def mk_whatsapp(sc):
    c = R.choice(CONTACTS)
    cn = CONTACTS_BN[c] if sc == "bn" else c
    msg = R.choice(MESSAGES_BN if sc == "bn" else MESSAGES_EN)
    t = {"bn": [f"{cn} কে মেসেজ দাও যে {msg}", f"হোয়াটসঅ্যাপে {cn} কে লিখো {msg}", f"{cn} কে জানাও {msg}"],
         "ml": [f"{cn} ke msg dao je {msg}", f"whatsapp e {cn} ke likho {msg}", f"{cn} ke janao {msg}"],
         "en": [f"message {cn} {msg}", f"send {cn} a whatsapp saying {msg}", f"tell {cn} {msg}"]}[sc]
    return R.choice(t), [f"WHATSAPP_SEND {q(c)} {q(msg)}"]


def mk_memory(sc):
    bn, ml = R.choice(MEMORIES)
    n = bn if sc == "bn" else ml
    t = {"bn": [f"{n} খোলো", f"{n} টা ওপেন করো"], "ml": [f"{n} khulo", f"{n} ta open koro"],
         "en": [f"open {n}", f"open the {n}"]}[sc]
    return R.choice(t), [f"OPEN_MEMORY {q(ml)}"]


def mk_type_memory(sc):
    bn, ml = R.choice(TYPE_MEMS)
    n = bn if sc == "bn" else ml
    t = {"bn": [f"{n} টাইপ করো", f"এখানে {n} লিখে দাও"], "ml": [f"{n} type koro", f"ekhane {n} likhe dao"],
         "en": [f"type {n}", f"type in {n}"]}[sc]
    return R.choice(t), [f"TYPE_MEMORY {q(ml)}"]


def mk_folder(sc):
    f = R.choice(list(FOLDERS))
    n = pick(FOLDERS, f, "bn" if sc == "bn" else "en")
    t = {"bn": [f"{n} খোলো", f"{n} টা ওপেন করো"], "ml": [f"{n} khulo", f"{n} ta open koro"],
         "en": [f"open {n}", f"open the {n}"]}[sc]
    return R.choice(t), [f"OPEN_FOLDER {q(f)}"]


def mk_copy(sc):
    fbn, fml = R.choice(FILES)
    a, b = R.sample(list(FOLDERS), 2)
    na, nb = pick(FOLDERS, a, "bn" if sc == "bn" else "en"), pick(FOLDERS, b, "bn" if sc == "bn" else "en")
    move = R.random() < 0.35
    fn = fbn if sc == "bn" else fml
    if sc == "bn":
        v = "সরিয়ে" if move else "কপি করে"
        t = [f"{na} থেকে {fn} {v} {nb} এ রাখো", f"{fn} টা {na} থেকে {nb} এ {'মুভ' if move else 'কপি'} করো"]
    elif sc == "ml":
        v = "move kore" if move else "copy kore"
        t = [f"{na} theke {fn} {v} {nb} e rakho", f"{fn} ta {na} theke {nb} e {'move' if move else 'copy'} koro"]
    else:
        v = "move" if move else "copy"
        t = [f"{v} the {fn} from {na} to {nb}", f"{v} {fn} from {na} into {nb}"]
    return R.choice(t), [f"{'MOVE_FILE' if move else 'COPY_FILE'} {q(fml)} {q(a)} {q(b)}"]


def mk_media(sc):
    a = R.choice(["play", "pause", "next", "previous"])
    t = {"play": ({"bn": ["গান চালাও", "গান প্লে করো"], "ml": ["gaan chalao", "gaan play koro", "song play koro"], "en": ["play music", "play a song", "resume the music"]}),
         "pause": ({"bn": ["গান থামাও", "গান বন্ধ করো"], "ml": ["gaan thamao", "gaan bondho koro"], "en": ["pause the music", "stop the song"]}),
         "next": ({"bn": ["পরের গান দাও"], "ml": ["porer gaan dao", "next song dao"], "en": ["next song", "skip this song"]}),
         "previous": ({"bn": ["আগের গানটা দাও"], "ml": ["ager gaan ta dao"], "en": ["previous song", "play the last song again"]})}[a][sc]
    return R.choice(t), [f"MEDIA {a}"]


def mk_volume(sc):
    a = R.choice(["up", "down", "mute", "set"])
    if a == "set":
        n = R.choice([20, 30, 40, 50, 60, 70, 80, 100])
        nbn = {20: "বিশ", 30: "ত্রিশ", 40: "চল্লিশ", 50: "পঞ্চাশ", 60: "ষাট", 70: "সত্তর", 80: "আশি", 100: "একশো"}[n]
        t = {"bn": [f"ভলিউম {nbn} করো", f"সাউন্ড {nbn} এ দাও"], "ml": [f"volume {n} koro", f"sound {n} e dao"],
             "en": [f"set volume to {n}", f"volume {n}"]}[sc]
        return R.choice(t), [f"VOLUME {n}"]
    t = {"up": {"bn": ["ভলিউম বাড়াও", "সাউন্ড একটু বাড়াও"], "ml": ["volume barao", "sound ektu barao"], "en": ["volume up", "turn it up"]},
         "down": {"bn": ["ভলিউম কমাও", "আওয়াজ কমাও"], "ml": ["volume komao", "awaj komao"], "en": ["volume down", "turn it down"]},
         "mute": {"bn": ["সাউন্ড মিউট করো"], "ml": ["sound mute koro", "mute koro"], "en": ["mute", "mute the sound"]}}[a][sc]
    return R.choice(t), [f"VOLUME {a}"]


def mk_dictate(sc):
    a = R.choice(["bn", "en", "stop"])
    t = {"bn": {"bn": ["টাইপ করো"], "ml": ["type koro"], "en": ["type koro"]},
         "en": {"bn": ["ডু টাইপ"], "ml": ["do type"], "en": ["do type"]},
         "stop": {"bn": ["টাইপ বন্ধ", "টাইপ করা বন্ধ করো"], "ml": ["type bondho", "type kora bondho koro"], "en": ["stop typing"]}}[a][sc]
    return R.choice(t), [f"DICTATE {a}"]


def mk_screenshot(sc):
    t = {"bn": ["একটা স্ক্রিনশট নাও", "স্ক্রিনশট নাও"], "ml": ["ekta screenshot nao", "screenshot nao"],
         "en": ["take a screenshot", "screenshot please"]}[sc]
    return R.choice(t), ["SCREENSHOT"]


SINGLE = [(mk_open_app, 6), (mk_new_tab, 6), (mk_close_tab, 2), (mk_search, 6), (mk_ask_ai, 6), (mk_whatsapp, 5),
          (mk_memory, 4), (mk_type_memory, 3), (mk_folder, 4), (mk_copy, 4), (mk_media, 4), (mk_volume, 4),
          (mk_dictate, 3), (mk_screenshot, 2)]
FNS, WTS = zip(*SINGLE)
JOIN = {"bn": [", ", " তারপর ", " এরপর ", " আর ", ", তারপর "], "ml": [", ", " tarpor ", " erpor ", " ar ", ", tarpor "],
        "en": [", ", " then ", " and then ", " and ", ", after that "]}


def mk_two_tabs(sc):
    """'chrome open koro, duita tab khulo, ektate youtube arektate deepseek ...' pattern."""
    s1, s2 = R.sample(list(SITES), 2)
    n1, n2 = pick(SITES, s1, "bn" if sc == "bn" else "en"), pick(SITES, s2, "bn" if sc == "bn" else "en")
    if sc == "bn":
        txt = f"ক্রোম খোলো, দুইটা ট্যাব খোলো, একটাতে {n1} আরেকটাতে {n2}"
    elif sc == "ml":
        txt = f"chrome open koro, duita tab khulo, ektate {n1} arektate {n2}"
    else:
        txt = f"open chrome, open two tabs, one with {n1} and the other with {n2}"
    cmds = ["OPEN_APP chrome", f"NEW_TAB {s1}", f"NEW_TAB {s2}"]
    if s1 in ("youtube", "google") and R.random() < 0.7:
        qry = R.choice(QUERIES_BN if sc == "bn" else QUERIES_EN)
        txt += {"bn": f", তারপর {n1} এ {qry} সার্চ দাও", "ml": f", erpor {n1} e {qry} likhe search dao",
                "en": f", then search {qry} on {n1}"}[sc]
        cmds.append(f"SEARCH {s1} {q(qry)}")
    return txt, cmds


NONE_BN = ["আজকে অনেক গরম পড়েছে", "আম্মু খেতে ডাকছে", "কালকে পরীক্ষা আছে", "আমি একটু পরে আসছি", "হাহা এটা তো মজার",
           "ওই ভিডিওটা দারুণ ছিল", "চা খেতে যাবি নাকি", "ভাই আজকে ক্লাস হবে না"]
NONE_ML = ["ajke onek gorom", "ammu khete dakche", "kalke porikkha ache", "ami ektu pore ashchi", "haha eta to moja",
           "oi video ta darun chilo", "cha khete jabi naki", "bhai ajke class hobe na", "chrome ta onek slow lage amar",
           "youtube e kal ekta video dekhlam"]
NONE_EN = ["it is really hot today", "i will call you later", "that movie was great", "the exam is tomorrow",
           "i used chrome yesterday", "my friend sent me a youtube link last week"]


def mk_none(sc):
    """Talk that mentions apps or sites but is NOT a request."""
    a = R.choice(list(APPS) + list(SITES))
    d = APPS if a in APPS else SITES
    n = pick(d, a, "bn" if sc == "bn" else "en")
    c = R.choice(CONTACTS)
    t = {"bn": [f"{n} টা আজকে অনেক স্লো", f"কালকে {n} এ একটা ভিডিও দেখলাম", f"আমি সবসময় {n} ব্যবহার করি", f"{n} এর নতুন আপডেট এসেছে",
                f"{CONTACTS_BN[c]} আজকে আসবে না", f"{n} নিয়ে পরে কথা বলব", f"তুমি কি {n} চেনো", f"{n} আমার ভালো লাগে না"],
         "ml": [f"{n} ta ajke onek slow", f"kalke {n} e ekta video dekhlam", f"ami shobshomoy {n} use kori", f"{n} er notun update eseche",
                f"{c} ajke ashbe na", f"{n} niye pore kotha bolbo", f"tumi ki {n} cheno", f"{n} amar bhalo lage na"],
         "en": [f"{n} is really slow today", f"i watched something on {n} yesterday", f"i always use {n}", f"{n} got a new update",
                f"{c} is not coming today", f"we can talk about {n} later", f"do you know {n}", f"i do not like {n}"]}[sc]
    return R.choice(t), ["NONE"]


def example():
    sc = R.choices(["bn", "ml", "en"], weights=[4, 4, 3])[0]
    r = R.random()
    if r < 0.02:
        return R.choice({"bn": NONE_BN, "ml": NONE_ML, "en": NONE_EN}[sc]), ["NONE"]
    if r < 0.08:
        return mk_none(sc)
    if r < 0.18:
        return mk_two_tabs(sc)
    k = R.choices([1, 2, 3, 4], weights=[50, 30, 14, 6])[0]
    parts, cmds = [], []
    for _ in range(k):
        t, c = R.choices(FNS, weights=WTS)[0](sc if R.random() > 0.1 else R.choice(["bn", "ml", "en"]))
        parts.append(t)
        cmds += c
    txt = parts[0]
    for p in parts[1:]:
        txt += R.choice(JOIN[sc]) + p
    if R.random() < 0.15:
        txt = R.choice({"bn": ["জার্ভিস, ", "এই জার্ভিস, "], "ml": ["jarvis, ", "ei jarvis "], "en": ["jarvis, ", "hey jarvis, "]}[sc]) + txt
    if R.random() < 0.3:
        txt = txt.lower() if sc != "bn" else txt
    return txt, cmds


if __name__ == "__main__":
    n_train, n_test = 24000, 1200
    seen, rows = set(), []
    while len(rows) < n_train + n_test:
        t, c = example()
        if t in seen:
            continue
        seen.add(t)
        rows.append({"input": " ".join(t.split()), "output": "\n".join(c)})
    R.shuffle(rows)
    for name, part in (("train", rows[n_test:]), ("test", rows[:n_test])):
        with open(f"{name}.jsonl", "w", encoding="utf-8") as f:
            for r in part:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("train", n_train, "test", n_test)
