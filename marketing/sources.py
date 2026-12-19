"""Read-only provider adapters. Only aggregate, allowlisted values cross this boundary."""

import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import google.auth
import requests
from catalog import CAMPAIGNS, CHANNELS, CONVERSIONS, GA, TERMS, count, label, metric
from google.auth import impersonated_credentials
from google.auth.transport.requests import AuthorizedSession

PANAMA = timezone(timedelta(hours=-5))
GOOGLE_SCOPES = {
    "GA4": "https://www.googleapis.com/auth/analytics.readonly",
    "Search Console": "https://www.googleapis.com/auth/webmasters.readonly",
}


def secret(name):
    value = (Path("/run/private") / name).read_text().strip()
    if not value:
        raise ValueError(name)
    return value


def client(source):
    if source == "VentaGO":
        session = requests.Session()
        session.headers["API-Key"] = secret("newrelic")
    else:
        target = os.environ["GOOGLE_READER"]
        if not re.fullmatch(r"[a-z0-9.-]+@[a-z0-9.-]+\.gserviceaccount\.com", target):
            raise ValueError("Google reader")
        adc, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        scoped = impersonated_credentials.Credentials(
            source_credentials=adc,
            target_principal=target,
            target_scopes=[GOOGLE_SCOPES[source]],
            lifetime=300,
        )
        session = AuthorizedSession(scoped)
    session.trust_env = False
    return session


def post(session, url, body):
    response = session.post(url, json=body, timeout=(6, 45), allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("provider refused query")
    return response.json()


def analytics(session, report, day):
    prop = os.environ["GA4_PROPERTY_ID"]
    count(prop)
    dims = GA[report]
    primary = "screenPageViews" if report in ("overview", "pages", "traffic") else "eventCount"
    metrics = [primary, "activeUsers", "sessions"]
    data = post(
        session,
        f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport",
        {
            "dateRanges": [{"startDate": str(day), "endDate": str(day)}],
            "dimensions": [{"name": key} for key in dims],
            "metrics": [{"name": key} for key in metrics],
            "orderBys": [{"metric": {"metricName": primary}, "desc": True}],
            "limit": "500",
        },
    )
    meta = data["metadata"]
    if meta.get("timeZone") != "America/Panama":
        raise ValueError("property timezone")
    rows = []
    for row in data.get("rows", []):
        item = {
            k: label(v["value"], allowed)
            for (k, allowed), v in zip(dims.items(), row.get("dimensionValues", []), strict=True)
        }
        item.update({k: count(v["value"]) for k, v in zip(metrics, row["metricValues"], strict=True)})
        rows.append(item)
    limited = (
        data.get("rowCount", 0) > len(rows)
        or meta.get("subjectToThresholding")
        or meta.get("samplingMetadatas")
        or meta.get("dataLossFromOtherRow")
    )
    return rows, bool(limited)


def search(session, report, day):
    sample = report == "keywords"
    data = post(
        session,
        "https://www.googleapis.com/webmasters/v3/sites/sc-domain%3Aventago.app/searchAnalytics/query",
        {
            "startDate": str(day),
            "endDate": str(day),
            "type": "web",
            "dataState": "final",
            "dimensions": ["query" if sample else "date"],
            "rowLimit": 250,
            "dimensionFilterGroups": [
                {
                    "filters": [
                        {
                            "dimension": "page",
                            "operator": "includingRegex",
                            "expression": r"^https://ventago\.app/",
                        }
                    ]
                }
            ],
        },
    )
    if "responseAggregationType" not in data and "rows" not in data:
        raise ValueError("invalid search report")
    rows = []
    for row in data.get("rows", []):
        key = " ".join(row["keys"][0].lower().split())
        if sample and (not key or len(key) > 95 or not set(key.split()) <= TERMS):
            continue
        if not sample and key != str(day):
            raise ValueError("unexpected date")
        rows.append(
            dict(key=key, **{k: metric(row[k]) for k in ("clicks", "impressions", "position", "ctr")})
        )
    return rows, sample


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
    if len(results) >= 5000:
        raise RuntimeError("facet cap")
    days = {start + timedelta(days=i): [] for i in range((end - start).days + 1)}
    for row in results:
        ordinal, event, channel, campaign = row["facet"]
        day = date(1970, 1, 1) + timedelta(days=int(ordinal))
        days[day].append(
            dict(
                event=label(event, CONVERSIONS),
                channel=label(channel, CHANNELS),
                campaign=label(campaign, CAMPAIGNS),
                count=count(row["total"]),
                baseCents=count(row["baseCents"]),
                taxCents=count(row["taxCents"]),
            )
        )
    return {day: (rows, False) for day, rows in days.items()}
