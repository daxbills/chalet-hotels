-- =====================================================================
-- Chalet Hotels: application-oriented queries
-- Run:  mysql -u <user> -p -t chalet_hotels < sql/queries.sql
-- Change the @variables to try other inputs.
-- =====================================================================
USE chalet_hotels;
SET collation_connection = 'utf8mb4_unicode_ci';

-- ---------------------------------------------------------------------
-- Q1 (Guest: "Look for hotels")
-- For a planned arrival month and party size, which hotel / room type
-- combinations have hosted a party that size, and what is the typical
-- nightly rate? Based on completed (Check-Out) stays.
-- ---------------------------------------------------------------------
SET @month = 8;        -- August
SET @party = 3;        -- adults + children

SELECT h.hotel_name,
       b.reserved_room_type                    AS room_type,
       COUNT(*)                                AS past_stays,
       ROUND(AVG(b.adr), 2)                    AS avg_nightly_rate,
       ROUND(MIN(b.adr), 2)                    AS min_rate,
       ROUND(MAX(b.adr), 2)                    AS max_rate
FROM bookings b
JOIN hotels h               ON h.hotel_id  = b.hotel_id
JOIN reservation_statuses s ON s.status_id = b.status_id
WHERE s.status_name = 'Check-Out'
  AND MONTH(b.arrival_date) = @month
  AND b.adults + b.children >= @party
  AND b.adr > 0
GROUP BY h.hotel_name, b.reserved_room_type
HAVING COUNT(*) >= 20
ORDER BY h.hotel_name, avg_nightly_rate;

-- ---------------------------------------------------------------------
-- Q2 (Guest: "My bookings")
-- All bookings for one guest, joined across five tables, with the
-- departure date derived from arrival date + nights.
-- ---------------------------------------------------------------------
SET @email = 'Christopher.Smith@gmail.com';

SELECT b.booking_id,
       h.hotel_name,
       b.arrival_date,
       DATE_ADD(b.arrival_date, INTERVAL b.weekend_nights + b.week_nights DAY) AS departure_date,
       b.weekend_nights + b.week_nights        AS nights,
       b.reserved_room_type                    AS room,
       m.description                           AS meal_plan,
       b.adr,
       ROUND(b.adr * (b.weekend_nights + b.week_nights), 2) AS stay_total,
       s.status_name                           AS status
FROM bookings b
JOIN guests g               ON g.guest_id  = b.guest_id
JOIN hotels h               ON h.hotel_id  = b.hotel_id
JOIN meal_plans m           ON m.meal_code = b.meal_code
JOIN reservation_statuses s ON s.status_id = b.status_id
WHERE g.email = @email COLLATE utf8mb4_unicode_ci
ORDER BY b.arrival_date DESC;

-- ---------------------------------------------------------------------
-- Q3 (Staff: "Track current stays")
-- On a given date, how many bookings are in house, arriving and
-- departing at each hotel? Canceled and no-show bookings are excluded.
-- ---------------------------------------------------------------------
SET @on_date = '2016-08-15';

SELECT h.hotel_name,
       SUM(b.arrival_date <= @on_date
           AND DATE_ADD(b.arrival_date, INTERVAL b.weekend_nights + b.week_nights DAY) > @on_date)
                                                        AS in_house,
       SUM(b.arrival_date = @on_date)                   AS arrivals,
       SUM(DATE_ADD(b.arrival_date, INTERVAL b.weekend_nights + b.week_nights DAY) = @on_date)
                                                        AS departures,
       SUM(CASE WHEN b.arrival_date <= @on_date
                 AND DATE_ADD(b.arrival_date, INTERVAL b.weekend_nights + b.week_nights DAY) > @on_date
                THEN b.adults + b.children + b.babies ELSE 0 END) AS guests_in_house
FROM bookings b
JOIN hotels h               ON h.hotel_id  = b.hotel_id
JOIN reservation_statuses s ON s.status_id = b.status_id
WHERE s.status_name NOT IN ('Canceled', 'No-Show')
  AND b.arrival_date BETWEEN DATE_SUB(@on_date, INTERVAL 90 DAY) AND @on_date
GROUP BY h.hotel_name;

-- ---------------------------------------------------------------------
-- Q4 (Staff: "Track past bookings" - monthly summary)
-- Per hotel and month of a year: bookings received, cancellation rate,
-- room-nights actually stayed, realised revenue and average rate.
-- ---------------------------------------------------------------------
SET @year = 2016;

SELECT h.hotel_name,
       DATE_FORMAT(b.arrival_date, '%Y-%m')                         AS month,
       COUNT(*)                                                     AS bookings,
       ROUND(100 * AVG(s.status_name = 'Canceled'), 1)              AS cancel_pct,
       SUM(CASE WHEN s.status_name = 'Check-Out'
                THEN b.weekend_nights + b.week_nights ELSE 0 END)   AS room_nights,
       ROUND(SUM(CASE WHEN s.status_name = 'Check-Out'
                THEN b.adr * (b.weekend_nights + b.week_nights) ELSE 0 END), 0) AS revenue,
       ROUND(AVG(CASE WHEN s.status_name = 'Check-Out' THEN b.adr END), 2)      AS avg_rate
FROM bookings b
JOIN hotels h               ON h.hotel_id  = b.hotel_id
JOIN reservation_statuses s ON s.status_id = b.status_id
WHERE YEAR(b.arrival_date) = @year
GROUP BY h.hotel_name, DATE_FORMAT(b.arrival_date, '%Y-%m')
ORDER BY h.hotel_name, month;

-- ---------------------------------------------------------------------
-- Q5 (Staff: cancellation risk)
-- Cancellation rate by deposit policy and how far ahead the booking was
-- made. Helps the hotel decide when to require a deposit.
-- ---------------------------------------------------------------------
SELECT d.type_name                                       AS deposit_policy,
       CASE WHEN b.lead_time <= 7   THEN '1: 0-7 days'
            WHEN b.lead_time <= 30  THEN '2: 8-30 days'
            WHEN b.lead_time <= 90  THEN '3: 31-90 days'
            ELSE                         '4: 91+ days' END AS booked_ahead,
       COUNT(*)                                          AS bookings,
       ROUND(100 * AVG(s.status_name = 'Canceled'), 1)   AS cancel_pct
FROM bookings b
JOIN deposit_types d        ON d.deposit_type_id = b.deposit_type_id
JOIN reservation_statuses s ON s.status_id       = b.status_id
GROUP BY d.type_name, booked_ahead
ORDER BY d.type_name, booked_ahead;
