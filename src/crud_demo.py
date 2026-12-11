"""Demonstrate Create, Read, Update and Delete on the Chalet Hotels database.

Uses only safe example records (a demo guest at example.com and a demo hotel),
removes any leftovers from earlier runs first, and deletes everything it
created at the end, so it can be re-run without affecting the loaded data.

Usage:  python src/crud_demo.py
"""
from datetime import date, timedelta

import pymysql

import booking_service as svc
from db import get_connection, print_rows

DEMO_EMAIL = "demo.guest@example.com"
DEMO_HOTEL = "Chalet Hotels Porto (demo)"


def show_booking(conn, booking_id, title):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT b.booking_id, h.hotel_name, b.arrival_date, b.weekend_nights,
                   b.week_nights, b.reserved_room_type, b.meal_code, b.adr,
                   b.special_requests, b.booking_changes, s.status_name, b.status_date
            FROM bookings b
            JOIN hotels h ON h.hotel_id = b.hotel_id
            JOIN reservation_statuses s ON s.status_id = b.status_id
            WHERE b.booking_id = %s""", (booking_id,))
        print_rows(cur, title)


def counts(conn, label):
    with conn.cursor() as cur:
        cur.execute("""SELECT (SELECT COUNT(*) FROM hotels) AS hotels,
                              (SELECT COUNT(*) FROM guests) AS guests,
                              (SELECT COUNT(*) FROM bookings) AS bookings""")
        print_rows(cur, f"Table counts {label}")


def cleanup(conn):
    with conn.cursor() as cur:
        cur.execute("DELETE b FROM bookings b JOIN guests g ON g.guest_id = b.guest_id WHERE g.email = %s",
                    (DEMO_EMAIL,))
        cur.execute("DELETE FROM guests WHERE email = %s", (DEMO_EMAIL,))
        cur.execute("DELETE FROM hotels WHERE hotel_name = %s", (DEMO_HOTEL,))
    conn.commit()


def main():
    conn = get_connection()
    cleanup(conn)
    today = date.today()
    counts(conn, "BEFORE demo")

    print("\n=== CREATE 1: staff adds a new hotel ===")
    hotel_id = svc.add_hotel(conn, DEMO_HOTEL)
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM hotels ORDER BY hotel_id")
        print_rows(cur, "hotels after insert")

    print("\n=== CREATE 2: a new guest registers ===")
    guest_id = svc.register_guest(conn, "Demo Guest", DEMO_EMAIL, "555-010-0000")
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM guests WHERE guest_id = %s", (guest_id,))
        print_rows(cur, "new guest row")

    print("\n=== CREATE 3: the guest books 3 nights at City Hotel, room A, B&B ===")
    with conn.cursor() as cur:
        cur.execute("SELECT hotel_id FROM hotels WHERE hotel_name = 'City Hotel'")
        city = cur.fetchone()[0]
    arrival = today + timedelta(days=60)
    booking_id = svc.create_booking(conn, guest_id, city, arrival, arrival + timedelta(days=3),
                                    room_type="A", meal_code="BB", adults=2, children=1,
                                    special_requests=1, country_code="PRT")
    show_booking(conn, booking_id, f"booking {booking_id} after CREATE")

    print("\n=== READ: the guest views 'My bookings' ===")
    print_rows(svc.get_guest_bookings(conn, DEMO_EMAIL), f"bookings for {DEMO_EMAIL}")

    print("\n=== UPDATE 1: guest moves the stay one week later, upgrades to room D, half board ===")
    show_booking(conn, booking_id, "BEFORE update")
    svc.modify_booking(conn, booking_id, arrival=arrival + timedelta(days=7),
                       room_type="D", meal_code="HB")
    show_booking(conn, booking_id, "AFTER update (booking_changes +1, rate re-quoted)")

    print("\n=== UPDATE 2: guest cancels the booking ===")
    svc.cancel_booking(conn, booking_id)
    show_booking(conn, booking_id, "AFTER cancel")
    try:
        svc.modify_booking(conn, booking_id, room_type="A")
    except svc.ValidationError as e:
        print(f"Attempt to modify the canceled booking is rejected: {e}")

    print("\n=== DELETE 1: deleting the guest while a booking exists ===")
    try:
        svc.delete_guest(conn, guest_id)
    except pymysql.err.IntegrityError as e:
        conn.rollback()
        print(f"Rejected by FOREIGN KEY fk_bk_guest: {e.args[1][:90]}...")

    print("\n=== DELETE 2: staff deletes the test booking, then the guest and demo hotel ===")
    print("bookings deleted:", svc.delete_booking(conn, booking_id))
    print("guests deleted:  ", svc.delete_guest(conn, guest_id))
    print("hotels deleted:  ", svc.delete_hotel(conn, hotel_id))
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS remaining_demo_rows FROM bookings WHERE booking_id = %s",
                    (booking_id,))
        print_rows(cur, "booking lookup after delete")

    counts(conn, "AFTER demo (back to the original)")
    conn.close()


if __name__ == "__main__":
    main()
