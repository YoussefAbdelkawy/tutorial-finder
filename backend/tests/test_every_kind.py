from types import SimpleNamespace

from app.pipeline.results import top_with_every_kind


def r(video_id):
    return SimpleNamespace(video_id=video_id)


def test_a_course_found_keeps_a_place_even_when_videos_fill_the_list():
    videos = [r(f"vid{i:08d}") for i in range(40)]  # 11-character YouTube-like ids
    courses = [r("course:udemy.com/course/watercolor"), r("course:domestika.org/courses/123")]
    ranked = videos + courses  # the courses rank below every video
    top = top_with_every_kind(ranked, limit=30, per_kind=3)
    assert len(top) == 30
    assert courses[0] in top and courses[1] in top
    assert top[-2:] == courses  # order is kept: they stay at the bottom
    assert videos[27] in top and videos[28] not in top  # the two lowest of the 30 made room


def test_short_lists_are_unchanged():
    ranked = [r("vid00000001"), r("course:udemy.com/course/x")]
    assert top_with_every_kind(ranked, limit=30) == ranked
