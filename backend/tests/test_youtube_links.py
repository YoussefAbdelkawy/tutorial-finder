import pytest

from app.youtube_links import extract_video_ids, extract_video_links

ID = "dQw4w9WgXcQ"
OTHER = "kJQP7kiw5Fk"


@pytest.mark.parametrize(
    "text",
    [
        f"https://www.youtube.com/watch?v={ID}",
        f"https://youtube.com/watch?feature=share&v={ID}",
        f"https://youtu.be/{ID}",
        f"https://www.youtube.com/shorts/{ID}",
        f"https://www.youtube.com/embed/{ID}",
        f"https://www.youtube-nocookie.com/embed/{ID}",
        f"https://www.youtube.com/live/{ID}",
        f"https://m.youtube.com/watch?v={ID}",
        f"youtube.com/watch?v={ID}",
        f"Watch this: (https://youtu.be/{ID}).",
    ],
)
def test_finds_every_link_shape(text):
    assert extract_video_ids(text) == [ID]


def test_html_with_amp_entities():
    text = f'<a href="https://www.youtube.com/watch?list=PL123&amp;v={ID}&amp;t=90s">video</a>'
    assert extract_video_links(text) == [(ID, 90)]


@pytest.mark.parametrize(
    ("link", "seconds"),
    [
        (f"https://www.youtube.com/watch?v={ID}&t=90s", 90),
        (f"https://youtu.be/{ID}?t=90", 90),
        (f"https://www.youtube.com/watch?v={ID}&t=1m30s", 90),
        (f"https://www.youtube.com/watch?v={ID}&t=1h2m3s", 3723),
        (f"https://www.youtube.com/embed/{ID}?start=45", 45),
        (f"https://www.youtube.com/watch?v={ID}#t=10", 10),
        (f"https://www.youtube.com/watch?v={ID}", None),
    ],
)
def test_reads_start_time(link, seconds):
    assert extract_video_links(link) == [(ID, seconds)]


def test_duplicates_are_kept_once_in_first_seen_order():
    text = f"youtu.be/{OTHER} then youtube.com/watch?v={ID} and again youtu.be/{OTHER}?t=5"
    assert extract_video_links(text) == [(OTHER, None), (ID, None)]


def test_ignores_non_youtube_links():
    text = f"https://vimeo.com/{ID} https://example.com/watch?v={ID} https://notyoutu.be.example/x"
    assert extract_video_ids(text) == []


def test_ignores_channel_and_playlist_links():
    text = "https://www.youtube.com/@fireship https://www.youtube.com/playlist?list=PLabcdefghijk"
    assert extract_video_ids(text) == []


def test_id_that_is_too_long_is_not_cut_short():
    assert extract_video_ids(f"https://youtu.be/{ID}XYZ") == []


@pytest.mark.parametrize("text", ["", None, "no links here"])
def test_empty_text(text):
    assert extract_video_ids(text) == []
