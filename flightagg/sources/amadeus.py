"""Amadeus Self-Service flight-offers adapter (enabled only when keys are set)."""
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from ..models import RawFlight
from .base import FlightSource, SourceError
from .base import urlopen as base_urlopen

CABIN_MAP = {"economy": "ECONOMY", "premium": "PREMIUM_ECONOMY", "business": "BUSINESS", "first": "FIRST"}


def _ts(iso):
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp())


def parse_offer(offer, carriers=None, cabin="economy"):
    """Map one Amadeus flight offer to a RawFlight (raises on malformed input)."""
    segs = offer["itineraries"][0]["segments"]
    first, last = segs[0], segs[-1]
    code = offer.get("validatingAirlineCodes", [first["carrierCode"]])[0]
    return RawFlight(
        flight_num=f"{first['carrierCode']}{first['number']}",
        airline=(carriers or {}).get(code, code),
        origin=first["departure"]["iataCode"], dest=last["arrival"]["iataCode"],
        d_ts=_ts(first["departure"]["at"]), a_ts=_ts(last["arrival"]["at"]),
        price=float(offer["price"]["grandTotal"]), currency=offer["price"]["currency"],
        stops=len(segs) - 1, cabin=cabin,
        url=f"https://www.google.com/travel/flights?q={first['departure']['iataCode']}+{last['arrival']['iataCode']}")


class AmadeusSource(FlightSource):
    name = "amadeus"
    host = "https://test.api.amadeus.com"

    def __init__(self, key, secret, host=None):
        self.key, self.secret = key, secret
        self.host = host or self.host
        self._token = None

    def _call(self, path, data=None, headers=None):
        req = urllib.request.Request(self.host + path, data=data, headers=headers or {})
        try:
            with base_urlopen(req, timeout=8) as r:
                return json.load(r)
        except (urllib.error.URLError, ValueError, TimeoutError) as e:
            raise SourceError(f"amadeus request failed: {e}") from e

    def _auth(self):
        if not self._token:
            body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                           "client_id": self.key, "client_secret": self.secret}).encode()
            self._token = self._call("/v1/security/oauth2/token", body)["access_token"]
        return {"Authorization": f"Bearer {self._token}"}

    def search(self, q):
        out = []
        for day in q.dates(cap=3):  # keep API usage small
            params = urllib.parse.urlencode({
                "originLocationCode": q.origin, "destinationLocationCode": q.dest,
                "departureDate": day.isoformat(), "adults": q.passengers,
                "travelClass": CABIN_MAP[q.cabin], "max": 25})
            data = self._call(f"/v2/shopping/flight-offers?{params}", headers=self._auth())
            carriers = data.get("dictionaries", {}).get("carriers", {})
            for offer in data.get("data", []):
                try:
                    out.append(parse_offer(offer, carriers, q.cabin))
                except (KeyError, IndexError, ValueError):
                    continue  # malformed offer
        return out
