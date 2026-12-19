APP_NAME = "Rongon's Personal Assistant"
APP_ID = "RongonsPersonalAssistant"
VERSION = "1.5.0"

WHATS_NEW = {
    "1.5.0": [
        "Jervis: the new screen agent (ideas from the open-source Mikuda project, MIT)",
        "Jervis pauses the moment you touch the mouse or keyboard; Esc twice stops it",
        "Jervis's risky steps (send, delete, install, pay) need a real click on Yes on the PC",
        "Website-only tasks run in Jervis's own background Chrome window: your mouse and keyboard stay free",
        "Clicks use positions as fractions of the screen, so they land right on any screen size",
        "Say 'stop' to stop Jervis or Jarvis talking; 'Jarvis, …' during a task changes the task",
        "Follow-ups: talk again within 8 s after Jarvis answers, no 'Jarvis' needed",
        "Update the Chrome extension: chrome://extensions → Jarvis Bridge → reload (↻)",
    ],
    "1.4.0": [
        "Always listening: turn on 👂 in the phone app, then just say \"Jarvis …\" (the phone mic stays on, also with the screen off)",
        "\"Jarvis\" is checked offline on the PC (small model, downloaded once); nothing goes to Gemini before you say it",
        "Saying \"Jarvis\" during a screen task stops it",
        "Reply pop-up above the tray that updates: শুনছি… → একটু অপেক্ষা করো… → ক্রোম খুলছি → হয়ে গেছে ✓",
        "Jarvis answers in the language you used (Bangla or English)",
        "Settings: choose replies by pop-up, voice or both",
    ],
    "1.3.0": [
        "Screen mode: if no fixed command fits, Jarvis looks at the screen and clicks/types step by step (speaks each step)",
        "Asks before sending, deleting/moving, installing/settings and paying; never types passwords or card numbers",
        "Stops after 15 steps to ask you; Stop anytime with Ctrl+Alt+X, the tray menu or the phone",
        "Chrome extension 'Jarvis Bridge': songs auto-play on YouTube, questions are typed and sent in Gemini/ChatGPT/Claude/DeepSeek, background tabs",
        "PowerShell for system jobs: read-only commands run at once, others ask first; Gemini reads you the result",
        "New commands: PLAY_SONG, OPEN_URL, SCREEN_TASK, RUN_PS",
    ],
    "1.2.0": [
        "Jarvis's brain is now a Gemini chat (free API key) — the local command model is removed",
        "Your voice goes straight to Gemini: much better Bangla, Whisper removed, far less RAM",
        "Gemini tab: API key (saved encrypted), model choice, test button, your own extra rules",
        "Chat tab: one Gemini chat stays open; make new chats, switch, rename, delete",
        "New commands: SAY (Jarvis answers questions) and TYPE_TEXT",
        "Dictation and yes/no answers also use Gemini",
        "Models tab: button to delete the old model files (frees disk space)",
    ],
    "1.1.3": [
        "Phone: Jarvis's replies can play on the phone speaker (PC / Phone / Both)",
        "Phone: lock, sleep, shut down (with cancel), volume slider, play/pause, PC screenshot",
        "Phone: share links, text and files to the PC; clipboard both ways (files go to Downloads\\Rongon's Remote)",
        "Phone: live CPU / GPU / NPU / RAM use",
        "Phone: edit Memory from the phone",
    ],
    "1.1.2": [
        "Phone tab: pair the 'Rongon's Remote' phone app with a 6-digit code",
        "Talk to Jarvis from your phone's mic (voice goes only to Jarvis, not to Windows)",
        "Type on the PC by voice from the phone (Bangla or English)",
        "The Chat is shown live on the phone too; answer Jarvis's yes/no questions from the phone",
    ],
    "1.1.1": [
        "New Chat tab: see everything you say to Jarvis and what Jarvis says and does (saved, kept after updates)",
        "Type a command in the Chat tab to test Jarvis without the microphone",
        "Speech fix: no more 40+ second waits or empty results (one decode, quiet mic boosted, Bangla/English only)",
        "Command model tries int8 on the NPU first, then the GPU; skips a failed NPU on the next start",
        "Re-importing a model ZIP while Jarvis is running now works (model is unloaded first)",
        "Timings for hearing and understanding shown in the chat",
    ],
    "1.1.0": [
        "First release",
        "Jarvis voice commands with a hotkey (Bangla, Banglish, English)",
        "Command LLM runs on your PC with OpenVINO (NPU / GPU / CPU)",
        "Dictation: 'type koro' (Bangla) and 'do type' (English)",
        "Replies in your own trained voice (Piper)",
        "Memory: saved links, folders, texts and contacts",
        "Resource overlay when the app uses more than your limits",
    ],
}
