"""A small free local sentiment model, to catch sarcasm and praise that isn't meant.

The word rules in app/votes.py see "great" and say "for", even in "great, another
tutorial that wastes your time". This model reads the whole sentence and says how
negative it sounds, so a later step can double-check a "for" vote.

Model: DistilBERT fine-tuned on SST-2 (distilbert/distilbert-base-uncased-finetuned-sst-2-english,
Apache-2.0), in the 8-bit ONNX build from Xenova/distilbert-base-uncased-finetuned-sst-2-english.
About 68 MB on disk, runs on the CPU with onnxruntime (already in requirements-onnx.txt).

It is optional. Nothing here downloads on its own: load_scorer() returns None when
onnxruntime or the files are missing, and the caller then keeps using the word rules.
Download once (from backend/):

    python -m app.sentiment_model --download

Try it:  python -m app.sentiment_model "great, another tutorial that wastes my time"
"""

import argparse
import logging
import sys
from pathlib import Path

from app.onnx_embedder import download

log = logging.getLogger(__name__)

MODEL = "Xenova/distilbert-base-uncased-finetuned-sst-2-english"
FILES = ("onnx/model_quantized.onnx", "tokenizer.json")
MAX_TOKENS = 128  # comments and titles are short; longer text is cut
BATCH = 32


def model_dir(cache_dir: str = "") -> Path:
    """MODEL_CACHE_DIR if set, else backend/.models (git-ignored)."""
    base = Path(cache_dir) if cache_dir else Path(__file__).resolve().parents[1] / ".models"
    return base / MODEL.replace("/", "--")


def download_model(cache_dir: str = "") -> Path:
    folder = model_dir(cache_dir)
    download(MODEL, folder, files=FILES)
    return folder


class SentimentScorer:
    """scorer(["text", ...]) -> [P(negative), ...], each between 0 and 1."""

    def __init__(self, session, tokenizer):
        self.session = session
        self.tokenizer = tokenizer
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        self.input_names = {i.name for i in session.get_inputs()}

    def __call__(self, texts: list[str]) -> list[float]:
        import numpy as np

        out: list[float] = []
        for start in range(0, len(texts), BATCH):
            encodings = self.tokenizer.encode_batch(list(texts[start:start + BATCH]))
            feed = {"input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
                    "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64)}
            logits = self.session.run(None, {k: v for k, v in feed.items() if k in self.input_names})[0]
            logits = logits - logits.max(axis=1, keepdims=True)
            probs = np.exp(logits) / np.exp(logits).sum(axis=1, keepdims=True)
            out.extend(probs[:, 0].tolist())  # SST-2 labels: 0 = NEGATIVE, 1 = POSITIVE
        return out


def load_scorer(cache_dir: str = "") -> SentimentScorer | None:
    """The scorer, or None if onnxruntime/tokenizers or the downloaded files are missing."""
    folder = model_dir(cache_dir)
    if not all((folder / f).is_file() for f in FILES):
        return None
    try:
        import onnxruntime
        from tokenizers import Tokenizer

        session = onnxruntime.InferenceSession(
            str(folder / FILES[0]), providers=["CPUExecutionProvider"])
        return SentimentScorer(session, Tokenizer.from_file(str(folder / FILES[1])))
    except Exception as error:  # a broken install must never break search
        log.warning("sentiment model not loaded: %s", error)
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--download", action="store_true", help="fetch the model files (about 68 MB)")
    parser.add_argument("texts", nargs="*", help="texts to score")
    args = parser.parse_args(argv)
    from app.config import get_settings
    cache_dir = get_settings().model_cache_dir
    if args.download:
        print(f"model ready in {download_model(cache_dir)}")
    if args.texts:
        scorer = load_scorer(cache_dir)
        if scorer is None:
            print("sentiment model not available: run with --download first", file=sys.stderr)
            return 1
        for text, p in zip(args.texts, scorer(args.texts)):
            print(f"{p:.2f} negative  {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
