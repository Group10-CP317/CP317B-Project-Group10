# Meridian Car Rental (Group 10, CP317B)

Final version. Stories: UI-1 to UI-7 (customer), ADM-1, ADM-2 (manager access and fleet), REP-1 to REP-3 (reports).
Stack: Python 3 + Flask + SQLite (the database file is created automatically).

## Run
    pip install -r requirements.txt
    python app.py          # then open http://127.0.0.1:5000

Demo manager login: manager@carrental.com / Manager123!
Customers register themselves at /register.

## Test
    python -m pytest -v

## Sprint 2 (in progress)
Stories: UI-3 Reserve Car, UI-4 Cancel Reservation, UI-5 Rental History, UI-7 Personal Data Control.

The `sprint2` branch starts from a shared skeleton (helper functions, styles, navigation and the automated tests) with each story's feature left as a TODO. Each story is implemented on its own branch (`ui-3-reserve`, `ui-4-cancel`, `ui-5-history`, `ui-7-mydata`) and merged into `sprint2` by pull request. The skeleton and tests were written with AI assistance.

## Changes after the final presentation feedback
- **Fleet shown first.** The search page lists every car with a picture, seats and daily price before anything is searched.
- **Search behaviour.** Every filter is optional. No filters shows every car, a type shows that type, and dates show only the cars that are free on those dates. A line above the list says which of these is being shown. Reserve needs dates.
- **Car pictures.** Each car shows a photo from `static/cars/`, named make-model in lowercase, like `toyota-rav4.jpg`. A car with no photo shows a drawing of its body style instead, so a manager can add a car without needing a picture. Photos are for course demonstration only.
- **Driver licence moved to booking.** Registration no longer asks for it. It is asked for on the booking review page, once.
- **Licence privacy.** The licence is stored only as a salted hash (the same scheme as passwords) plus its last 4 characters, which are shown as "ending 6789". The plain number is never saved. Licence numbers saved by older versions are hashed and wiped the first time the app starts. Deleting an account removes the hash too.
- **Privacy explained.** The My Data page has a "How we protect your privacy" section.
- **Confirmation layout.** The review and confirmation pages are centred in two columns with the car picture beside the details.
