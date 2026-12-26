"""Reads what a signed-in Azure subscription is allowed to do. Creates, registers and changes nothing.

    .tools/az/bin/python scripts/azure-inspect.py [SUBSCRIPTION_ID]

Every call is a GET, except the Cost Management query, which Azure defines as a POST that only reads. Anything that can't be read is
reported as unknown, never guessed. Ids, names and addresses aren't printed."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AZ = str(Path(__file__).resolve().parents[1] / ".tools/az/bin/az")
ARM = "https://management.azure.com"
SIZES = ("Standard_B2ats_v2", "Standard_B2pts_v2", "Standard_B1s", "Standard_B2as_v2")
PROVIDERS = ("Microsoft.Compute", "Microsoft.Network", "Microsoft.Storage", "Microsoft.KeyVault", "Microsoft.DBforPostgreSQL", "Microsoft.ManagedIdentity", "Microsoft.Consumption", "Microsoft.CostManagement")


class Unknown(Exception):
    pass


def az(*args):
    r = subprocess.run([AZ, *args, "-o", "json", "--only-show-errors"], capture_output=True, text=True, timeout=120)
    if r.returncode:
        text = r.stderr.strip().splitlines()
        raise Unknown(text[-1][:200] if text else "no answer")
    return json.loads(r.stdout or "null")


def get(path):
    return az("rest", "--method", "get", "--url", ARM + path)


def attempt(f, *a):
    try:
        return f(*a)
    except (Unknown, KeyError, ValueError, TypeError, subprocess.TimeoutExpired) as e:
        return Unknown(str(e) or type(e).__name__)


def show(label, value, text=lambda v: v):
    print(f"{label:<30} {'unknown: ' + str(value) if isinstance(value, Unknown) else text(value)}")


def main():
    accounts = attempt(az, "account", "list", "--all")
    if isinstance(accounts, Unknown) or not accounts:
        sys.exit("Not signed in, or no subscription. Run: .tools/az/bin/az login")
    chosen = [a for a in accounts if len(sys.argv) < 2 or a["id"] == sys.argv[1]]
    if len(chosen) != 1:
        print("Several subscriptions; run again with one id:" if chosen else "No such subscription:")
        for a in accounts:
            print(" ", a["id"], a["name"], a["state"])
        return
    sub = f"/subscriptions/{chosen[0]['id']}"
    s = attempt(get, f"{sub}?api-version=2022-12-01")
    show("Subscription", s, lambda v: f"{v['displayName']}, {v['state']}")
    show("Offer (quota id)", s, lambda v: v["subscriptionPolicies"]["quotaId"])
    show("Spending limit", s, lambda v: v["subscriptionPolicies"]["spendingLimit"])

    def cost():
        body = {"type": "ActualCost", "timeframe": "MonthToDate", "dataset": {"granularity": "None", "aggregation": {"t": {"name": "Cost", "function": "Sum"}}}}
        p = az("rest", "--method", "post", "--url", f"{ARM}{sub}/providers/Microsoft.CostManagement/query?api-version=2023-11-01", "--body", json.dumps(body))["properties"]
        return " ".join(map(str, p["rows"][0])) if p["rows"] else "nothing yet"

    def regions():
        found = set()
        for a in get(f"{sub}/providers/Microsoft.Authorization/policyAssignments?api-version=2023-04-01")["value"]:
            for k, v in (a["properties"].get("parameters") or {}).items():
                if "location" in k.lower() and isinstance(v.get("value"), list):
                    found |= {x.lower().replace(" ", "") for x in v["value"]}
        return sorted(found)

    def roles():
        me = az("ad", "signed-in-user", "show", "--query", "id")
        out = set()
        for r in get(f"{sub}/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&$filter=assignedTo('{me}')")["value"]:
            out.add(get(f"{r['properties']['roleDefinitionId']}?api-version=2022-04-01")["properties"]["roleName"])
        return sorted(out)

    with ThreadPoolExecutor(8) as pool:
        jobs = {n: pool.submit(attempt, f, *a) for n, (f, *a) in {
            "cost": (cost,), "regions": (regions,), "roles": (roles,), "resources": (get, f"{sub}/resources?api-version=2021-04-01"),
            "budgets": (get, f"{sub}/providers/Microsoft.Consumption/budgets?api-version=2023-05-01")}.items()}
        providers = {p: pool.submit(attempt, get, f"{sub}/providers/{p}?api-version=2021-04-01") for p in PROVIDERS}
        allowed = jobs["regions"].result()
        show("Used this month", jobs["cost"].result())
        show("Allowed regions", allowed, lambda v: ", ".join(v) or "no region policy found")
        show("My roles", jobs["roles"].result(), ", ".join)
        show("Existing resources", jobs["resources"].result(), lambda v: ", ".join(sorted(r["type"] for r in v["value"])) or "none")
        show("Budgets", jobs["budgets"].result(), lambda v: f"readable, {len(v['value'])} set")
        for name, job in providers.items():
            show(name, job.result(), lambda v: v["registrationState"])
        look = allowed if isinstance(allowed, list) and allowed else ["canadacentral"]

        def region(loc):
            lines = []
            skus = attempt(get, f"{sub}/providers/Microsoft.Compute/skus?api-version=2021-07-01&$filter=location eq '{loc}'")
            for size in SIZES:
                item = None if isinstance(skus, Unknown) else next((k for k in skus["value"] if k["name"] == size and k["resourceType"] == "virtualMachines"), None)
                lines.append((f"  {size}", skus if isinstance(skus, Unknown) else "not offered" if not item else "available" if not item["restrictions"] else "restricted: " + ", ".join(r["reasonCode"] for r in item["restrictions"])))
            usage = attempt(get, f"{sub}/providers/Microsoft.Compute/locations/{loc}/usages?api-version=2024-07-01")
            for u in [] if isinstance(usage, Unknown) else usage["value"]:
                if u["name"]["value"] in ("cores", "standardBasv2Family", "standardBpsv2Family", "standardBSFamily"):
                    lines.append((f"  quota {u['name']['value']}", f"{u['currentValue']} of {u['limit']} cores used"))
            pg = attempt(get, f"{sub}/providers/Microsoft.DBforPostgreSQL/locations/{loc}/capabilities?api-version=2024-08-01")
            lines.append(("  PostgreSQL B1ms", pg if isinstance(pg, Unknown) else "restricted for this subscription" if any(v.get("restricted") == "Enabled" for v in pg["value"]) else "offered; capacity is only known when creating" if "standard_b1ms" in json.dumps(pg).lower() else "not offered"))
            return loc, lines
        for loc, lines in pool.map(region, look):
            print(loc)
            for line in lines:
                show(*line)
    print("\nNot readable by any call here: remaining credit, its end date and the free-service meters.\nSee microsoftazuresponsorships.com/balance or, in the portal, the subscription's overview and 'Free services'.")


if __name__ == "__main__":
    main()
