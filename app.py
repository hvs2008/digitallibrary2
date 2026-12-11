import os, sqlite3, smtplib
from dotenv import load_dotenv
from functools import wraps
from datetime import datetime, timedelta
from email.message import EmailMessage
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, abort
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
DATABASE = os.path.join(BASE_DIR, "bookshare.db")
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()

def init_db():
    conn = sqlite3.connect(DATABASE)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL,
      role TEXT NOT NULL DEFAULT 'user',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS books (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      title TEXT NOT NULL,
      author TEXT NOT NULL,
      category TEXT NOT NULL,
      condition TEXT NOT NULL,
      description TEXT DEFAULT '',
      owner_id INTEGER NOT NULL REFERENCES users(id),
      status TEXT NOT NULL DEFAULT 'available',
      exchange_available INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS borrow_requests (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      book_id INTEGER NOT NULL REFERENCES books(id),
      borrower_id INTEGER NOT NULL REFERENCES users(id),
      status TEXT NOT NULL DEFAULT 'pending',
      requested_at TEXT NOT NULL,
      issue_date TEXT,
      due_date TEXT,
      returned_at TEXT
    );
    CREATE TABLE IF NOT EXISTS wishlists (
      user_id INTEGER NOT NULL REFERENCES users(id),
      book_id INTEGER NOT NULL REFERENCES books(id),
      PRIMARY KEY(user_id, book_id)
    );
    CREATE TABLE IF NOT EXISTS exchange_requests (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      offered_book_id INTEGER NOT NULL REFERENCES books(id),
      requested_book_id INTEGER NOT NULL REFERENCES books(id),
      requester_id INTEGER NOT NULL REFERENCES users(id),
      status TEXT NOT NULL DEFAULT 'pending',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS notifications (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id INTEGER NOT NULL REFERENCES users(id),
      message TEXT NOT NULL,
      is_read INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL
    );
    """)
    # Keep databases from earlier versions compatible with the new email/issue-date feature.
    borrow_columns = {row[1] for row in conn.execute("PRAGMA table_info(borrow_requests)").fetchall()}
    if "issue_date" not in borrow_columns:
        conn.execute("ALTER TABLE borrow_requests ADD COLUMN issue_date TEXT")
    book_columns = {row[1] for row in conn.execute("PRAGMA table_info(books)").fetchall()}
    if "exchange_available" not in book_columns:
        conn.execute("ALTER TABLE books ADD COLUMN exchange_available INTEGER NOT NULL DEFAULT 0")

    count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    if count == 0:
        # Seed demo books; a demo account is created below for their ownership.
        demo_email = "library@bookshare.local"
        row = conn.execute("SELECT id FROM users WHERE email=?", (demo_email,)).fetchone()
        if row:
            owner_id = row[0]
        else:
            cur = conn.execute("INSERT INTO users(name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                ("Community Library", demo_email, generate_password_hash("library123"), "admin", datetime.now().isoformat(timespec="minutes")))
            owner_id = cur.lastrowid
        samples = [
          ("The Alchemist","Paulo Coelho","Fiction","Good","A journey about following your dreams."),
          ("Atomic Habits","James Clear","Self-help","Like new","Small habits can lead to remarkable results."),
          ("A Brief History of Time","Stephen Hawking","Science","Good","An introduction to cosmology."),
          ("The Psychology of Money","Morgan Housel","Finance","Like new","Timeless lessons on wealth and behaviour."),
          ("Ikigai","Héctor García","Self-help","Good","Discovering purpose and everyday meaning."),
          ("Clean Code","Robert C. Martin","Technology","Good","A practical guide to writing maintainable code."),
          ("Wings of Fire","A. P. J. Abdul Kalam","Biography","Readable","The inspiring autobiography of Dr. Kalam."),
          ("The Little Prince","Antoine de Saint-Exupéry","Children","Like new","A classic story for readers of all ages.")
        ]
        for item in samples:
            conn.execute("""INSERT INTO books(title,author,category,condition,description,owner_id,status,created_at)
                            VALUES(?,?,?,?,?,?,?,?)""", (*item[:5], owner_id, "available", datetime.now().isoformat(timespec="minutes")))
    conn.commit()
    conn.close()

def current_user():
    if "user_id" not in session:
        return None
    return db().execute("SELECT id,name,email,role FROM users WHERE id=?", (session["user_id"],)).fetchone()

@app.context_processor
def inject_globals():
    user = current_user()
    unread = 0
    if user:
        unread = db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (user["id"],)).fetchone()[0]
    return {"current_user": user, "unread_notifications": unread}

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not current_user():
            flash("Please sign in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped

def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user or user["role"] != "admin":
            abort(403)
        return fn(*args, **kwargs)
    return wrapped

def send_email(to_address, subject, body):
    """Send an email using SMTP environment settings. Returns False if not configured or failed."""
    host = os.environ.get("SMTP_HOST")
    username = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("SMTP_FROM") or username
    if not all([host, username, password, sender, to_address]):
        app.logger.info("Email not sent: SMTP settings are incomplete.")
        return False
    try:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = sender
        message["To"] = to_address
        message.set_content(body)
        port = int(os.environ.get("SMTP_PORT", "587"))
        if os.environ.get("SMTP_USE_SSL", "false").lower() == "true":
            with smtplib.SMTP_SSL(host, port, timeout=20) as server:
                server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.ehlo()
                if os.environ.get("SMTP_USE_TLS", "true").lower() == "true":
                    server.starttls()
                    server.ehlo()
                server.login(username, password)
                server.send_message(message)
        return True
    except Exception:
        app.logger.exception("Unable to send BookShare email.")
        return False

def notify(user_id, message):
    db().execute("INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)",
                 (user_id, message, datetime.now().isoformat(timespec="minutes")))
    db().commit()

@app.route("/")
def index():
    if not current_user():
        return redirect(url_for("login"))
    conn = db()
    stats = {
      "available": conn.execute("SELECT COUNT(*) FROM books WHERE status='available'").fetchone()[0],
      "donated": conn.execute("SELECT COUNT(*) FROM books").fetchone()[0],
      "members": conn.execute("SELECT COUNT(*) FROM users WHERE role='user'").fetchone()[0],
      "borrowed": conn.execute("SELECT COUNT(*) FROM borrow_requests WHERE status='approved'").fetchone()[0]
    }
    books = conn.execute("""SELECT b.*,u.name AS owner_name FROM books b JOIN users u ON b.owner_id=u.id
                            WHERE b.status='available' ORDER BY b.created_at DESC LIMIT 4""").fetchall()
    my_requests = conn.execute("""SELECT r.*,b.title,b.author FROM borrow_requests r JOIN books b ON b.id=r.book_id
                                  WHERE r.borrower_id=? ORDER BY r.requested_at DESC LIMIT 5""", (current_user()["id"],)).fetchall()
    saved={r["book_id"] for r in conn.execute("SELECT book_id FROM wishlists WHERE user_id=?",(current_user()["id"],))}
    return render_template("dashboard.html", stats=stats, books=books, my_requests=my_requests, saved=saved)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name","").strip()
        email = request.form.get("email","").strip().lower()
        password = request.form.get("password","")
        if not name or not email or len(password) < 8:
            flash("Enter your name, a valid email and a password of at least 8 characters.", "danger")
        else:
            try:
                cur = db().execute("INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
                    (name,email,generate_password_hash(password),datetime.now().isoformat(timespec="minutes")))
                db().commit()
                session.clear()
                session["user_id"] = cur.lastrowid
                session.permanent = True
                flash("Welcome to BookShare! Your account is ready.", "success")
                return redirect(url_for("index"))
            except sqlite3.IntegrityError:
                flash("That email is already registered. Please sign in.", "warning")
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        email=request.form.get("email","").strip().lower()
        password=request.form.get("password","")
        user=db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"],password):
            session.clear()
            session["user_id"]=user["id"]
            session.permanent=True
            return redirect(request.args.get("next") or url_for("index"))
        flash("Incorrect email or password.", "danger")
    return render_template("auth.html", mode="login")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))

@app.route("/books")
@login_required
def books():
    q=request.args.get("q","").strip()
    category=request.args.get("category","")
    sql="""SELECT b.*,u.name AS owner_name FROM books b JOIN users u ON u.id=b.owner_id
           WHERE b.status='available' AND (b.title LIKE ? OR b.author LIKE ? OR b.description LIKE ?)"""
    params=[f"%{q}%",f"%{q}%",f"%{q}%"]
    if category:
        sql+=" AND b.category=?"; params.append(category)
    sql+=" ORDER BY b.created_at DESC"
    rows=db().execute(sql,params).fetchall()
    categories=[r["category"] for r in db().execute("SELECT DISTINCT category FROM books ORDER BY category")]
    saved={r["book_id"] for r in db().execute("SELECT book_id FROM wishlists WHERE user_id=?",(current_user()["id"],))}
    return render_template("books.html", books=rows, q=q, category=category, categories=categories, saved=saved)

@app.route("/donate", methods=["GET","POST"])
@login_required
def donate():
    if request.method=="POST":
        title=request.form.get("title","").strip()
        author=request.form.get("author","").strip()
        category=request.form.get("category","Other")
        condition=request.form.get("condition","Good")
        description=request.form.get("description","").strip()
        exchange_available = 1 if request.form.get("exchange_available") == "on" else 0
        if not title or not author:
            flash("Book title and author are required.","danger")
        else:
            db().execute("""INSERT INTO books(title,author,category,condition,description,owner_id,status,exchange_available,created_at)
                            VALUES(?,?,?,?,?,?,?,?,?)""",
                         (title,author,category,condition,description,current_user()["id"],"available",exchange_available,datetime.now().isoformat(timespec="minutes")))
            db().commit()
            flash("Thank you! Your book has been added to the community library.","success")
            return redirect(url_for("books"))
    return render_template("donate.html")

@app.route("/borrow/<int:book_id>", methods=["POST"])
@login_required
def borrow(book_id):
    conn=db(); user=current_user()
    book=conn.execute("SELECT * FROM books WHERE id=?",(book_id,)).fetchone()
    if not book or book["status"]!="available":
        flash("This book is no longer available.","warning")
    elif book["owner_id"]==user["id"]:
        flash("You cannot borrow your own donated book.","warning")
    else:
        existing=conn.execute("SELECT id FROM borrow_requests WHERE book_id=? AND borrower_id=? AND status IN ('pending','approved')",(book_id,user["id"])).fetchone()
        if existing:
            flash("You already have an active request for this book.","info")
        else:
            conn.execute("INSERT INTO borrow_requests(book_id,borrower_id,status,requested_at) VALUES(?,?,?,?)",
                         (book_id,user["id"],"pending",datetime.now().isoformat(timespec="minutes")))
            conn.commit()
            notify(book["owner_id"], f'{user["name"]} requested to borrow "{book["title"]}".')
            flash("Borrow request sent to the book owner.","success")
    return redirect(request.referrer or url_for("books"))

@app.route("/requests")
@login_required
def requests_page():
    user=current_user()
    incoming=db().execute("""SELECT r.*,b.title,b.author,u.name AS borrower_name FROM borrow_requests r
      JOIN books b ON b.id=r.book_id JOIN users u ON u.id=r.borrower_id
      WHERE b.owner_id=? ORDER BY r.requested_at DESC""",(user["id"],)).fetchall()
    outgoing=db().execute("""SELECT r.*,b.title,b.author,u.name AS owner_name FROM borrow_requests r
      JOIN books b ON b.id=r.book_id JOIN users u ON u.id=b.owner_id
      WHERE r.borrower_id=? ORDER BY r.requested_at DESC""",(user["id"],)).fetchall()
    return render_template("requests.html", incoming=incoming, outgoing=outgoing)

@app.route("/request/<int:req_id>/<action>", methods=["POST"])
@login_required
def update_request(req_id,action):
    if action not in ("approve","reject","return"): abort(400)
    conn=db(); user=current_user()
    req=conn.execute("""SELECT r.*,b.owner_id,b.title,b.id AS book_id FROM borrow_requests r
                        JOIN books b ON b.id=r.book_id WHERE r.id=?""",(req_id,)).fetchone()
    if not req: abort(404)
    if action in ("approve","reject"):
        if req["owner_id"]!=user["id"] or req["status"]!="pending": abort(403)
        status="approved" if action=="approve" else "rejected"
        issue_date = datetime.now().date()
        due_date = issue_date + timedelta(days=14) if action=="approve" else None
        conn.execute("UPDATE borrow_requests SET status=?,issue_date=?,due_date=? WHERE id=?",
                     (status, issue_date.isoformat() if action=="approve" else None,
                      due_date.isoformat() if due_date else None, req_id))
        if action=="approve":
            conn.execute("UPDATE books SET status='borrowed' WHERE id=?",(req["book_id"],))
        conn.commit()
        notify(req["borrower_id"],f'Your request for "{req["title"]}" was {status}.')
        if action=="approve":
            borrower = conn.execute("SELECT name,email FROM users WHERE id=?",(req["borrower_id"],)).fetchone()
            if borrower:
                email_body = (
                    f"Hello {borrower['name']},\n\n"
                    "Good news! Your BookShare borrowing request has been approved.\n\n"
                    f"Book: {req['title']}\n"
                    f"Date of issue: {issue_date.strftime('%d %B %Y')}\n"
                    f"Due date: {due_date.strftime('%d %B %Y')}\n\n"
                    "Please return the book by the due date and use BookShare to mark it as returned. "
                    "Please coordinate the physical handover directly with the book owner.\n\n"
                    "Happy reading!\nBookShare Community Library"
                )
                sent = send_email(borrower["email"], f'BookShare: "{req["title"]}" issued successfully', email_body)
                flash(f"Request approved. {'Email notification sent.' if sent else 'In-app notification created; email is not configured or could not be sent.'}", "success")
            else:
                flash("Request approved.", "success")
        else:
            flash("Request rejected.", "success")
    else:
        if req["borrower_id"]!=user["id"] or req["status"]!="approved": abort(403)
        conn.execute("UPDATE borrow_requests SET status='returned',returned_at=? WHERE id=?",
                     (datetime.now().isoformat(timespec="minutes"),req_id))
        conn.execute("UPDATE books SET status='available' WHERE id=?",(req["book_id"],))
        conn.commit()
        notify(req["owner_id"],f'"{req["title"]}" has been marked as returned.')
        owner = conn.execute("SELECT name,email FROM users WHERE id=?",(req["owner_id"],)).fetchone()
        borrower = conn.execute("SELECT name FROM users WHERE id=?",(req["borrower_id"],)).fetchone()
        if owner:
            return_body = (
                f"Hello {owner['name']},\n\n"
                f"{borrower['name'] if borrower else 'The borrower'} has marked the following book as returned in BookShare.\n\n"
                f"Book: {req['title']}\n"
                f"Returned on: {datetime.now().strftime('%d %B %Y')}\n\n"
                "Please coordinate and confirm the physical handover directly.\n\nBookShare Community Library"
            )
            sent = send_email(owner["email"], f'BookShare: "{req["title"]}" marked as returned', return_body)
            flash(f"Return recorded. {'Owner email notification sent.' if sent else 'In-app notification created; owner email is not configured or could not be sent.'}", "success")
        else:
            flash("Return recorded. Thank you!","success")
    return redirect(url_for("requests_page"))

@app.route("/wishlist/<int:book_id>",methods=["POST"])
@login_required
def wishlist_toggle(book_id):
    conn=db(); uid=current_user()["id"]
    exists=conn.execute("SELECT 1 FROM wishlists WHERE user_id=? AND book_id=?",(uid,book_id)).fetchone()
    if exists: conn.execute("DELETE FROM wishlists WHERE user_id=? AND book_id=?",(uid,book_id))
    else: conn.execute("INSERT OR IGNORE INTO wishlists(user_id,book_id) VALUES(?,?)",(uid,book_id))
    conn.commit()
    return redirect(request.referrer or url_for("books"))

@app.route("/wishlist")
@login_required
def wishlist_page():
    rows=db().execute("""SELECT b.*,u.name AS owner_name FROM wishlists w JOIN books b ON b.id=w.book_id
                         JOIN users u ON u.id=b.owner_id WHERE w.user_id=? ORDER BY b.title""",(current_user()["id"],)).fetchall()
    return render_template("books.html",books=rows,q="",category="",categories=[],saved={r["id"] for r in rows},wishlist_page=True)

@app.route("/exchange")
@login_required
def exchange_page():
    conn=db(); uid=current_user()["id"]
    offered=conn.execute("""SELECT b.*,u.name AS owner_name FROM books b JOIN users u ON u.id=b.owner_id
                            WHERE b.status='available' AND b.exchange_available=1 AND b.owner_id!=?
                            ORDER BY b.created_at DESC""",(uid,)).fetchall()
    my_books=conn.execute("""SELECT * FROM books WHERE owner_id=? AND status='available' AND exchange_available=1""",(uid,)).fetchall()
    incoming=conn.execute("""SELECT x.*, ob.title AS offered_title, rb.title AS requested_title, u.name AS requester_name
        FROM exchange_requests x JOIN books ob ON ob.id=x.offered_book_id
        JOIN books rb ON rb.id=x.requested_book_id JOIN users u ON u.id=x.requester_id
        WHERE rb.owner_id=? ORDER BY x.created_at DESC""",(uid,)).fetchall()
    outgoing=conn.execute("""SELECT x.*, ob.title AS offered_title, rb.title AS requested_title
        FROM exchange_requests x JOIN books ob ON ob.id=x.offered_book_id
        JOIN books rb ON rb.id=x.requested_book_id WHERE x.requester_id=? ORDER BY x.created_at DESC""",(uid,)).fetchall()
    return render_template("exchange.html", offered=offered, my_books=my_books, incoming=incoming, outgoing=outgoing)

@app.route("/exchange/request/<int:book_id>", methods=["POST"])
@login_required
def create_exchange_request(book_id):
    conn=db(); uid=current_user()["id"]
    requested=conn.execute("SELECT * FROM books WHERE id=? AND status='available' AND exchange_available=1",(book_id,)).fetchone()
    offered_id=request.form.get("offered_book_id",type=int)
    offered=conn.execute("SELECT * FROM books WHERE id=? AND owner_id=? AND status='available' AND exchange_available=1",(offered_id,uid)).fetchone()
    if not requested or requested["owner_id"]==uid or not offered or offered["id"]==book_id:
        flash("Choose one of your available exchange books and a valid community listing.","warning")
    else:
        conn.execute("INSERT INTO exchange_requests(offered_book_id,requested_book_id,requester_id,status,created_at) VALUES(?,?,?,?,?)",
                     (offered_id,book_id,uid,"pending",datetime.now().isoformat(timespec="minutes")))
        conn.commit()
        notify(requested["owner_id"],f'{current_user()["name"]} proposed exchanging a book for "{requested["title"]}".')
        flash("Exchange proposal sent to the book owner.","success")
    return redirect(url_for("exchange_page"))

@app.route("/exchange/<int:req_id>/<action>", methods=["POST"])
@login_required
def update_exchange(req_id,action):
    if action not in ("approve","reject"): abort(400)
    conn=db(); uid=current_user()["id"]
    req=conn.execute("""SELECT x.*, rb.owner_id AS target_owner, rb.title AS requested_title, ob.title AS offered_title
        FROM exchange_requests x JOIN books rb ON rb.id=x.requested_book_id
        JOIN books ob ON ob.id=x.offered_book_id WHERE x.id=?""",(req_id,)).fetchone()
    if not req: abort(404)
    if req["target_owner"]!=uid or req["status"]!="pending": abort(403)
    status="approved" if action=="approve" else "rejected"
    conn.execute("UPDATE exchange_requests SET status=? WHERE id=?",(status,req_id))
    if action=="approve":
        conn.execute("UPDATE books SET status='exchanged',exchange_available=0 WHERE id IN (?,?)",(req["offered_book_id"],req["requested_book_id"]))
    conn.commit()
    notify(req["requester_id"],f'Your exchange proposal for "{req["requested_title"]}" was {status}.')
    flash(f"Exchange proposal {status}.","success")
    return redirect(url_for("exchange_page"))

@app.route("/notifications")
@login_required
def notifications():
    conn=db(); uid=current_user()["id"]
    rows=conn.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC",(uid,)).fetchall()
    conn.execute("UPDATE notifications SET is_read=1 WHERE user_id=?",(uid,)); conn.commit()
    return render_template("notifications.html", notifications=rows)

@app.route("/admin")
@login_required
@admin_required
def admin():
    conn=db()
    users=conn.execute("SELECT id,name,email,role,created_at FROM users ORDER BY created_at DESC").fetchall()
    books=conn.execute("SELECT b.*,u.name AS owner_name FROM books b JOIN users u ON u.id=b.owner_id ORDER BY b.created_at DESC").fetchall()
    return render_template("admin.html",users=users,books=books)

@app.route("/admin/book/<int:book_id>/remove",methods=["POST"])
@login_required
@admin_required
def admin_remove_book(book_id):
    conn=db()
    conn.execute("UPDATE books SET status='removed' WHERE id=?",(book_id,))
    conn.commit()
    flash("Book listing removed.","success")
    return redirect(url_for("admin"))

@app.errorhandler(403)
def forbidden(error):
    return render_template("error.html",code=403,message="You do not have permission to access this page."),403
@app.errorhandler(404)
def not_found(error):
    return render_template("error.html",code=404,message="The page or item could not be found."),404

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
