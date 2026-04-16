"""
Generate realistic sample data for the Customer 360 platform.

Design: Each customer gets a continuous 'churn_propensity' [0, 1].
Features are drawn from propensity-scaled distributions with Gaussian noise.
The churn label is derived from propensity > threshold, but features are
INTENTIONALLY NOISY — customers near the boundary look similar regardless of label.

Target: ROC-AUC ~0.78-0.88 on a 500-row dataset.
"""

import os
import json
import uuid
import random
from datetime import datetime, timedelta

import pandas as pd
import numpy as np
from faker import Faker

fake = Faker()
Faker.seed(42)
random.seed(42)
np.random.seed(42)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

TODAY = datetime.now().strftime("%Y%m%d")
NOW = datetime.now()

CHURN_RATE_TARGET = 0.20   # 20% of customers will be labelled churned


def rand_dt(start_days_ago=730, end_days_ago=0):
    """Return a random datetime uniformly distributed between start_days_ago and end_days_ago before NOW."""
    start = NOW - timedelta(days=start_days_ago)
    end = NOW - timedelta(days=end_days_ago)
    delta = end - start
    return start + timedelta(seconds=random.randint(0, int(delta.total_seconds())))


def noisy(value, noise_frac=0.35, lo=0, hi=None):
    """Add multiplicative Gaussian noise to a value and clamp."""
    result = value * (1 + np.random.normal(0, noise_frac))
    result = max(lo, result)
    if hi is not None:
        result = min(hi, result)
    return result


def build_customer_profiles(n=500):
    """
    Generate customer profiles from a continuous propensity score.
    propensity ~ Beta(1.5, 5) → skewed low (most customers don't churn),
    with ~20% above CHURN_THRESHOLD.
    """
    plan_types = ["free", "basic", "premium"]
    profiles = []

    # Draw propensities; set threshold so exactly CHURN_RATE_TARGET fraction is churned
    propensities = np.random.beta(1.5, 5.0, size=n)
    churn_threshold = float(np.percentile(propensities, (1 - CHURN_RATE_TARGET) * 100))

    for i in range(n):
        p = float(propensities[i])
        is_churned = p > churn_threshold
        created_at = rand_dt(730, 60)
        account_age_days = max((NOW - created_at).days, 1)

        # --- Features are continuous functions of propensity + noise ---
        # Higher propensity → worse metrics. Noise ensures boundary overlap.

        # Days since last activity: high-propensity customers inactive longer
        # Range: low propensity ~1-15 days, high ~20-120 days, overlap in 10-40
        base_inactive = 2 + p * 100
        days_inactive = int(noisy(base_inactive, noise_frac=0.50, lo=1, hi=180))

        if is_churned:
            churned_at = NOW - timedelta(days=random.randint(5, max(5, days_inactive)))
            plan_type = np.random.choice(plan_types, p=[0.40, 0.38, 0.22])
        else:
            churned_at = None
            plan_type = np.random.choice(plan_types, p=[0.18, 0.46, 0.36])

        # Billing failure rate: low-propensity ~3-8%, high ~12-32%, overlap in 8-15%
        base_fail_prob = 0.03 + p * 0.30
        billing_fail_prob = float(np.clip(noisy(base_fail_prob, noise_frac=0.45), 0.01, 0.55))

        # Logins per month: low-propensity avg ~14, high avg ~5, overlap in 5-10
        base_logins_pm = 14 * (1 - p * 0.70)
        logins_per_month = max(0.0, noisy(base_logins_pm, noise_frac=0.55))

        # Feature use per month: similar scaling
        base_feature_pm = 10 * (1 - p * 0.75)
        feature_use_per_month = max(0.0, noisy(base_feature_pm, noise_frac=0.60))

        # Total events per month
        base_events_pm = 55 * (1 - p * 0.65)
        events_per_month = max(1.0, noisy(base_events_pm, noise_frac=0.55))

        # Transactions (monetary signal)
        base_tx = 12 * (1 - p * 0.60)
        n_transactions = max(1, int(noisy(base_tx, noise_frac=0.55)))

        # Scale by account age, cap lookback windows
        months = float(np.clip(account_age_days / 30, 1, 24))
        n_events = max(2, int(events_per_month * min(months, 12)))
        n_logins = max(0, int(logins_per_month * min(months, 6)))
        n_feature_uses = max(0, int(feature_use_per_month * min(months, 6)))

        # Recent logins (last 30 days): derived from recency + noise
        # Key overlap: some churned customers still have a few recent logins
        if days_inactive < 30:
            recent_login_frac = max(0.0, noisy(0.7, noise_frac=0.40))
        else:
            recent_login_frac = max(0.0, noisy(0.05, noise_frac=1.20))  # big noise here
        recent_login_count = int(logins_per_month * recent_login_frac)
        recent_login_count = int(np.clip(recent_login_count, 0, 15))

        profiles.append({
            "customer_id": str(uuid.uuid4()),
            "email": fake.unique.email(),
            "phone": fake.phone_number(),
            "first_name": fake.first_name(),
            "last_name": fake.last_name(),
            "created_at": created_at,
            "updated_at": created_at + timedelta(days=random.randint(0, 30)),
            "plan_type": plan_type,
            "region": np.random.choice(
                ["NA", "EU", "APAC", "LATAM", "MEA"],
                p=[0.35, 0.30, 0.20, 0.10, 0.05]
            ),
            "city": fake.city(),
            "is_active": not is_churned,
            "churned_at": churned_at,
            "loaded_at": NOW,
            "source_system": "postgres_cdc",
            # behavioral params
            "_propensity": p,
            "_is_churned": is_churned,
            "_days_inactive": days_inactive,
            "_billing_fail_prob": billing_fail_prob,
            "_n_transactions": n_transactions,
            "_n_events": n_events,
            "_n_logins": n_logins,
            "_n_feature_uses": n_feature_uses,
            "_recent_login_count": recent_login_count,
            "_account_age_days": account_age_days,
        })

    return profiles


# ---------------------------------------------------------------------------
# Data generators
# ---------------------------------------------------------------------------

def generate_customers(profiles):
    """Extract customer-facing columns from profiles (drops internal _* simulation fields)."""
    keep_cols = [
        "customer_id", "email", "phone", "first_name", "last_name",
        "created_at", "updated_at", "plan_type", "region", "city",
        "is_active", "churned_at", "loaded_at", "source_system",
    ]
    return pd.DataFrame(profiles)[keep_cols]


def generate_crm_contacts(profiles):
    """Generate a HubSpot CRM contact record for each customer profile."""
    lead_sources = ["organic", "paid", "referral", "direct"]
    records = []
    for p in profiles:
        # Lead source and lifecycle stage loosely correlated with propensity
        if p["_propensity"] > 0.5:
            src = np.random.choice(lead_sources, p=[0.15, 0.50, 0.20, 0.15])
            stage = np.random.choice(["customer", "churned"], p=[0.30, 0.70])
        else:
            src = np.random.choice(lead_sources, p=[0.30, 0.25, 0.25, 0.20])
            stage = np.random.choice(["lead", "customer"], p=[0.12, 0.88])

        records.append({
            "contact_id": str(uuid.uuid4()),
            "customer_email": p["email"],
            "hubspot_id": str(random.randint(100000, 999999)),
            "lead_source": src,
            "account_manager": fake.name(),
            "lifecycle_stage": stage,
            "created_at": p["created_at"] + timedelta(days=random.randint(0, 7)),
            "loaded_at": NOW,
            "source_system": "hubspot_crm",
        })
    return pd.DataFrame(records)


def generate_billing_transactions(profiles):
    """Generate billing transaction records whose failure rates are driven by each customer's propensity."""
    records = []
    for p in profiles:
        cid = p["customer_id"]
        fail_prob = p["_billing_fail_prob"]
        age = p["_account_age_days"]
        days_inactive = p["_days_inactive"]

        for _ in range(p["_n_transactions"]):
            # Spread transactions over account history; recent inactivity shifts them older
            lo = min(days_inactive, age)
            hi = min(age, 730)
            if lo >= hi:
                lo = max(0, hi - 30)
            tx_days_ago = random.randint(lo, hi)

            created_at = NOW - timedelta(days=tx_days_ago)
            period_start = created_at.replace(day=1)
            period_end = (period_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)

            r = random.random()
            if r < fail_prob:
                status = "failed"
            elif r < fail_prob + 0.025:
                status = "refunded"
            else:
                status = "success"

            base_amount = {"free": 12, "basic": 49, "premium": 149}.get(p["plan_type"], 49)
            amount = round(max(5.0, float(np.random.normal(base_amount, base_amount * 0.30))), 2)

            records.append({
                "transaction_id": str(uuid.uuid4()),
                "customer_id": cid,
                "amount": amount,
                "currency": "USD",
                "status": status,
                "created_at": created_at,
                "billing_period_start": period_start,
                "billing_period_end": period_end,
                "plan_type": p["plan_type"],
                "loaded_at": NOW,
                "source_system": "billing_system",
            })

    return pd.DataFrame(records)


def generate_app_events(profiles):
    """Generate app event stream records (login, page_view, feature_use, export, api_call) per customer."""
    records = []

    for p in profiles:
        cid = p["customer_id"]
        age = p["_account_age_days"]
        days_inactive = p["_days_inactive"]

        def make_event(etype, lo_days, hi_days):
            lo = int(np.clip(lo_days, 0, age))
            hi = int(np.clip(hi_days, lo, min(age, 730)))
            if lo > hi:
                lo = hi
            d = random.randint(lo, hi)
            ts = NOW - timedelta(days=d, seconds=random.randint(0, 86400))
            props = {"page": fake.uri_path(), "ip": fake.ipv4()}
            if etype == "feature_use":
                props["feature_name"] = random.choice(
                    ["dashboard", "reports", "export", "api", "settings"]
                )
            return {
                "event_id": str(uuid.uuid4()),
                "customer_id": cid,
                "event_type": etype,
                "event_timestamp": ts,
                "session_id": str(uuid.uuid4()),
                "properties": json.dumps(props),
                "loaded_at": NOW,
                "source_system": "app_tracking",
            }

        # Historical logins (before inactivity window)
        for _ in range(p["_n_logins"]):
            records.append(make_event("login", days_inactive, min(age, 365)))

        # Recent logins (last 30 days) — creates overlap at the boundary
        for _ in range(p["_recent_login_count"]):
            records.append(make_event("login", 0, 29))

        # Feature use events
        for _ in range(p["_n_feature_uses"]):
            records.append(make_event("feature_use", days_inactive, min(age, 365)))

        # Other events spread across full history
        n_other = max(0, p["_n_events"] - p["_n_logins"] - p["_n_feature_uses"])
        other_types = ["page_view", "export", "api_call"]
        other_weights = [0.65, 0.20, 0.15]
        for _ in range(n_other):
            et = random.choices(other_types, weights=other_weights)[0]
            records.append(make_event(et, 0, min(age, 730)))

    return pd.DataFrame(records)


# ---------------------------------------------------------------------------

def save_parquet(df, path):
    """Write df to a Parquet file at path, creating parent directories if needed."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    df.to_parquet(path, index=False)
    print(f"  Saved {len(df)} rows -> {path}")


def main():
    """Generate all synthetic datasets and write date-stamped Parquet files to data_lake/raw/."""
    print("Building customer profiles (propensity-based with noise)...")
    profiles = build_customer_profiles(n=500)
    n_churned = sum(1 for p in profiles if p["_is_churned"])
    print(f"  {n_churned} churned ({n_churned/len(profiles):.0%}), {len(profiles)-n_churned} active")

    print("Generating customers...")
    customers_df = generate_customers(profiles)

    print("Generating CRM contacts...")
    crm_df = generate_crm_contacts(profiles)

    print("Generating billing transactions...")
    billing_df = generate_billing_transactions(profiles)

    print("Generating app events...")
    events_df = generate_app_events(profiles)

    # Signal sanity check — verify distributions overlap
    cids_churned = {p["customer_id"] for p in profiles if p["_is_churned"]}
    ev_c = events_df[events_df["customer_id"].isin(cids_churned)]
    ev_a = events_df[~events_df["customer_id"].isin(cids_churned)]
    logins_c = ev_c[ev_c["event_type"] == "login"].groupby("customer_id").size()
    logins_a = ev_a[ev_a["event_type"] == "login"].groupby("customer_id").size()
    bill_c = billing_df[billing_df["customer_id"].isin(cids_churned)]
    bill_a = billing_df[~billing_df["customer_id"].isin(cids_churned)]
    propensities = [p["_propensity"] for p in profiles]
    print(f"\n  Propensity — mean={np.mean(propensities):.2f}  "
          f"churned frac: {n_churned/len(profiles):.0%}")
    print(f"  Login count — churned: mean={logins_c.mean():.1f} std={logins_c.std():.1f}  "
          f"active: mean={logins_a.mean():.1f} std={logins_a.std():.1f}")
    print(f"  Billing fail% — churned: {(bill_c['status']=='failed').mean():.1%}  "
          f"active: {(bill_a['status']=='failed').mean():.1%}")

    save_parquet(customers_df, os.path.join(
        PROJECT_ROOT, f"data_lake/raw/postgres_cdc/customers_{TODAY}.parquet"))
    save_parquet(crm_df, os.path.join(
        PROJECT_ROOT, f"data_lake/raw/crm/crm_contacts_{TODAY}.parquet"))
    save_parquet(billing_df, os.path.join(
        PROJECT_ROOT, f"data_lake/raw/billing/billing_transactions_{TODAY}.parquet"))
    save_parquet(events_df, os.path.join(
        PROJECT_ROOT, f"data_lake/raw/events/app_events_{TODAY}.parquet"))

    print("\nData generation complete!")
    print(f"  customers:             {len(customers_df)} rows")
    print(f"  crm_contacts:          {len(crm_df)} rows")
    print(f"  billing_transactions:  {len(billing_df)} rows")
    print(f"  app_events:            {len(events_df)} rows")


if __name__ == "__main__":
    main()
