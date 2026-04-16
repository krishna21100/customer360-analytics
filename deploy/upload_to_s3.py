"""
Upload raw Parquet files from data_lake/raw/ to an S3 data lake.

Usage:
    python deploy/upload_to_s3.py                  # upload all files
    python deploy/upload_to_s3.py --dry-run        # preview without uploading
    python deploy/upload_to_s3.py --latest-only    # upload only the most-recent file per source
    python deploy/upload_to_s3.py --skip-existing  # skip files already in S3 (size-match check)

Required environment variable:
    S3_BUCKET   — destination bucket name (e.g. "my-customer360-datalake")

Optional environment variables (boto3 also reads ~/.aws/credentials and IAM roles):
    AWS_ACCESS_KEY_ID
    AWS_SECRET_ACCESS_KEY
    AWS_DEFAULT_REGION    (default: us-east-1)

S3 layout produced:
    s3://<bucket>/raw/postgres_cdc/   — customers_YYYYMMDD.parquet, cdc_changes_YYYYMMDD.parquet
    s3://<bucket>/raw/crm/            — crm_contacts_YYYYMMDD.parquet, api_pull_YYYYMMDD.parquet
    s3://<bucket>/raw/billing/        — billing_transactions_YYYYMMDD.parquet
    s3://<bucket>/raw/events/         — app_events_YYYYMMDD.parquet
"""

import argparse
import os
import sys
import glob
from pathlib import Path

# boto3 is not in requirements.txt (AWS-optional dep).
# Install via: pip install boto3  or  pip install -r requirements-aws.txt
try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
except ImportError:
    print("ERROR: boto3 is not installed.")
    print("Run: pip install boto3  (or: pip install -r requirements-aws.txt)")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR   = Path(__file__).parent
PROJECT_ROOT = SCRIPT_DIR.parent
DATA_LAKE    = PROJECT_ROOT / "data_lake" / "raw"

# Each local subdirectory maps 1-to-1 to an S3 prefix under raw/
SOURCE_DIRS = ["postgres_cdc", "crm", "billing", "events"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_bucket() -> str:
    """Read the S3 bucket name from the S3_BUCKET environment variable."""
    bucket = os.environ.get("S3_BUCKET", "").strip()
    if not bucket:
        print("ERROR: S3_BUCKET environment variable is not set.")
        print("  export S3_BUCKET=my-customer360-datalake")
        sys.exit(1)
    return bucket


def build_s3_key(local_path: Path, source_dir: str) -> str:
    """Map a local Parquet file path to its destination S3 key.

    Example:
        data_lake/raw/crm/crm_contacts_20260411.parquet
        → raw/crm/crm_contacts_20260411.parquet
    """
    return f"raw/{source_dir}/{local_path.name}"


def collect_files(latest_only: bool) -> list[tuple[Path, str]]:
    """Return a list of (local_path, s3_key) pairs for all files to upload.

    If latest_only is True, include only the most-recently-modified Parquet
    per subdirectory (matches the behaviour of loaders/load_to_duckdb.py).
    """
    pairs = []
    for source_dir in SOURCE_DIRS:
        local_dir = DATA_LAKE / source_dir
        if not local_dir.is_dir():
            print(f"  WARNING: {local_dir} does not exist — skipping")
            continue

        files = sorted(local_dir.glob("*.parquet"), key=lambda p: p.stat().st_mtime)
        if not files:
            print(f"  WARNING: no .parquet files in {local_dir} — skipping")
            continue

        candidates = [files[-1]] if latest_only else files
        for f in candidates:
            pairs.append((f, build_s3_key(f, source_dir)))

    return pairs


def s3_object_exists(s3_client, bucket: str, key: str, local_size: int) -> bool:
    """Return True if an S3 object with the same key and size already exists."""
    try:
        head = s3_client.head_object(Bucket=bucket, Key=key)
        return head["ContentLength"] == local_size
    except ClientError as e:
        if e.response["Error"]["Code"] == "404":
            return False
        raise


def upload_file(
    s3_client,
    local_path: Path,
    bucket: str,
    key: str,
    skip_existing: bool,
    dry_run: bool,
) -> str:
    """Upload a single Parquet file to S3; return one of 'uploaded', 'skipped', 'dry-run'."""
    local_size = local_path.stat().st_size

    if dry_run:
        size_kb = local_size / 1024
        print(f"  [dry-run] would upload  {local_path.name}  →  s3://{bucket}/{key}  ({size_kb:.1f} KB)")
        return "dry-run"

    if skip_existing and s3_object_exists(s3_client, bucket, key, local_size):
        print(f"  [skip]    {local_path.name}  (already in S3, same size)")
        return "skipped"

    s3_client.upload_file(
        Filename=str(local_path),
        Bucket=bucket,
        Key=key,
        ExtraArgs={"ContentType": "application/octet-stream"},
    )
    size_kb = local_size / 1024
    print(f"  [upload]  {local_path.name}  →  s3://{bucket}/{key}  ({size_kb:.1f} KB)")
    return "uploaded"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    """Parse arguments, collect Parquet files, and upload them to S3."""
    parser = argparse.ArgumentParser(
        description="Upload Customer 360 raw Parquet files to S3.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be uploaded without actually uploading.",
    )
    parser.add_argument(
        "--latest-only",
        action="store_true",
        help="Upload only the most-recent file per source directory (mirrors DuckDB loader behaviour).",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip S3 objects that already exist with the same file size.",
    )
    parser.add_argument(
        "--bucket",
        default=None,
        help="S3 bucket name. Overrides the S3_BUCKET environment variable.",
    )
    args = parser.parse_args()

    bucket = args.bucket or get_bucket()
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")

    print(f"Customer 360 → S3 Data Lake Upload")
    print(f"  Bucket : s3://{bucket}")
    print(f"  Region : {region}")
    print(f"  Source : {DATA_LAKE}")
    if args.dry_run:
        print("  Mode   : DRY RUN (no files will be uploaded)")
    elif args.latest_only:
        print("  Mode   : latest-only per source dir")
    else:
        print("  Mode   : all files")
    print()

    # Build file list
    pairs = collect_files(latest_only=args.latest_only)
    if not pairs:
        print("No files found to upload. Run `make generate` first.")
        sys.exit(1)

    print(f"Found {len(pairs)} file(s) to process:\n")

    # Set up S3 client
    try:
        s3_client = boto3.client("s3", region_name=region)
    except (BotoCoreError, NoCredentialsError) as exc:
        print(f"ERROR: Could not initialise boto3 S3 client: {exc}")
        sys.exit(1)

    # Verify bucket exists (skip for dry-run)
    if not args.dry_run:
        try:
            s3_client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in ("403", "404"):
                print(f"ERROR: Bucket '{bucket}' not found or access denied (code={code}).")
                print("  Create it first:  aws s3 mb s3://{bucket} --region {region}")
            else:
                print(f"ERROR: {exc}")
            sys.exit(1)

    # Upload
    counts = {"uploaded": 0, "skipped": 0, "dry-run": 0, "error": 0}
    for local_path, key in pairs:
        try:
            result = upload_file(
                s3_client=s3_client,
                local_path=local_path,
                bucket=bucket,
                key=key,
                skip_existing=args.skip_existing,
                dry_run=args.dry_run,
            )
            counts[result] += 1
        except (ClientError, BotoCoreError) as exc:
            print(f"  [ERROR]   {local_path.name}: {exc}")
            counts["error"] += 1

    # Summary
    print()
    print("Upload complete:")
    if args.dry_run:
        print(f"  {counts['dry-run']} file(s) would be uploaded")
    else:
        print(f"  {counts['uploaded']} uploaded")
        print(f"  {counts['skipped']} skipped (already in S3)")
    if counts["error"]:
        print(f"  {counts['error']} errors — review output above")
        sys.exit(1)

    if not args.dry_run and counts["uploaded"] > 0:
        print()
        print(f"S3 layout:")
        for source_dir in SOURCE_DIRS:
            print(f"  s3://{bucket}/raw/{source_dir}/")


if __name__ == "__main__":
    main()
