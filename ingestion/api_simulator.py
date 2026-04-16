"""
Simulates a HubSpot API pull for contact updates.
Generates 100 contact update records and saves to Parquet.
"""

import os
import uuid
import random
from datetime import datetime, timedelta

import pandas as pd
from faker import Faker

fake = Faker()
Faker.seed(77)
random.seed(77)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

TODAY = datetime.now().strftime("%Y%m%d")
OUTPUT_PATH = os.path.join(
    PROJECT_ROOT, f"data_lake/raw/crm/api_pull_{TODAY}.parquet"
)


def generate_api_pull(n=100):
    """Generate n synthetic HubSpot contact records as a nightly API pull snapshot."""
    lead_sources = ["organic", "paid", "referral", "direct"]
    lifecycle_stages = ["lead", "customer", "churned"]
    records = []

    for _ in range(n):
        updated_at = datetime.now() - timedelta(hours=random.randint(1, 24))
        records.append(
            {
                "contact_id": str(uuid.uuid4()),
                "customer_email": fake.unique.email(),
                "hubspot_id": str(random.randint(100000, 999999)),
                "lead_source": random.choice(lead_sources),
                "account_manager": fake.name(),
                "lifecycle_stage": random.choice(lifecycle_stages),
                "created_at": updated_at - timedelta(days=random.randint(1, 365)),
                "updated_at": updated_at,
                "pull_timestamp": datetime.now(),
                "loaded_at": datetime.now(),
                "source_system": "hubspot_api",
            }
        )

    return pd.DataFrame(records)


def main():
    """Simulate and persist one HubSpot API pull batch to the data lake."""
    print("Simulating HubSpot API pull...")
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    df = generate_api_pull(100)
    df.to_parquet(OUTPUT_PATH, index=False)
    print(f"  Saved {len(df)} API contact records -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
