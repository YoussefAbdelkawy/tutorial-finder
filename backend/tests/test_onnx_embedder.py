import sys
import types

import pytest

# Only with requirements-onnx.txt installed; the normal dev install skips these tests.
np = pytest.importorskip("numpy")
pytest.importorskip("tokenizers")
from tokenizers import Tokenizer  # noqa: E402
from tokenizers.models import WordLevel  # noqa: E402
from tokenizers.pre_tokenizers import Whitespace  # noqa: E402

import app.relevance as relevance  # noqa: E402
from app import onnx_embedder  # noqa: E402
from app.config import Settings  # noqa: E402
from app.onnx_embedder import OnnxEmbedder  # noqa: E402

VOCAB = {"[PAD]": 0, "[UNK]": 1, "git": 2, "undo": 3, "commit": 4, "bread": 5}


def tokenizer() -> Tokenizer:
    t = Tokenizer(WordLevel(VOCAB, unk_token="[UNK]"))
    t.pre_tokenizer = Whitespace()
    return t


class FakeSession:
    """Stands in for onnxruntime: each word piece's vector is one-hot on its id, scaled by 1 + position."""

    def __init__(self, inputs=("input_ids", "attention_mask", "token_type_ids")):
        self.inputs = inputs
        self.feeds = []

    def get_inputs(self):
        return [types.SimpleNamespace(name=n) for n in self.inputs]

    def run(self, _outputs, feed):
        self.feeds.append(feed)
        ids = feed["input_ids"]
        tokens = np.zeros((*ids.shape, len(VOCAB)), dtype=np.float32)
        for b, row in enumerate(ids):
            for p, i in enumerate(row):
                tokens[b, p, i] = 1.0
        return [tokens]


def test_vectors_are_unit_length_and_padding_is_left_out():
    session = FakeSession()
    vectors = OnnxEmbedder(session, tokenizer()).encode(["git", "undo git commit"])
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)
    # "git" is padded to 3 word pieces; padding must not pull its vector towards [PAD].
    assert vectors[0][VOCAB["[PAD]"]] == 0.0
    assert vectors[0][VOCAB["git"]] == pytest.approx(1.0)
    assert vectors[1][VOCAB["undo"]] == pytest.approx(vectors[1][VOCAB["commit"]])


def test_token_type_ids_sent_only_when_the_model_wants_them():
    with_types = FakeSession()
    OnnxEmbedder(with_types, tokenizer()).encode(["git"])
    without = FakeSession(inputs=("input_ids", "attention_mask"))
    OnnxEmbedder(without, tokenizer()).encode(["git"])
    assert "token_type_ids" in with_types.feeds[0]
    assert "token_type_ids" not in without.feeds[0]


def test_long_lists_go_in_batches_and_keep_their_order():
    session = FakeSession()
    texts = ["git"] * 70 + ["bread"]
    vectors = OnnxEmbedder(session, tokenizer()).encode(texts)
    assert len(session.feeds) == 2 and len(vectors) == 71
    assert vectors[-1][VOCAB["bread"]] == pytest.approx(1.0)


def test_long_texts_are_cut_to_the_model_limit():
    session = FakeSession()
    OnnxEmbedder(session, tokenizer()).encode(["git " * 400])
    assert session.feeds[0]["input_ids"].shape[1] == onnx_embedder.MAX_TOKENS


def test_files_already_there_are_not_downloaded(tmp_path, monkeypatch):
    for f in onnx_embedder.FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    monkeypatch.setattr(onnx_embedder.httpx, "stream", lambda *a, **k: pytest.fail("downloaded again"))
    onnx_embedder.download("any/model", tmp_path)


def test_model_dir_reuses_a_complete_download(tmp_path):
    folder = tmp_path / "org--model"
    for f in onnx_embedder.FILES:
        (folder / f).parent.mkdir(parents=True, exist_ok=True)
        (folder / f).write_text("x")
    assert onnx_embedder.model_dir("org/model", str(tmp_path)) == folder


@pytest.fixture
def no_sentence_transformers(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # import now raises ImportError
    relevance.get_embedder.cache_clear()
    yield
    relevance.get_embedder.cache_clear()


def test_without_pytorch_the_onnx_engine_loads(no_sentence_transformers, monkeypatch):
    loaded = []
    monkeypatch.setattr(relevance, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(OnnxEmbedder, "load", classmethod(lambda cls, name, cache: loaded.append(name) or "onnx"))
    assert relevance.get_embedder() == "onnx"
    assert loaded == ["sentence-transformers/all-MiniLM-L6-v2"]


def test_onnx_engine_can_be_forced(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(
        SentenceTransformer=lambda *a, **k: pytest.fail("used PyTorch")))
    monkeypatch.setattr(relevance, "get_settings", lambda: Settings(_env_file=None, relevance_engine="onnx"))
    monkeypatch.setattr(OnnxEmbedder, "load", classmethod(lambda cls, name, cache: "onnx"))
    relevance.get_embedder.cache_clear()
    try:
        assert relevance.get_embedder() == "onnx"
    finally:
        relevance.get_embedder.cache_clear()


def test_onnx_load_failure_falls_back_to_keywords(no_sentence_transformers, monkeypatch):
    monkeypatch.setattr(relevance, "get_settings", lambda: Settings(_env_file=None))

    def broken(cls, name, cache):
        raise OSError("offline")

    monkeypatch.setattr(OnnxEmbedder, "load", classmethod(broken))
    assert relevance.get_embedder() is None
