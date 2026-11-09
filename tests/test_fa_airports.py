import time

import pytest

from fa_helpers import FLIGHT_DAY, FakeSource, raw, signup
from flightagg import __main__ as cli
from flightagg import airports


def codes(q, limit=8):
    return [a["code"] for a in airports.search(q, limit)]


@pytest.mark.parametrize("q", ["ohare", "O'Hare", "o hare", "OHARE", "Chicago O'Hare", "o'hare airport"])
def test_ohare_spellings_find_ord_first(q):
    assert codes(q)[0] == "ORD"
    assert airports.resolve(q) == "ORD"


def test_dataset_is_trimmed_but_broad():
    assert 2000 <= len(airports._AIRPORTS) <= 4500
    for c in ("ORD", "JFK", "LHR", "HND", "ZRH", "GRU", "SYD", "DXB"):
        assert airports.get(c)["code"] == c


def test_chicago_lists_both_airports():
    assert codes("chicago")[:2] == ["ORD", "MDW"]


def test_state_returns_state_airports_with_ord_near_top():
    r = airports.search("illinois", 8)
    assert r[0]["code"] == "ORD" and {"MDW", "SPI"} <= {a["code"] for a in r}
    assert all(a["region"] == "Illinois" for a in r) and all(a["match"] == "region" for a in r)


def test_country_returns_biggest_airports():
    r = airports.search("japan", 10)
    assert {"HND", "NRT", "KIX"} <= {a["code"] for a in r}
    assert all(a["country_code"] == "JP" and a["match"] == "country" for a in r)
    assert codes("usa")[0] == "ATL"  # country alias wins over the USA airport code
    assert codes("uk")[0] == "LHR"


def test_nickname_and_name_matches():
    assert codes("heathrow")[0] == "LHR"
    assert codes("midway")[0] == "MDW"
    assert codes("vegas")[0] == "LAS"
    assert codes("philly")[0] == "PHL"
    assert codes("kennedy")[0] == "JFK"
    assert airports.search("heathrow")[0]["match"] == "alias"


@pytest.mark.parametrize("q", ["newyork", "new york", "New York", "nyc", "new york city"])
def test_new_york_spellings(q):
    assert set(codes(q)[:3]) == {"JFK", "LGA", "EWR"}


@pytest.mark.parametrize("q", ["st louis", "saint louis", "St. Louis", "stlouis"])
def test_saint_equivalence(q):
    assert codes(q)[0] == "STL"


def test_ft_and_mt_equivalence():
    assert "FLL" in codes("ft lauderdale") and "MHU" in codes("mt hotham")


def test_san_francisco_nicknames():
    for q in ("sf", "san fran", "san francisco", "SFO"):
        assert codes(q)[0] == "SFO" and {"OAK", "SJC"} <= set(codes(q))
    assert codes("la")[0] == "LAX" and codes("los angeles")[0] == "LAX"
    assert codes("LAX")[0] == "LAX" and codes("losangeles")[0] == "LAX"
    assert codes("vegas") and codes("dc")[:2] == ["IAD", "DCA"]


def test_diacritics_are_ignored():
    for q in ("zurich", "Zürich", "ZURICH"):
        assert codes(q)[0] == "ZRH"
    for q in ("sao paulo", "São Paulo", "saopaulo"):
        assert codes(q)[0] == "GRU"
    assert airports.norm("Ærø Øl Straße Łódź") == "aero ol strasse lodz"


@pytest.mark.parametrize("q,want", [("chigago", "ORD"), ("losangeles", "LAX"), ("los angelas", "LAX"),
                                    ("londn", "LHR"), ("newyrok", "JFK"), ("san fransisco", "SFO"),
                                    ("frankfrut", "FRA"), ("amsterdan", "AMS")])
def test_typos(q, want):
    r = airports.search(q)
    assert r and r[0]["code"] == want, [a["code"] for a in r]
    assert airports.resolve(q) == want


def test_fuzzy_is_labelled_and_does_not_invent_matches():
    assert airports.search("chigago")[0]["match"] == "fuzzy"
    assert airports.search("qzxwvu") == []
    assert airports.search("xyz") == [] and airports.resolve("xyz") is None


@pytest.mark.parametrize("q", ["jfk", "JFK", "Jfk", "ord", "lhr"])
def test_iata_case_insensitive_first(q):
    r = airports.search(q)
    assert r[0]["code"] == q.upper() and r[0]["match"] == "code"
    assert airports.resolve(q) == q.upper()


def test_empty_and_whitespace_queries_return_popular():
    for q in ("", "   ", None):
        r = airports.search(q)
        assert len(r) == 8 and r[0]["code"] == "ATL" and all(a["match"] == "popular" for a in r)
    assert airports.resolve("") is None and airports.resolve(None) is None
    assert airports.search("!!!") == []


def test_huge_and_hostile_queries_are_cheap_and_safe():
    t = time.perf_counter()
    for q in ("a" * 100_000, "chicago " * 5_000, "'; DROP TABLE x;--", "\x00\x01", "é" * 50_000):
        assert isinstance(airports.search(q), list)
        airports.resolve(q)
    assert time.perf_counter() - t < 1.0


def test_result_shape_and_label():
    a = airports.search("ohare")[0]
    assert {"code", "name", "city", "region", "country", "label", "match", "group"} <= set(a)
    assert a["label"] == "Chicago, IL, US - O'Hare International (ORD)"
    assert a["city"] == "Chicago" and a["region"] == "Illinois" and a["country"] == "United States"
    assert airports.get("lhr")["label"].endswith("Heathrow (LHR)") and airports.get("QQQ") is None


def test_ranking_prefers_bigger_airports():
    r = airports.search("springfield", 8)
    assert r and r[0]["code"] in {"SPI", "SGF", "SPG", "SGH"}
    assert airports.search("london")[0]["code"] == "LHR"


def test_limit_is_respected_for_plain_queries():
    assert len(airports.search("japan", 3)) == 3
    assert len(airports.search("japan", 500)) == airports.MAX_LIMIT
    assert len(airports.search("japan", 0)) == 1


# ---- metro groups -------------------------------------------------------
METROS = [
    ("New York", {"JFK", "LGA", "EWR"}, "New York, NY"),
    ("london", {"LHR", "LGW", "STN", "LTN", "LCY", "SEN"}, "London, GB"),
    ("chicago", {"ORD", "MDW"}, "Chicago, IL"),
    ("washington", {"IAD", "DCA", "BWI"}, "Washington, DC"),
    ("paris", {"CDG", "ORY"}, "Paris, FR"),
    ("tokyo", {"HND", "NRT"}, "Tokyo, JP"),
    ("los angeles", {"LAX", "BUR", "LGB", "SNA", "ONT"}, "Los Angeles, CA"),
    ("milan", {"MXP", "LIN", "BGY"}, "Milan, IT"),
    ("moscow", {"SVO", "DME", "VKO"}, "Moscow, RU"),
]


@pytest.mark.parametrize("q,members,name", METROS)
@pytest.mark.parametrize("limit", [1, 2, 8])
def test_metro_group_is_returned_whole_and_first(q, members, name, limit):
    r = airports.search_full(q, limit)
    n = len(members)
    head = r["airports"][:n]
    assert {a["code"] for a in head} == members, [a["code"] for a in r["airports"]]
    assert all(a["group"] == name for a in head)
    assert r["groups"][0] == {"name": name, "count": n, "codes": [a["code"] for a in head]}
    assert len(r["airports"]) >= n and len(r["airports"]) <= airports.MAX_LIMIT


def test_group_members_ordered_biggest_first_and_resolve_picks_primary():
    assert airports.search_full("new york")["groups"][0]["codes"] == ["JFK", "LGA", "EWR"]
    assert airports.search_full("london")["groups"][0]["codes"][0] == "LHR"
    assert airports.resolve("london") == "LHR" and airports.resolve("washington") == "IAD"
    assert airports.resolve("Los Angeles") == "LAX" and airports.resolve("tokyo") == "HND"


def test_group_labels_do_not_leak_onto_other_hits():
    r = airports.search_full("london", 12)["airports"]
    yxu = next(a for a in r if a["code"] == "YXU")  # London, Ontario is not part of the metro
    assert yxu["group"] is None
    assert all(a["group"] is None for a in airports.search("illinois"))


def test_partial_and_typo_metro_names_still_group():
    assert set(codes("new yo", 1)) == {"JFK", "LGA", "EWR"}
    assert set(codes("los ang", 1)) == {"LAX", "BUR", "LGB", "SNA", "ONT"}
    assert set(codes("londn", 1)) >= {"LHR", "SEN"}
    assert airports.search_full("newyork")["groups"][0]["name"] == "New York, NY"


def test_exact_code_stays_first_and_keeps_its_group():
    r = airports.search_full("lax", 1)
    assert r["airports"][0]["code"] == "LAX" and r["airports"][0]["match"] == "code"
    assert r["groups"][0]["name"] == "Los Angeles, CA" and len(r["airports"]) == 5
    assert [a["code"] for a in airports.search_full("jfk", 5)["airports"]][0] == "JFK"


def test_dataset_municipality_groups_work_without_curation():
    # Not in the curated metro list: two airports share the municipality, still grouped.
    r = airports.search_full("rio de janeiro", 1)
    assert {"GIG", "SDU"} <= {a["code"] for a in r["airports"]}
    auto = [(g["name"], g["codes"]) for g in airports.search_full("honolulu", 1)["groups"]]
    assert all(len(c) > 1 for _, c in auto)


def test_state_and_country_queries_have_no_groups():
    assert airports.search_full("illinois")["groups"] == []
    assert airports.search_full("japan")["groups"] == []
    assert airports.search_full("")["groups"] == []


# ---- resolve ------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("JFK", "JFK"), ("jfk", "JFK"), ("  lax  ", "LAX"),
    ("New York (JFK)", "JFK"), ("New York (jfk) ", "JFK"),
    ("Chicago, IL - O'Hare (ORD)", "ORD"), ("Chicago, IL, US - O'Hare International (ORD)", "ORD"),
    ("Chicago, IL, US - Midway International (MDW)", "MDW"),
    ("ohare", "ORD"), ("heathrow", "LHR"), ("chicago", "ORD"), ("paris france", "CDG"),
    ("illinois", "ORD"), ("st louis", "STL"),
])
def test_resolve_formats(text, want):
    assert airports.resolve(text) == want


@pytest.mark.parametrize("text", ["", "   ", "xyz", "zzzzzz", "12345", "JF", "a", "japan", "texas", "!!!", "New York (QQQ)"])
def test_resolve_rejects_unknown_or_ambiguous(text):
    assert airports.resolve(text) is None


def test_require_messages():
    with pytest.raises(airports.AirportError, match=r"Couldn't find an airport matching 'xyz'\. Try a city or airport code\."):
        airports.require("xyz")
    with pytest.raises(airports.AirportError, match="several airports"):
        airports.require("japan")
    with pytest.raises(airports.AirportError, match="Enter the origin"):
        airports.require("", "origin")
    assert airports.require("ohare") == "ORD"


def test_search_latency_under_50ms():
    queries = ["ohare", "newyork", "illinois", "japan", "chigago", "st louis", "zurich", "a", "united states", "la",
               "san fransisco", "xyz", "london heathrow", "chicago il", "mexico", "JFK"]
    airports.search("warmup")
    for q in queries:
        best = min(_timed(q) for _ in range(3))
        assert best < 0.05, (q, best)


def _timed(q):
    t = time.perf_counter()
    airports.search_full(q, 8)
    return time.perf_counter() - t


# ---- API ----------------------------------------------------------------
@pytest.fixture
def anon(make_app):
    return make_app([FakeSource("fake", [])]).test_client()


def test_airports_endpoint_is_public(anon):
    r = anon.get("/api/airports?q=ohare")
    assert r.status_code == 200
    body = r.get_json()
    assert body["airports"][0]["code"] == "ORD" and body["groups"] == []
    assert body["airports"][0]["label"] == "Chicago, IL, US - O'Hare International (ORD)"


def test_airports_endpoint_empty_query_lists_popular(anon):
    for url in ("/api/airports", "/api/airports?q=", "/api/airports?q=%20"):
        a = anon.get(url).get_json()["airports"]
        assert len(a) == 8 and a[0]["code"] == "ATL"


def test_airports_endpoint_limit_cap_and_junk(anon):
    assert len(anon.get("/api/airports?q=japan&limit=3").get_json()["airports"]) == 3
    assert len(anon.get("/api/airports?q=japan&limit=999").get_json()["airports"]) == 20
    assert len(anon.get("/api/airports?q=japan&limit=0").get_json()["airports"]) == 1
    assert len(anon.get("/api/airports?q=japan&limit=abc").get_json()["airports"]) == 8
    assert anon.get("/api/airports?q=" + "x" * 50_000).get_json()["airports"] == []
    assert anon.get("/api/airports?q=zzzzzz").get_json() == {"airports": [], "groups": []}


def test_airports_endpoint_returns_whole_metro_despite_limit(anon):
    body = anon.get("/api/airports?q=london&limit=2").get_json()
    assert {"LHR", "LGW", "STN", "LTN", "LCY", "SEN"} == {a["code"] for a in body["airports"][:6]}
    assert body["groups"] == [{"name": "London, GB", "count": 6, "codes": ["LHR", "LGW", "STN", "LTN", "LCY", "SEN"]}]
    ny = anon.get("/api/airports?q=new%20york&limit=1").get_json()
    assert [a["code"] for a in ny["airports"]] == ["JFK", "LGA", "EWR"]
    assert {a["group"] for a in ny["airports"]} == {"New York, NY"}


@pytest.fixture
def env(make_app):
    seen = []

    def flights(q):
        seen.append(q)
        return [raw(origin=q.origin, dest=q.dest, cabin=q.cabin)]
    c = make_app([FakeSource("fake", flights)]).test_client()
    signup(c)
    c.seen = seen
    return c


def test_search_accepts_free_text_and_echoes_airports(env):
    r = env.get(f"/api/search?origin=ohare&dest=New%20York&date={FLIGHT_DAY}")
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert (env.seen[0].origin, env.seen[0].dest) == ("ORD", "JFK")
    assert body["origin_airport"]["code"] == "ORD" and "O'Hare" in body["origin_airport"]["label"]
    assert body["dest_airport"]["code"] == "JFK" and body["dest_airport"]["city"] == "New York"
    assert body["flights"][0]["origin"] == "ORD"


def test_search_label_roundtrip_and_exact_codes_unchanged(env):
    r = env.get("/api/search", query_string={"origin": "Chicago, IL, US - O'Hare International (ORD)",
                                              "dest": "lax", "date": FLIGHT_DAY})
    assert r.status_code == 200
    assert (env.seen[-1].origin, env.seen[-1].dest) == ("ORD", "LAX")
    body = env.get(f"/api/search?origin=JFK&dest=LAX&date={FLIGHT_DAY}").get_json()
    assert body["origin_airport"]["code"] == "JFK" and body["dest_airport"]["code"] == "LAX"


@pytest.mark.parametrize("params,bad", [({"origin": "xyz", "dest": "LAX"}, "xyz"),
                                        ({"origin": "JFK", "dest": "qwertyuiop"}, "qwertyuiop"),
                                        ({"origin": "", "dest": "LAX"}, "origin"),
                                        ({"origin": "JFK"}, "destination")])
def test_search_garbage_is_400_with_message(env, params, bad):
    r = env.get("/api/search", query_string={**params, "date": FLIGHT_DAY})
    assert r.status_code == 400 and bad in r.get_json()["error"]
    assert env.seen == []


def test_search_garbage_message_matches_spec(env):
    r = env.get("/api/search", query_string={"origin": "xyz", "dest": "LAX", "date": FLIGHT_DAY})
    assert r.get_json()["error"] == "Couldn't find an airport matching 'xyz'. Try a city or airport code."


def test_search_ambiguous_text_is_400_listing_options(env):
    r = env.get("/api/search", query_string={"origin": "japan", "dest": "LAX", "date": FLIGHT_DAY})
    assert r.status_code == 400 and "several airports" in r.get_json()["error"]


def test_search_same_airport_after_resolution_is_400(env):
    r = env.get("/api/search", query_string={"origin": "ohare", "dest": "ORD", "date": FLIGHT_DAY})
    assert r.status_code == 400


def test_saved_search_accepts_free_text(env):
    r = env.post("/api/saved-searches", json={"origin": "ohare", "dest": "heathrow", "max_price": 500})
    assert r.status_code == 201, r.get_json()
    s = r.get_json()["search"]
    assert (s["origin"], s["dest"]) == ("ORD", "LHR")
    assert s["origin_airport"]["code"] == "ORD" and s["dest_airport"]["city"] == "London"
    bad = env.post("/api/saved-searches", json={"origin": "xyz", "dest": "LAX", "max_price": 500})
    assert bad.status_code == 400 and "Couldn't find an airport" in bad.get_json()["error"]


def test_cli_search_resolves_free_text(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FLIGHTAGG_SOURCES", "demo")
    rc = cli.main(["search", "ohare", "heathrow", "2030-01-15", "--db", str(tmp_path / "c.db")])
    out = capsys.readouterr().out
    assert rc == 0 and "demo: ok" in out


def test_cli_search_rejects_unknown_airport(tmp_path, capsys):
    rc = cli.main(["search", "xyz", "LAX", "2030-01-15", "--db", str(tmp_path / "c.db")])
    assert rc == 2 and "Couldn't find an airport matching 'xyz'" in capsys.readouterr().out
