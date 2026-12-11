# BookShare – Full-stack community book platform

A beginner-friendly full-stack project built with **Python Flask + SQLite + HTML/CSS/JavaScript**.

## Features
- User registration, login and logout (passwords are hashed).
- Dashboard and community book statistics.
- Add donated books to the library.
- Search books by title, author or description and filter by category.
- Borrow requests: owners can approve/reject; borrowers can mark approved books as returned.
- Wishlist.
- Notifications for borrow request updates.
- Admin panel for viewing members and removing listings.
- Light/dark theme toggle; selected theme persists in the browser.
- Responsive layout for desktop and mobile.

## Requirements
- Python 3.9 or newer
- Internet connection on first load for Google Fonts and Font Awesome CDN icons (the core app works without them, but icons/fonts may be unavailable).

## Run on Windows
1. Extract the ZIP file.
2. Open the extracted `bookshare_fullstack` folder in VS Code.
3. Open Terminal in that folder.
4. Create a virtual environment (recommended):
   ```bash
   py -m venv venv
   venv\Scripts\activate
   ```
5. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
6. Start the application:
   ```bash
   python app.py
   ```
7. Open `http://127.0.0.1:5000` in your browser.

## Run on macOS / Linux
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```
Then open `http://127.0.0.1:5000`.

## Demo admin account
- Email: `library@bookshare.local`
- Password: `library123`

The demo account is created automatically when the database is initialized for the first time. Sign in with it to access the Admin panel. It also owns the sample books.

## Database
The SQLite database `bookshare.db` is created automatically on first run. It stores users, books, borrow requests, wishlists and notifications. To reset the demo database, stop the server and delete `bookshare.db`; it will be recreated the next time you run the app.

## Important notes before real deployment
This is a functional academic/demo project, not a production-hardened service. Before deploying publicly:
- Set a long, random `SECRET_KEY` environment variable.
- Change or remove the seeded demo admin password.
- Run with `debug=False` behind a production WSGI server (for example, Waitress or Gunicorn).
- Add CSRF protection, email verification/password reset, rate limiting, audit logging and stronger admin account provisioning.
- Define a safe handover process for physical books. The app records requests; it does not arrange delivery or verify physical returns.
- Borrow requests are approved by the book owner. Only one active request per borrower/book is prevented; consider adding a reservation/locking workflow for multiple simultaneous requests.
- The exchange workflow supports proposals and owner acceptance/decline. Physical handover still needs to be arranged by the two members.

## Email notifications (Gmail example)

1. Install dependencies using `pip install -r requirements.txt`.
2. Copy `.env.example` to a new file named `.env` in the project root.
3. In your Google Account, enable 2-Step Verification and create an App Password for mail.
4. Put the generated app password in `SMTP_PASSWORD` in `.env`. Set `SMTP_USER` and `SMTP_FROM` to your sending Gmail address. Do not use your normal Google password.
5. Keep `.env` private. Never upload it to GitHub or share it.
6. Restart the app using `python app.py`.

When the book owner approves a borrow request, BookShare emails the borrower the book title, author, issue date and due date. The issue date is the approval date and the default loan period is 14 days. When the borrower marks the book returned, the owner receives a return notification email.

If SMTP is not configured or the mail server rejects the message, the borrowing workflow still completes and the in-app notification is saved. Check the terminal log for SMTP errors. This demo sends email synchronously; a production deployment should use a background task queue and a transactional email provider.
