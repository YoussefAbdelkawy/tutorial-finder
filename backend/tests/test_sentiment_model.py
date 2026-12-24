import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("tokenizers")
from tokenizers import Tokenizer  # noqa: E402
from tokenizers.models import WordLevel  # noqa: E402
from tokenizers.pre_tokenizers import Whitespace  # noqa: E402

from app import sentiment_model  # noqa: E402
from app.sentiment_model import SentimentScorer, load_scorer  # noqa: E402

VOCAB = {"[PAD]": 0, "[UNK]": 1, "great": 2, "awful": 3}


class FakeSession:
    """Stands in for onnxruntime: logits (negative, positive) are fixed per first word."""

    def get_inputs(self):
        return [type("I", (), {"name": n}) for n in ("input_ids", "attention_mask")]

    def run(self, _outputs, feed):
        assert set(feed) == {"input_ids", "attention_mask"}
        rows = [[3.0, -3.0] if row[0] == 3 else [-3.0, 3.0] for row in feed["input_ids"]]
        return [np.array(rows, dtype=np.float32)]


def scorer() -> SentimentScorer:
    t = Tokenizer(WordLevel(VOCAB, unk_token="[UNK]"))
    t.pre_tokenizer = Whitespace()
    return SentimentScorer(FakeSession(), t)


def test_scorer_returns_probability_of_negative():
    low, high = scorer()(["great", "awful great"])
    assert low < 0.01 < 0.99 < high


def test_scorer_handles_more_than_one_batch():
    out = scorer()(["awful"] * (sentiment_model.BATCH + 5))
    assert len(out) == sentiment_model.BATCH + 5 and min(out) > 0.99


def test_missing_files_means_no_scorer_and_no_download(tmp_path, monkeypatch):
    monkeypatch.setattr(sentiment_model, "download", lambda *a, **k: pytest.fail("must not download"))
    assert load_scorer(str(tmp_path)) is None


def test_broken_files_mean_no_scorer(tmp_path):
    folder = sentiment_model.model_dir(str(tmp_path))
    for f in sentiment_model.FILES:
        (folder / f).parent.mkdir(parents=True, exist_ok=True)
        (folder / f).write_text("not a model")
    assert load_scorer(str(tmp_path)) is None


def test_download_command_fetches_into_cache_dir(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(sentiment_model, "download",
                        lambda name, folder, files: calls.append((name, folder, tuple(files))))
    monkeypatch.setenv("MODEL_CACHE_DIR", str(tmp_path))
    from app.config import get_settings
    get_settings.cache_clear()
    try:
        assert sentiment_model.main(["--download"]) == 0
    finally:
        get_settings.cache_clear()
    assert calls == [(sentiment_model.MODEL, sentiment_model.model_dir(str(tmp_path)), sentiment_model.FILES)]
    assert "model ready" in capsys.readouterr().out


@pytest.mark.skipif(load_scorer() is None, reason="run python -m app.sentiment_model --download first")
def test_real_model_tells_praise_from_sarcasm():
    praise, sarcasm = load_scorer()(["this tutorial is wonderful and clear",
                                     "great, another tutorial that wastes my time"])
    assert praise < 0.2 and sarcasm > 0.8
