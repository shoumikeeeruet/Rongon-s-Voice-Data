"""
Jarvis command LLM: LoRA fine-tune of a small Qwen model on Kaggle (GPU + Internet ON).

    import urllib.request, runpy
    urllib.request.urlretrieve('https://raw.githubusercontent.com/shoumikeeeruet/Rongon-s-Voice-Data/main/training/llm/train_llm.py', 'train_llm.py')
    runpy.run_path('train_llm.py', run_name='__main__')

Env: BASE (default Qwen/Qwen2.5-0.5B-Instruct), EPOCHS (2), SMOKE=1 for a 2-minute check.
Output: /kaggle/working/out/  (merged model, OpenVINO int8 + int4 exports, eval report)
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

W = "/kaggle/working"
OUT = os.path.join(W, "out")
RAW = "https://raw.githubusercontent.com/shoumikeeeruet/Rongon-s-Voice-Data/{ref}/training/llm/{name}"
REF = os.environ.get("REF", "main")
BASE = os.environ.get("BASE", "Qwen/Qwen2.5-0.5B-Instruct")
SMOKE = os.environ.get("SMOKE", "0") == "1"
EPOCHS = float(os.environ.get("EPOCHS", "2"))
SYSTEM = ("You are Jarvis's command parser. Convert the user's spoken request (Bangla, Banglish or English) "
          "into commands, one per line. If it is not a request, reply NONE.")
LOG = os.path.join(W, "llm_log.txt")


def log(m):
    line = time.strftime("%H:%M:%S ") + str(m)
    print(line, flush=True)
    open(LOG, "a", encoding="utf-8").write(line + "\n")


def sh(cmd, check=True):
    log("$ " + cmd)
    r = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    open(LOG, "a", encoding="utf-8").write(r.stdout)
    print(r.stdout[-3000:], flush=True)
    if check and r.returncode:
        raise SystemExit(f"FAILED: {cmd}")
    return r.returncode


def load(name):
    p = os.path.join(W, name)
    urllib.request.urlretrieve(RAW.format(ref=REF, name=name), p)
    rows = [json.loads(l) for l in open(p, encoding="utf-8")]
    return rows[:400] if SMOKE and name == "train.jsonl" else rows[:200] if SMOKE else rows


def main():
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    os.environ["CUDA_VISIBLE_DEVICES"] = "0"  # one GPU: DataParallel gathers full-vocab logits and runs out of memory
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    # Kaggle ships an old torchao that newer peft refuses to import alongside; it is not needed here.
    sh(f"{sys.executable} -m pip uninstall -y -q torchao", check=False)
    sh(f"{sys.executable} -m pip install -q -U peft accelerate")
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import (AutoModelForCausalLM, AutoTokenizer, DataCollatorForSeq2Seq, Trainer,
                              TrainingArguments)

    log(f"base={BASE} epochs={EPOCHS} smoke={SMOKE} cuda={torch.cuda.is_available()}")
    train, test = load("train.jsonl"), load("test.jsonl")
    log(f"train {len(train)}  test {len(test)}")

    tok = AutoTokenizer.from_pretrained(BASE)
    tok.padding_side = "right"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    def prompt(text):
        return tok.apply_chat_template([{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
                                       tokenize=False, add_generation_prompt=True)

    def encode(r):
        p = tok(prompt(r["input"]), add_special_tokens=False)["input_ids"]
        a = tok(r["output"] + tok.eos_token, add_special_tokens=False)["input_ids"]
        ids = (p + a)[:256]
        return {"input_ids": ids, "attention_mask": [1] * len(ids), "labels": ([-100] * len(p) + a)[:256]}

    ds_train = [encode(r) for r in train]
    log(f"max tokens {max(len(x['input_ids']) for x in ds_train)}")

    model = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.float32).cuda()
    model = get_peft_model(model, LoraConfig(r=32, lora_alpha=64, lora_dropout=0.05, task_type="CAUSAL_LM",
                                             target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                                                             "gate_proj", "up_proj", "down_proj"]))
    model.print_trainable_parameters()

    args = TrainingArguments(
        output_dir="/tmp/llm_ckpt", num_train_epochs=EPOCHS, per_device_train_batch_size=8,
        gradient_accumulation_steps=4, learning_rate=2e-4, lr_scheduler_type="cosine", warmup_steps=30,
        logging_steps=50, save_strategy="no", fp16=True, report_to=[], dataloader_num_workers=2)
    Trainer(model=model, args=args, train_dataset=ds_train,
            data_collator=DataCollatorForSeq2Seq(tok, padding=True, label_pad_token_id=-100)).train()
    log(f"training done in {(time.time() - t0) / 60:.1f} min")

    # ---------------- evaluate (greedy, batched)
    model = model.merge_and_unload().half().eval()
    tok.padding_side = "left"
    exact, cmd_hit, cmd_total, bad = 0, 0, 0, []
    for i in range(0, len(test), 64):
        batch = test[i:i + 64]
        enc = tok([prompt(r["input"]) for r in batch], return_tensors="pt", padding=True,
                  add_special_tokens=False).to("cuda")
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=128, do_sample=False, pad_token_id=tok.pad_token_id)
        for r, o in zip(batch, out):
            pred = tok.decode(o[enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()
            gold = r["output"].strip()
            exact += pred == gold
            g, p = gold.split("\n"), pred.split("\n")
            cmd_total += len(g)
            cmd_hit += sum(1 for k, x in enumerate(g) if k < len(p) and p[k].strip() == x)
            if pred != gold and len(bad) < 60:
                bad.append({"input": r["input"], "gold": gold, "pred": pred})
    report = {"exact_match": round(exact / len(test), 4), "command_accuracy": round(cmd_hit / cmd_total, 4),
              "test_size": len(test), "base": BASE, "epochs": EPOCHS, "errors": bad}
    json.dump(report, open(os.path.join(OUT, "eval_report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"EXACT MATCH {report['exact_match']:.2%}   COMMAND ACCURACY {report['command_accuracy']:.2%}")

    # ---------------- speed check on GPU (single request, like the app)
    enc = tok([prompt(test[0]["input"])], return_tensors="pt", add_special_tokens=False).to("cuda")
    t = time.time()
    for _ in range(5):
        model.generate(**enc, max_new_tokens=64, do_sample=False, pad_token_id=tok.pad_token_id)
    log(f"GPU latency per request ~{(time.time() - t) / 5 * 1000:.0f} ms")

    # ---------------- save merged model + OpenVINO exports
    merged = os.path.join(OUT, "jarvis-cmd-hf")
    model.save_pretrained(merged, safe_serialization=True)
    tok.save_pretrained(merged)
    json.dump({"system_prompt": SYSTEM}, open(os.path.join(merged, "jarvis_prompt.json"), "w"))
    del model
    torch.cuda.empty_cache()
    if sh(f"{sys.executable} -m pip install -q 'optimum-intel[openvino]' nncf", check=False) == 0:
        for fmt in ("int8", "int4"):
            sh(f"optimum-cli export openvino --model {merged} --task text-generation-with-past "
               f"--weight-format {fmt} {os.path.join(OUT, 'jarvis-cmd-ov-' + fmt)}", check=False)
    sh(f"cd {OUT} && zip -qr {W}/jarvis_cmd_models.zip . -x 'jarvis-cmd-hf/*'", check=False)
    log(f"ALL DONE in {(time.time() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()
