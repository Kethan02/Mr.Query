"""Build small, repeatable CSV input files from the original publishers."""

import argparse
import csv
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from io import TextIOWrapper
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile
from zlib import crc32

import duckdb
from openpyxl import load_workbook

from database import MAX_CSV_BYTES, identifier
from demos import DEMO_DATA, DEMO_ROOT

TLC_BASE = "https://d37ci6vzurychx.cloudfront.net"
RETAIL_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
COLLISIONS_SNAPSHOT = (
    "https://huggingface.co/datasets/langutang/nyc-vehicle-crashes/resolve/"
    "9ad21965be48b71f7ce734d8d1cde596a6c026d7/NYC_Vehicle_Collisions.csv"
)
TAXI_YEAR = 2025
TAXI_SAMPLE_DIVISOR = 1800
RETAIL_START, RETAIL_STOP = datetime(2010, 12, 1), datetime(2011, 12, 1)
RETAIL_SAMPLE_DIVISOR = 25
COLLISION_YEAR = 2023
COLLISION_SAMPLE_DIVISOR = 8


def download(url: str, path: Path) -> None:
    print(f"Downloading {path.name} …", flush=True)
    req = Request(url, headers={"User-Agent": "text2sql-builder-course-demo/0.1"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=90) as response, path.open("wb") as destination:
                shutil.copyfileobj(response, destination)
            return
        except (URLError, TimeoutError) as error:
            if attempt == 2 or isinstance(error, HTTPError) and error.code < 500:
                raise
            sleep(attempt + 1)


def export_csv(connection, sql: str, parameters: list, path: Path) -> None:
    cursor = connection.execute(sql, parameters)
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow([column[0] for column in cursor.description])
        while rows := cursor.fetchmany(5000):
            writer.writerows(rows)


def taxi(output: Path, temp: Path) -> None:
    download(f"{TLC_BASE}/misc/taxi_zone_lookup.csv", output / "zones.csv")
    months = [date(TAXI_YEAR, month, 1) for month in range(1, 13)]

    def fetch_month(month: date) -> Path:
        parquet = temp / f"yellow_tripdata_{month:%Y-%m}.parquet"
        download(f"{TLC_BASE}/trip-data/{parquet.name}", parquet)
        return parquet

    fields = """tpep_pickup_datetime, tpep_dropoff_datetime, PULocationID, DOLocationID,
                passenger_count, trip_distance, payment_type, fare_amount, tip_amount, total_amount"""
    month_filter = "tpep_pickup_datetime >= ? AND tpep_pickup_datetime < ?"
    with duckdb.connect() as connection:
        # Filter each published file to its own pickup month so months do not overlap.
        with ThreadPoolExecutor(max_workers=3) as pool:
            for index, (month, parquet) in enumerate(zip(months, pool.map(fetch_month, months), strict=True)):
                following = months[index + 1] if index < 11 else date(TAXI_YEAR + 1, 1, 1)
                relation = "read_parquet(?, file_row_number=true)"
                params = [str(parquet), month, following]
                sample = f"""SELECT {fields} FROM {relation} WHERE {month_filter}
                             AND hash(CAST(? AS DATE), file_row_number) % {TAXI_SAMPLE_DIVISOR} = 0"""
                create_or_append = "CREATE TABLE trips AS" if index == 0 else "INSERT INTO trips"
                connection.execute(f"{create_or_append} {sample}", [*params, month])
                volume = f"""SELECT CAST(? AS DATE) AS pickup_month, count(*) AS recorded_trips,
                                    avg(trip_distance) FILTER (WHERE trip_distance > 0) AS avg_distance_miles
                             FROM {relation} WHERE {month_filter}"""
                create_or_append = "CREATE TABLE taxi_monthly AS" if index == 0 else "INSERT INTO taxi_monthly"
                connection.execute(f"{create_or_append} {volume}", [month, *params])
                parquet.unlink()
        export_csv(
            connection, "SELECT * FROM trips ORDER BY ALL", [], output / "trips.csv",
        )
        export_csv(
            connection, "SELECT * FROM taxi_monthly ORDER BY pickup_month", [], output / "taxi_monthly.csv",
        )


def retail(output: Path, temp: Path) -> None:
    archive = temp / "online-retail-ii.zip"
    workbook = temp / "retail.xlsx"
    download(RETAIL_URL, archive)
    with ZipFile(archive) as bundle:
        member, = [name for name in bundle.namelist() if name.lower().endswith(".xlsx")]
        with bundle.open(member) as source, workbook.open("wb") as target:
            shutil.copyfileobj(source, target)
    book = load_workbook(workbook, read_only=True, data_only=True)
    try:
        sheet = next(sheet for sheet in book.worksheets if "2010-2011" in sheet.title)
        with (output / "invoice_lines.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(["invoice_no", "stock_code", "description", "quantity", "invoice_date", "unit_price", "country"])
            for invoice, stock, description, quantity, date, price, _, country in sheet.iter_rows(
                min_row=2, max_col=8, values_only=True,
            ):
                if (
                    invoice is not None and isinstance(date, datetime) and RETAIL_START <= date < RETAIL_STOP
                    and crc32(str(invoice).encode("utf-8")) % RETAIL_SAMPLE_DIVISOR == 0
                ):
                    writer.writerow([invoice, stock, description, quantity, date, price, country])
    finally:
        book.close()


def collisions(output: Path, _temp: Path) -> None:
    # The archive isn't sorted by date. Scan it once and write only the selected
    # crash IDs and their vehicle slots.
    print(f"Streaming the NYC crash snapshot for {COLLISION_YEAR} …", flush=True)
    request = Request(
        COLLISIONS_SNAPSHOT,
        headers={"User-Agent": "text2sql-builder-course-demo/0.1"},
    )
    with (
        urlopen(request, timeout=45) as source,
        TextIOWrapper(source, encoding="utf-8-sig", errors="replace", newline="") as text,
        (output / "crashes.csv").open("w", newline="", encoding="utf-8") as crash_file,
        (output / "vehicles.csv").open("w", newline="", encoding="utf-8") as vehicle_file,
    ):
        reader = csv.DictReader(text)
        crashes = csv.writer(crash_file)
        vehicles = csv.writer(vehicle_file)
        crashes.writerow(["collision_id", "crash_date", "borough", "number_of_persons_injured"])
        vehicles.writerow(["collision_id", "vehicle_slot", "vehicle_type"])
        for row in reader:
            collision = row["COLLISION_ID"]
            raw_date = row["CRASH DATE"]
            if not collision or not raw_date or not raw_date.endswith(f"/{COLLISION_YEAR}"):
                continue
            if crc32(collision.encode("utf-8")) % COLLISION_SAMPLE_DIVISOR:
                continue
            day = datetime.strptime(raw_date, "%m/%d/%Y").date()
            crashes.writerow([collision, day, row["BOROUGH"], row["NUMBER OF PERSONS INJURED"]])
            for slot in range(1, 6):
                if value := (row[f"VEHICLE TYPE CODE {slot}"] or "").strip():
                    vehicles.writerow([collision, slot, value])


def prepare(demo: str) -> None:
    builders = {"taxi": taxi, "retail": retail, "collisions": collisions}
    dates = {
        "taxi": ("trips", "tpep_pickup_datetime"),
        "retail": ("invoice_lines", "invoice_date"),
        "collisions": ("crashes", "crash_date"),
    }
    with TemporaryDirectory(prefix="demo-data-") as directory:
        temp = Path(directory)
        output = temp / "output"
        output.mkdir()
        builders[demo](output, temp)
        with duckdb.connect() as connection:
            for filename in DEMO_DATA[demo]["files"]:
                path = output / filename
                table = identifier(path.stem)
                if path.stat().st_size > MAX_CSV_BYTES:
                    raise ValueError(f"{filename} exceeds the app's upload limit.")
                connection.execute(
                    f"CREATE TABLE {table} AS SELECT * FROM read_csv(?, header=true, delim=',')",
                    [str(path)],
                )
                count = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                if not count:
                    raise ValueError(f"{filename} is empty.")
                print(f"{filename}: {count:,} rows", flush=True)
            table, column = map(identifier, dates[demo])
            start, stop, months = connection.execute(
                f"""SELECT min({column}), max({column}), count(DISTINCT date_trunc('month', {column}))
                    FROM {table}"""
            ).fetchone()
            if months != 12:
                raise ValueError(f"{demo} only has data for {months} months. Expected 12.")
            print(f"{demo}: {start} to {stop}, across {months} months", flush=True)
        destination = DEMO_ROOT / demo
        destination.mkdir(parents=True, exist_ok=True)
        for filename in DEMO_DATA[demo]["files"]:
            shutil.copyfile(output / filename, destination / filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?", choices=[*DEMO_DATA, "all"], default="all")
    selection = parser.parse_args().dataset
    for dataset in DEMO_DATA if selection == "all" else [selection]:
        prepare(dataset)
