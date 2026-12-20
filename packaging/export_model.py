"""One-time export of the NER model to a small offline ONNX file.

Runs at build time (needs torch + transformers), never inside the app.
Output: <out>/model.onnx (int8), tokenizer.json, labels.json
"""
import json
import shutil
import sys
from pathlib import Path

import torch
from huggingface_hub import hf_hub_download
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModelForTokenClassification, AutoTokenizer

MODEL_ID = "ivlcic/snerta-12l-base"  # Apache-2.0, mdeberta-v3-base, trained incl. Slovak + Czech


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(MODEL_ID)
    model = AutoModelForTokenClassification.from_pretrained(MODEL_ID).eval()

    sample = tok("Ján Novák býva v Bratislave.", return_tensors="pt")
    fp32 = out / "model_fp32.onnx"
    torch.onnx.export(
        model,
        (sample["input_ids"], sample["attention_mask"]),
        str(fp32),
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamic_axes={
            "input_ids": {0: "batch", 1: "seq"},
            "attention_mask": {0: "batch", 1: "seq"},
            "logits": {0: "batch", 1: "seq"},
        },
        opset_version=17,
        dynamo=False,
    )
    quantize_dynamic(str(fp32), str(out / "model.onnx"), weight_type=QuantType.QInt8)
    fp32.unlink()
    for extra in out.glob("*.data"):
        extra.unlink()

    shutil.copy(hf_hub_download(MODEL_ID, "tokenizer.json"), out / "tokenizer.json")
    labels = {int(k): v for k, v in model.config.id2label.items()}
    (out / "labels.json").write_text(json.dumps(labels, ensure_ascii=False))
    (out / "SOURCE.txt").write_text(
        f"{MODEL_ID}\nLicense: Apache-2.0\nhttps://huggingface.co/{MODEL_ID}\n"
    )
    print("exported to", out, sum(f.stat().st_size for f in out.iterdir()) // 1_000_000, "MB")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "models/ner")
