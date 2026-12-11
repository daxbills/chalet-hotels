"""Application-level database operations for the Chalet Hotels platform.

These functions are the backend the Streamlit app will call. Each one uses
parameterised SQL (no string formatting of user input) and validates input
in Python before the database enforces its own constraints.
"""
import re
from datetime import date, timedelta

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PARTY = 10


class ValidationError(ValueError):
    """Raised when input fails an application-side rule."""


# ---------------------------------------------------------------- helpers
def _lookup_id(cur, table, id_col, name_col, name):
    cur.execute(f"SELECT {id_col} FROM {table} WHERE {name_col} = %s", (name,))
    row = cur.fetchone()
    if row is None:
        raise ValidationError(f"Unknown {table} value: {name!r}")
    return row[0]


def split_nights(arrival, departure):
    """Return (weekend_nights, week_nights). Weekend = Saturday or Sunday night,
    matching the definition used in the source dataset."""
    weekend = week = 0
    d = arrival
    while d < departure:
        if d.weekday() in (5, 6):
            weekend += 1
        else:
            week += 1
        d += timedelta(days=1)
    return weekend, week


def _validate_stay(arrival, departure, adults, children, babies, today):
    if arrival < today:
        raise ValidationError("Arrival date cannot be in the past.")
    if departure <= arrival:
        raise ValidationError("Departure must be at least one night after arrival.")
    if adults < 1:
        raise ValidationError("A booking needs at least one adult.")
    if min(children, babies) < 0 or adults + children + babies > MAX_PARTY:
        raise ValidationError(f"Party size must be between 1 and {MAX_PARTY}.")


# ------------------------------------------------------------------ guests
def register_guest(conn, name, email, phone):
    """CREATE a guest account. Email is the login identity and must be unique."""
    if not name.strip():
        raise ValidationError("Name is required.")
    if not EMAIL_RE.match(email):
        raise ValidationError(f"Invalid email address: {email!r}")
    with conn.cursor() as cur:
        cur.execute("SELECT guest_id FROM guests WHERE email = %s", (email,))
        if cur.fetchone():
            raise ValidationError(f"An account with {email} already exists.")
        cur.execute("INSERT INTO guests (name, email, phone) VALUES (%s, %s, %s)",
                    (name.strip(), email, phone))
        conn.commit()
        return cur.lastrowid


def delete_guest(conn, guest_id):
    """DELETE a guest account. Refused by the database (FK) while bookings exist."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM guests WHERE guest_id = %s", (guest_id,))
        conn.commit()
        return cur.rowcount


# ------------------------------------------------------------------ search
def quote_rate(conn, hotel_id, room_type, month):
    """READ: suggested nightly rate = historical average ADR of completed stays
    for this hotel, room type and arrival month."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT ROUND(AVG(b.adr), 2)
            FROM bookings b JOIN reservation_statuses s ON s.status_id = b.status_id
            WHERE b.hotel_id = %s AND b.reserved_room_type = %s
              AND MONTH(b.arrival_date) = %s AND s.status_name = 'Check-Out'
              AND b.adr > 0""", (hotel_id, room_type, month))
        rate = cur.fetchone()[0]
    if rate is None:
        raise ValidationError("No rate available for that hotel, room type and month.")
    return float(rate)


# ---------------------------------------------------------------- bookings
def create_booking(conn, guest_id, hotel_id, arrival, departure, room_type,
                   meal_code="BB", adults=2, children=0, babies=0,
                   special_requests=0, parking_spaces=0, country_code=None,
                   today=None):
    """CREATE a direct booking made through the Chalet Hotels platform."""
    today = today or date.today()
    _validate_stay(arrival, departure, adults, children, babies, today)
    weekend, week = split_nights(arrival, departure)
    adr = quote_rate(conn, hotel_id, room_type, arrival.month)
    with conn.cursor() as cur:
        status_id = _lookup_id(cur, "reservation_statuses", "status_id", "status_name", "Confirmed")
        segment_id = _lookup_id(cur, "market_segments", "segment_id", "segment_name", "Direct")
        channel_id = _lookup_id(cur, "distribution_channels", "channel_id", "channel_name", "Direct")
        cust_id = _lookup_id(cur, "customer_types", "customer_type_id", "type_name", "Transient")
        deposit_id = _lookup_id(cur, "deposit_types", "deposit_type_id", "type_name", "No Deposit")
        # Repeat-guest history is derived from the guest's earlier bookings.
        cur.execute("""
            SELECT COUNT(*),
                   COALESCE(SUM(s.status_name = 'Canceled'), 0),
                   COALESCE(SUM(s.status_name <> 'Canceled'), 0)
            FROM bookings b JOIN reservation_statuses s ON s.status_id = b.status_id
            WHERE b.guest_id = %s""", (guest_id,))
        n_prev, n_canc, n_kept = cur.fetchone()
        cur.execute("""
            INSERT INTO bookings (guest_id, hotel_id, reserved_room_type, assigned_room_type,
                meal_code, country_code, segment_id, channel_id, customer_type_id,
                deposit_type_id, agent_id, status_id, arrival_date, weekend_nights,
                week_nights, lead_time, adults, children, babies, is_repeated_guest,
                previous_cancellations, previous_bookings_not_canceled, booking_changes,
                days_in_waiting_list, adr, parking_spaces, special_requests, status_date)
            VALUES (%s,%s,%s,NULL,%s,%s,%s,%s,%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,0,%s,%s,%s,%s)""",
            (guest_id, hotel_id, room_type, meal_code, country_code, segment_id, channel_id,
             cust_id, deposit_id, status_id, arrival, weekend, week, (arrival - today).days,
             adults, children, babies, n_prev > 0, int(n_canc), int(n_kept), adr,
             parking_spaces, special_requests, today))
        conn.commit()
        return cur.lastrowid


def get_guest_bookings(conn, email):
    """READ: all bookings of one guest, newest first, with readable labels."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT b.booking_id, h.hotel_name, b.arrival_date,
                   DATE_ADD(b.arrival_date, INTERVAL b.weekend_nights + b.week_nights DAY) AS departure_date,
                   b.reserved_room_type AS room, m.description AS meal,
                   b.adults, b.children, b.adr, s.status_name AS status
            FROM bookings b
            JOIN guests g ON g.guest_id = b.guest_id
            JOIN hotels h ON h.hotel_id = b.hotel_id
            JOIN meal_plans m ON m.meal_code = b.meal_code
            JOIN reservation_statuses s ON s.status_id = b.status_id
            WHERE g.email = %s
            ORDER BY b.arrival_date DESC""", (email,))
        return cur


def modify_booking(conn, booking_id, arrival=None, departure=None, room_type=None,
                   meal_code=None, special_requests=None, today=None):
    """UPDATE: change dates, room or meal of a confirmed booking.
    booking_changes is incremented, as in the source data."""
    today = today or date.today()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT b.arrival_date, b.weekend_nights + b.week_nights, b.reserved_room_type,
                   b.meal_code, b.special_requests, b.adults, b.children, b.babies,
                   s.status_name, b.hotel_id
            FROM bookings b JOIN reservation_statuses s ON s.status_id = b.status_id
            WHERE b.booking_id = %s""", (booking_id,))
        row = cur.fetchone()
        if row is None:
            raise ValidationError(f"Booking {booking_id} does not exist.")
        (cur_arr, nights, cur_room, cur_meal, cur_req, adults, children, babies,
         status, hotel_id) = row
        if status != "Confirmed":
            raise ValidationError(f"Only confirmed bookings can be modified (status is {status}).")
        arrival = arrival or cur_arr
        departure = departure or (arrival + timedelta(days=nights))
        _validate_stay(arrival, departure, adults, children, babies, today)
        weekend, week = split_nights(arrival, departure)
        room_type = room_type or cur_room
        adr = quote_rate(conn, hotel_id, room_type, arrival.month)
        cur.execute("""
            UPDATE bookings
            SET arrival_date = %s, weekend_nights = %s, week_nights = %s,
                reserved_room_type = %s, meal_code = %s, special_requests = %s,
                adr = %s, lead_time = %s, booking_changes = booking_changes + 1,
                status_date = %s
            WHERE booking_id = %s""",
            (arrival, weekend, week, room_type, meal_code or cur_meal,
             cur_req if special_requests is None else special_requests,
             adr, (arrival - today).days, today, booking_id))
        conn.commit()
        return cur.rowcount


def cancel_booking(conn, booking_id, today=None):
    """UPDATE: cancel a confirmed booking (guest or hotel initiated)."""
    today = today or date.today()
    with conn.cursor() as cur:
        canceled = _lookup_id(cur, "reservation_statuses", "status_id", "status_name", "Canceled")
        cur.execute("""
            UPDATE bookings b JOIN reservation_statuses s ON s.status_id = b.status_id
            SET b.status_id = %s, b.status_date = %s
            WHERE b.booking_id = %s AND s.status_name = 'Confirmed'""",
            (canceled, today, booking_id))
        conn.commit()
        if cur.rowcount == 0:
            raise ValidationError(f"Booking {booking_id} is not a confirmed booking.")
        return cur.rowcount


def delete_booking(conn, booking_id):
    """DELETE: staff removes a booking record (e.g. a test or duplicate entry)."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM bookings WHERE booking_id = %s", (booking_id,))
        conn.commit()
        return cur.rowcount


# ------------------------------------------------------------------ hotels
def add_hotel(conn, hotel_name):
    """CREATE: Chalet Hotels adds a new property."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO hotels (hotel_name) VALUES (%s)", (hotel_name,))
        conn.commit()
        return cur.lastrowid


def delete_hotel(conn, hotel_id):
    """DELETE: remove a hotel. Refused by the database (FK) while it has bookings."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM hotels WHERE hotel_id = %s", (hotel_id,))
        conn.commit()
        return cur.rowcount
