"""Read-only Azure calls with the VM's managed identity: no stored cloud credentials anywhere."""
from datetime import datetime, timezone

import httpx

IMDS = "http://169.254.169.254/metadata/identity/oauth2/token"
ARM = "https://management.azure.com"


def token(resource: str) -> str:
    r = httpx.get(IMDS, params={"api-version": "2018-02-01", "resource": resource}, headers={"Metadata": "true"}, timeout=10, trust_env=False)
    r.raise_for_status()
    return r.json()["access_token"]


def resources(subscription: str) -> list[dict]:
    head, url, out = {"Authorization": f"Bearer {token(ARM + '/')}"}, f"{ARM}/subscriptions/{subscription}/resources?api-version=2021-04-01", []
    while url:
        r = httpx.get(url, headers=head, timeout=30)
        r.raise_for_status()
        out += r.json()["value"]
        url = r.json().get("nextLink")
    return out


def month_cost(subscription: str) -> dict:
    body = {"type": "ActualCost", "timeframe": "MonthToDate", "dataset": {"granularity": "None", "aggregation": {"total": {"name": "Cost", "function": "Sum"}},
                                                                         "grouping": [{"type": "Dimension", "name": "ServiceName"}]}}
    r = httpx.post(f"{ARM}/subscriptions/{subscription}/providers/Microsoft.CostManagement/query?api-version=2023-11-01", json=body,
                   headers={"Authorization": f"Bearer {token(ARM + '/')}"}, timeout=30)
    r.raise_for_status()
    p = r.json()["properties"]
    at = {c["name"]: i for i, c in enumerate(p["columns"])}
    by = {row[at["ServiceName"]]: row[at["Cost"]] for row in p["rows"]}
    return {"month": datetime.now(timezone.utc).date().replace(day=1), "amount": sum(by.values()), "by_service": by,
            "currency": p["rows"][0][at["Currency"]] if p["rows"] else "unknown"}
