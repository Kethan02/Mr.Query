import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from google.api_core.exceptions import NotFound
from google.cloud import storage

from models import Join

DEMO_ROOT = Path(__file__).parent / "demo_data" / "trends"
DEMO_DATA = {
    "taxi": {
        "name": "NYC Yellow Taxi (2025)",
        "files": ["trips.csv", "zones.csv", "taxi_monthly.csv"],
        "joins": [
            Join(left_table="trips", left_column="PULocationID", right_table="zones",
                 right_column="LocationID", reason="The TLC lookup maps the pickup zone ID to its name and borough."),
            Join(left_table="trips", left_column="DOLocationID", right_table="zones",
                 right_column="LocationID", reason="The same lookup covers the drop-off zone ID."),
        ],
        "description": "Sampled trips across 2025, a zone lookup, and full source totals by month.",
        "questions": [
            "Which five Queens pickup zones had the most trips in the 2025 sample?",
            "Show recorded taxi trip totals by month in 2025. Which month had the most trips?",
            "Do cash riders tip less than credit card riders?",
        ],
        "documentation": """The trips table contains a reproducible sample of pickups across all twelve months of 2025.
Each trips row is a sampled trip. The zones file has one row per taxi zone. trips.PULocationID
is the pickup zone, and trips.DOLocationID is the drop-off zone. Both map to zones.LocationID.
zones.Zone gives the zone name and zones.Borough gives the borough. Zone detail is available
for sampled trips.

Use taxi_monthly to answer questions about monthly totals across the source files.
taxi_monthly has one row per pickup_month, stored as the first day of that month.
recorded_trips is the count of all records with a pickup in the stated month in that month's
TLC file. avg_distance_miles is the mean trip distance among rows with positive trip distance.
This table is pre-aggregated across all zones and has no individual trip or zone details.

In trips, payment_type 1 indicates credit card and 2 indicates cash. The tip_amount
column records card tips and excludes cash tips. A zero in a cash row cannot be used
to compare actual tips across payment methods.

trip_distance is in miles. fare_amount is the metered fare. total_amount is
the amount charged and excludes cash tips.
Source: https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf""",
    },
    "retail": {
        "name": "UCI Online Retail II (Dec 2010–Nov 2011)",
        "files": ["invoice_lines.csv"],
        "joins": [],
        "description": "Twelve months of UK retail data, sampled by invoice so invoice lines stay together.",
        "questions": [
            "How many distinct non-canceled invoices are in the sample for November 2011?",
            "Show the number of distinct non-canceled invoices in the sample by month.",
        ],
        "documentation": """These are sampled invoices from December 2010 through November 2011.
Invoices were sampled by ID using a fixed rule across months, and all their available lines
within the date range were retained. Counts describe this sample.

Each row is a product line on an invoice.
An invoice can appear on several lines. Count distinct invoice_no values to count invoices.
An invoice_no with a C prefix, regardless of case, represents a cancellation. Exclude those IDs
when counting non-canceled invoices.

stock_code identifies a product, quantity is the number of units on a line,
unit_price is the price per unit in pounds sterling, and country is the customer's country.
Source: https://doi.org/10.24432/C5CG6D (Daqing Chen, Online Retail II, CC BY 4.0).""",
    },
    "collisions": {
        "name": "NYC Motor Vehicle Collisions (2023)",
        "files": ["crashes.csv", "vehicles.csv"],
        "upload_only": True,
        "suggestion_schema": {
            "crashes": ["collision_id", "crash_date", "borough", "number_of_persons_injured"],
            "vehicles": ["collision_id", "vehicle_slot"],
        },
        "joins": [
            Join(left_table="crashes", left_column="collision_id", right_table="vehicles",
                 right_column="collision_id", reason="A crash can have multiple associated vehicle slots."),
        ],
        "description": "Download and upload two CSVs to build a workspace from sampled 2023 crash reports.",
        "questions": [
            "How many crashes were recorded in each borough?",
            "What percentage of sampled crashes had any injuries, by month?",
            "For each month, how many crashes had at least two recorded vehicle slots?",
            "Which borough had the most crashes with at least two recorded vehicle slots in each month?",
        ],
        "documentation": """The files contain a reproducible sample of crash reports across twelve months of 2023
from an archived NYC Open Data export. Counts describe the sample. A crash was sampled by
collision_id, and every populated vehicle slot on each sampled crash was retained.

The crashes table has one row per collision. The vehicles table has one row for each
populated vehicle type slot in the source crash record, up to five per collision. Two
vehicles can have the same type. This is a count of populated slots, not necessarily
all vehicles involved in a crash. Join on collision_id. For a threshold on slots, first
group vehicle rows by collision_id and keep the qualifying IDs. Join those IDs to crashes,
then count the crashes by the requested time period or borough.
Report blank boroughs as Unknown if included.
number_of_persons_injured counts people injured in a crash.
Source: https://data.cityofnewyork.us/d/h9gi-nx95""",
    },
}


def demo_paths(demo_id: str) -> list[tuple[str, Path]]:
    return [(name, DEMO_ROOT / demo_id / name) for name in DEMO_DATA[demo_id]["files"]]


class DemoUnavailable(LookupError):
    pass


@lru_cache(maxsize=1)
def demo_bucket() -> storage.Bucket | None:
    name = os.environ.get("DEMO_BUCKET")
    if name:
        return storage.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT")).bucket(name)
    return None


def available_demos() -> set[str]:
    bucket = demo_bucket()
    if bucket is None:
        return {demo_id for demo_id in DEMO_DATA if all(path.is_file() for _, path in demo_paths(demo_id))}

    objects = {blob.name for blob in bucket.list_blobs(prefix="trends/")}
    return {
        demo_id for demo_id, demo in DEMO_DATA.items()
        if all(f"trends/{demo_id}/{name}" in objects for name in demo["files"])
    }


@contextmanager
def stage_demo(demo_id: str) -> Iterator[list[tuple[str, Path]]]:
    bucket = demo_bucket()
    if bucket is None:
        files = demo_paths(demo_id)
        if not all(path.is_file() for _, path in files):
            raise DemoUnavailable
        yield files
        return

    with TemporaryDirectory(prefix="demo-") as directory:
        files = [(name, Path(directory) / name) for name in DEMO_DATA[demo_id]["files"]]
        try:
            for name, path in files:
                bucket.blob(f"trends/{demo_id}/{name}").download_to_filename(str(path))
        except NotFound as error:
            raise DemoUnavailable from error
        yield files
