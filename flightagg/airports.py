"""Free-text airport lookup over the bundled OurAirports subset (data/airports.json + data/aliases.json).

search(q)       -> ranked airport dicts (cities, states, countries, names, nicknames, IATA codes, typos)
search_full(q)  -> {"airports": [...], "groups": [...]}; every matched city/metro group is returned whole
resolve(text)   -> IATA code or None; require(text) raises AirportError with a user-facing message
The index is built once at import; a query touches only airports whose text contains it.
"""
import bisect
import json
import re
import unicodedata
from pathlib import Path

DATA = Path(__file__).parent / "data"
MAX_QUERY = 80
MAX_LIMIT = 20
_SYN = {"st": "saint", "ft": "fort", "mt": "mount", "intl": "international"}
_TRANS = str.maketrans({"ø": "o", "ß": "ss", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i"})
_APOS = re.compile(r"['’‘`´]")
_SEP = re.compile(r"[\W_]+")
_PAREN = re.compile(r"\(([A-Za-z]{3})\)\s*$")
_GENERIC = {"international", "airport", "regional", "municipal", "intl", "field", "county", "memorial", "national"}
_KIND_OUT = {"loc": "name", "kw": "alias"}
_SHORT_REGION = {"US", "CA", "AU"}  # where people write "Chicago, IL"


class AirportError(ValueError):
    pass


def norm(s):
    """Lowercase, strip diacritics/apostrophes/punctuation, expand st/ft/mt; tokens joined by single spaces."""
    s = unicodedata.normalize("NFKD", str(s).lower().translate(_TRANS))
    s = _SEP.sub(" ", _APOS.sub("", "".join(c for c in s if not unicodedata.combining(c))))
    return " ".join(_SYN.get(t, t) for t in s.split())


def _term(text, kind, weight):
    toks = tuple(norm(text).split())
    if not toks:
        return None
    bounds, pos = [], 0
    for t in toks:
        bounds.append(pos)
        pos += len(t)
    return ("".join(toks), tuple(bounds), toks, kind, weight)


class _Airport:
    __slots__ = ("rec", "idx", "rank", "pop", "terms", "blob", "tblob", "public", "city_key", "city_c")


def _short_name(name, city):
    n = re.sub(r"\s+Airport$", "", name, flags=re.I)
    if n.lower().startswith(city.lower() + " "):
        rest = n[len(city) + 1:]
        if any(w.lower() not in _GENERIC for w in rest.split()):
            return rest
    return n


def _load():
    recs = json.loads((DATA / "airports.json").read_text(encoding="utf-8"))
    cfg = json.loads((DATA / "aliases.json").read_text(encoding="utf-8"))
    popular = {c: i for i, c in enumerate(cfg["popular"])}
    alias_codes = {}
    for text, codes in cfg["aliases"].items():
        alias_codes.setdefault("".join(norm(text).split()), []).extend(codes)
    country_alias, country_keys = {}, set()
    for text, cc in cfg["countries"].items():
        country_alias.setdefault(cc, []).append(text)
        country_keys.add("".join(norm(text).split()))

    airports = []
    for rec in recs:
        a = _Airport()
        a.rec, a.idx = rec, len(airports)
        a.rank = 4 if rec["code"] in popular else rec["rank"]
        a.pop = popular.get(rec["code"], 9999)
        city = rec["city"]
        a.city_c = "".join(norm(city).split())
        a.city_key = (a.city_c, rec["region_code"] or rec["region"], rec["country_code"])
        cand = [(city, "city", 1.0), (rec["name"], "name", 0.95)]
        if rec["region"]:
            cand.append((rec["region"], "region", 0.95))
        if rec["region_code"] and rec["country_code"] in _SHORT_REGION:
            cand.append((rec["region_code"], "region", 0.95))
        cand.append((rec["country"], "country", 0.95))
        cand += [(t, "country", 0.95) for t in country_alias.get(rec["country_code"], ())]
        cand += [(k, "kw", 0.85) for k in rec.get("kw", "").split(", ") if k]
        loc = " ".join(x for x in (rec["name"], city, rec["region"], rec["region_code"], rec["country"]) if x)
        cand.append((loc, "loc", 0.8))
        terms = {}
        for text, kind, w in cand:
            t = _term(text, kind, w)
            if t and (t[0], t[3]) not in terms:
                terms[(t[0], t[3])] = t
        a.terms = tuple(terms.values())
        a.blob = "|".join(t[0] for t in a.terms)
        a.tblob = " ".join({tok for t in a.terms for tok in t[2]})
        pc = rec["region_code"] if rec["region_code"] else ""
        short = _short_name(rec["name"], city)
        label = ", ".join(x for x in (city, pc, rec["country_code"]) if x) + f" - {short} ({rec['code']})"
        a.public = {"code": rec["code"], "name": rec["name"], "city": city, "region": rec["region"],
                    "region_code": rec["region_code"], "country": rec["country"],
                    "country_code": rec["country_code"], "lat": rec["lat"], "lon": rec["lon"], "label": label}
        airports.append(a)
    by_code = {a.rec["code"]: a for a in airports}

    alias = {}
    for key, codes in alias_codes.items():
        alias[key] = [by_code[c].idx for c in codes if c in by_code]

    metros = []
    for m in cfg["metros"]:
        members = tuple(by_code[c].idx for c in m["codes"] if c in by_code)
        names = {"".join(norm(n).split()) for n in m["names"]}
        if members:
            metros.append((m["name"], names, members))
            for n in names:
                alias.setdefault(n, [])  # keeps metro names out of fuzzy "unknown word" handling
    return airports, by_code, alias, metros, popular, country_keys


_AIRPORTS, _BY_CODE, _ALIAS, _METROS, _POPULAR, _COUNTRY_KEYS = _load()
_POP_LIST = sorted((a for a in _AIRPORTS if a.rec["code"] in _POPULAR), key=lambda a: a.pop)


def _build_vocab():
    weight = {}
    for a in _AIRPORTS:
        for C, _, toks, kind, _w in a.terms:
            if kind in ("kw", "loc"):
                continue
            words = [t for t in toks if len(t) >= 4 and t.isalpha()]
            if len(toks) > 1 and len(C) >= 5 and kind in ("city", "region", "country"):
                words.append(C)
            for w in words:
                weight[w] = max(weight.get(w, 0), a.rank)
    for key in _ALIAS:
        if len(key) >= 4 and key.isalpha():
            weight[key] = max(weight.get(key, 0), 4)
    for name, names, _ in _METROS:
        for n in names:
            if len(n) >= 4:
                weight[n] = 4
    dele = {}
    for w in weight:
        dele.setdefault(w, set()).add(w)
        for i in range(len(w)):
            dele.setdefault(w[:i] + w[i + 1:], set()).add(w)
    return weight, dele, sorted(weight)


_VWEIGHT, _VDEL, _VSORT = _build_vocab()


def _osa(a, b, limit):
    """Optimal-string-alignment edit distance; returns limit+1 once it must exceed limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _correct(tok):
    if len(tok) < 4:
        return tok
    i = bisect.bisect_left(_VSORT, tok)
    if i < len(_VSORT) and _VSORT[i].startswith(tok):
        return tok  # already a valid word or prefix
    maxd = 2 if len(tok) >= 8 else 1
    cands = set(_VDEL.get(tok, ()))
    for k in range(len(tok)):
        cands |= _VDEL.get(tok[:k] + tok[k + 1:], set())
    best = None
    for w in cands:
        d = _osa(tok, w, maxd)
        if d <= maxd and (best is None or (d, -_VWEIGHT[w], w) < best[0]):
            best = ((d, -_VWEIGHT[w], w), w)
    return best[1] if best else tok


def _variants(qn):
    toks = qn.split()
    out = []
    if len(toks) == 1 and toks[0][:2] in ("st", "ft", "mt") and len(toks[0]) > 3:
        out.append(_SYN[toks[0][:2]] + toks[0][2:])  # "stlouis"
    fixed = [_correct(t) for t in toks]
    if fixed != toks:
        out.append(" ".join(fixed))
    if len(toks) > 1:
        c = _correct("".join(toks))
        if c != "".join(toks):
            out.append(c)
    return out


def _quality(term, Q, QT):
    C, B, T = term[0], term[1], term[2]
    if C == Q:
        return 100
    if C.startswith(Q):
        return 80
    if Q in C:
        for b in B:
            if b and C.startswith(Q, b):
                return 60
    if len(QT) > 1 and all(any(t.startswith(q) for t in T) for q in QT):
        return 50
    return 0


def _collect(qn):
    """Score every airport against one normalized query. -> (scores{idx: (score, kind)}, groups, strong)."""
    QT = qn.split()
    Q = "".join(QT)
    scores = {}

    def put(idx, s, kind):
        if idx not in scores or scores[idx][0] < s:
            scores[idx] = (s, kind)

    if len(Q) == 3 and Q.isalpha() and Q.upper() in _BY_CODE and Q not in _COUNTRY_KEYS:
        put(_BY_CODE[Q.upper()].idx, 1000, "code")
    for i, idx in enumerate(_ALIAS.get(Q, ())):
        put(idx, 200 - i, "alias")
    multi = len(QT) > 1
    exact_city, strong = [], 0
    for a in (_POP_LIST if len(Q) == 1 else _AIRPORTS):  # 1 letter matches everything: popular only
        if Q not in a.blob and not (multi and all(t in a.tblob for t in QT)):
            continue
        best, bk = 0, None
        for term in a.terms:
            q = _quality(term, Q, QT)
            if q:
                s = q * term[4]
                if s > best:
                    best, bk = s, term[3]
                if q == 100 and term[3] == "city":
                    exact_city.append(a)
        if best:
            if best >= 45 and bk != "loc":
                strong += 1
            put(a.idx, best + 3 * a.rank, _KIND_OUT.get(bk, bk))

    groups, covered = [], set()
    exact, prefix = [], []
    for name, names, members in _METROS:
        if Q in names:
            exact.append((name, members, True))
        elif len(Q) >= 3 and any(n.startswith(Q) for n in names):
            prefix.append((name, members, False))
    for name, members, ex in exact + prefix:
        groups.append({"name": name, "members": list(members), "exact": ex})
        covered.update(members)
    if len(Q) >= 3:
        buckets = {}
        for a in exact_city:
            buckets.setdefault(a.city_key, {})[a.idx] = a
        for key, mem in buckets.items():
            if len(mem) > 1 and not set(mem) <= covered:
                ordered = sorted(mem.values(), key=lambda a: (-a.rank, a.pop, a.rec["name"]))
                first = ordered[0].rec
                groups.append({"name": f"{first['city']}, {first['region_code'] or first['country_code']}",
                               "members": [a.idx for a in ordered], "exact": True})
    return scores, groups, strong


def _run(q, limit):
    """-> (rows[(idx, kind, group_name|None, score)], groups[{name, count, codes, exact}])."""
    qn = norm(str(q or "")[:MAX_QUERY])
    if not qn:
        return [], []
    scores, groups, strong = _collect(qn)
    if not groups and strong < 3:
        for var in _variants(qn):
            s2, g2, _ = _collect(var)
            for idx, (s, _k) in s2.items():
                if idx not in scores:
                    scores[idx] = (s - 40, "fuzzy")
            groups += g2
    order = sorted(scores, key=lambda i: (-scores[i][0], _AIRPORTS[i].pop, _AIRPORTS[i].rec["name"]))
    rows, placed, group_of, out_groups = [], set(), {}, []

    def place(idx, kind):
        placed.add(idx)
        rows.append([idx, kind])

    for idx in order:
        if scores[idx][1] == "code":
            place(idx, "code")
    for g in groups:
        new = [i for i in g["members"] if i not in placed]
        if len(placed) + len(new) > MAX_LIMIT or any(o["name"] == g["name"] for o in out_groups):
            continue
        for pos, idx in enumerate(g["members"]):
            if idx not in placed:
                place(idx, scores[idx][1] if idx in scores else "city")
            group_of.setdefault(idx, g["name"])
        out_groups.append({"name": g["name"], "count": len(g["members"]),
                           "codes": [_AIRPORTS[i].rec["code"] for i in g["members"]], "exact": g["exact"]})
    target = min(MAX_LIMIT, max(limit, len(placed)))
    skip = ("region", "country") if any(g["exact"] for g in out_groups) else ()  # state/country spill-over is noise
    for idx in order:
        if len(placed) >= target:
            break
        if idx not in placed and scores[idx][1] not in skip:
            place(idx, scores[idx][1])
    return [(i, k, group_of.get(i), scores.get(i, (0,))[0]) for i, k in rows], out_groups


def _public(a, match, group=None):
    return {**a.public, "match": match, "group": group}


def search_full(q, limit=8):
    limit = max(1, min(int(limit), MAX_LIMIT))
    if not str(q or "").strip():
        return {"airports": [_public(a, "popular") for a in _POP_LIST[:limit]], "groups": []}
    rows, groups = _run(q, limit)
    return {"airports": [_public(_AIRPORTS[i], k, g) for i, k, g, _ in rows],
            "groups": [{k: v for k, v in g.items() if k != "exact"} for g in groups]}


def search(q, limit=8):
    return search_full(q, limit)["airports"]


def get(code):
    a = _BY_CODE.get(str(code or "").strip().upper())
    return _public(a, "code") if a else None


def resolve(text):
    """Free text (or 'Chicago, IL - O'Hare (ORD)') -> IATA code, or None when unknown or ambiguous."""
    s = str(text or "").strip()[:MAX_QUERY]
    if not s:
        return None
    m = _PAREN.search(s)
    if m and m[1].upper() in _BY_CODE:
        return m[1].upper()
    if len(s) == 3 and s.upper() in _BY_CODE and s.lower() not in _COUNTRY_KEYS:
        return s.upper()
    rows, groups = _run(s, 3)
    if not rows:
        return None
    idx, kind, group, score = rows[0]
    if kind in ("code", "alias") or (group and (len(groups) == 1 or groups[0]["exact"])):
        return _AIRPORTS[idx].rec["code"]
    if len(norm(s).replace(" ", "")) < 3:
        return None  # too short to trust a bare prefix match
    if len(rows) == 1:
        return _AIRPORTS[idx].rec["code"]
    a, b = _AIRPORTS[rows[0][0]], _AIRPORTS[rows[1][0]]
    if score - rows[1][3] >= 3 or a.city_key == b.city_key:
        return a.rec["code"]
    return None


def require(text, what="airport"):
    """resolve() or raise AirportError with the message shown to API/CLI users."""
    code = resolve(text)
    if code:
        return code
    shown = str(text or "").strip()[:40]
    if not shown:
        raise AirportError(f"Enter the {what} (a city or airport code).")
    top = search(shown, 3)
    if top and top[0]["match"] != "fuzzy":
        opts = ", ".join(f"{a['city']} {a['code']}" for a in top)
        raise AirportError(f"'{shown}' matches several airports ({opts}). Pick one from the list or use an airport code.")
    raise AirportError(f"Couldn't find an airport matching '{shown}'. Try a city or airport code.")
