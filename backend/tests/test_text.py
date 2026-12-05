

def test_html_to_text_drops_scripts_and_styles():
    from app.sources.text import html_to_text

    page = ('<p>Great anime list</p><script type="application/ld+json">{"@context":"https://schema.org",'
            '"uploadDate":"2026-03-13"}</script><STYLE>p{color:red}</STYLE><p>Watch this one</p>')
    assert html_to_text(page) == "Great anime list Watch this one"


def test_trim_partial_tags_cuts_half_tags_off_both_ends():
    from app.sources.text import html_to_text, trim_partial_tags

    chunk = 'svg" data-src="//www.youtube-nocookie.com/embed/94W--f7VT5w" allowfullscreen> Here is the game <a href="x'
    assert html_to_text(trim_partial_tags(chunk)) == "Here is the game"
    assert trim_partial_tags("<p>whole</p>") == "<p>whole</p>"
