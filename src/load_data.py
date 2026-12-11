"""Create the Chalet Hotels database and load the cleaned Kaggle data.

Usage:
    python src/load_data.py                      # uses data/hotel_booking.csv
    python src/load_data.py path/to/hotel_booking.csv

Steps
  1. Run sql/schema.sql (drops and recreates the database).
  2. Clean the raw CSV (rules C1-C8, documented below and in the report).
  3. Split it into 10 lookup tables + guests + bookings.
  4. Insert everything and print record counts.
"""
import sys
from pathlib import Path

import pandas as pd

import m3_auth
from db import get_connection

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT / "data" / "hotel_booking.csv"
SCHEMA_SQL = ROOT / "sql" / "schema.sql"

MEAL_DESCRIPTIONS = {
    "BB": "Bed & Breakfast",
    "HB": "Half board (breakfast and one other meal)",
    "FB": "Full board (breakfast, lunch and dinner)",
    "SC": "Self catering / no meal package",
}
# Statuses found in the data, plus 'Confirmed' for new bookings made in the app.
STATUSES = ["Check-Out", "Canceled", "No-Show", "Confirmed"]

MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], start=1)}


def run_sql_file(conn, path):
    """Execute a .sql file statement by statement (comments stripped)."""
    text = "\n".join(line.split("--")[0] for line in Path(path).read_text().splitlines())
    with conn.cursor() as cur:
        for stmt in text.split(";"):
            if stmt.strip():
                cur.execute(stmt)
    conn.commit()


def clean(df):
    """Apply cleaning rules and return (clean_df, log of removed rows)."""
    log = [("Raw rows", len(df))]

    # C1. Missing values: children NaN -> 0; country/agent NaN stay NULL.
    df["children"] = df["children"].fillna(0).astype(int)

    # C2. Remove bookings with no guests at all.
    mask = (df["adults"] + df["children"] + df["babies"]) == 0
    log.append(("Removed: zero adults, children and babies", int(mask.sum())))
    df = df[~mask]

    # C3. Remove negative or extreme average daily rate (outside 0-1000).
    mask = (df["adr"] < 0) | (df["adr"] > 1000)
    log.append(("Removed: ADR < 0 or > 1000", int(mask.sum())))
    df = df[~mask]

    # C4. Remove rows whose market segment or channel is 'Undefined'.
    mask = (df["market_segment"] == "Undefined") | (df["distribution_channel"] == "Undefined")
    log.append(("Removed: 'Undefined' market segment or distribution channel", int(mask.sum())))
    df = df[~mask].copy()

    # C5. Standardise values with the same meaning.
    df["meal"] = df["meal"].replace({"Undefined": "SC"})        # both mean no meal package
    df["country"] = df["country"].replace({"CN": "CHN"})        # 2-letter code for China -> ISO alpha-3

    # C6. Build proper dates; week number is dropped (derivable from the date).
    df["arrival_date"] = pd.to_datetime(dict(
        year=df["arrival_date_year"],
        month=df["arrival_date_month"].map(MONTHS),
        day=df["arrival_date_day_of_month"])).dt.date
    df["status_date"] = pd.to_datetime(df["reservation_status_date"]).dt.date

    # C7. Drop redundant/unused fields: is_canceled (same as reservation_status),
    #     company (94% missing), credit_card (not needed, sensitive).
    df = df.drop(columns=["is_canceled", "company", "credit_card",
                          "arrival_date_year", "arrival_date_month",
                          "arrival_date_week_number", "arrival_date_day_of_month",
                          "reservation_status_date"])
    log.append(("Clean rows loaded as bookings", len(df)))
    return df.reset_index(drop=True), log


def build_guests(df):
    """C8. One guest per (name, email) pair.

    Contact details in the Kaggle file are synthetic. Its generator built
    emails from first initial + surname, so ~2.6k emails are shared by
    different people (e.g. Anne and Amanda Anderson -> AAnderson@comcast.net).
    Because email is the guest's login identity (UNIQUE), the 2nd, 3rd, ...
    person sharing an email gets a plus-tag: AAnderson+2@comcast.net.
    """
    pairs = df[["name", "email", "phone-number"]].drop_duplicates(["name", "email"]).copy()
    pairs["rank"] = pairs.groupby("email").cumcount() + 1
    local = pairs["email"].str.split("@").str[0]
    domain = pairs["email"].str.split("@").str[1]
    pairs["email_final"] = pairs["email"].where(
        pairs["rank"] == 1, local + "+" + pairs["rank"].astype(str) + "@" + domain)
    pairs = pairs.reset_index(drop=True)
    pairs["guest_id"] = pairs.index + 1
    return pairs


def insert_many(cur, sql, rows, batch=5000):
    for i in range(0, len(rows), batch):
        cur.executemany(sql, rows[i:i + batch])


def main(csv_path):
    print(f"Reading {csv_path}")
    raw = pd.read_csv(csv_path)
    df, log = clean(raw)
    print("\nCleaning summary")
    for label, n in log:
        print(f"  {label:<62} {n:>7,}")

    # ---- lookup values (IDs are assigned in sorted order) ----
    def ids(values):
        return {v: i for i, v in enumerate(sorted(values), start=1)}

    hotels = ids(df["hotel"].unique())
    segments = ids(df["market_segment"].unique())
    channels = ids(df["distribution_channel"].unique())
    cust_types = ids(df["customer_type"].unique())
    deposits = ids(df["deposit_type"].unique())
    statuses = {s: i for i, s in enumerate(STATUSES, start=1)}
    room_types = sorted(set(df["reserved_room_type"]) | set(df["assigned_room_type"]))
    countries = sorted(df["country"].dropna().unique())
    agents = sorted(int(a) for a in df["agent"].dropna().unique())

    guests = build_guests(df)
    gkey = {(n, e): g for n, e, g in zip(guests["name"], guests["email"], guests["guest_id"])}

    def nn(v, cast=None):
        """pandas NaN -> SQL NULL."""
        if pd.isna(v):
            return None
        return cast(v) if cast else v

    bookings = [(
        gkey[(r.name, r.email)], hotels[r.hotel], r.reserved_room_type, r.assigned_room_type,
        r.meal, nn(r.country), segments[r.market_segment], channels[r.distribution_channel],
        cust_types[r.customer_type], deposits[r.deposit_type], nn(r.agent, int),
        statuses[r.reservation_status], r.arrival_date, int(r.stays_in_weekend_nights),
        int(r.stays_in_week_nights), int(r.lead_time), int(r.adults), int(r.children),
        int(r.babies), bool(r.is_repeated_guest), int(r.previous_cancellations),
        int(r.previous_bookings_not_canceled), int(r.booking_changes),
        int(r.days_in_waiting_list), round(float(r.adr), 2),
        int(r.required_car_parking_spaces), int(r.total_of_special_requests), r.status_date,
    ) for r in df.rename(columns={"phone-number": "phone"}).itertuples(index=False)]

    conn = get_connection(database=None)
    print("\nCreating schema from", SCHEMA_SQL.name)
    run_sql_file(conn, SCHEMA_SQL)
    conn.select_db("chalet_hotels")

    with conn.cursor() as cur:
        cur.executemany("INSERT INTO hotels (hotel_id, hotel_name) VALUES (%s,%s)",
                        [(i, n) for n, i in hotels.items()])
        cur.executemany("INSERT INTO room_types VALUES (%s)", [(c,) for c in room_types])
        cur.executemany("INSERT INTO meal_plans VALUES (%s,%s)", list(MEAL_DESCRIPTIONS.items()))
        cur.executemany("INSERT INTO countries VALUES (%s)", [(c,) for c in countries])
        cur.executemany("INSERT INTO market_segments VALUES (%s,%s)", [(i, n) for n, i in segments.items()])
        cur.executemany("INSERT INTO distribution_channels VALUES (%s,%s)", [(i, n) for n, i in channels.items()])
        cur.executemany("INSERT INTO agents VALUES (%s)", [(a,) for a in agents])
        cur.executemany("INSERT INTO customer_types VALUES (%s,%s)", [(i, n) for n, i in cust_types.items()])
        cur.executemany("INSERT INTO deposit_types VALUES (%s,%s)", [(i, n) for n, i in deposits.items()])
        cur.executemany("INSERT INTO reservation_statuses VALUES (%s,%s)", [(i, n) for n, i in statuses.items()])

        insert_many(cur, "INSERT INTO guests (guest_id, name, email, phone) VALUES (%s,%s,%s,%s)",
                    list(zip(guests["guest_id"].astype(int), guests["name"],
                             guests["email_final"], guests["phone-number"])))

        insert_many(cur, """INSERT INTO bookings (
            guest_id, hotel_id, reserved_room_type, assigned_room_type, meal_code, country_code,
            segment_id, channel_id, customer_type_id, deposit_type_id, agent_id, status_id,
            arrival_date, weekend_nights, week_nights, lead_time, adults, children, babies,
            is_repeated_guest, previous_cancellations, previous_bookings_not_canceled,
            booking_changes, days_in_waiting_list, adr, parking_spaces, special_requests,
            status_date) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,%s,%s)""", bookings)
    conn.commit()

    # Milestone 3: create the administrator account from .env.
    admin_email = m3_auth.seed_admin(conn)
    print(f"\nAdministrator account ready: {admin_email}")

    print("\nRecord counts")
    tables = ["hotels", "room_types", "meal_plans", "countries", "market_segments",
              "distribution_channels", "agents", "customer_types", "deposit_types",
              "reservation_statuses", "guests", "bookings", "users"]
    with conn.cursor() as cur:
        for t in tables:
            cur.execute(f"SELECT COUNT(*) FROM {t}")
            print(f"  {t:<24} {cur.fetchone()[0]:>8,}")
    conn.close()
    print("\nDone.")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV)
