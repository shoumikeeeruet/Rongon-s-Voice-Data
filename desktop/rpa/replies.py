"""What Jarvis says, in Bangla or English, in apni / tumi / tui style. {t} = user's title (Boss)."""

BN = {
    "hello": {"apni": "হ্যালো {t}, আমি প্রস্তুত।", "tumi": "হ্যালো {t}, আমি রেডি।", "tui": "হ্যালো {t}, আমি রেডি রে।"},
    "listening": {"apni": "বলুন {t}।", "tumi": "বলো {t}।", "tui": "বল {t}।"},
    "not_understood": {"apni": "দুঃখিত, বুঝতে পারিনি। আবার বলবেন?", "tumi": "বুঝিনি, আবার বলো তো।", "tui": "বুঝলাম না, আবার বল।"},
    "done": {"apni": "কাজটা হয়ে গেছে।", "tumi": "হয়ে গেছে।", "tui": "হয়ে গেছে রে।"},
    "no_models": {"apni": "জেমিনি কি এখনো দেওয়া হয়নি, জেমিনি ট্যাবে কি দিন।", "tumi": "জেমিনি কি এখনো দেওয়া হয়নি, জেমিনি ট্যাবে কি দাও।", "tui": "জেমিনি কি দেওয়া হয়নি, জেমিনি ট্যাবে দে।"},
    "confirm": {"apni": "{q} করবো?", "tumi": "{q} করবো?", "tui": "{q} করবো?"},
    "cancelled": {"apni": "বাতিল করা হয়েছে।", "tumi": "বাতিল করলাম।", "tui": "বাদ দিলাম।"},
    "typing_bn": {"apni": "বাংলায় টাইপ করছি, বলুন।", "tumi": "বাংলায় টাইপ করছি, বলো।", "tui": "বাংলায় টাইপ করছি, বল।"},
    "typing_en": {"apni": "ইংরেজিতে টাইপ করছি, বলুন।", "tumi": "ইংরেজিতে টাইপ করছি, বলো।", "tui": "ইংরেজিতে টাইপ করছি, বল।"},
    "typing_stop": {"apni": "টাইপ করা বন্ধ করলাম।", "tumi": "টাইপ বন্ধ।", "tui": "টাইপ বন্ধ।"},
    "not_found": {"apni": "{q} খুঁজে পাইনি।", "tumi": "{q} খুঁজে পাইনি।", "tui": "{q} পাইনি রে।"},
}
BN.update({
    "s_listening": {k: "শুনছি…" for k in ("apni", "tumi", "tui")},
    "s_thinking": {"apni": "একটু অপেক্ষা করুন…", "tumi": "একটু অপেক্ষা করো…", "tui": "একটু দাঁড়া…"},
    "s_working": {k: "করছি…" for k in ("apni", "tumi", "tui")},
    "s_done": {k: "হয়ে গেছে ✓" for k in ("apni", "tumi", "tui")},
    "s_paused": {k: "থেমে আছি — তুমি মাউস/কিবোর্ড ধরেছ" for k in ("apni", "tumi", "tui")},
    "s_stopped": {k: "থামিয়ে দিয়েছি ⏹" for k in ("apni", "tumi", "tui")},
})
EN = {
    "hello": {"apni": "Hello {t}, I am ready.", "tumi": "Hello {t}, I'm ready.", "tui": "Hey {t}, ready!"},
    "listening": {"apni": "Yes {t}?", "tumi": "Yes {t}?", "tui": "Yeah?"},
    "not_understood": {"apni": "Sorry, I did not understand. Could you say that again?", "tumi": "Sorry, say that again?",
                       "tui": "Didn't get that, again?"},
    "done": {"apni": "Done.", "tumi": "Done.", "tui": "Done!"},
    "no_models": {"apni": "Please add your Gemini key in the Gemini tab.", "tumi": "Add your Gemini key in the Gemini tab.",
                  "tui": "No Gemini key yet, add it in the Gemini tab."},
    "confirm": {"apni": "Shall I {q}?", "tumi": "Should I {q}?", "tui": "{q}?"},
    "cancelled": {"apni": "Cancelled.", "tumi": "Cancelled.", "tui": "Okay, skipped."},
    "typing_bn": {"apni": "Typing in Bangla.", "tumi": "Typing in Bangla.", "tui": "Bangla typing on."},
    "typing_en": {"apni": "Typing in English.", "tumi": "Typing in English.", "tui": "English typing on."},
    "typing_stop": {"apni": "Typing stopped.", "tumi": "Typing stopped.", "tui": "Typing off."},
    "not_found": {"apni": "I could not find {q}.", "tumi": "Couldn't find {q}.", "tui": "{q} not found."},
}


def reply(key, settings, lang=None, **kw):
    table = BN if (lang or settings.get("reply_language")) == "bn" else EN
    style = settings.get("jarvis_style") or "tumi"
    return table.get(key, {}).get(style, "").format(t=settings.get("user_title") or "Boss", **kw)


EN.update({
    "s_listening": {k: "Listening…" for k in ("apni", "tumi", "tui")},
    "s_thinking": {k: "One moment…" for k in ("apni", "tumi", "tui")},
    "s_working": {k: "On it…" for k in ("apni", "tumi", "tui")},
    "s_done": {k: "Done ✓" for k in ("apni", "tumi", "tui")},
    "s_paused": {k: "Paused — you used the mouse/keyboard" for k in ("apni", "tumi", "tui")},
    "s_stopped": {k: "Stopped ⏹" for k in ("apni", "tumi", "tui")},
})
