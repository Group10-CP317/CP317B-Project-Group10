"""Tests for the changes made after the final presentation feedback.

Browse the fleet, optional search filters, car images, licence asked at booking and hashed,
and the centred two-column confirmation.
"""
import sqlite3
from datetime import date, timedelta

import pytest

from app import create_app

TOKEN = "test-token"
USER = dict(full_name="Test User", email="test@example.com", phone="5195551234",
            password="Passw0rd1", confirm="Passw0rd1", consent="on")


@pytest.fixture
def client(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db")})
    c = app.test_client()
    with c.session_transaction() as s:
        s["_csrf"] = TOKEN
    return c


def post(c, url, **data):
    data["_csrf"] = TOKEN
    return c.post(url, data=data)


def iso(days):
    return (date.today() + timedelta(days=days)).isoformat()


def sign_in(c):
    post(c, "/register", **USER)
    post(c, "/login", email=USER["email"], password=USER["password"])
    with c.session_transaction() as s:
        s["_csrf"] = TOKEN


def db_of(c):
    return sqlite3.connect(c.application.config["DATABASE"])


# ---------- show cars before searching ----------
def test_search_page_shows_whole_fleet_before_any_search(client):
    sign_in(client)
    r = client.get("/search")
    assert r.status_code == 200
    for name in (b"RAV4", b"Civic", b"Yaris", b"F-150"):
        assert name in r.data
    assert b"Our fleet" in r.data and b"9 cars" in r.data


def test_fleet_view_shows_price_and_no_reserve_button_without_dates(client):
    sign_in(client)
    r = client.get("/search")
    assert b"$79" in r.data and b"per day" in r.data
    assert b"Choose dates to reserve" in r.data and b"Reserve RAV4" not in r.data


# ---------- search with no filters ----------
def test_search_with_no_filters_shows_every_car_and_says_so(client):
    sign_in(client)
    r = client.get("/search", query_string={"car_type": "", "pickup": "", "return": ""})
    assert r.status_code == 200 and b"9 cars" in r.data
    assert b"No filters were chosen, so every car in the fleet is shown" in r.data


def test_search_by_type_only_shows_that_type(client):
    sign_in(client)
    r = client.get("/search", query_string={"car_type": "Truck", "pickup": "", "return": ""})
    assert b"F-150" in r.data and b"RAV4" not in r.data
    assert b"Add pickup and return dates" in r.data


def test_search_by_dates_only_checks_every_type(client):
    sign_in(client)
    # the seed data books RAV4 (day 3 to 6) and Civic (day 2 to 4), so both are taken here
    r = client.get("/search", query_string={"car_type": "", "pickup": iso(3), "return": iso(4)})
    assert b"RAV4" not in r.data and b"Civic" not in r.data
    assert b"CR-V" in r.data and b"F-150" in r.data and b"7 found" in r.data
    assert b"Reserve Honda CR-V" in r.data


def test_search_with_only_one_date_asks_for_the_other(client):
    sign_in(client)
    r = client.get("/search", query_string={"car_type": "", "pickup": iso(3), "return": ""})
    assert b"Choose a return date" in r.data


# ---------- car images ----------
def test_every_car_has_an_image_on_the_search_page(client):
    sign_in(client)
    r = client.get("/search")
    # a real photo if one is saved in static/cars, otherwise a drawing, so always 9 pictures
    assert r.data.count(b'class="car-photo"') + r.data.count(b'class="car-art"') == 9


def test_all_nine_seed_cars_have_a_real_photo_saved():
    from pathlib import Path
    import app as app_module
    for name in ("toyota-rav4", "honda-cr-v", "ford-escape", "honda-civic", "toyota-corolla",
                 "hyundai-elantra", "toyota-yaris", "kia-rio", "ford-f-150"):
        assert (Path(app_module.BASE_DIR) / "static" / "cars" / f"{name}.jpg").exists()


def test_photo_is_used_when_saved_and_a_drawing_when_not(client):
    from pathlib import Path
    import app as app_module
    db = db_of(client)
    db.execute("INSERT INTO cars (make,model,car_type,seats,daily_rate) VALUES ('Zed','Photo','Sedan',5,60)")
    db.execute("INSERT INTO cars (make,model,car_type,seats,daily_rate) VALUES ('Zed','Plain','Sedan',5,61)")
    db.commit()
    photo = Path(app_module.BASE_DIR) / "static" / "cars" / "zed-photo.jpg"
    photo.write_bytes(b"\xff\xd8\xff")
    try:
        sign_in(client)
        r = client.get("/search")
        assert b"cars/zed-photo.jpg" in r.data
        assert b"Illustration of a Zed Plain" in r.data and b"Illustration of a Zed Photo" not in r.data
    finally:
        photo.unlink()


# ---------- licence moved to booking ----------
def test_registration_no_longer_asks_for_licence(client):
    r = client.get("/register")
    assert b"licence_no" not in r.data and b"Driver licence number" not in r.data
    assert post(client, "/register", **USER).status_code == 302


def test_first_booking_asks_for_licence_and_rejects_blank(client):
    sign_in(client)
    page = client.get("/reserve/review", query_string={"car_id": 2, "pickup": iso(10), "return": iso(12)})
    assert b"Driver licence number" in page.data
    r = post(client, "/reserve", car_id=2, pickup=iso(10), licence_no="", **{"return": iso(12)})
    assert r.status_code == 200 and b"Enter your driver licence number" in r.data
    assert db_of(client).execute("SELECT COUNT(*) FROM reservations WHERE user_id=2").fetchone()[0] == 0


def test_licence_is_saved_as_hash_with_last4_only(client):
    sign_in(client)
    r = post(client, "/reserve", car_id=2, pickup=iso(10), licence_no="A1234-56789", **{"return": iso(12)})
    assert r.status_code == 302
    lic, h, last4 = db_of(client).execute(
        "SELECT licence_no, licence_hash, licence_last4 FROM users WHERE id=2").fetchone()
    assert lic == "" and last4 == "6789" and h and "A123456789" not in h and "A1234-56789" not in h
    assert h.startswith(("scrypt:", "pbkdf2:"))   # a salted one-way hash
    # the plain licence is nowhere in the database file
    raw = open(client.application.config["DATABASE"], "rb").read()
    assert b"A1234-56789" not in raw and b"A123456789" not in raw


def test_second_booking_does_not_ask_again(client):
    sign_in(client)
    post(client, "/reserve", car_id=2, pickup=iso(10), licence_no="A1234-56789", **{"return": iso(12)})
    page = client.get("/reserve/review", query_string={"car_id": 3, "pickup": iso(20), "return": iso(21)})
    assert b"Driver licence on file" in page.data and b"6789" in page.data
    assert b'name="licence_no"' not in page.data
    r = post(client, "/reserve", car_id=3, pickup=iso(20), **{"return": iso(21)})  # no licence sent
    assert r.status_code == 302


def test_my_data_shows_hash_note_not_the_licence(client):
    sign_in(client)
    post(client, "/reserve", car_id=2, pickup=iso(10), licence_no="A1234-56789", **{"return": iso(12)})
    r = client.get("/account")
    assert b"Stored as a secure hash, ending 6789" in r.data and b"A1234-56789" not in r.data
    assert b"How we protect your privacy" in r.data


def test_old_plain_text_licences_are_hashed_when_the_app_starts(tmp_path):
    path = str(tmp_path / "old.db")
    app = create_app({"TESTING": True, "DATABASE": path})
    db = sqlite3.connect(path)
    db.execute("INSERT INTO users (full_name,email,phone,licence_no,password_hash) "
               "VALUES ('Old User','old@example.com','5195550000','Z9999-88888','x')")
    db.commit(); db.close()
    create_app({"TESTING": True, "DATABASE": path})   # starting again runs the migration
    lic, h, last4 = sqlite3.connect(path).execute(
        "SELECT licence_no, licence_hash, licence_last4 FROM users WHERE email='old@example.com'").fetchone()
    assert lic == "" and h and last4 == "8888"


# ---------- confirmation layout ----------
def test_review_and_confirmation_use_the_centred_two_column_layout(client):
    sign_in(client)
    r = client.get("/reserve/review", query_string={"car_id": 2, "pickup": iso(10), "return": iso(12)})
    assert b'class="confirm"' in r.data and b"confirm-grid" in r.data and b"Honda CR-V" in r.data
    assert b"car-photo" in r.data or b"car-art" in r.data
    loc = post(client, "/reserve", car_id=2, pickup=iso(10), licence_no="A1234-56789",
               **{"return": iso(12)}).headers["Location"]
    page = client.get(loc)
    assert b"confirm-grid" in page.data and (b"car-photo" in page.data or b"car-art" in page.data)
