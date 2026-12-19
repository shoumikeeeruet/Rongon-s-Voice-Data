# Rongon's Voice Data — Voice Dataset Recorder

Android app for recording a personal Bangla + English voice dataset, used to train a TTS model that speaks in your own voice and accent.

## Features
- 10 built-in folders (5 Bangla, 5 English), 1,064 labeled sentences (Round 1)
- Record ➜ Stop ➜ Play / **Save** / **Record again**
- Sentence list per folder with status (✅ recorded, ⏳ not yet, ⏭ skipped), search, and re-record of any sentence
- Old recording is kept until the new take is saved
- Live mic level, timer, warnings (too short, too long, clipping, too quiet, background noise)
- Phone voice filters (noise suppression, auto gain, echo cancel) turned off for clean audio
- 44.1 kHz, 16-bit, mono WAV
- Resume where you stopped, skip hard sentences
- **Import sentence pack** for later rounds (new folders without rebuilding the app)
- **Export** a folder or everything as a ZIP

## Export format
```
wavs/bn_0001.wav ...
metadata.csv        bn_0001|sentence text      (LJSpeech / Piper format)
metadata_full.tsv   label, folder, text
skipped.txt
```

## Sentence pack format (for Import)
UTF-8 text file, one sentence per line, separated by TAB:
```
bn_0530	11 - Bangla 6	sentence text here
```
Lines starting with `#` are ignored. A pack with an existing label replaces that sentence.

## Build
GitHub Actions builds the APK on every push to `main`. Download it from **Releases**.
The repo includes a fixed debug signing key, so new builds install over old ones without losing recordings.

## Recording tips
- Quiet room, fans and AC off if possible
- Same phone, same distance (15–20 cm) every time
- Calm, natural voice; real tone for questions and exclamations
- Export regularly as a backup (uninstalling the app deletes the recordings)

---

# Rongon's Personal Assistant (Windows) — `desktop/`

Tray app: press **Ctrl+Alt+J**, speak a command (Bangla / Banglish / English). Whisper turns speech into text, the fine-tuned
command LLM (OpenVINO, NPU/GPU/CPU) turns it into commands (`training/llm/COMMANDS.md`), and the app carries them out.
**Ctrl+Alt+D** (or saying "type koro" / "do type") starts dictation. Replies use the Piper voice trained in `training/`.

- Data lives in `%LOCALAPPDATA%\RongonsPersonalAssistant` (settings, memory, models), so installing a new version updates in place.
- Build: push to `main` → GitHub Actions builds `RongonsPersonalAssistant-Setup-vX.Y.Z.exe` and publishes it under Releases (`app-vX.Y.Z`).
- Version: `desktop/rpa/__init__.py` (`VERSION`, `WHATS_NEW`). Semantic versioning starting at 1.1.0.
