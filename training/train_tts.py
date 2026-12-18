"""
Rongon's voice: Piper (VITS) fine-tune on Kaggle.

Usage in a Kaggle notebook cell (GPU + Internet ON):
    !wget -q -O train_tts.py https://raw.githubusercontent.com/shoumikeeeruet/Rongon-s-Voice-Data/main/training/train_tts.py
    !SMOKE=1 python train_tts.py          # quick test (2 epochs)
    !EPOCHS=1000 python train_tts.py      # real training

Env options:
    LANGS    "bn,en"  languages to train, in order
    EPOCHS   max epochs per language (learning-rate anneal is planned for this)
    MAXTIME  safety stop per language, DD:HH:MM:SS (default 00:05:15:00)
    SMOKE    1 = 2 epochs, quick end-to-end check
"""
import glob
import os
import shutil
import subprocess
import sys
import time

W = "/kaggle/working"
OUT = os.path.join(W, "out")
REPO = "/tmp/piper1-gpl"
LANGS = os.environ.get("LANGS", "bn,en").split(",")
SMOKE = os.environ.get("SMOKE", "0") == "1"
EPOCHS = int(os.environ.get("SMOKE_EPOCHS", "2")) if SMOKE else int(os.environ.get("EPOCHS", "500"))
DEVICES = os.environ.get("DEVICES", "1")  # multi-GPU (DDP) breaks piper data setup
VAL_EVERY = "1" if SMOKE else os.environ.get("VAL_EVERY", "10")
MAXTIME = "00:00:20:00" if SMOKE else os.environ.get("MAXTIME", "00:05:15:00")
ESPEAK = {"bn": "bn", "en": "en-us"}
NAMES = {"bn": "bn_BD-rongon-medium", "en": "en_US-rongon-medium"}
SAMPLES = {
    "bn": [
        "হ্যালো বস, আমি প্রস্তুত।",
        "ক্রোম খুলছি, একটু অপেক্ষা করুন।",
        "তুমি কি আজকে নাস্তা করেছ?",
        "বাহ, কাজটা তো দারুণ হয়েছে!",
        "আজকে আকাশে অনেক মেঘ জমেছে, মনে হচ্ছে বৃষ্টি হবে।",
    ],
    "en": [
        "Hello Boss, I am ready.",
        "Opening Chrome, please wait a moment.",
        "Did you finish the lab report today?",
        "Wow, that worked perfectly!",
        "The weather looks cloudy, it might rain this evening.",
    ],
}
LOG = os.path.join(W, "train_log.txt")


def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(cmd, cwd=None, check=True):
    log("$ " + (cmd if isinstance(cmd, str) else " ".join(cmd)))
    p = subprocess.Popen(cmd, cwd=cwd, shell=isinstance(cmd, str), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, bufsize=1)
    tail = []
    with open(LOG, "a", encoding="utf-8") as f:
        for line in p.stdout:
            sys.stdout.write(line)
            f.write(line)
            tail = (tail + [line])[-40:]
    p.wait()
    if check and p.returncode != 0:
        raise SystemExit(f"FAILED ({p.returncode}): {cmd}\n" + "".join(tail))
    return p.returncode


def setup():
    run("nvidia-smi || true", check=False)
    run("apt-get -qq update && apt-get -qq install -y build-essential cmake ninja-build > /dev/null")
    if not os.path.isdir(REPO):
        run(f"git clone -q --depth 1 https://github.com/OHF-voice/piper1-gpl.git {REPO}")
    run(f"{sys.executable} -m pip install -q -e '.[train]'", cwd=REPO)
    run("./build_monotonic_align.sh", cwd=REPO)
    run(f"{sys.executable} setup.py build_ext --inplace", cwd=REPO)
    run(f"{sys.executable} -c \"import torch;print('torch',torch.__version__,'cuda',torch.cuda.is_available())\"")


def base_checkpoint():
    dst = "/tmp/base_lessac_medium.ckpt"
    if os.path.exists(dst):
        return dst
    from huggingface_hub import hf_hub_download, list_repo_files
    files = [f for f in list_repo_files("rhasspy/piper-checkpoints", repo_type="dataset")
             if f.startswith("en/en_US/lessac/medium/") and f.endswith(".ckpt")]
    log("base checkpoint candidates: " + ", ".join(files))
    path = hf_hub_download("rhasspy/piper-checkpoints", files[0], repo_type="dataset")
    shutil.copy(path, dst)
    return dst


def find_dataset():
    hits = glob.glob("/kaggle/input/**/metadata_bn.csv", recursive=True)
    if not hits:
        raise SystemExit("Dataset not found. Add the 'voice-data' dataset to this notebook.")
    d = os.path.dirname(hits[0])
    log(f"dataset: {d}  wavs: {len(glob.glob(os.path.join(d, 'wavs', '*.wav')))}")
    return d


def make_csv(ds, lang):
    os.makedirs(os.path.join(W, "data"), exist_ok=True)
    out = os.path.join(W, "data", f"{lang}.csv")
    n = 0
    with open(os.path.join(ds, f"metadata_{lang}.csv"), encoding="utf-8") as fin, \
            open(out, "w", encoding="utf-8") as fout:
        for line in fin:
            line = line.strip()
            if "|" not in line:
                continue
            lab, txt = line.split("|", 1)
            if os.path.exists(os.path.join(ds, "wavs", lab + ".wav")):
                fout.write(f"{lab}.wav|{txt}\n")
                n += 1
    log(f"{lang}: {n} clips")
    return out


def train(ds, lang, ckpt):
    root = os.path.join("/tmp/runs", lang)  # big checkpoints stay out of /kaggle/working
    cfg = os.path.join(OUT, NAMES[lang] + ".onnx.json")
    os.makedirs(OUT, exist_ok=True)
    run([sys.executable, "-m", "piper_tts.train", "fit",
         "--data.voice_name", f"rongon_{lang}",
         "--data.csv_path", make_csv(ds, lang),
         "--data.audio_dir", os.path.join(ds, "wavs"),
         "--model.sample_rate", "22050",
         "--data.espeak_voice", ESPEAK[lang],
         "--data.cache_dir", f"/tmp/cache_{lang}",
         "--data.config_path", cfg,
         "--data.batch_size", "32",
         "--model.warmstart_ckpt", ckpt,
         "--trainer.max_epochs", str(EPOCHS),
         "--trainer.max_time", MAXTIME,
         "--trainer.default_root_dir", root,
         "--data.num_workers", "3",
         "--model.mos_metric", os.environ.get("MOS", "utmos" if SMOKE else "none"),
         "--trainer.check_val_every_n_epoch", VAL_EVERY,
         "--trainer.accelerator", "gpu",
         "--trainer.devices", DEVICES]
        + (["--trainer.strategy", "ddp_find_unused_parameters_true"] if DEVICES != "1" else []), cwd=REPO)
    lasts = sorted(glob.glob(os.path.join(root, "**", "last.ckpt"), recursive=True), key=os.path.getmtime)
    if not lasts:
        raise SystemExit(f"No checkpoint found for {lang}")
    return lasts[-1], cfg


def export_and_sample(lang, ckpt, cfg):
    onnx = os.path.join(OUT, NAMES[lang] + ".onnx")
    run([sys.executable, "-m", "piper_tts.train.export_onnx", "--checkpoint", ckpt, "--output-file", onnx], cwd=REPO)
    shutil.copy(ckpt, os.path.join(OUT, f"{NAMES[lang]}-last.ckpt"))
    sdir = os.path.join(OUT, "samples")
    os.makedirs(sdir, exist_ok=True)
    for i, text in enumerate(SAMPLES[lang], 1):
        tf = f"/tmp/s_{lang}_{i}.txt"
        open(tf, "w", encoding="utf-8").write(text + "\n")
        run([sys.executable, "-m", "piper_tts", "-m", onnx, "-c", cfg, "-i", tf,
             "-f", os.path.join(sdir, f"{lang}_{i}.wav")], cwd=REPO, check=False)


def main():
    t0 = time.time()
    log(f"start: langs={LANGS} devices={DEVICES} epochs={EPOCHS} maxtime={MAXTIME} smoke={SMOKE}")
    setup()
    ds = find_dataset()
    ckpt = base_checkpoint()
    for lang in LANGS:
        t = time.time()
        last, cfg = train(ds, lang, ckpt)
        export_and_sample(lang, last, cfg)
        log(f"{lang} done in {(time.time() - t) / 60:.1f} min")
    shutil.make_archive(os.path.join(W, "rongon_voice_models"), "zip", OUT)
    log(f"ALL DONE in {(time.time() - t0) / 60:.1f} min. Download /kaggle/working/rongon_voice_models.zip")


if __name__ == "__main__":
    main()
