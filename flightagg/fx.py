"""Static FX table (units per 1 USD). Demo-grade, not live rates.

TODO: pull real rates from a free FX API and cache them daily. app.js has a copy of this table, keep in sync till then.
"""

RATES = {"USD": 1.0, "EUR": 0.92, "GBP": 0.79, "CAD": 1.36, "AUD": 1.52, "JPY": 150.0, "MXN": 17.0}
DISCLAIMER = "Exchange rates are static estimates and may differ from the rates the provider charges."


def convert(amount, cur, to):
    cur, to = cur.upper(), to.upper()
    if cur not in RATES or to not in RATES:
        raise ValueError(f"unsupported currency: {cur if cur not in RATES else to}")
    return amount / RATES[cur] * RATES[to]
