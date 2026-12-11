"""Chalet Hotels - Streamlit front end.

Run from the repo root:   streamlit run src/app.py

All writes go through booking_service.py, so the app gets the same validation
as crud_demo.py and integrity_tests.py. Reads for the dashboard are plain SQL.

Milestone 3. Every block that differs from Milestone 2 is marked with the step
it belongs to:

  STEP 1  accounts and roles        spec parts 1, 2, 6
  STEP 2  Book a stay page          spec part 3
  STEP 3  My bookings page          spec part 4
  STEP 4  Admin Bookings page       spec part 5

Everything outside a marked block is unchanged from Milestone 2. The dashboard
in particular is byte-identical.
"""
from datetime import date, timedelta

import pandas as pd
import pymysql
import streamlit as st

import booking_service as svc
import m3_auth
import m3_queries as mq
from db import get_connection

# ==== STEP 1 - CHANGE 1 ====================================================
# Was: st.set_page_config(page_title=..., page_icon=..., layout="wide")
# The sidebar now starts collapsed when nobody is signed in, and the Deploy
# button is hidden. Reading session_state before set_page_config is allowed:
# it draws nothing, and set_page_config only has to precede the first draw.
_signed_in = "user" in st.session_state
st.set_page_config(page_title="Chalet Hotels", page_icon="🏔️", layout="wide",
                   initial_sidebar_state="expanded" if _signed_in else "collapsed")

# CSS is the only way to hide Streamlit's Deploy button.
st.markdown(
    '<style>[data-testid="stAppDeployButton"] { display: none; }</style>',
    unsafe_allow_html=True)
# ==== end STEP 1 - CHANGE 1 ================================================


# ------------------------------------------------------------ connection
@st.cache_resource
def _shared_conn():
    return get_connection()


def conn():
    """One connection reused across reruns. ping() reconnects if MySQL dropped it;
    rollback() ends the old transaction so reads see fresh data (autocommit is off,
    and InnoDB would otherwise keep showing the snapshot from the first SELECT)."""
    c = _shared_conn()
    c.ping(reconnect=True)
    c.rollback()
    return c


@st.cache_data(ttl=600)
def query_df(sql, params=None):
    with conn().cursor() as cur:
        cur.execute(sql, params)
        return pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])


def cursor_df(cur):
    return pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])


def run_write(fn, *args, **kwargs):
    """Call a booking_service function and turn its errors into messages."""
    c = conn()
    try:
        result = fn(c, *args, **kwargs)
    except svc.ValidationError as e:
        st.error(str(e))
        return None
    except pymysql.err.MySQLError as e:
        c.rollback()
        st.error(f"Database rejected the change: {e.args[-1]}")
        return None
    query_df.clear()          # dashboard numbers changed
    return result


def flash(msg):
    """Show a success message after st.rerun()."""
    st.session_state.flash = msg
    st.rerun()


# ==== STEP 1 - CHANGE 2 ====================================================
# New: the sign-in gate. A signed-out visitor sees this card and nothing else.
# It sits here, after the helpers (it needs conn() and run_write) and before
# the lookups, so a signed-out visitor does not run five lookup queries.
def sign_in_card():
    """Centred card with Sign in / Create account tabs, and no sidebar."""
    st.markdown("""
    <style>
      [data-testid="stSidebar"],
      [data-testid="stSidebarCollapsedControl"] { display: none; }
    </style>
    """, unsafe_allow_html=True)

    _, middle, _ = st.columns([1, 1.3, 1])
    with middle:
        st.write("")
        with st.container(border=True):
            st.markdown("## 🏔️ Chalet Hotels")
            st.caption("Sign in to book a stay or manage reservations.")
            tab_in, tab_up = st.tabs(["Sign in", "Create account"])

            with tab_in, st.form("sign_in"):
                in_email = st.text_input("Email")
                in_password = st.text_input("Password", type="password")
                if st.form_submit_button("Sign in", type="primary",
                                         use_container_width=True):
                    # Deliberately not run_write(): that reports a database
                    # failure itself, and we must not then add a contradictory
                    # "wrong password" message on top of it.
                    try:
                        found = m3_auth.authenticate(conn(), in_email, in_password)
                    except pymysql.err.MySQLError as e:
                        conn().rollback()
                        st.error(f"Could not reach the database: {e.args[-1]}")
                    else:
                        if found is None:
                            # One message for a wrong email and a wrong
                            # password, so the form does not reveal which
                            # emails have accounts.
                            st.error("Email or password is incorrect.")
                        else:
                            st.session_state.user = found
                            flash(f"Welcome back, {found['name']}.")

            with tab_up, st.form("sign_up"):
                up_name = st.text_input("Full name")
                up_email = st.text_input("Email ")
                up_phone = st.text_input("Phone")
                pw_a, pw_b = st.columns(2)
                up_pw1 = pw_a.text_input(
                    "Password", type="password",
                    help=f"At least {m3_auth.MIN_PASSWORD} characters.")
                up_pw2 = pw_b.text_input("Confirm password", type="password")
                if st.form_submit_button("Create account", type="primary",
                                         use_container_width=True):
                    made = run_write(m3_auth.create_account, up_name, up_email,
                                     up_phone, up_pw1, up_pw2)
                    if made:
                        st.session_state.user = made
                        welcome = f"Welcome, {made['name']}."
                        if made["linked_existing_guest"]:
                            welcome += " We found your existing reservations."
                        flash(welcome)


if not _signed_in:
    sign_in_card()
    st.stop()        # nothing below this line runs for a signed-out visitor

user = st.session_state.user

# An admin has no guest link, and the routing below keeps it off guest pages.
guest = ({"guest_id": user["guest_id"], "name": user["name"], "email": user["email"]}
         if user["role"] == "guest" else None)
# ==== end STEP 1 - CHANGE 2 ================================================


# ------------------------------------------------------------ lookups
hotels = query_df("SELECT hotel_id, hotel_name FROM hotels ORDER BY hotel_id")
hotel_ids = dict(zip(hotels.hotel_name, hotels.hotel_id))
room_types = query_df("SELECT * FROM room_types").iloc[:, 0].tolist()
meals = query_df("SELECT meal_code, description FROM meal_plans")
meal_labels = dict(zip(meals.meal_code, meals.description))
countries = [None] + query_df("SELECT * FROM countries").iloc[:, 0].tolist()

# ==== STEP 4 - CHANGE 5 ====================================================
# One added lookup: the admin status filter needs the list of statuses.
# This is the only change to the lookups block in the whole milestone.
statuses = query_df(
    "SELECT status_name FROM reservation_statuses ORDER BY status_name"
).status_name.tolist()
# ==== end STEP 4 - CHANGE 5 ================================================


# ==== STEP 1 - CHANGE 3 ====================================================
# Was: sidebar title, a page radio over three fixed pages, an email-only
# sign-in, a "New here? Register" expander, and a signed-in block.
# Now: the page menu is built from the role, and the sidebar carries only who
# is signed in plus Sign out. All sign-in widgets moved into CHANGE 2.
GUEST_PAGES = ["Book a stay", "My bookings"]
ADMIN_PAGES = ["Bookings", "Dashboard"]        # "Bookings" added in step 4
PAGES = GUEST_PAGES if user["role"] == "guest" else ADMIN_PAGES

# A page can request a switch by setting _goto before its rerun. It has to be
# applied here, before the radio is created: Streamlit raises if a widget's
# value is set after that widget already exists in the same run.
if "_goto" in st.session_state:
    target = st.session_state.pop("_goto")
    if target in PAGES:
        st.session_state.nav = target

# A page name left over from the other role is not in this menu's options.
if st.session_state.get("nav") not in PAGES:
    st.session_state.pop("nav", None)

st.sidebar.title("🏔️ Chalet Hotels")
page = st.sidebar.radio("Go to", PAGES, key="nav")

st.sidebar.divider()
# Name and email are typed by the guest at sign-up, so they are rendered as
# plain markdown. Only the role badge uses raw HTML, and role is a database
# ENUM, not free text.
st.sidebar.markdown(f"**{user['name']}**")
st.sidebar.markdown(user["email"])
st.sidebar.markdown(
    "<span style='font-size:0.78rem;background:#eef1f5;color:#333;"
    f"padding:1px 8px;border-radius:10px'>{user['role']}</span>",
    unsafe_allow_html=True)
st.sidebar.write("")
if st.sidebar.button("Sign out", use_container_width=True):
    st.session_state.clear()
    st.rerun()

if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))
# ==== end STEP 1 - CHANGE 3 ================================================


# ==== STEPS 2-4 - CHANGE 6 =================================================
# New: small shared pieces used by the rebuilt pages. Defined here because
# the dialogs must be module-level functions, and they need the lookups and
# `user` above.
STATUS_COLOURS = {"Confirmed": "#1b7f4b", "Canceled": "#b3261e",
                  "Check-Out": "#50555c", "No-Show": "#8a6d00"}

SPECIAL_REQUESTS = ["Early check-in", "Late check-out", "High floor",
                    "Quiet room", "Baby cot"]


def money(value):
    return f"€{float(value):,.2f}"


def status_badge(status):
    """A coloured pill. Only `status` is interpolated, and it comes from the
    reservation_statuses lookup table, never from user input."""
    colour = STATUS_COLOURS.get(status, "#50555c")
    return (f"<span style='background:{colour};color:#fff;padding:2px 10px;"
            f"border-radius:12px;font-size:0.78rem;white-space:nowrap'>"
            f"{status}</span>")


def price_quote(hotel_id, room_type, arrival, departure):
    """(nightly rate, nights, total) from the same quote_rate create_booking
    uses, so the price shown is the price stored. Raises ValidationError.

    This is also where check-out-after-check-in is enforced. The date inputs
    deliberately do not take min_value from each other: a bound that moves
    with another widget makes Streamlit either silently reset the second date
    or raise StreamlitValueBelowMinError.
    """
    nights = (departure - arrival).days
    if nights < 1:
        raise svc.ValidationError(
            "Check-out must be at least one night after check-in.")
    rate = svc.quote_rate(conn(), int(hotel_id), room_type, arrival.month)
    return rate, nights, rate * nights


def edit_fields(booking, key_prefix):
    """The field set shared by the guest Change popup and the admin Edit tab
    (spec 5.4 asks for the same fields in both). Returns the chosen values.

    Every key carries the booking id. A Streamlit widget with a fixed key
    reads its value from session_state, which overrides the index/value
    argument -- so one shared key would show the previously opened booking's
    dates and room, and saving would write them to the wrong booking.
    """
    bid = int(booking["booking_id"])
    today = date.today()
    c1, c2 = st.columns(2)
    arrival = c1.date_input("Check-in", max(booking["arrival_date"], today),
                            min_value=today, key=f"{key_prefix}_arr_{bid}")
    departure = c2.date_input("Check-out",
                              max(booking["departure_date"], today + timedelta(days=1)),
                              min_value=today, key=f"{key_prefix}_dep_{bid}")
    c1, c2 = st.columns(2)
    room = c1.selectbox(
        "Room type", room_types,
        index=room_types.index(booking["room"]) if booking["room"] in room_types else 0,
        key=f"{key_prefix}_room_{bid}")
    codes = list(meals.meal_code)
    meal = c2.selectbox(
        "Meal plan", codes,
        index=codes.index(booking["meal_code"]) if booking["meal_code"] in codes else 0,
        format_func=lambda m: meal_labels[m], key=f"{key_prefix}_meal_{bid}")
    return arrival, departure, room, meal


def show_new_price(booking, room, arrival, departure):
    """Nights, nightly rate and new total with the change against the old
    total, shown before anything is written (spec 4.4). Returns True when the
    stay can be priced at all."""
    try:
        rate, nights, total = price_quote(booking["hotel_id"], room, arrival, departure)
    except svc.ValidationError as e:
        st.warning(str(e))
        return False
    c1, c2, c3 = st.columns(3)
    c1.metric("Nights", nights)
    c2.metric("Nightly rate", money(rate))
    c3.metric("New total", money(total),
              f"{total - float(booking['total']):+,.2f}", delta_color="inverse")
    return True


@st.dialog("Change booking")
def change_dialog(booking):
    """Guest Change popup (spec 4.3, 4.4)."""
    bid = int(booking["booking_id"])
    st.caption(f"Booking #{bid} · {booking['hotel_name']}")
    arrival, departure, room, meal = edit_fields(booking, "chg")
    st.divider()
    priced = show_new_price(booking, room, arrival, departure)

    c1, c2 = st.columns(2)
    if c1.button("Save changes", type="primary", use_container_width=True,
                 disabled=not priced, key=f"chg_save_{bid}"):
        # guest_id is passed to the read above, not to modify_booking: the
        # booking was already confirmed to belong to this guest before the
        # dialog opened.
        if run_write(svc.modify_booking, bid, arrival=arrival, departure=departure,
                     room_type=room, meal_code=meal):
            flash(f"Booking #{bid} updated and re-priced.")
    if c2.button("Keep as it is", use_container_width=True, key=f"chg_keep_{bid}"):
        st.rerun()


@st.dialog("Cancel booking")
def cancel_dialog(booking):
    """Guest Cancel popup, which confirms first (spec 4.5)."""
    bid = int(booking["booking_id"])
    st.write(f"Cancel booking **#{bid}** at **{booking['hotel_name']}**, "
             f"arriving {booking['arrival_date']:%d %b %Y}?")
    st.caption("The reservation stays on file as canceled. This cannot be undone "
               "here — you would need to make a new booking.")
    c1, c2 = st.columns(2)
    if c1.button("Yes, cancel it", type="primary", use_container_width=True,
                 key=f"cxl_yes_{bid}"):
        if run_write(svc.cancel_booking, bid):
            flash(f"Booking #{bid} canceled.")
    if c2.button("Keep my booking", use_container_width=True, key=f"cxl_no_{bid}"):
        st.rerun()


def bucket_of(row, today):
    """Spec 4.1 gives three buckets; the data has four statuses. Canceled is
    cancelled; Upcoming is confirmed and not yet arrived; Past is everything
    else, which catches Check-Out, No-Show, and confirmed stays whose arrival
    has already passed."""
    if row["status"] == "Canceled":
        return "Canceled"
    if row["status"] == "Confirmed" and row["arrival_date"] >= today:
        return "Upcoming"
    return "Past"
# ==== end STEPS 2-4 - CHANGE 6 =============================================


# ------------------------------------------------------------ page: book
# ==== STEP 2 - CHANGE 7 ====================================================
# Replaces the Milestone 2 Book a stay form (three rows of columns and a
# metric strip) with the two-column layout spec part 3 describes.
if page == "Book a stay":
    st.header("Book a stay")
    today = date.today()

    left, right = st.columns([2, 1], gap="large")

    with left:
        with st.container(border=True):
            st.subheader("Where and when")
            hotel = st.selectbox("Hotel", hotels.hotel_name)
            c1, c2 = st.columns(2)
            # Both bounds are today; ordering is checked in price_quote.
            arrival = c1.date_input("Check-in", today + timedelta(days=30),
                                    min_value=today, key="bk_arrival")
            departure = c2.date_input("Check-out", today + timedelta(days=33),
                                      min_value=today, key="bk_departure")

        with st.container(border=True):
            st.subheader("Who's coming")
            c1, c2, c3 = st.columns(3)
            adults = c1.number_input("Adults", 1, svc.MAX_PARTY, 2)
            children = c2.number_input("Children", 0, svc.MAX_PARTY, 0)
            babies = c3.number_input("Babies", 0, svc.MAX_PARTY, 0)
            party_ok = adults + children + babies <= svc.MAX_PARTY
            if not party_ok:
                st.warning(f"A booking holds at most {svc.MAX_PARTY} guests. "
                           f"Split the party across two bookings.")

        with st.container(border=True):
            st.subheader("Room and meals")
            c1, c2 = st.columns(2)
            room = c1.selectbox("Room type", room_types)
            # Full description, not the code (spec 3.4).
            meal = c2.selectbox("Meal plan", meals.meal_code,
                                format_func=lambda m: meal_labels[m])

        with st.container(border=True):
            st.subheader("Extras")
            st.caption("Special requests are passed to the hotel. The booking "
                       "records how many were asked for.")
            # bookings.special_requests is an integer, so only the count is
            # stored; the tick boxes are a friendlier way to choose a number.
            picked = []
            cols = st.columns(3)
            for i, label in enumerate(SPECIAL_REQUESTS):
                if cols[i % 3].checkbox(label, key=f"bk_req_{i}"):
                    picked.append(label)
            requests = len(picked)

            st.write("")
            c1, c2 = st.columns([1, 2])
            wants_parking = c1.toggle("Parking")
            parking = c2.number_input("Parking spaces", 1, 3, 1) if wants_parking else 0

            country = st.selectbox("Country (optional)", countries,
                                   format_func=lambda c: c or "—")

    with right:
        with st.container(border=True):
            st.subheader("Your booking")

            party = f"{adults} adult" + ("s" if adults != 1 else "")
            if children:
                party += f", {children} child" + ("ren" if children != 1 else "")
            if babies:
                party += f", {babies} bab" + ("ies" if babies != 1 else "y")

            try:
                rate, nights, total = price_quote(hotel_ids[hotel], room,
                                                  arrival, departure)
                priced = True
            except svc.ValidationError as e:
                st.warning(str(e))
                rate = nights = total = None
                priced = False

            for label, value in [
                    ("Hotel", hotel),
                    ("Check-in", f"{arrival:%a %d %b %Y}"),
                    ("Check-out", f"{departure:%a %d %b %Y}"),
                    ("Nights", str(nights) if priced else "—"),
                    ("Room", room),
                    ("Meals", meal_labels[meal]),
                    ("Guests", party),
                    ("Requests", str(requests)),
                    ("Parking", f"{parking} space(s)" if parking else "No")]:
                a, b = st.columns([1, 1.3])
                a.caption(label)
                b.markdown(f"**{value}**")

            st.divider()
            if priced:
                a, b = st.columns([1, 1.3])
                a.caption("Nightly rate")
                b.markdown(f"**{money(rate)}**")
                a, b = st.columns([1, 1.3])
                a.caption("Total")
                b.markdown(f"### {money(total)}")
            st.write("")

            if not party_ok:
                st.caption("Reduce the party size to confirm.")
            if st.button("Confirm booking", type="primary", use_container_width=True,
                         disabled=not (priced and party_ok)):
                bid = run_write(
                    svc.create_booking, guest["guest_id"], int(hotel_ids[hotel]),
                    arrival, departure, room, meal_code=meal, adults=int(adults),
                    children=int(children), babies=int(babies),
                    special_requests=requests, parking_spaces=int(parking),
                    country_code=country)
                if bid:
                    # Consumed by CHANGE 3 before the radio is built (spec 3.7).
                    st.session_state._goto = "My bookings"
                    flash(f"Booking #{bid} confirmed at {hotel}.")
# ==== end STEP 2 - CHANGE 7 ================================================


# ------------------------------------------------------------ page: my bookings
# ==== STEP 3 - CHANGE 8 ====================================================
# Replaces the Milestone 2 My bookings page (a dataframe, a booking dropdown,
# and Modify/Cancel tabs) with the filtered cards spec part 4 describes.
elif page == "My bookings":
    st.header("My bookings")
    today = date.today()

    # Read by guest_id, the link the users table holds, rather than by email.
    df = cursor_df(mq.my_bookings(conn(), guest["guest_id"]))
    if df.empty:
        st.info("You have no bookings yet. Head to **Book a stay** to make one.")
        st.stop()

    df["bucket"] = df.apply(lambda r: bucket_of(r, today), axis=1)
    counts = df.bucket.value_counts()
    choice = st.radio("Show", ["Upcoming", "Past", "Canceled"], horizontal=True,
                      format_func=lambda b: f"{b} ({counts.get(b, 0)})",
                      label_visibility="collapsed")

    shown = df[df.bucket == choice]
    if shown.empty:
        st.caption(f"No {choice.lower()} bookings.")
        st.stop()

    # Upcoming reads best soonest first; history reads best newest first.
    shown = shown.sort_values("arrival_date", ascending=(choice == "Upcoming"))

    for _, row in shown.iterrows():
        with st.container(border=True):
            head, badge = st.columns([4, 1])
            head.markdown(f"### {row['hotel_name']}")
            head.caption(f"Booking #{row['booking_id']}")
            badge.markdown(status_badge(row["status"]), unsafe_allow_html=True)

            c1, c2, c3, c4 = st.columns(4)
            c1.caption("Dates")
            c1.markdown(f"**{row['arrival_date']:%d %b %Y}** → "
                        f"**{row['departure_date']:%d %b %Y}**")
            c2.caption("Nights")
            c2.markdown(f"**{row['nights']}**")
            c3.caption("Room / meals")
            c3.markdown(f"**{row['room']}** · {row['meal']}")
            c4.caption("Total")
            c4.markdown(f"**{money(row['total'])}**")

            # Change and Cancel only on Upcoming cards. No delete anywhere on
            # this page: cancelling keeps the row, which is what the
            # dashboard's cancellation rate counts (spec 4.6, 4.7).
            if row["bucket"] == "Upcoming":
                b1, b2, _ = st.columns([1, 1, 4])
                if b1.button("Change", key=f"open_chg_{row['booking_id']}",
                             use_container_width=True):
                    # Re-read with guest_id in the WHERE clause, so the write
                    # path is only reachable for this guest's own bookings
                    # (spec 4.8).
                    booking = run_write(mq.one_booking, int(row["booking_id"]),
                                        guest_id=guest["guest_id"])
                    if booking:
                        change_dialog(booking)
                if b2.button("Cancel", key=f"open_cxl_{row['booking_id']}",
                             use_container_width=True):
                    booking = run_write(mq.one_booking, int(row["booking_id"]),
                                        guest_id=guest["guest_id"])
                    if booking:
                        cancel_dialog(booking)
# ==== end STEP 3 - CHANGE 8 ================================================


# ------------------------------------------------------------ page: bookings (admin)
# ==== STEP 4 - CHANGE 9 ====================================================
# New page. Staff may read, update, cancel and delete bookings. There is no
# create path (spec 5.5), and nothing here touches any other table.
elif page == "Bookings":
    st.header("Bookings")
    PAGE_SIZE = 50
    ANY = "Any"

    with st.container(border=True):
        f1, f2, f3, f4, f5 = st.columns([1, 2, 2, 1.5, 2.5])
        f_bid = f1.text_input("Booking ID", placeholder="e.g. 1042")
        f_email = f2.text_input("Guest email", placeholder="contains…")
        f_hotel = f3.selectbox("Hotel", [ANY] + list(hotels.hotel_name))
        f_status = f4.selectbox("Status", [ANY] + statuses)
        f_dates = f5.date_input("Arrival between", value=(),
                                help="Pick a start and an end date.")

    d_from = d_to = None
    if isinstance(f_dates, (tuple, list)):
        if len(f_dates) >= 1:
            d_from = f_dates[0]
        if len(f_dates) >= 2:
            d_to = f_dates[1]

    filters = {
        "booking_id": f_bid.strip() if f_bid.strip().isdigit() else None,
        "email": f_email.strip() or None,
        "hotel_id": None if f_hotel == ANY else int(hotel_ids[f_hotel]),
        "status": None if f_status == ANY else f_status,
        "arrival_from": d_from,
        "arrival_to": d_to,
    }

    # Changing a filter sends the reader back to page 1; otherwise you can be
    # looking at page 4 of a two-page result.
    signature = str(sorted(filters.items(), key=lambda kv: kv[0]))
    if st.session_state.get("adm_sig") != signature:
        st.session_state.adm_sig = signature
        st.session_state.adm_page = 0

    pg = st.session_state.get("adm_page", 0)
    rows, cols, total = mq.search_bookings(
        conn(), limit=PAGE_SIZE, offset=pg * PAGE_SIZE, **filters)
    bookings_df = pd.DataFrame(rows, columns=cols)

    if total == 0:
        st.info("No bookings match those filters.")
        st.stop()

    pages = max(1, -(-total // PAGE_SIZE))      # ceiling division
    if pg >= pages:                             # a delete shrank the results
        st.session_state.adm_page = pages - 1
        st.rerun()

    table = bookings_df[["booking_id", "guest_name", "guest_email", "hotel_name",
                         "arrival_date", "nights", "room", "status", "total"]].rename(
        columns={"booking_id": "ID", "guest_name": "Guest", "guest_email": "Email",
                 "hotel_name": "Hotel", "arrival_date": "Check-in",
                 "nights": "Nights", "room": "Room", "status": "Status",
                 "total": "Total"})

    st.caption(f"{total:,} booking(s) · page {pg + 1} of {pages} · "
               f"select a row to open it")
    # The key carries a revision counter, bumped on delete, so a stale row
    # selection is dropped: selection is by row index, and after a delete that
    # index points at a different booking.
    rev = st.session_state.get("adm_rev", 0)
    event = st.dataframe(table, hide_index=True, use_container_width=True,
                         on_select="rerun", selection_mode="single-row",
                         key=f"adm_table_{rev}")

    nav_prev, nav_next, _ = st.columns([1, 1, 6])
    if nav_prev.button("← Prev", disabled=(pg == 0), use_container_width=True):
        st.session_state.adm_page = pg - 1
        st.rerun()
    if nav_next.button("Next →", disabled=(pg + 1 >= pages), use_container_width=True):
        st.session_state.adm_page = pg + 1
        st.rerun()

    selected = list(event.selection.rows) if event is not None else []
    if selected and selected[0] < len(bookings_df):
        sel_id = int(bookings_df.iloc[selected[0]]["booking_id"])
        booking = run_write(mq.one_booking, sel_id)
        if booking:
            st.divider()
            st.subheader(f"Booking #{sel_id}")
            t_details, t_edit, t_danger = st.tabs(
                ["Details", "Edit", "Cancel or delete"])

            with t_details:
                c1, c2, c3 = st.columns(3)
                c1.markdown(f"**Guest**  \n{booking['guest_name']}")
                c1.markdown(f"**Email**  \n{booking['guest_email']}")
                c1.markdown(f"**Guest ID**  \n{booking['guest_id']}")
                c2.markdown(f"**Hotel**  \n{booking['hotel_name']}")
                c2.markdown(f"**Check-in**  \n{booking['arrival_date']}")
                c2.markdown(f"**Check-out**  \n{booking['departure_date']}")
                c2.markdown(f"**Nights**  \n{booking['nights']}")
                c3.markdown(f"**Room**  \n{booking['room']}")
                c3.markdown(f"**Meals**  \n{booking['meal']}")
                c3.markdown(f"**Country**  \n{booking['country_code'] or '—'}")

                st.divider()
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Nightly rate", money(booking["adr"]))
                m2.metric("Total", money(booking["total"]))
                m3.metric("Party", f"{booking['adults']}+{booking['children']}"
                                   f"+{booking['babies']}")
                m4.metric("Changes made", booking["booking_changes"])

                c1, c2, c3 = st.columns(3)
                c1.caption("Special requests")
                c1.markdown(f"**{booking['special_requests']}**")
                c2.caption("Parking spaces")
                c2.markdown(f"**{booking['parking_spaces']}**")
                c3.caption("Status")
                c3.markdown(status_badge(booking["status"]), unsafe_allow_html=True)
                c3.caption(f"since {booking['status_date']}")

            with t_edit:
                # modify_booking only accepts Confirmed bookings, and this
                # table deliberately shows every status, so for finished,
                # cancelled and no-show rows there is nothing to edit. A
                # message beats a form that fails on submit.
                if booking["status"] != "Confirmed":
                    st.info(f"This booking is {booking['status'].lower()}, so its "
                            f"dates, room and meal plan are fixed. Only confirmed "
                            f"bookings can be edited.")
                else:
                    adm_arr, adm_dep, adm_room, adm_meal = edit_fields(booking, "adm")
                    st.divider()
                    adm_priced = show_new_price(booking, adm_room, adm_arr, adm_dep)
                    if st.button("Save changes", type="primary",
                                 disabled=not adm_priced, key=f"adm_save_{sel_id}"):
                        if run_write(svc.modify_booking, sel_id, arrival=adm_arr,
                                     departure=adm_dep, room_type=adm_room,
                                     meal_code=adm_meal):
                            flash(f"Booking #{sel_id} updated and re-priced.")

            with t_danger:
                st.subheader("Cancel")
                if booking["status"] == "Confirmed":
                    st.caption("The booking stays on file as Canceled, so it "
                               "still counts towards the dashboard's "
                               "cancellation rate.")
                    if st.button("Cancel this booking", key=f"adm_cxl_{sel_id}"):
                        if run_write(svc.cancel_booking, sel_id):
                            flash(f"Booking #{sel_id} canceled.")
                else:
                    st.caption(f"Nothing to cancel — this booking is "
                               f"{booking['status'].lower()}.")

                st.divider()
                st.subheader("Delete permanently")
                st.warning("Deleting removes the row from the database. It will "
                           "no longer appear in any report.")
                if booking["status"] == "Canceled":
                    st.warning("This booking is canceled. Deleting it will lower "
                               "the cancellation rate shown on the dashboard.")
                typed = st.text_input(f"Type {sel_id} to confirm",
                                      key=f"adm_del_{sel_id}")
                if st.button("Delete permanently", type="primary",
                             disabled=(typed.strip() != str(sel_id)),
                             key=f"adm_delbtn_{sel_id}"):
                    if run_write(svc.delete_booking, sel_id):
                        st.session_state.adm_rev = rev + 1
                        flash(f"Booking #{sel_id} deleted.")
# ==== end STEP 4 - CHANGE 9 ================================================


# ------------------------------------------------------------ page: dashboard
# ==== STEP 1 - CHANGE 4 ====================================================
# Was: `else:`. Now an explicit test, so that a page name not in this role's
# menu renders nothing instead of falling through into the dashboard.
elif page == "Dashboard":
# ==== end STEP 1 - CHANGE 4 ================================================
    st.header("Booking dashboard")
    pick = st.multiselect("Hotels", hotels.hotel_name, default=list(hotels.hotel_name))
    if not pick:
        st.stop()
    ids = tuple(int(hotel_ids[h]) for h in pick)
    where = "b.hotel_id IN %s"   # pymysql expands a tuple into (1, 2, ...)

    kpi = query_df(f"""
        SELECT COUNT(*) AS bookings,
               AVG(s.status_name = 'Canceled') AS cancel_rate,
               AVG(CASE WHEN s.status_name = 'Check-Out' AND b.adr > 0 THEN b.adr END) AS avg_adr,
               AVG(b.lead_time) AS avg_lead
        FROM bookings b JOIN reservation_statuses s ON s.status_id = b.status_id
        WHERE {where}""", (ids,)).iloc[0]
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Bookings", f"{int(kpi.bookings):,}")
    k2.metric("Cancellation rate", f"{float(kpi.cancel_rate):.1%}")
    k3.metric("Avg daily rate (stays)", f"€{float(kpi.avg_adr):,.2f}")
    k4.metric("Avg lead time", f"{float(kpi.avg_lead):.0f} days")

    monthly = query_df(f"""
        SELECT DATE_FORMAT(b.arrival_date, '%%Y-%%m') AS month, h.hotel_name, COUNT(*) AS n
        FROM bookings b JOIN hotels h ON h.hotel_id = b.hotel_id
        WHERE {where} GROUP BY month, h.hotel_name ORDER BY month""", (ids,))
    st.subheader("Bookings by arrival month")
    st.line_chart(monthly.pivot(index="month", columns="hotel_name", values="n"))

    left, right = st.columns(2)
    seg = query_df(f"""
        SELECT ms.segment_name AS segment, AVG(s.status_name = 'Canceled') AS cancel_rate
        FROM bookings b
        JOIN market_segments ms ON ms.segment_id = b.segment_id
        JOIN reservation_statuses s ON s.status_id = b.status_id
        WHERE {where} GROUP BY ms.segment_name ORDER BY cancel_rate DESC""", (ids,))
    left.subheader("Cancellation rate by market segment")
    left.bar_chart(seg.set_index("segment").astype(float))

    adr = query_df(f"""
        SELECT b.reserved_room_type AS room, h.hotel_name, AVG(b.adr) AS adr
        FROM bookings b
        JOIN hotels h ON h.hotel_id = b.hotel_id
        JOIN reservation_statuses s ON s.status_id = b.status_id
        WHERE {where} AND s.status_name = 'Check-Out' AND b.adr > 0
        GROUP BY room, h.hotel_name ORDER BY room""", (ids,))
    right.subheader("Average daily rate by room type")
    right.bar_chart(adr.pivot(index="room", columns="hotel_name", values="adr").astype(float))

    top = query_df(f"""
        SELECT b.country_code AS country, COUNT(*) AS bookings
        FROM bookings b WHERE {where} AND b.country_code IS NOT NULL
        GROUP BY b.country_code ORDER BY bookings DESC LIMIT 10""", (ids,))
    st.subheader("Top 10 guest countries")
    st.bar_chart(top.set_index("country"), horizontal=True)
