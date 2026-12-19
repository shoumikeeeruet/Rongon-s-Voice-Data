"""Imports the model ZIPs downloaded from Kaggle into the app's data folder."""
import logging
import shutil
import zipfile
from pathlib import Path

from .config import LLM_DIR, VOICE_DIR

log = logging.getLogger("models")


def import_zip(path, progress=None):
    """Takes rongon_voice_models.zip and/or jarvis_cmd_models.zip. Returns a list of what was added."""
    added = []
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        total = len(names)
        for i, n in enumerate(names):
            if progress and i % 20 == 0:
                progress(int(i * 100 / max(total, 1)))
            p = Path(n)
            if n.endswith("/") or p.suffix == ".ckpt":
                continue
            # voice: *.onnx + *.onnx.json at any depth, not inside the LLM folders
            if p.suffix in (".onnx", ".json") and "rongon" in p.name and "jarvis-cmd" not in n:
                dest = VOICE_DIR / p.name
            else:
                parts = p.parts
                hit = next((k for k, part in enumerate(parts) if part.startswith("jarvis-cmd-ov-")), None)
                if hit is not None:
                    dest = LLM_DIR.joinpath(*parts[hit:])
                elif p.name == "jarvis_prompt.json":
                    dest = LLM_DIR / p.name
                elif p.name == "eval_report.json":
                    dest = LLM_DIR / p.name
                else:
                    continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            top = dest.parts[len(LLM_DIR.parts)] if LLM_DIR in dest.parents else dest.name
            if top not in added:
                added.append(top)
    if progress:
        progress(100)
    log.info("imported from %s: %s", path, added)
    return added


def status():
    voices = sorted(f.name for f in VOICE_DIR.glob("*.onnx"))
    llms = sorted(d.name for d in LLM_DIR.glob("jarvis-cmd-ov-*") if (d / "openvino_model.xml").exists())
    return voices, llms
