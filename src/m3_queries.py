"""Read-only queries added for Milestone 3.

These live here rather than in booking_service.py so that file — a Milestone 2
deliverable — shows no diff at all. Everything in here is a SELECT; every write
still goes through booking_service.

One shared projection, _BOOKING_SELECT, backs all three functions, so the guest
cards and the staff console cannot drift apart on what a booking looks like.
Note that `bookings` has no departure_date column, so departure and nights are
derived from arrival_date plus the two night counts.
"""
from booking_service import ValidationError

_BOOKING_SELECT = """
    SELECT b.booking_id,
           b.guest_id,
           g.name                              AS guest_name,
           g.email                             AS guest_email,
           b.hotel_id,
           h.hotel_name,
           b.arrival_date,
           DATE_ADD(b.arrival_date,
                    INTERVAL (b.weekend_nights + b.week_nights) DAY)
                                               AS departure_date,
           b.weekend_nights + b.week_nights    AS nights,
           b.reserved_room_type                AS room,
           b.meal_code,
           m.description                       AS meal,
           b.adults, b.children, b.babies,
           b.country_code,
           b.special_requests,
           b.parking_spaces,
           b.booking_changes,
           b.adr,
           ROUND(b.adr * (b.weekend_nights + b.week_nights), 2) AS total,
           s.status_name                       AS status,
           b.status_date
    FROM bookings b
    JOIN guests g               ON g.guest_id  = b.guest_id
    JOIN hotels h               ON h.hotel_id  = b.hotel_id
    JOIN meal_plans m           ON m.meal_code = b.meal_code
    JOIN reservation_statuses s ON s.status_id = b.status_id
"""


def my_bookings(conn, guest_id):
    """Every booking belonging to one guest, newest arrival first.

    Scoped by guest_id rather than email: guest_id is the link the `users`
    table actually holds, and it survives a change of email address.
    """
    with conn.cursor() as cur:
        cur.execute(_BOOKING_SELECT + """
            WHERE b.guest_id = %s
            ORDER BY b.arrival_date DESC""", (int(guest_id),))
        return cur


def one_booking(conn, booking_id, guest_id=None):
    """One booking as a dict.

    Passing guest_id puts `AND b.guest_id = %s` in the WHERE clause, so a guest
    cannot read — and therefore cannot reach the Change or Cancel path for — a
    booking that is not theirs, even with a guessed booking id. The admin pages
    pass nothing and so are unrestricted.
    """
    gid = None if guest_id is None else int(guest_id)
    with conn.cursor() as cur:
        cur.execute(_BOOKING_SELECT + """
            WHERE b.booking_id = %s
              AND (%s IS NULL OR b.guest_id = %s)""",
            (int(booking_id), gid, gid))
        row = cur.fetchone()
        cols = [d[0] for d in cur.description]
    if row is None:
        raise ValidationError(f"Booking {booking_id} was not found.")
    return dict(zip(cols, row))


def search_bookings(conn, booking_id=None, email=None, hotel_id=None, status=None,
                    arrival_from=None, arrival_to=None, limit=50, offset=0):
    """Filtered, paginated booking list for staff.

    Returns (rows, columns, total_matching). Only values are ever passed as
    parameters; the SQL text is built from fixed column names, so no user input
    reaches the statement itself.
    """
    clauses, params = [], []
    if booking_id:
        clauses.append("b.booking_id = %s")
        params.append(int(booking_id))
    if email:
        clauses.append("g.email LIKE %s")
        params.append(f"%{email}%")
    if hotel_id:
        clauses.append("b.hotel_id = %s")
        params.append(int(hotel_id))
    if status:
        clauses.append("s.status_name = %s")
        params.append(status)
    if arrival_from:
        clauses.append("b.arrival_date >= %s")
        params.append(arrival_from)
    if arrival_to:
        clauses.append("b.arrival_date <= %s")
        params.append(arrival_to)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""

    with conn.cursor() as cur:
        # Counted separately so the pager knows the total without fetching it.
        cur.execute(f"""
            SELECT COUNT(*)
            FROM bookings b
            JOIN guests g               ON g.guest_id  = b.guest_id
            JOIN reservation_statuses s ON s.status_id = b.status_id
            {where}""", params)
        total = cur.fetchone()[0]

        cur.execute(_BOOKING_SELECT + where + """
            ORDER BY b.arrival_date DESC, b.booking_id DESC
            LIMIT %s OFFSET %s""", params + [int(limit), int(offset)])
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description]
    return rows, cols, total
