"""Only aggregate certificate conversion telemetry leaves the source."""

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from catalog import aggregate, count

PANAMA = timezone(timedelta(hours=-5))


def secret(name):
    value = (Path("/run/private") / name).read_text().strip()
    if not value:
        raise ValueError(name)
    return value


def client():
    session = requests.Session()
    session.trust_env = False
    session.headers["API-Key"] = secret("newrelic")
    return session


def post(session, url, body):
    response = session.post(url, json=body, timeout=(6, 45), allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("provider refused query")
    return response.json()


def conversions(session, start, end, now):
    # Explicit epoch milliseconds avoid timezone/relative-date ambiguity in NRQL.
    def midnight(day):
        return int(datetime.combine(day, datetime.min.time(), PANAMA).timestamp() * 1000)

    until = min(midnight(end + timedelta(days=1)), int(now.timestamp() * 1000))
    nrql = (
        "SELECT count(*) AS total, sum(vgBaseCents) AS baseCents, sum(vgTaxCents) AS taxCents "
        "FROM Log WHERE service='orders-service' AND message='signature_conversion' "
        "FACET floor((timestamp - 18000000) / 86400000), vgConversion, vgChannel, vgCampaign "
        f"SINCE {midnight(start)} UNTIL {until} LIMIT MAX"
    )
    host = {"us": "api", "eu": "api.eu", "jp": "api.jp"}[os.environ.get("NR_REGION", "us")]
    data = post(
        session,
        f"https://{host}.newrelic.com/graphql",
        {
            "query": "query($id:Int!,$q:Nrql!){actor{account(id:$id){nrql(query:$q,timeout:40){results}}}}",
            "variables": {"id": count(os.environ["NR_ACCOUNT_ID"]), "q": nrql},
        },
    )
    if data.get("errors"):
        raise RuntimeError("partial NRQL response")
    results = data["data"]["actor"]["account"]["nrql"]["results"]
    if not isinstance(results, list) or len(results) >= 5000:
        raise RuntimeError("facet cap")
    days = {start + timedelta(days=i): [] for i in range((end - start).days + 1)}
    for row in results:
        ordinal, event, channel, campaign = row["facet"]
        day = date(1970, 1, 1) + timedelta(days=int(ordinal))
        days[day].append(
            aggregate(
                dict(
                    event=event,
                    channel=channel,
                    campaign=campaign,
                    count=row["total"],
                    baseCents=row["baseCents"],
                    taxCents=row["taxCents"],
                )
            )
        )
    return {day: (rows, False) for day, rows in days.items()}
