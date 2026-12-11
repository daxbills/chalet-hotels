"""Accounts and sign-in for the Chalet Hotels app (Milestone 3).

Passwords are only ever stored as bcrypt hashes. bcrypt is the standard choice
here: it is deliberately slow, and it salts every password automatically, so
two people who pick the same password still get different hashes.

A row in `users` is either an administrator (guest_id NULL) or a guest linked
to a row in `guests`. The schema enforces that with chk_user_role, so the rule
holds even if a row is inserted by hand.
"""
import os
import re

import bcrypt

from booking_service import ValidationError

# Mirrors chk_guest_email / chk_user_email in schema.sql.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MIN_PASSWORD = 8
MAX_PASSWORD_BYTES = 72     # not a style choice: bcrypt refuses anything longer


# ---------------------------------------------------------------- hashing
def hash_password(password):
    """Return a bcrypt hash (the salt is stored inside it) as a str."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password, password_hash):
    """Check a password against a stored hash.

    Returns False rather than raising if the stored hash is malformed or the
    password is over bcrypt's length limit, so a bad row cannot crash sign-in.
    """
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# A real hash to check against when the email is unknown, so that a wrong email
# and a wrong password take about the same time. Without it, response time
# tells an attacker which emails have accounts.
_DUMMY_HASH = hash_password("chalet-hotels-dummy-password")


def _check_password_rules(password):
    if len(password) < MIN_PASSWORD:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD} characters.")
    # Counted in bytes, not characters: 30 emoji is 30 characters but 120 bytes.
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValidationError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes.")


# ------------------------------------------------------------------ login
def authenticate(conn, email, password):
    """Return the signed-in user as a dict, or None if the credentials are wrong.

    One return value for both failures, so the caller can show a single message
    and the form does not reveal which emails have accounts.
    """
    email = (email or "").strip()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT u.user_id, u.email, u.password_hash, u.role, u.guest_id, g.name
            FROM users u
            LEFT JOIN guests g ON g.guest_id = u.guest_id
            WHERE u.email = %s""", (email,))
        row = cur.fetchone()

    if row is None:
        verify_password(password or "", _DUMMY_HASH)      # equalise timing
        return None

    user_id, stored_email, pw_hash, role, guest_id, name = row
    if not verify_password(password or "", pw_hash):
        return None
    return {
        "user_id": user_id,
        "email": stored_email,
        "role": role,
        "guest_id": guest_id,
        "name": name or "Administrator",
    }


# ---------------------------------------------------------------- sign-up
def create_account(conn, name, email, phone, password, confirm):
    """Create a guest account. Three cases, per the requirements:

      1. `users` already holds this email -> refused.
      2. `guests` holds this email (an imported guest) -> the new account links
         to that guest row, which is what makes their past bookings appear.
         The imported name and phone are kept rather than overwritten: this is
         loaded source data and sign-up is not the place to edit it.
      3. Neither -> the guests row and the users row are created together, in
         one transaction, so a failure halfway cannot leave an orphan guest.
    """
    name = (name or "").strip()
    email = (email or "").strip()
    phone = (phone or "").strip()

    if not name:
        raise ValidationError("Name is required.")
    if not EMAIL_RE.match(email):
        raise ValidationError(f"Invalid email address: {email!r}")
    if not phone:
        # guests.phone is NOT NULL in the schema.
        raise ValidationError("Phone number is required.")
    if password != confirm:
        raise ValidationError("The two passwords do not match.")
    _check_password_rules(password)

    pw_hash = hash_password(password)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM users WHERE email = %s", (email,))
        if cur.fetchone():
            raise ValidationError(
                f"An account with {email} already exists. Sign in instead.")

        cur.execute("SELECT guest_id, name FROM guests WHERE email = %s", (email,))
        existing = cur.fetchone()
        if existing:
            guest_id, name = existing          # case 2
            linked = True
        else:
            cur.execute("INSERT INTO guests (name, email, phone) VALUES (%s, %s, %s)",
                        (name, email, phone))
            guest_id = cur.lastrowid
            linked = False

        cur.execute("""INSERT INTO users (email, password_hash, role, guest_id)
                       VALUES (%s, %s, 'guest', %s)""", (email, pw_hash, guest_id))
        user_id = cur.lastrowid
        conn.commit()

    return {"user_id": user_id, "email": email, "role": "guest",
            "guest_id": guest_id, "name": name,
            "linked_existing_guest": linked}


# ------------------------------------------------------------ admin seed
def seed_admin(conn, email=None, password=None):
    """Create (or reset) the single administrator account from the environment.

    Called by load_data.py after the data is loaded. Credentials come from
    ADMIN_EMAIL and ADMIN_PASSWORD in .env, which is gitignored, so no password
    reaches the repository. ON DUPLICATE KEY UPDATE means re-running
    load_data.py resets the admin rather than failing on the unique email.
    """
    email = (email or os.getenv("ADMIN_EMAIL", "")).strip()
    password = password or os.getenv("ADMIN_PASSWORD", "")

    if not email or not password:
        raise ValidationError(
            "ADMIN_EMAIL and ADMIN_PASSWORD must be set in .env "
            "to create the administrator account.")
    if not EMAIL_RE.match(email):
        raise ValidationError(f"Invalid ADMIN_EMAIL: {email!r}")
    _check_password_rules(password)

    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO users (email, password_hash, role, guest_id)
            VALUES (%s, %s, 'admin', NULL)
            ON DUPLICATE KEY UPDATE password_hash = VALUES(password_hash),
                                    role = 'admin', guest_id = NULL""",
                    (email, hash_password(password)))
        conn.commit()
    return email
