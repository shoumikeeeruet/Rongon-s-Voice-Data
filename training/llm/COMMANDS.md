# Jarvis command list (v1)

The command LLM turns speech into these lines, one per action, in order.

| Command | Example |
|---|---|
| `OPEN_APP <app>` | `OPEN_APP chrome` |
| `NEW_TAB [site]` | `NEW_TAB youtube` / `NEW_TAB` |
| `CLOSE_TAB` | |
| `SEARCH <youtube\|google> "<query>"` | `SEARCH youtube "lofi study music"` |
| `ASK_AI <claude\|gemini\|chatgpt\|deepseek> "<question>"` | |
| `WHATSAPP_SEND "<contact>" "<message>"` | needs confirmation |
| `OPEN_MEMORY "<name>"` | saved link / file |
| `TYPE_MEMORY "<name>"` | saved text |
| `OPEN_FOLDER "<folder>"` | |
| `COPY_FILE "<file>" "<from>" "<to>"` | |
| `MOVE_FILE "<file>" "<from>" "<to>"` | needs confirmation |
| `MEDIA <play\|pause\|next\|previous>` | |
| `VOLUME <up\|down\|mute\|0-100>` | |
| `DICTATE <bn\|en\|stop>` | |
| `SCREENSHOT` | |
| `NONE` | not a request |

Apps: chrome, whatsapp, claude, word, excel, powerpoint, vscode, explorer, calculator, notepad, matlab, telegram, settings, spotify.
Sites: youtube, facebook, gmail, deepseek, gemini, chatgpt, claude, github, drive, kaggle, google, linkedin.

Data: `make_data.py` (24,000 train / 1,200 test). Training: `train_llm.py` on Kaggle.
