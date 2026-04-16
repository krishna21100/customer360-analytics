"""
Simulates Debezium CDC (Change Data Capture) events for the customers table.
Generates INSERT, UPDATE, and DELETE operations and saves as Parquet.
"""

import os
import json
import uuid
import random
from datetime import datetime

import pandas as pd
from faker import Faker

fake = Faker()
Faker.seed(99)
random.seed(99)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

TODAY = datetime.now().strftime("%Y%m%d")
OUTPUT_PATH = os.path.join(
    PROJECT_ROOT, f"data_lake/raw/postgres_cdc/cdc_changes_{TODAY}.parquet"
)


def make_customer_record():
    """Build a synthetic customer dict representing a single Debezium CDC before/after payload."""
    plan_types = ["free", "basic", "premium"]
    return {
        "customer_id": str(uuid.uuid4()),
        "email": fake.unique.email(),
        "phone": fake.phone_number(),
        "first_name": fake.first_name(),
        "last_name": fake.last_name(),
        "plan_type": random.choice(plan_types),
        "country": fake.country_code(),
        "city": fake.city(),
        "is_active": True,
        "churned_at": None,
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }


def generate_cdc_events(n=50):
    """Generate n CDC events (INSERT/UPDATE/DELETE) with weighted operation distribution."""
    operations = ["I", "U", "D"]
    op_weights = [0.40, 0.45, 0.15]
    records = []

    for _ in range(n):
        op = random.choices(operations, weights=op_weights)[0]
        before_record = make_customer_record()
        after_record = make_customer_record()

        if op == "I":
            before_json = None
            after_json = json.dumps(after_record)
        elif op == "U":
            after_record["customer_id"] = before_record["customer_id"]
            after_record["email"] = before_record["email"]
            after_record["plan_type"] = random.choice(["free", "basic", "premium"])
            after_record["updated_at"] = datetime.now().isoformat()
            before_json = json.dumps(before_record)
            after_json = json.dumps(after_record)
        else:  # D
            before_json = json.dumps(before_record)
            after_json = None

        records.append(
            {
                "op": op,
                "before": before_json,
                "after": after_json,
                "ts_ms": int(datetime.now().timestamp() * 1000),
                "source_table": "customers",
            }
        )

    return pd.DataFrame(records)


def main():
    """Simulate and persist one batch of CDC change events to the data lake."""
    print("Simulating CDC events...")
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    df = generate_cdc_events(50)
    df.to_parquet(OUTPUT_PATH, index=False)
    print(f"  Saved {len(df)} CDC events -> {OUTPUT_PATH}")
    op_counts = df["op"].value_counts().to_dict()
    print(f"  Operations: {op_counts}")


if __name__ == "__main__":
    main()
