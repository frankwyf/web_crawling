from web_crawling.webui import create_app


def make_index(word, url):
    return {word: [{"Page": 0, "URL": url, "Frequency": 1, "Positions": [0], "Links": 0}]}


def test_apps_keep_separate_indexes_caches_and_dashboard():
    first = create_app(index_data=make_index("apple", "https://example.com/apple")).test_client()
    second = create_app(index_data=make_index("pear", "https://example.com/pear")).test_client()
    assert first.get("/api/search?q=apple").json["results"]
    assert second.get("/api/search?q=apple").json["results"] == []
    assert first.get("/api/search?q=apple").json["meta"]["cached"] is True
    assert second.get("/api/search?q=pear").json["results"]
    assert first.get("/health").json["index_words"] == 1


def test_legacy_non_http_links_and_csv_formulas_are_rendered_safely():
    client = create_app(index_data=make_index("apple", "javascript:example")).test_client()
    assert b'href="javascript:' not in client.get("/?q=apple").data
    client = create_app(index_data=make_index("apple", "=example")).test_client()
    assert "'=example" in client.get("/api/export?q=apple&format=csv").text
    assert client.get("/api/search?q=apple").json["results"][0]["url"] == "=example"


def test_default_log_omits_query(tmp_path):
    log = tmp_path / "access.log"
    client = create_app(index_data=make_index("apple", "https://example.com"), log_file_path=str(log)).test_client()
    client.get("/api/search?q=private-query")
    assert "private-query" not in next(tmp_path.glob("access_*.log")).read_text()


def test_query_limits_and_snapshot_ownership():
    data = make_index("apple", "https://example.com/apple")
    client = create_app(index_data=data).test_client()
    data.clear()
    assert client.get("/api/search?q=apple").json["results"]
    for route in ("/", "/api/search", "/api/export"):
        assert client.get(route, query_string={"q": "a" * 513}).status_code == 400
