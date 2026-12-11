-- =====================================================================
-- Chalet Hotels: database schema (MySQL 8.0.16+; also tested on MariaDB 10.11)
-- Implements the Milestone 1 design: one central `bookings` table,
-- one `guests` table, and ten lookup tables.
-- Running this file DROPS and recreates the database.
-- =====================================================================

DROP DATABASE IF EXISTS chalet_hotels;
CREATE DATABASE chalet_hotels CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE chalet_hotels;

-- ---------------------------------------------------------------------
-- Lookup tables
-- ---------------------------------------------------------------------
CREATE TABLE hotels (
    hotel_id    INT          NOT NULL AUTO_INCREMENT,
    hotel_name  VARCHAR(100) NOT NULL,
    PRIMARY KEY (hotel_id),
    UNIQUE KEY uq_hotel_name (hotel_name)
);

CREATE TABLE room_types (
    room_type_code VARCHAR(2) NOT NULL,
    PRIMARY KEY (room_type_code)
);

CREATE TABLE meal_plans (
    meal_code   VARCHAR(2)  NOT NULL,
    description VARCHAR(50) NOT NULL,
    PRIMARY KEY (meal_code)
);

CREATE TABLE countries (
    country_code VARCHAR(3) NOT NULL,
    PRIMARY KEY (country_code)
);

CREATE TABLE market_segments (
    segment_id   INT         NOT NULL AUTO_INCREMENT,
    segment_name VARCHAR(30) NOT NULL,
    PRIMARY KEY (segment_id),
    UNIQUE KEY uq_segment_name (segment_name)
);

CREATE TABLE distribution_channels (
    channel_id   INT         NOT NULL AUTO_INCREMENT,
    channel_name VARCHAR(30) NOT NULL,
    PRIMARY KEY (channel_id),
    UNIQUE KEY uq_channel_name (channel_name)
);

CREATE TABLE agents (
    agent_id INT NOT NULL,           -- anonymised agent ID from the source data
    PRIMARY KEY (agent_id)
);

CREATE TABLE customer_types (
    customer_type_id INT         NOT NULL AUTO_INCREMENT,
    type_name        VARCHAR(30) NOT NULL,
    PRIMARY KEY (customer_type_id),
    UNIQUE KEY uq_customer_type (type_name)
);

CREATE TABLE deposit_types (
    deposit_type_id INT         NOT NULL AUTO_INCREMENT,
    type_name       VARCHAR(30) NOT NULL,
    PRIMARY KEY (deposit_type_id),
    UNIQUE KEY uq_deposit_type (type_name)
);

CREATE TABLE reservation_statuses (
    status_id   INT         NOT NULL AUTO_INCREMENT,
    status_name VARCHAR(20) NOT NULL,
    PRIMARY KEY (status_id),
    UNIQUE KEY uq_status_name (status_name)
);

-- ---------------------------------------------------------------------
-- Guests
-- ---------------------------------------------------------------------
CREATE TABLE guests (
    guest_id INT          NOT NULL AUTO_INCREMENT,
    name     VARCHAR(100) NOT NULL,
    email    VARCHAR(150) NOT NULL,
    phone    VARCHAR(30)  NOT NULL,
    PRIMARY KEY (guest_id),
    UNIQUE KEY uq_guest_email (email),
    CONSTRAINT chk_guest_email CHECK (email LIKE '%_@_%._%'),
    CONSTRAINT chk_guest_name  CHECK (CHAR_LENGTH(TRIM(name)) > 0)
);
-- ---------------------------------------------------------------------
-- Application accounts
--
-- PASTE THIS INTO sql/schema.sql between the `guests` block and the
-- "Bookings (central fact table)" comment -- i.e. after line 90, before
-- line 92. It has a foreign key to guests, so guests must be created
-- first. bookings does not reference it, so before bookings is fine.
--
-- A row is either an administrator (guest_id NULL) or a guest linked to a
-- row in `guests`. Passwords are stored only as bcrypt hashes.
--
-- This file contains no semicolon other than the one that ends the
-- statement, and no inline comments. run_sql_file in load_data.py strips
-- comments with line.split("--") and then splits on ";", so a semicolon
-- anywhere else would cut the statement in two.
-- ---------------------------------------------------------------------
CREATE TABLE users (
    user_id       INT          NOT NULL AUTO_INCREMENT,
    email         VARCHAR(150) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role          ENUM('guest','admin') NOT NULL DEFAULT 'guest',
    guest_id      INT          NULL,
    created_at    TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id),
    UNIQUE KEY uq_user_email (email),
    UNIQUE KEY uq_user_guest (guest_id),

    CONSTRAINT fk_user_guest   FOREIGN KEY (guest_id) REFERENCES guests(guest_id),

    CONSTRAINT chk_user_email  CHECK (email LIKE '%_@_%._%'),
    CONSTRAINT chk_user_role   CHECK ((role = 'admin' AND guest_id IS NULL)
                                   OR (role = 'guest' AND guest_id IS NOT NULL))
);
-- Note: fk_user_guest uses the default ON DELETE RESTRICT, matching the rest
-- of the schema, so a guest with an account cannot be deleted.
-- uq_user_guest makes users-to-guests one-to-one: a guest can hold at most
-- one account. MySQL allows repeated NULLs in a unique index, so it does not
-- restrict administrators, who all have guest_id NULL.
-- VARCHAR(255) holds a 60-character bcrypt hash with room for a future
-- algorithm change.

-- ---------------------------------------------------------------------
-- Bookings (central fact table)
-- ---------------------------------------------------------------------
CREATE TABLE bookings (
    booking_id                     INT          NOT NULL AUTO_INCREMENT,
    guest_id                       INT          NOT NULL,
    hotel_id                       INT          NOT NULL,
    reserved_room_type             VARCHAR(2)   NOT NULL,
    assigned_room_type             VARCHAR(2)   NULL,      -- NULL until the hotel assigns a room
    meal_code                      VARCHAR(2)   NOT NULL,
    country_code                   VARCHAR(3)   NULL,      -- unknown for some source rows
    segment_id                     INT          NOT NULL,
    channel_id                     INT          NOT NULL,
    customer_type_id               INT          NOT NULL,
    deposit_type_id                INT          NOT NULL,
    agent_id                       INT          NULL,      -- NULL = booked without an agent
    status_id                      INT          NOT NULL,
    arrival_date                   DATE         NOT NULL,
    weekend_nights                 INT          NOT NULL DEFAULT 0,
    week_nights                    INT          NOT NULL DEFAULT 0,
    lead_time                      INT          NOT NULL DEFAULT 0,
    adults                         INT          NOT NULL DEFAULT 1,
    children                       INT          NOT NULL DEFAULT 0,
    babies                         INT          NOT NULL DEFAULT 0,
    is_repeated_guest              BOOLEAN      NOT NULL DEFAULT FALSE,
    previous_cancellations         INT          NOT NULL DEFAULT 0,
    previous_bookings_not_canceled INT          NOT NULL DEFAULT 0,
    booking_changes                INT          NOT NULL DEFAULT 0,
    days_in_waiting_list           INT          NOT NULL DEFAULT 0,
    adr                            DECIMAL(8,2) NOT NULL,
    parking_spaces                 INT          NOT NULL DEFAULT 0,
    special_requests               INT          NOT NULL DEFAULT 0,
    status_date                    DATE         NOT NULL,
    PRIMARY KEY (booking_id),

    CONSTRAINT fk_bk_guest     FOREIGN KEY (guest_id)           REFERENCES guests(guest_id),
    CONSTRAINT fk_bk_hotel     FOREIGN KEY (hotel_id)           REFERENCES hotels(hotel_id),
    CONSTRAINT fk_bk_reserved  FOREIGN KEY (reserved_room_type) REFERENCES room_types(room_type_code),
    CONSTRAINT fk_bk_assigned  FOREIGN KEY (assigned_room_type) REFERENCES room_types(room_type_code),
    CONSTRAINT fk_bk_meal      FOREIGN KEY (meal_code)          REFERENCES meal_plans(meal_code),
    CONSTRAINT fk_bk_country   FOREIGN KEY (country_code)       REFERENCES countries(country_code),
    CONSTRAINT fk_bk_segment   FOREIGN KEY (segment_id)         REFERENCES market_segments(segment_id),
    CONSTRAINT fk_bk_channel   FOREIGN KEY (channel_id)         REFERENCES distribution_channels(channel_id),
    CONSTRAINT fk_bk_custtype  FOREIGN KEY (customer_type_id)   REFERENCES customer_types(customer_type_id),
    CONSTRAINT fk_bk_deposit   FOREIGN KEY (deposit_type_id)    REFERENCES deposit_types(deposit_type_id),
    CONSTRAINT fk_bk_agent     FOREIGN KEY (agent_id)           REFERENCES agents(agent_id),
    CONSTRAINT fk_bk_status    FOREIGN KEY (status_id)          REFERENCES reservation_statuses(status_id),

    CONSTRAINT chk_bk_party    CHECK (adults + children + babies > 0),
    CONSTRAINT chk_bk_counts   CHECK (adults >= 0 AND children >= 0 AND babies >= 0),
    CONSTRAINT chk_bk_nights   CHECK (weekend_nights >= 0 AND week_nights >= 0),
    CONSTRAINT chk_bk_adr      CHECK (adr >= 0 AND adr <= 1000),
    CONSTRAINT chk_bk_other    CHECK (lead_time >= 0 AND parking_spaces >= 0
                                      AND special_requests >= 0 AND booking_changes >= 0
                                      AND days_in_waiting_list >= 0
                                      AND previous_cancellations >= 0
                                      AND previous_bookings_not_canceled >= 0),

    INDEX idx_bk_arrival (arrival_date)
);
-- Note: foreign keys use the default ON DELETE RESTRICT, so a guest, hotel or
-- lookup value that is still referenced by a booking cannot be deleted.
