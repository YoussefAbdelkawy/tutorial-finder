import json
from pathlib import Path

import pytest

from app.votes import classify_vote

LABELLED = json.loads((Path(__file__).parent / "fixtures" / "labelled_mentions.json").read_text(encoding="utf-8"))


def test_accuracy_on_50_hand_labelled_mentions():
    wrong = [(m["text"], m["label"], classify_vote(m["text"], m["source"]).vote)
             for m in LABELLED if classify_vote(m["text"], m["source"]).vote != m["label"]]
    accuracy = 1 - len(wrong) / len(LABELLED)
    print(f"\nvote accuracy: {accuracy:.0%} ({len(LABELLED) - len(wrong)}/{len(LABELLED)})")
    for text, expected, got in wrong:
        print(f"  expected {expected}, got {got}: {text}")
    assert len(LABELLED) == 50
    assert accuracy >= 0.8


@pytest.mark.parametrize(
    "text", ["I made a video explaining this", "Shameless plug: my channel", "Here's my tutorial, it's great"]
)
def test_self_promotion_gets_no_vote(text):
    vote = classify_vote(text, "stackexchange")
    assert vote.vote == "none" and vote.self_promo


def test_warning_beats_praise():
    assert classify_vote("Great video but it's outdated now").vote == "against"


def test_negated_praise_is_against():
    assert classify_vote("I wouldn't recommend this").vote == "against"
    assert classify_vote("not very helpful").vote == "against"


def test_version_specific_breakage_is_against():
    vote = classify_vote("doesn't work in v3 of the library")
    assert vote.vote == "against" and "doesn't work" in vote.reason


def test_curated_list_entry_is_for():
    assert classify_vote("[Git] Git for Professionals - Tobias", "awesome_lists").vote == "for"


@pytest.mark.parametrize("text", [None, "", "   "])
def test_empty_text_is_none(text):
    assert classify_vote(text).vote == "none"


def test_reason_names_the_trigger_words():
    assert classify_vote("Highly recommend this playlist").reason == "praise: highly recommend"


def test_curly_apostrophes_are_handled():
    assert classify_vote("Doesn’t work anymore").vote == "against"
