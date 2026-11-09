"""Read-only local dashboard model and HTML shell coverage."""

from scraper.state import record_price_observation, set_price_floor
from scraper.web import build_dashboard_data, predict_next, render_dashboard_html


def dashboard_paths(tmp_path):
    return {
        "price_history": tmp_path / "price-history.json",
        "price_floors": tmp_path / "price-floors.json",
    }


def test_dashboard_data_builds_ranges_from_persisted_history(tmp_path):
    paths = dashboard_paths(tmp_path)
    record_price_observation(paths["price_history"], "GPU:New", 650, "Amazon", "GPU one")
    record_price_observation(paths["price_history"], "GPU:New", 599, "Newegg", "GPU two")
    set_price_floor(paths["price_floors"], "GPU:New", 599)

    data = build_dashboard_data(paths)
    summary = data["summaries"][0]

    assert summary["key"] == "GPU:New"
    assert summary["count"] == 2
    assert summary["lowest"] == 599.0
    assert summary["highest"] == 650.0
    assert summary["floor"] == 599
    assert summary["recordCount"] == 2
    assert summary["latestIsRecordLow"] is True
    assert data["history"]["GPU:New"][1]["source"] == "Newegg"


def test_dashboard_html_is_self_contained_and_uses_the_json_endpoint():
    html = render_dashboard_html()

    assert 'id="chart"' in html
    assert 'fetch(\'/api/prices\'' in html
    assert "setInterval(load, 30000)" in html
    assert "tooltip" in html
    assert "dateOnly" in html
    assert "dateTime" in html
    assert "estimate" in html
    assert 'id="search-form"' in html
    assert 'id="category-filter"' in html
    assert "pinTooltip" in html
    assert "5000" in html
    assert "tooltip.pinned" in html
    assert "#series" in html
    assert "category-row" in html
    assert "selection-ring" in html
    assert "warning-list" in html
    assert "addEventListener('wheel'" in html


def test_legacy_category_history_is_split_into_distinct_listing_series(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"CPU:New": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":300,"source":"Amazon","title":"CPU A","url":"https://amazon.test/a"},'
        '{"timestamp":"2026-01-02T00:00:00+00:00","price":280,"source":"Amazon","title":"CPU B","url":"https://amazon.test/b"}'
        ']}',
        encoding="utf-8",
    )

    data = build_dashboard_data(paths)

    assert [row["title"] for row in data["summaries"]] == ["CPU A", "CPU B"]


def test_legacy_history_survives_after_a_new_aggregate_point_is_appended(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"CPU:New": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":300,"source":"Amazon","title":"CPU A","url":"https://amazon.test/a"},'
        '{"timestamp":"2026-01-02T00:00:00+00:00","price":280,"source":"Amazon","title":"CPU B","url":"https://amazon.test/b"},'
        '{"timestamp":"2026-01-03T00:00:00+00:00","price":270,"source":"Newegg","title":"CPU C","url":"https://newegg.test/c","aggregate":true}'
        ']}',
        encoding="utf-8",
    )

    data = build_dashboard_data(paths)

    assert [row["title"] for row in data["summaries"]] == ["CPU A", "CPU B"]


def test_prediction_uses_median_cadence_and_linear_trend():
    prediction = predict_next(
        [
            {"timestamp": "2026-01-01T00:00:00+00:00", "price": 100},
            {"timestamp": "2026-01-03T00:00:00+00:00", "price": 90},
            {"timestamp": "2026-01-07T00:00:00+00:00", "price": 70},
        ]
    )

    assert prediction["date"].startswith("2026-01-10")
    assert prediction["price"] == 55.0
    assert prediction["cadenceDays"] == 3.0
    assert predict_next([{"timestamp": "2026-01-01T00:00:00+00:00", "price": 100}]) is None


def test_dashboard_summary_keeps_listing_image_and_source_site(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"GPU:New:Amazon:gpu-1": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":500,"source":"Amazon","title":"GPU one","url":"https://www.amazon.com/dp/gpu-1","image":"https://images.test/gpu.jpg","itemId":"gpu-1","category":"GPU","condition":"New"}'
        ']}',
        encoding="utf-8",
    )

    summary = build_dashboard_data(paths)["summaries"][0]

    assert summary["site"] == "amazon.com"
    assert summary["image"].endswith("gpu.jpg")
    assert summary["logo"].endswith("amazon.com/favicon.ico")


def test_configured_item_identifier_merges_retailer_series(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"CPU:New:Amazon:a": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":350,"source":"Amazon","title":"AMD Ryzen 7 5800X3D CPU","url":"https://amazon.test/a"}],'
        '"CPU:New:eBay:b": ['
        '{"timestamp":"2026-01-02T00:00:00+00:00","price":320,"source":"eBay","title":"Ryzen 7 5800 X3D processor","url":"https://ebay.test/b"}]}',
        encoding="utf-8",
    )
    identifiers = [{"category": "CPU", "id": "ryzen-7-5800x3d", "name": "AMD Ryzen 7 5800X3D", "aliases": ["5800 x3d"]}]

    data = build_dashboard_data(paths, identifiers)

    assert [row["key"] for row in data["summaries"]] == ["CPU:New:item:ryzen-7-5800x3d"]
    assert data["summaries"][0]["count"] == 2
    assert data["summaries"][0]["title"] == "AMD Ryzen 7 5800X3D"


def test_configured_item_identifier_merges_new_and_used_rows(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"CPU:New:Amazon:a": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":350,"source":"Amazon","title":"AMD Ryzen 7 5800X3D CPU","url":"https://amazon.test/a","category":"CPU","condition":"New"}],'
        '"CPU:Used:eBay:b": ['
        '{"timestamp":"2026-01-02T00:00:00+00:00","price":300,"source":"eBay","title":"AMD Ryzen 7 5800X3D","url":"https://ebay.test/b","category":"CPU","condition":"Used"}]}',
        encoding="utf-8",
    )
    identifiers = [{"category": "CPU", "id": "ryzen-7-5800x3d", "name": "AMD Ryzen 7 5800X3D", "aliases": ["5800 x3d"]}]

    data = build_dashboard_data(paths, identifiers)

    assert [row["key"] for row in data["summaries"]] == ["CPU:item:ryzen-7-5800x3d"]
    assert data["summaries"][0]["count"] == 2
    assert {point["condition"] for point in data["history"]["CPU:item:ryzen-7-5800x3d"]} == {"New", "Used"}


def test_dashboard_hides_legacy_whole_system_points(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"GPU:New:Newegg:pc": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":900,"source":"Newegg","title":"ArsenalPC ASUS Prime AP202 - AMD Ryzen 7-9800X3D - GeForce RTX 5070 Ti - 32GB DDR5 - Windows 11 Liquid Cooled GamingPC","url":"https://newegg.test/pc"}],'
        '"GPU:New:Newegg:card": ['
        '{"timestamp":"2026-01-02T00:00:00+00:00","price":599,"source":"Newegg","title":"ASUS PRIME GeForce RTX 5060 Ti 16GB Graphics Card","url":"https://newegg.test/card"}]}',
        encoding="utf-8",
    )

    titles = [row["title"] for row in build_dashboard_data(paths, validate_pc=True)["summaries"]]

    assert titles == ["ASUS PRIME GeForce RTX 5060 Ti 16GB Graphics Card"]


def test_dashboard_merges_exact_titles_from_multiple_listing_urls(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"GPU:New:Amazon:a": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":600,"source":"Amazon","title":"ASUS RTX 5060 Ti 16GB Graphics Card","url":"https://amazon.test/a","category":"GPU","condition":"New"}],'
        '"GPU:New:eBay:b": ['
        '{"timestamp":"2026-01-02T00:00:00+00:00","price":580,"source":"eBay","title":"ASUS RTX 5060 Ti 16GB Graphics Card","url":"https://ebay.test/b","category":"GPU","condition":"New"}]}',
        encoding="utf-8",
    )

    data = build_dashboard_data(paths)

    assert len(data["summaries"]) == 1
    assert data["summaries"][0]["count"] == 2
    assert data["warnings"][0]["kind"] == "duplicate"
    assert data["warnings"][0]["count"] == 2


def test_dashboard_validation_warns_and_hides_stale_gpu_rows(tmp_path):
    paths = dashboard_paths(tmp_path)
    paths["price_history"].write_text(
        '{"GPU:New:Amazon:adapter": ['
        '{"timestamp":"2026-01-01T00:00:00+00:00","price":20,"source":"Amazon","title":"PCIe 5.1 12V-2x6 GPU Adapter, 600W Power Connector for RTX cards","url":"https://amazon.test/adapter"}],'
        '"GPU:New:Amazon:8gb": ['
        '{"timestamp":"2026-01-02T00:00:00+00:00","price":350,"source":"Amazon","title":"MSI Ventus GeForce RTX 5060 Ti 8GB GDDR7 Graphics Card","url":"https://amazon.test/8gb"}],'
        '"GPU:New:Amazon:16gb": ['
        '{"timestamp":"2026-01-03T00:00:00+00:00","price":600,"source":"Amazon","title":"ASUS PRIME GeForce RTX 5060 Ti 16GB Graphics Card","url":"https://amazon.test/16gb"}]}',
        encoding="utf-8",
    )

    data = build_dashboard_data(paths, validate_pc=True)

    assert [row["title"] for row in data["summaries"]] == ["ASUS PRIME GeForce RTX 5060 Ti 16GB Graphics Card"]
    assert any("power adapter/cable" in warning["message"] for warning in data["warnings"])
    assert any("8GB variant" in warning["message"] for warning in data["warnings"])
