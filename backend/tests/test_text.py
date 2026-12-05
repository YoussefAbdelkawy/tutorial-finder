

def test_html_to_text_drops_scripts_and_styles():
    from app.sources.text import html_to_text

    page = ('<p>Great anime list</p><script type="application/ld+json">{"@context":"https://schema.org",'
            '"uploadDate":"2026-03-13"}</script><STYLE>p{color:red}</STYLE><p>Watch this one</p>')
    assert html_to_text(page) == "Great anime list Watch this one"
