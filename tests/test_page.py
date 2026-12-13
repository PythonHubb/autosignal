import re


def test_index_page(client):
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert "fonts.googleapis" not in html and "fonts.gstatic" not in html
    assert 'data-featured-make="HONDA"' in html and 'data-featured-family="Accord"' in html and 'data-featured-year="2018"' in html
    assert "Mockup controls" not in html and 'class="mock"' not in html
    assert re.search(r"/static/js/app\.js\?v=\d+", html) and re.search(r"/static/css/app\.css\?v=\d+", html)
    assert not re.search(r"\son[a-z]+=", html)  # no inline event handlers


def test_static_assets_are_served(client):
    for p in ("css/tokens.css", "css/base.css", "css/app.css", "js/app.js", "fonts/urbanist-latin-400-normal.woff2"):
        assert client.get("/static/" + p).status_code == 200
