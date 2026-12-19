APP_NAME = "Rongon's Personal Assistant"
APP_ID = "RongonsPersonalAssistant"
VERSION = "1.1.1"

WHATS_NEW = {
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
