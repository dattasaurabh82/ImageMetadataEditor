"""robots.txt, sitemap.xml and the guide pages a search engine is pointed to."""

import main


def test_robots_points_to_the_sitemap(client):
    answer = client.get("/robots.txt")
    assert answer.status_code == 200
    assert "Disallow: /api/" in answer.text
    assert "Sitemap: http://testserver/sitemap.xml" in answer.text


def test_sitemap_lists_pages_that_exist(client):
    answer = client.get("/sitemap.xml")
    assert answer.status_code == 200
    for page in main.SITEMAP_PAGES:
        assert f"<loc>http://testserver/{page}</loc>" in answer.text
        assert client.get("/" + page).status_code == 200
    assert "legal" not in answer.text


def test_a_strange_host_header_is_not_echoed(client):
    answer = client.get("/robots.txt", headers={"host": "evil.example/<script>"})
    assert "<script>" not in answer.text
