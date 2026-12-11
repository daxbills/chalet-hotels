"""Show how invalid data is rejected, by the database and by the application.

Every test is expected to FAIL to insert/update/delete. Each runs inside a
transaction that is rolled back, so the database is never changed.

Usage:  python src/integrity_tests.py

Milestone 3 added the `users` table. The blocks marked "MILESTONE 3" below
exercise its three new constraints and the sign-in rules; everything else is
unchanged.
"""
from datetime import date, timedelta

import pymysql

import booking_service as svc
import m3_auth                                           # MILESTONE 3
from db import get_connection

# A minimal valid booking; each test breaks one rule.
VALID = dict(guest_id=1, hotel_id=1, reserved_room_type="A", meal_code="BB",
             segment_id=1, channel_id=1, customer_type_id=1, deposit_type_id=1,
             status_id=1, arrival_date="2017-09-01", weekend_nights=1, week_nights=2,
             adults=2, children=0, babies=0, adr=95.00, status_date="2017-09-04")


def insert_booking(cur, **overrides):
    row = {**VALID, **overrides}
    cols = ", ".join(row)
    marks = ", ".join(["%s"] * len(row))
    cur.execute(f"INSERT INTO bookings ({cols}) VALUES ({marks})", list(row.values()))


# ===== MILESTONE 3 ====================================================
# A minimal valid account, for the same reason VALID exists above: each
# test below changes one field and expects the database to refuse it.
# password_hash is just a VARCHAR here; nothing checks its shape, so a
# placeholder of the right length stands in for a real bcrypt hash.
VALID_USER = dict(email="integrity.check@example.com",
                  password_hash="$2b$12$placeholder.hash.not.a.real.password.00000000000",
                  role="guest", guest_id=1)


def insert_user(cur, **overrides):
    row = {**VALID_USER, **overrides}
    cols = ", ".join(row)
    marks = ", ".join(["%s"] * len(row))
    cur.execute(f"INSERT INTO users ({cols}) VALUES ({marks})", list(row.values()))
# ===== end MILESTONE 3 ================================================


DB_TESTS = [
    ("Booking with zero guests (adults = children = babies = 0)",
     lambda c: insert_booking(c, adults=0)),
    ("Negative average daily rate",
     lambda c: insert_booking(c, adr=-6.38)),
    ("Unknown room type 'Z' (no such room_types row)",
     lambda c: insert_booking(c, reserved_room_type="Z")),
    ("Booking for a guest that does not exist (guest_id 999999999)",
     lambda c: insert_booking(c, guest_id=999999999)),
    ("Booking without an arrival date (NOT NULL)",
     lambda c: insert_booking(c, arrival_date=None)),
    ("Second guest account with an existing email",
     lambda c: (c.execute("SELECT email FROM guests WHERE guest_id = 1"),
                c.execute("INSERT INTO guests (name, email, phone) VALUES ('Copy Cat', %s, '000')",
                          (c.fetchone()[0],)))),
    ("Guest email without '@' / domain",
     lambda c: c.execute("INSERT INTO guests (name, email, phone) VALUES ('No Mail', 'no-mail', '000')")),
    ("Delete a hotel that still has bookings",
     lambda c: c.execute("DELETE FROM hotels WHERE hotel_id = 1")),
    ("Delete a lookup value in use (meal plan 'BB')",
     lambda c: c.execute("DELETE FROM meal_plans WHERE meal_code = 'BB'")),

    # ===== MILESTONE 3: the `users` table =============================
    # chk_user_role is the rule that an account is EITHER an administrator
    # with no guest link OR a guest with one. Both halves are tested.
    ("Administrator account carrying a guest link (chk_user_role)",
     lambda c: insert_user(c, role="admin", guest_id=1)),
    ("Guest account with no guest link (chk_user_role)",
     lambda c: insert_user(c, role="guest", guest_id=None)),

    ("Second account for an email that already has one (uq_user_email)",
     lambda c: (c.execute("SELECT email FROM users LIMIT 1"),
                insert_user(c, email=c.fetchone()[0]))),

    ("Account email without '@' / domain (chk_user_email)",
     lambda c: insert_user(c, email="no-mail")),

    ("Two accounts for the same guest (uq_user_guest)",
     lambda c: (insert_user(c, email="first.account@example.com", guest_id=1),
                insert_user(c, email="second.account@example.com", guest_id=1))),

    ("Account for a guest that does not exist (fk_user_guest)",
     lambda c: insert_user(c, guest_id=999999999)),

    # A fresh guest with no bookings, so only fk_user_guest can reject the
    # delete -- guest 1 already has bookings, which would make it ambiguous.
    ("Delete a guest who holds an account (fk_user_guest, ON DELETE RESTRICT)",
     lambda c: (c.execute("INSERT INTO guests (name, email, phone) "
                          "VALUES ('Temp Account', 'temp.integrity@example.com', '000')"),
                c.execute("INSERT INTO users (email, password_hash, role, guest_id) "
                          "VALUES ('temp.integrity@example.com', %s, 'guest', LAST_INSERT_ID())",
                          (VALID_USER["password_hash"],)),
                c.execute("DELETE FROM guests WHERE email = 'temp.integrity@example.com'"))),
    # ===== end MILESTONE 3 ============================================
]


def main():
    conn = get_connection()
    print("Database-level constraints\n" + "-" * 70)
    for label, action in DB_TESTS:
        try:
            with conn.cursor() as cur:
                action(cur)
            print(f"[UNEXPECTED PASS] {label}")
        except (pymysql.err.IntegrityError, pymysql.err.OperationalError) as e:
            print(f"[REJECTED] {label}\n           -> error {e.args[0]}: {e.args[1][:170]}")
        finally:
            conn.rollback()

    print("\nApplication-level validation (booking_service.py)\n" + "-" * 70)
    today = date.today()
    app_tests = [
        ("New booking with arrival date in the past",
         lambda: svc.create_booking(conn, 1, 1, today - timedelta(days=5), today, "A")),
        ("New booking where departure is before arrival",
         lambda: svc.create_booking(conn, 1, 1, today + timedelta(days=10),
                                    today + timedelta(days=8), "A")),
        ("New booking with only children (no adult)",
         lambda: svc.create_booking(conn, 1, 1, today + timedelta(days=10),
                                    today + timedelta(days=12), "A", adults=0, children=2)),
        ("Register guest with malformed email",
         lambda: svc.register_guest(conn, "Test", "test@nowhere", "000")),
        ("Cancel a booking that is already Check-Out (booking 1)",
         lambda: svc.cancel_booking(conn, 1)),

        # ===== MILESTONE 3: sign-up rules ============================
        ("Create an account where the two passwords differ",
         lambda: m3_auth.create_account(conn, "Test", "newperson@example.com",
                                        "000", "longenough1", "longenough2")),
        ("Create an account with a password under 8 characters",
         lambda: m3_auth.create_account(conn, "Test", "newperson@example.com",
                                        "000", "short", "short")),
        ("Create an account with a password over bcrypt's 72-byte limit",
         lambda: m3_auth.create_account(conn, "Test", "newperson@example.com",
                                        "000", "x" * 73, "x" * 73)),
        ("Create an account with no phone number (guests.phone is NOT NULL)",
         lambda: m3_auth.create_account(conn, "Test", "newperson@example.com",
                                        "", "longenough1", "longenough1")),
        ("Create a second account for an email that already has one",
         lambda: m3_auth.create_account(conn, "Test", _any_user_email(conn),
                                        "000", "longenough1", "longenough1")),
        # ===== end MILESTONE 3 =======================================
    ]
    for label, action in app_tests:
        try:
            action()
            print(f"[UNEXPECTED PASS] {label}")
        except svc.ValidationError as e:
            print(f"[REJECTED] {label}\n           -> {e}")
        finally:
            conn.rollback()

    # ===== MILESTONE 3 ================================================
    # These do not raise: a failed sign-in returns None rather than an
    # error, so they are checked by assertion instead. Together they are
    # the evidence for "wrong password does not sign in" and "passwords
    # are never stored as plain text".
    print("\nAuthentication rules (m3_auth.py)\n" + "-" * 70)
    plain = "a-test-password"
    stored = m3_auth.hash_password(plain)
    known_email = _any_user_email(conn)

    auth_checks = [
        ("Stored value is a bcrypt hash, not the password",
         stored.startswith("$2b$") and plain not in stored),
        ("The same password hashed twice gives different values (salted)",
         m3_auth.hash_password(plain) != m3_auth.hash_password(plain)),
        ("The correct password verifies",
         m3_auth.verify_password(plain, stored) is True),
        ("A wrong password does not verify",
         m3_auth.verify_password("A-Test-Password", stored) is False),
        ("Sign-in with a real email and a wrong password is refused",
         m3_auth.authenticate(conn, known_email, "not-the-password") is None),
        ("Sign-in with an email that has no account is refused",
         m3_auth.authenticate(conn, "nobody@example.com", "whatever") is None),
    ]
    for label, passed in auth_checks:
        print(f"[{'OK' if passed else 'FAILED'}] {label}")
    conn.rollback()
    # ===== end MILESTONE 3 ============================================

    conn.close()


# ===== MILESTONE 3 ====================================================
def _any_user_email(conn):
    """An email that definitely already has an account: the administrator
    seeded by load_data.py. Read rather than hard-coded, because it comes
    from ADMIN_EMAIL in .env."""
    with conn.cursor() as cur:
        cur.execute("SELECT email FROM users ORDER BY user_id LIMIT 1")
        row = cur.fetchone()
    if row is None:
        raise RuntimeError(
            "No rows in `users`. Run load_data.py first so the administrator "
            "account exists.")
    return row[0]
# ===== end MILESTONE 3 ================================================


if __name__ == "__main__":
    main()
