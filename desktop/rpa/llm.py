"""Command LLM (fine-tuned Qwen 0.5B, OpenVINO). Turns a sentence into command lines."""
import json
import logging
import re
import time

from . import VERSION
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
    def __init__(self, variant="int4", device="AUTO", settings=None):
        self.variant, self.device, self.s = variant, device, settings
        self.pipe = None
        self.used_device = None
        self.used_variant = None

    def available(self):
        return (model_dir(self.variant) / "openvino_model.xml").exists() or \
            (model_dir("int8") / "openvino_model.xml").exists()

    def unload(self):
        """Free the model so its files can be replaced (Windows locks files that are in use)."""
        self.pipe = None
        self.used_device = None
        import gc
        gc.collect()
        time.sleep(0.5)

    def _plan(self):
        """(device, variant) pairs to try, best first. The NPU likes int8 (int4 failed to compile in v1.1.0)."""
        have = [v for v in ("int8", "int4") if (model_dir(v) / "openvino_model.xml").exists()]
        pref = [self.variant] + [v for v in have if v != self.variant]
        pref = [v for v in pref if v in have]
        npu_order = [v for v in ("int8", "int4") if v in have]
        if self.device != "AUTO":
            order = [self.device] + (["CPU"] if self.device != "CPU" else [])
            return [(d, v) for d in order for v in (npu_order if d == "NPU" else pref)]
        plan = []
        skip_npu = self.s is not None and self.s.get("llm_npu_failed") == VERSION
        if not skip_npu:
            plan += [("NPU", v) for v in npu_order]
        plan += [("GPU", pref[0]), ("CPU", pref[0])]
        return plan

    def load(self):
        import openvino_genai as ov
        global SYSTEM
        prompt_file = LLM_DIR / "jarvis_prompt.json"
        if prompt_file.exists():
            SYSTEM = json.loads(prompt_file.read_text(encoding="utf-8")).get("system_prompt", SYSTEM)
        cache = LLM_DIR / "cache"
        cache.mkdir(exist_ok=True)
        last, npu_tried, npu_ok = None, False, False
        for dev, variant in self._plan():
            path = model_dir(variant)
            props = {"CACHE_DIR": str(cache)}
            if dev == "NPU":
                npu_tried = True
                props.update({"MAX_PROMPT_LEN": 384, "MIN_RESPONSE_LEN": 128})
            try:
                t = time.time()
                try:
                    self.pipe = ov.LLMPipeline(str(path), dev, **props)
                except TypeError:
                    self.pipe = ov.LLMPipeline(str(path), dev)
                self.used_device, self.used_variant = dev, variant
                if dev == "NPU":
                    npu_ok = True
                log.info("LLM loaded on %s (%s) in %.1fs", dev, variant, time.time() - t)
                break
            except Exception as e:
                last = e
                log.warning("LLM could not load on %s (%s): %s", dev, variant, str(e).splitlines()[-1][:300])
        if self.s is not None and npu_tried and not npu_ok and self.device == "AUTO":
            self.s.set("llm_npu_failed", VERSION)  # skip the slow NPU try next start (until the next update)
        if self.pipe is None:
            raise RuntimeError(f"LLM failed to load: {last}")
        try:  # warm-up so the first real command is fast
            t = time.time()
            self.parse("chrome khulo", warm=True)
            log.info("LLM warm-up %.0f ms", (time.time() - t) * 1000)
        except Exception:
            log.debug("warm-up failed", exc_info=True)
        return f"{self.used_device} ({self.used_variant})"

    def parse(self, text, warm=False):
        quick = None if warm else QUICK.get(_clean(text))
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
