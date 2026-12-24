import json
from pathlib import Path

import pytest

from app.votes import classify_vote

LABELLED = json.loads((Path(__file__).parent / "fixtures" / "labelled_mentions.json").read_text(encoding="utf-8"))


def test_accuracy_on_hand_labelled_mentions():
    wrong = [(m["text"], m["label"], classify_vote(m["text"], m["source"]).vote)
             for m in LABELLED if classify_vote(m["text"], m["source"]).vote != m["label"]]
    accuracy = 1 - len(wrong) / len(LABELLED)
    print(f"\nvote accuracy: {accuracy:.0%} ({len(LABELLED) - len(wrong)}/{len(LABELLED)})")
    for text, expected, got in wrong:
        print(f"  expected {expected}, got {got}: {text}")
    assert len(LABELLED) == 68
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


def fake(p):
    return lambda texts: [p] * len(texts)


def test_sarcasm_cue_is_none_without_the_model():
    vote = classify_vote("Great, another tutorial that wastes your time")
    assert vote.vote == "none" and vote.reason.startswith("sounds sarcastic")


def test_sarcasm_cue_with_a_negative_model_is_against():
    vote = classify_vote("Great, another tutorial that wastes your time", scorer=fake(0.99))
    assert vote.vote == "against" and vote.reason == "sounds sarcastic: great, another"
    assert vote.model != classify_vote("great tutorial").model


def test_tone_alone_never_changes_a_vote():
    assert classify_vote("Life saver. I was stuck for hours", scorer=fake(1.0)).vote == "for"


def test_model_never_turns_against_into_for_or_none():
    assert classify_vote("Great video but it's outdated now", scorer=fake(0.0)).vote == "against"
    assert classify_vote("I wouldn't recommend this", scorer=fake(0.0)).vote == "against"
    assert classify_vote("Oh sure, outdated", scorer=fake(0.0)).vote == "against"


def test_model_is_not_asked_for_other_votes():
    def boom(texts):
        raise AssertionError("scorer must only run for praise with a sarcasm cue")
    assert classify_vote("Highly recommend this playlist", scorer=boom).vote == "for"
    assert classify_vote("[Git] Intro", "awesome_lists", scorer=boom).vote == "for"
    assert classify_vote("no opinion here", scorer=boom).vote == "none"


@pytest.mark.parametrize("text", ["Not exactly the best tutorial I've seen", "Far from great, honestly",
                                  "Hardly helpful for beginners", "Not a good tutorial, sorry"])
def test_more_negated_praise_is_against(text):
    assert classify_vote(text).vote == "against"
