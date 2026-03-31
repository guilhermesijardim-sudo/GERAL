import os
import json
from datetime import datetime, timedelta
from flask import Flask, jsonify, render_template, request
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(BASE_DIR, "data", "settings.json")

os.makedirs(os.path.join(BASE_DIR, "data"), exist_ok=True)

ACCOUNT_STATUS_MAP = {
    1: "ATIVO",
    2: "DESATIVADO",
    3: "SEM CADASTRO",
    7: "PENDENTE",
    8: "PEND. FECHAMENTO",
    9: "ENCERRADA",
}

# Meta returns balance as string in currency minor units (centavos for BRL)
BALANCE_DIVISOR = int(os.getenv("BALANCE_DIVISOR", "100"))


def load_settings():
    try:
        with open(SETTINGS_FILE) as f:
            return json.load(f)
    except Exception:
        return {"manual_budget": 0, "notes": ""}


def save_settings(data):
    with open(SETTINGS_FILE, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def extract_leads(actions):
    lead_types = {
        "lead",
        "onsite_conversion.lead_grouped",
        "contact",
        "complete_registration",
    }
    for a in actions or []:
        if a.get("action_type") in lead_types:
            v = float(a.get("value", 0))
            if v > 0:
                return v
    return 0.0


def extract_cpl(cpa_list, actions, spend):
    lead_types = {
        "lead",
        "onsite_conversion.lead_grouped",
        "contact",
        "complete_registration",
    }
    for a in cpa_list or []:
        if a.get("action_type") in lead_types:
            v = float(a.get("value", 0))
            if v > 0:
                return v
    leads = extract_leads(actions)
    if leads > 0 and spend > 0:
        return spend / leads
    return None


def fetch_meta_data():
    from facebook_business.api import FacebookAdsApi
    from facebook_business.adobjects.adaccount import AdAccount
    from facebook_business.adobjects.user import User

    FacebookAdsApi.init(access_token=ACCESS_TOKEN)
    raw_accounts = list(User(fbid="me").get_ad_accounts(fields=[
        "id", "name", "account_status", "currency",
        "balance", "spend_cap", "amount_spent",
    ]))

    today = datetime.now()
    seven_ago = today - timedelta(days=6)
    projects = []

    for acc in raw_accounts:
        acct = AdAccount(acc["id"])

        # --- 7-day aggregate ---
        r7 = list(acct.get_insights(
            fields=["spend", "actions", "cost_per_action_type",
                    "impressions", "clicks", "ctr"],
            params={"date_preset": "last_7d", "level": "account"},
        ))

        spend_7d = leads_7d = ctr_7d = 0.0
        cpl_7d = None
        impressions_7d = clicks_7d = 0

        if r7:
            i = r7[0]
            spend_7d = float(i.get("spend", 0))
            leads_7d = extract_leads(i.get("actions", []))
            cpl_7d = extract_cpl(
                i.get("cost_per_action_type", []),
                i.get("actions", []),
                spend_7d,
            )
            impressions_7d = int(i.get("impressions", 0))
            clicks_7d = int(i.get("clicks", 0))
            ctr_7d = float(i.get("ctr", 0))

        # --- This month ---
        rm = list(acct.get_insights(
            fields=["spend"],
            params={"date_preset": "this_month", "level": "account"},
        ))
        spend_month = float(rm[0].get("spend", 0)) if rm else 0.0

        # --- Daily breakdown for CPL evolution ---
        rd = list(acct.get_insights(
            fields=["spend", "actions", "cost_per_action_type", "date_start"],
            params={
                "time_range": {
                    "since": seven_ago.strftime("%Y-%m-%d"),
                    "until": today.strftime("%Y-%m-%d"),
                },
                "time_increment": "1",
                "level": "account",
            },
        ))

        daily_cpl = []
        for d in rd:
            ds = float(d.get("spend", 0))
            dl = extract_leads(d.get("actions", []))
            dc = extract_cpl(d.get("cost_per_action_type", []), d.get("actions", []), ds)
            daily_cpl.append({
                "date": d.get("date_start", ""),
                "cpl": round(dc, 2) if dc else None,
                "spend": round(ds, 2),
                "leads": int(dl),
            })

        # --- Balance ---
        balance = float(acc.get("balance", 0)) / BALANCE_DIVISOR
        daily_rate = spend_7d / 7.0 if spend_7d > 0 else 0.0
        days_remaining = round(balance / daily_rate, 1) if daily_rate > 0 and balance > 0 else None

        # --- CPL trend (first vs last 3 days) ---
        cpl_trend = None
        valid_cpls = [d["cpl"] for d in daily_cpl if d["cpl"] is not None]
        if len(valid_cpls) >= 4:
            avg_first = sum(valid_cpls[:3]) / 3
            avg_last = sum(valid_cpls[-3:]) / 3
            if avg_first > 0:
                cpl_trend = round(((avg_last - avg_first) / avg_first) * 100, 1)

        projects.append({
            "id": acc["id"],
            "name": acc.get("name", ""),
            "status": ACCOUNT_STATUS_MAP.get(acc.get("account_status", 0), "?"),
            "is_active": acc.get("account_status", 0) == 1,
            "currency": acc.get("currency", "BRL"),
            "balance": round(balance, 2),
            "spend_7d": round(spend_7d, 2),
            "leads_7d": int(leads_7d),
            "cpl_7d": round(cpl_7d, 2) if cpl_7d else None,
            "cpl_trend": cpl_trend,
            "impressions_7d": impressions_7d,
            "clicks_7d": clicks_7d,
            "ctr_7d": round(ctr_7d, 2),
            "spend_month": round(spend_month, 2),
            "daily_cpl": daily_cpl,
            "days_remaining": days_remaining,
            "daily_rate": round(daily_rate, 2),
        })

    return projects


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/data")
def api_data():
    try:
        projects = fetch_meta_data()
        settings = load_settings()

        total_spend = sum(p["spend_month"] for p in projects)
        all_cpls = [p["cpl_7d"] for p in projects if p["cpl_7d"]]
        avg_cpl = round(sum(all_cpls) / len(all_cpls), 2) if all_cpls else None

        return jsonify({
            "ok": True,
            "projects": projects,
            "summary": {
                "total_projects": len(projects),
                "active_projects": sum(1 for p in projects if p["is_active"]),
                "total_spend_month": round(total_spend, 2),
                "total_leads_7d": sum(p["leads_7d"] for p in projects),
                "avg_cpl": avg_cpl,
                "manual_budget": settings.get("manual_budget", 0),
            },
            "updated_at": datetime.now().strftime("%d/%m/%Y às %H:%M"),
        })
    except Exception as e:
        import traceback
        return jsonify({
            "ok": False,
            "error": str(e),
            "trace": traceback.format_exc(),
        }), 500


@app.route("/api/settings", methods=["GET", "POST"])
def settings_endpoint():
    if request.method == "POST":
        data = request.get_json(force=True) or {}
        s = load_settings()
        s.update(data)
        save_settings(s)
        return jsonify({"ok": True})
    return jsonify(load_settings())


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
