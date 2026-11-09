class SourceError(Exception):
    """Raised by a source when it cannot return results.

    permanent=True tells the collector not to retry (auth failure, quota, ...).
    """

    def __init__(self, message="", permanent=False):
        super().__init__(message)
        self.permanent = permanent


class FlightSource:
    """Protocol: set `name`, implement `search(q: SearchQuery) -> list[RawFlight]`."""

    name = "source"
    max_dates = None  # optional cap on departure dates per search (quota-limited APIs)

    def search(self, q):
        raise NotImplementedError


def _ssl_context():
    # Prefer certifi's CA bundle: some Windows cert stores hold an expired root that breaks
    # verification of otherwise-valid sites (seen with serpapi.com). Falls back to system store.
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_CTX = None


def urlopen(req, timeout=8):
    import urllib.request
    global _CTX
    if _CTX is None:
        _CTX = _ssl_context()
    return urllib.request.urlopen(req, timeout=timeout, context=_CTX)
