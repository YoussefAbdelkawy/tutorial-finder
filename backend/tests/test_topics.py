import pytest



@pytest.mark.parametrize(
    ("query", "topic"),
    [
        ("how to make chess app", "programming"),  # a tie goes to programming, listed first
        ("how to raise chess elo", "chess"),
        ("top ten isekai anime with female mc's", "anime"),
        ("golf swing basics for beginners", "golf"),
        ("best fantasy books of all time", "books"),
        ("learn japanese for beginners", "languages"),
        ("proper squat form", "fitness"),
        ("learn python for beginners", "python"),
    ],
)
def test_real_map_detects_new_topics(query, topic):
    from app.topics import load_topics

    assert load_topics().detect(query).name == topic
