"""The relevance model without PyTorch, for small hosts like Vercel.

sentence-transformers needs PyTorch (about 700 MB installed), which is more than
Vercel's 500 MB limit for a Python app. all-MiniLM-L6-v2 also ships as an ONNX
file on Hugging Face, and onnxruntime runs it with the same weights in about
60 MB. This module does the three steps sentence-transformers does for this
model: cut each text to 256 word pieces, average the word vectors (mean
pooling), and scale the result to length 1. So the scores match the PyTorch
version to about 6 decimal places.

Install with:  python -m pip install -r requirements-onnx.txt
The model files (about 90 MB) download once into MODEL_CACHE_DIR.
"""

import logging
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

FILES = ("onnx/model.onnx", "tokenizer.json")
MAX_TOKENS = 256  # the model's max_seq_length in sentence-transformers
BATCH = 64


def model_dir(name: str, cache_dir: str = "") -> Path:
    """Where the model files live: MODEL_CACHE_DIR if set, else backend/.models.

    If backend/.models can't be written (a read-only host), use the temp folder.
    """
    base = Path(cache_dir) if cache_dir else Path(__file__).resolve().parents[1] / ".models"
    target = base / name.replace("/", "--")
    if all((target / f).is_file() for f in FILES):
        return target
    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".write-test"
        probe.touch()
        probe.unlink()
        return target
    except OSError:
        return Path(tempfile.gettempdir()) / "models" / name.replace("/", "--")


def download(name: str, folder: Path, timeout: float = 120.0, files: Sequence[str] = FILES) -> None:
    """Fetch the ONNX file and tokenizer from Hugging Face, unless they are already there."""
    folder.mkdir(parents=True, exist_ok=True)
    for file in files:
        path = folder / file
        if path.is_file():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/{name}/resolve/main/{file}"
        part = path.with_suffix(path.suffix + ".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=timeout) as response:
            response.raise_for_status()
            with part.open("wb") as out:
                for chunk in response.iter_bytes():
                    out.write(chunk)
        os.replace(part, path)  # only a complete file gets the real name
        log.info("onnx: downloaded %s", url)


class OnnxEmbedder:
    """Same encode() as the sentence-transformers wrapper: one unit-length vector per text."""

    def __init__(self, session, tokenizer):
        self.session = session
        self.tokenizer = tokenizer
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        self.input_names = {i.name for i in session.get_inputs()}

    @classmethod
    def load(cls, name: str, cache_dir: str = "") -> "OnnxEmbedder":
        import onnxruntime
        from tokenizers import Tokenizer

        folder = model_dir(name, cache_dir)
        download(name, folder)
        options = onnxruntime.SessionOptions()
        options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
        session = onnxruntime.InferenceSession(
            str(folder / "onnx/model.onnx"), options, providers=["CPUExecutionProvider"])
        return cls(session, Tokenizer.from_file(str(folder / "tokenizer.json")))

    def encode(self, texts: list[str]) -> Sequence[Sequence[float]]:
        import numpy as np

        # Texts of similar length go in the same batch: each batch is padded to its longest text, so a
        # one-line comment next to a long story would cost as much as the story. Same vectors, less work
        # (sentence-transformers does the same); the original order is restored at the end.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        texts = [texts[i] for i in order]
        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            encodings = self.tokenizer.encode_batch(list(texts[start:start + BATCH]))
            ids = np.array([e.ids for e in encodings], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.input_names:
                feed["token_type_ids"] = np.zeros_like(ids)
            tokens = self.session.run(None, feed)[0]  # (texts, word pieces, 384)
            weights = mask[:, :, None].astype(np.float32)
            mean = (tokens * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
            mean /= np.clip(np.linalg.norm(mean, axis=1, keepdims=True), 1e-12, None)
            out.extend(mean.tolist())
        restored: list[list[float]] = [[]] * len(out)
        for position, i in enumerate(order):
            restored[i] = out[position]
        return restored


def _compare(name: str = "sentence-transformers/all-MiniLM-L6-v2") -> None:
    """Live check: python -m app.onnx_embedder  (needs both requirements-ml.txt and requirements-onnx.txt)

    Prints the biggest difference between the PyTorch and ONNX vectors for a few texts.
    """
    import numpy as np
    from sentence_transformers import SentenceTransformer

    texts = ["how to undo a git commit", "Git Tutorial: revert vs reset", "how to make sourdough bread",
             "beginner guitar chords " * 80]  # the last one is longer than 256 word pieces
    torch_vectors = SentenceTransformer(name, device="cpu").encode(texts, normalize_embeddings=True)
    onnx_vectors = np.array(OnnxEmbedder.load(name).encode(texts))
    print(f"largest difference: {np.abs(torch_vectors - onnx_vectors).max():.2e}")
    print("same similarity order:", (torch_vectors @ torch_vectors[0]).argsort().tolist()
          == (onnx_vectors @ onnx_vectors[0]).argsort().tolist())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _compare()
