"""Command LLM (fine-tuned Qwen 0.5B, OpenVINO). Turns a sentence into command lines."""
import json
import logging
import re
import time

from .config import LLM_DIR

log = logging.getLogger("llm")

SYSTEM = ("You are Jarvis's command parser. Convert the user's spoken request (Bangla, Banglish or English) "
          "into commands, one per line. If it is not a request, reply NONE.")

# Exact phrases that skip the LLM entirely (instant)
QUICK = {
    "type koro": "DICTATE bn", "টাইপ করো": "DICTATE bn", "do type": "DICTATE en", "ডু টাইপ": "DICTATE en",
    "stop typing": "DICTATE stop", "type bondho": "DICTATE stop", "টাইপ বন্ধ": "DICTATE stop",
    "gaan chalao": "MEDIA play", "গান চালাও": "MEDIA play", "gaan thamao": "MEDIA pause", "গান থামাও": "MEDIA pause",
    "volume barao": "VOLUME up", "ভলিউম বাড়াও": "VOLUME up", "volume komao": "VOLUME down", "ভলিউম কমাও": "VOLUME down",
    "screenshot nao": "SCREENSHOT", "স্ক্রিনশট নাও": "SCREENSHOT",
}


def _clean(text):
    return re.sub(r"[।.!?,]+$", "", text.strip().lower()).strip()


def model_dir(variant):
    return LLM_DIR / f"jarvis-cmd-ov-{variant}"


class CommandLLM:
    def __init__(self, variant="int4", device="AUTO"):
        self.variant, self.device = variant, device
        self.pipe = None
        self.used_device = None

    def available(self):
        return (model_dir(self.variant) / "openvino_model.xml").exists() or \
            (model_dir("int8") / "openvino_model.xml").exists()

    def load(self):
        import openvino_genai as ov
        path = model_dir(self.variant)
        if not (path / "openvino_model.xml").exists():
            path = model_dir("int8" if self.variant == "int4" else "int4")
        prompt_file = path.parent / "jarvis_prompt.json"
        global SYSTEM
        if prompt_file.exists():
            SYSTEM = json.loads(prompt_file.read_text(encoding="utf-8")).get("system_prompt", SYSTEM)
        order = [self.device] if self.device != "AUTO" else ["NPU", "GPU", "CPU"]
        if "CPU" not in order:
            order.append("CPU")
        last = None
        for dev in order:
            try:
                t = time.time()
                self.pipe = ov.LLMPipeline(str(path), dev)
                self.used_device = dev
                log.info("LLM loaded on %s in %.1fs from %s", dev, time.time() - t, path)
                return dev
            except Exception as e:  # NPU/GPU drivers missing etc.
                last = e
                log.warning("LLM could not load on %s: %s", dev, e)
        raise RuntimeError(f"LLM failed to load: {last}")

    def parse(self, text):
        quick = QUICK.get(_clean(text))
        if quick:
            return quick
        if self.pipe is None:
            self.load()
        import openvino_genai as ov
        prompt = (f"<|im_start|>system\n{SYSTEM}<|im_end|>\n<|im_start|>user\n{text}<|im_end|>\n"
                  f"<|im_start|>assistant\n")
        cfg = ov.GenerationConfig()
        cfg.max_new_tokens = 128
        cfg.do_sample = False
        try:
            cfg.apply_chat_template = False  # prompt above is already in chat format
        except Exception:
            pass
        t = time.time()
        out = str(self.pipe.generate(prompt, cfg)).strip()
        log.info("LLM %.0f ms: %r -> %r", (time.time() - t) * 1000, text, out)
        return out.split("<|im_end|>")[0].strip()
