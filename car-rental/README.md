README
 · MD
Meridian Car Rental (Group 10, CP317B)

Final version of our car rental system for CP317-B Software Engineering, Fall 2026, Wilfrid Laurier University. Python 3 + Flask + SQLite. All 12 backlog stories are done, and 97 automated tests pass.

Team: Muzzammil Khan (Product Owner), Maruf Mohammed Hossain (Developer), Hamza Waseem (Group Leader), Mobeen Akhtar (Scrum Master), Maninder Dhillon (Developer)

Features

Customers

UI-1 Create account, UI-6 login and logout (3 failed logins lock the account for 5 minutes, sessions end after 15 minutes idle)
UI-2 Browse the whole fleet with pictures and prices, then optionally filter by car type and/or dates
UI-3 Reserve a car (review page, then confirmation). Double bookings are blocked
UI-4 Cancel a booking, UI-5 rental history (upcoming, past, cancelled)
UI-7 View and delete personal data, with a privacy explanation

Managers

ADM-2 Manager pages are only open to manager accounts
ADM-1 Add, edit and remove cars (a car with live bookings cannot be removed)
REP-1 Daily rentals, REP-2 car usage report, REP-3 customer preferences (no names)
Run

Needs Python 3.

pip install -r requirements.txt
python app.py          # then open http://127.0.0.1:5000

The database file (carrental.db) is created on first start with the demo manager and nine cars. Delete the file to reset.

Test accounts
Role	Email	Password
Manager (seeded)	manager@carrental.com	Manager123!
Customer	register at /register	your own (8+ characters)

The driver licence is asked for on the booking review page, not at registration. Any 5 to 20 letters or numbers work for testing.

Test
python -m pytest -v

97 tests: test_app.py (27, Sprint 1), test_sprint2.py (27), test_sprint3.py (27), test_final.py (16, final refinements). Each test uses a temporary database.

Project layout
app.py            routes, access checks, database helpers
schema.sql        tables: users, cars, reservations
templates/        Jinja pages (base.html, search, reserve, manager pages...)
static/           style.css, logo, fonts, cars/ (car photos)
tests/            pytest suites
screenshots/      screenshots from earlier sprints
Car pictures

Each car shows a photo from static/cars/, named make-model in lowercase (for example toyota-rav4.jpg). A car with no photo shows a drawing of its body style, so a manager can add a car without a picture. Photos are for course demonstration only.

Privacy and security
Passwords and driver licence numbers are stored only as salted hashes. For a licence we also keep the last 4 characters (shown as "ending 6789"). Licences saved by older versions are hashed and wiped on first start.
Managers see names and phone numbers on bookings, never passwords or licence numbers. Preference reports are aggregated.
Customers can see everything stored about them and delete their account (password required), which also removes the licence hash.
Forms carry a CSRF token, queries are parameterised, and sessions expire after 15 minutes idle.
For a real deployment set the SECRET_KEY environment variable and use HTTPS.
Changes after the final presentation feedback
Fleet shown first. The search page lists every car with a picture, seats and daily price before anything is searched.
Search behaviour. Every filter is optional. No filters shows every car, a type shows that type, and dates show only the cars that are free on those dates. A line above the list says which of these is being shown. Reserve needs dates.
Car pictures. See above.
Driver licence moved to booking. Registration no longer asks for it. It is asked for once, on the booking review page.
Licence privacy. Hashed plus last 4 only. The plain number is never saved.
Privacy explained. The My Data page has a "How we protect your privacy" section.
Confirmation layout. The review and confirmation pages are centred in two columns with the car picture beside the details.
Known limitations
A booking total uses the car's current rate, so changing a rate changes old totals.
A removed car cannot be restored, and removing asks for no confirmation.
Reports are on screen only and are not paged.
No payment and no email confirmations.
Development history

Sprint 1: UI-1, UI-2, UI-6, ADM-2. Sprint 2: UI-3, UI-4, UI-5, UI-7. Sprint 3: ADM-1, REP-1, REP-2, REP-3. Final: feedback changes above.

Sprint 2 setup: the sprint2 branch started from a shared skeleton (helper functions, styles, navigation and the automated tests) with each story's feature left as a TODO. Each story was implemented on its own branch (ui-3-reserve, ui-4-cancel, ui-5-history, ui-7-mydata) and merged into sprint2 by pull request.
