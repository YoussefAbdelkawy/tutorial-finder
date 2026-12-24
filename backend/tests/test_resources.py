import pytest

from app.resources import classify, find_resources, is_resource_id, kind_of, needle, resource_url
from app.youtube_links import is_playlist


@pytest.mark.parametrize("url, rid, title", [
    ("https://www.guitartricks.com/", "course:guitartricks.com", "Guitar Tricks"),
    ("https://www.halleonard.com/product/697281/hal-leonard-guitar-method", "book:halleonard.com/product/697281", "Hal leonard guitar method"),
    ("https://creatureartteacher.com/product/how-to-draw-horses/", "course:creatureartteacher.com/product/how-to-draw-horses", "How to draw horses"),
    ("https://www.fender.com/play/lessons", "course:fender.com/play", "Fender Play"),
    ("https://jane.teachable.com/p/watercolor-basics", "course:jane.teachable.com/p/watercolor-basics", "Watercolor basics"),
    ("https://www.wanikani.com/", "course:wanikani.com", "WaniKani"),
    ("https://www.guidetojapanese.org/learn/grammar", "book:guidetojapanese.org", "Tae Kim's Guide to Learning Japanese"),
    ("https://www.proko.com/course/figure-drawing-fundamentals", "course:proko.com/course/figure-drawing-fundamentals", "Figure drawing fundamentals"),
    ("https://drawabox.com/lesson/1", "course:drawabox.com", "Drawabox"),
    ("https://www.barnesandnoble.com/w/figure-drawing-for-all-its-worth-andrew-loomis/1100458395?ean=1",
     "book:barnesandnoble.com/w/figure-drawing-for-all-its-worth-andrew-loomis/1100458395", "Figure drawing for all its worth andrew loomis"),
    ("https://www.amazon.com/Clean-Code-Handbook-Software-Craftsmanship/dp/0132350882/ref=sr_1_1?tag=x",
     "book:amazon.com/dp/0132350882", "Clean Code Handbook Software Craftsmanship"),
    ("https://amazon.co.uk/gp/product/B01N5AX61W", "book:amazon.com/dp/B01N5AX61W", None),
    ("https://www.goodreads.com/book/show/3735293-clean-code", "book:goodreads.com/book/show/3735293", "Clean code"),
    ("https://www.oreilly.com/library/view/fluent-python-2nd/9781492056348/", "book:oreilly.com/library/view/fluent-python-2nd/9781492056348", "Fluent python 2nd"),
    ("https://automatetheboringstuff.com/2e/chapter1/", "book:automatetheboringstuff.com", "Automate the Boring Stuff with Python"),
    ("https://doc.rust-lang.org/book/ch01-00-getting-started.html", "book:doc.rust-lang.org/book", "The Rust Programming Language"),
    ("https://www.coursera.org/learn/machine-learning?utm_source=x", "course:coursera.org/learn/machine-learning", "Machine learning"),
    ("https://www.udemy.com/course/the-complete-javascript-course/", "course:udemy.com/course/the-complete-javascript-course", "The complete javascript course"),
    ("https://www.edx.org/learn/computer-science/harvard-cs50", "course:edx.org/learn/computer-science/harvard-cs50", "Harvard cs50"),
    ("https://www.khanacademy.org/math/algebra/x2f8bb11595b61c86:foundation", "course:khanacademy.org/math/algebra", "Algebra"),
    ("https://www.skillshare.com/en/classes/watercolor-basics/123", "course:skillshare.com/classes/watercolor-basics", "Watercolor basics"),
    ("https://www.justinguitar.com/classes/beginner-guitar-course-grade-one", "course:justinguitar.com", "Justin Guitar"),
    ("https://cs50.harvard.edu/ai/2024/", "course:cs50.harvard.edu/ai", None),
    ("https://ocw.mit.edu/courses/electrical-engineering-and-computer-science/6-0001-intro-python/", "course:ocw.mit.edu/courses/electrical-engineering-and-computer-science/6-0001-intro-python", "6 0001 intro python"),
    ("https://ocw.mit.edu/courses/18-06-linear-algebra-spring-2010/", "course:ocw.mit.edu/courses/18-06-linear-algebra-spring-2010", "18 06 linear algebra spring 2010"),
    ("https://github.com/sindresorhus/awesome", "repo:github.com/sindresorhus/awesome", "sindresorhus/awesome"),
    ("https://github.com/jwasham/coding-interview-university/blob/main/README.md", "repo:github.com/jwasham/coding-interview-university", "jwasham/coding-interview-university"),
    ("https://dev.to/alice/how-to-learn-rust-in-2026-4k2j", "article:dev.to/alice/how-to-learn-rust-in-2026-4k2j", "How to learn rust in 2026"),
    ("https://medium.com/@bob/understanding-python-decorators-1a2b3c4d5e6f", "article:medium.com/@bob/understanding-python-decorators-1a2b3c4d5e6f", "Understanding python decorators"),
    ("https://example.com/blog/how-to-tune-a-guitar", "article:example.com/blog/how-to-tune-a-guitar", "How to tune a guitar"),
])
def test_classify(url, rid, title):
    r = classify(url)
    assert r is not None and r.id == rid and r.title == title
    assert resource_url(r.id) == r.url


@pytest.mark.parametrize("url", [
    "http://localhost/tutorial/how-to-git-revert-a-commit-example",  # a builder's link left in a page
    "http://127.0.0.1:8000/blog/my-first-post-here",
    "https://www.amazon.com/",  # home page
    "https://www.amazon.com/s?k=python+books",  # a search
    "https://github.com/topics/python",
    "https://github.com/torvalds",  # a profile
    "https://github.com/python/cpython/issues/123",
    "https://www.coursera.org/",
    "https://www.coursera.org/search?query=ml",
    "https://example.com/blog/",
    "https://example.com/about-us",  # not a post
    "https://news.ycombinator.com/item?id=1",
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://example.com/blog/image.png",
])
def test_ignores_links_that_are_not_one_resource(url):
    assert classify(url) is None


def test_finds_links_in_html_with_their_text_and_skips_menus_and_own_site():
    page = """
    <nav><a href="https://www.coursera.org/learn/nav-course">Menu course</a></nav>
    <p>Start with <a href="https://www.amazon.com/dp/0132350882">Clean Code by Robert Martin</a>,
    then <a href="https://github.com/donnemartin/system-design-primer">this repo</a>.
    Our own <a href="https://myblog.com/blog/my-other-post-here">older post</a>.</p>
    <footer><a href="https://github.com/me/site-source">source</a></footer>
    """
    found = find_resources(page, skip_host="https://www.myblog.com/blog/current-post")
    assert [(r.id, r.title) for r in found] == [
        ("book:amazon.com/dp/0132350882", "Clean Code by Robert Martin"),
        ("repo:github.com/donnemartin/system-design-primer", "donnemartin/system-design-primer"),
    ]


def test_finds_markdown_and_bare_links_once():
    text = ("- [Odin Project](https://www.theodinproject.com/paths) is great\n"
            "also https://www.theodinproject.com/lessons/foo and https://www.udemy.com/course/python-bootcamp/")
    found = find_resources(text)
    assert [(r.kind, r.title) for r in found] == [("course", "Odin Project"), ("course", "Python bootcamp")]


def test_ids_never_look_like_youtube_ids():
    rid = classify("https://github.com/a/b").id
    assert is_resource_id(rid) and not is_resource_id("dQw4w9WgXcQ")
    assert kind_of(rid) == "repo" and kind_of("dQw4w9WgXcQ") == "video" and kind_of("PL" + "x" * 30) == "playlist"
    assert not is_playlist(rid)
    assert needle("book:amazon.com/dp/0132350882") == "0132350882"
    assert needle("repo:github.com/a/b") == "a/b"


def test_a_list_keeps_the_query_that_names_the_page():
    found = find_resources("[CS250](https://learn.saylor.org/course/view.php?id=61&utm_source=x)", kind="course")
    assert [r.id for r in found] == ["course:learn.saylor.org/course/view.php?id=61"]


def test_a_list_of_books_makes_every_link_a_book():
    text = ("* [Think Python](https://greenteapress.com/wp/think-python-2e/) - Allen B. Downey\n"
            "* [Dive into Python 3](https://github.com/diveintomark/diveintopython3)\n"
            "* [Python Crash Course](https://www.amazon.com/Python-Crash-Course/dp/1718502702)\n"
            "* ![cover](https://example.com/cover.png) [video](https://youtu.be/dQw4w9WgXcQ)\n")
    assert [(r.id, r.title) for r in find_resources(text, kind="book")] == [
        ("book:greenteapress.com/wp/think-python-2e", "Think Python"),
        ("book:github.com/diveintomark/diveintopython3", "Dive into Python 3"),
        ("book:amazon.com/dp/1718502702", "Python Crash Course"),
    ]


def test_link_words_that_are_part_of_a_sentence_give_way_to_the_name_in_the_url():
    text = ('<a href="https://pickupmusic.com/blog/beginner-guide-buying-guitar">beginner guide to buying a guitar here</a> '
            '<a href="https://www.coursera.org/learn/guitar">Introduction to Guitar</a> '
            '<a href="https://www.udemy.com/course/x1">check out this course</a>')
    assert [r.title for r in find_resources(text)] == ["Beginner guide buying guitar", "Introduction to Guitar", "check out this course"]


def test_a_course_category_page_is_not_a_course():
    from app.resources import classify

    assert classify("https://www.domestika.org/en/courses/area/104-watercolor-painting") is None
    found = classify("https://www.domestika.org/en/courses/5329-mastering-watercolor-skies")
    assert found is not None and found.kind == "course"
