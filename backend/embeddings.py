import hashlib
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock
from urllib.request import urlopen

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer


REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL = f"sentence-transformers/all-MiniLM-L6-v2@{REVISION}/quint8-avx2"
DIRECTORY = Path(os.getenv("GS_MODELS", Path(os.getenv("LOCALAPPDATA", Path.home())) / "GraphScholar"))
FILES = {
    "minilm.onnx": ("onnx/model_quint8_avx2.onnx", "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    "tokenizer.json": ("tokenizer.json", "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
}
inference_lock = Lock()


def download_model() -> None:
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    for filename, (remote, digest) in FILES.items():
        target = DIRECTORY / filename
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            continue
        url = f"https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/{REVISION}/{remote}"
        with urlopen(url, timeout=90) as response:
            data = response.read(30_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError("Unexpected embedding model checksum")
        target.write_bytes(data)


@lru_cache(maxsize=1)
def encoder():
    tokenizer = Tokenizer.from_file(str(DIRECTORY / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    model = ort.InferenceSession(str(DIRECTORY / "minilm.onnx"), options, providers=["CPUExecutionProvider"])
    return tokenizer, model


def embed(texts: list[str]) -> list[list[float]]:
    vectors = []
    with inference_lock:
        tokenizer, model = encoder()
        for start in range(0, len(texts), 8):
            encoded = tokenizer.encode_batch(texts[start:start + 8])
            ids = np.array([item.ids for item in encoded], dtype=np.int64)
            mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
            hidden = model.run(None, {
                "input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)
            })[0]
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
            normalized = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
            if normalized.shape[1] != 384 or not np.isfinite(normalized).all():
                raise ValueError("Invalid embedding output")
            vectors.extend(normalized.tolist())
    return vectors


if __name__ == "__main__":
    download_model()
    print(f"Ready: {MODEL}, {len(embed(['test'])[0])} dimensions")
