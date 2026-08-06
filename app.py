import os

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(_APP_DIR)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(_APP_DIR, '.env'))
except ImportError:
    pass

import sqlite3
import hashlib
import secrets
import smtplib
from email.mime.text import MIMEText
from datetime import datetime, timedelta
from functools import wraps

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, g, jsonify
)
from werkzeug.utils import secure_filename

try:
    import stripe
except ImportError:
    stripe = None

try:
    from twilio.rest import Client as TwilioClient
except ImportError:
    TwilioClient = None

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
app.config['UPLOAD_FOLDER'] = os.path.join(_APP_DIR, 'static', 'uploads', 'products')
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024

ALLOWED_IMAGE_EXT = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'}
DB_PATH = os.path.join(_APP_DIR, 'haitian_spice.db')

STATUS_FLOW = ['pending', 'confirmed', 'preparing', 'out_for_delivery', 'delivered']
STATUS_LABELS = {
    'pending': 'Order received',
    'confirmed': 'Payment confirmed',
    'preparing': 'Preparing your order',
    'out_for_delivery': 'Out for delivery',
    'delivered': 'Delivered',
    'cancelled': 'Cancelled',
}

if stripe:
    stripe.api_key = os.environ.get('STRIPE_SECRET_KEY', '')
STRIPE_PUBLISHABLE_KEY = os.environ.get('STRIPE_PUBLISHABLE_KEY', '')
STRIPE_WEBHOOK_SECRET = os.environ.get('STRIPE_WEBHOOK_SECRET', '')


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop('db', None)
    if db:
        db.close()


def hash_password(password):
    salt = secrets.token_hex(16)
    hashed = hashlib.sha256((salt + password).encode()).hexdigest()
    return f"{salt}:{hashed}"


def check_password(stored, password):
    salt, hashed = stored.split(':')
    return hashlib.sha256((salt + password).encode()).hexdigest() == hashed


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        is_admin INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        slug TEXT UNIQUE NOT NULL,
        tagline TEXT DEFAULT '',
        description TEXT DEFAULT '',
        price_cents INTEGER NOT NULL,
        image_filename TEXT DEFAULT '',
        is_active INTEGER DEFAULT 1,
        sort_order INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_number TEXT UNIQUE NOT NULL,
        customer_name TEXT NOT NULL,
        customer_email TEXT NOT NULL,
        customer_phone TEXT DEFAULT '',
        customer_address TEXT DEFAULT '',
        payment_method TEXT NOT NULL,
        payment_status TEXT NOT NULL DEFAULT 'pending',
        stripe_session_id TEXT DEFAULT '',
        subtotal_cents INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        estimated_delivery_date TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        product_id INTEGER,
        product_name TEXT NOT NULL,
        unit_price_cents INTEGER NOT NULL,
        quantity INTEGER NOT NULL,
        FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS order_status_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        status TEXT NOT NULL,
        note TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS admin_notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER,
        message TEXT NOT NULL,
        is_read INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS site_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )''')

    admin = db.execute('SELECT id FROM users WHERE username = ?', ('admin',)).fetchone()
    if not admin:
        db.execute(
            'INSERT INTO users (username, email, password, is_admin) VALUES (?, ?, ?, 1)',
            ('admin', 'admin@haitianspice.com', hash_password('Spice@2026'))
        )

    defaults = {
        'business_name': 'Haitian Spice',
        'tagline': 'Authentic Haitian flavors, made lakay-style.',
        'about_text': "Haitian Spice brings the bold, authentic flavors of Haiti straight to your kitchen. Every jar of Epis Lakay, Pikliz Lakay, and Chanmchanm Lakay is made with love, tradition, and the real taste of home.",
        'phone': '',
        'email': 'contact@haitianspice.com',
        'address': '',
        'instagram': '',
        'facebook': '',
        'zelle_email': '',
        'zelle_phone': '',
        'zelle_name': 'Haitian Spice',
        'currency_symbol': '$',
        'delivery_days': '3-5',
        'notify_admin_email': '',
    }
    for k, v in defaults.items():
        existing = db.execute('SELECT key FROM site_settings WHERE key = ?', (k,)).fetchone()
        if not existing:
            db.execute('INSERT INTO site_settings (key, value) VALUES (?, ?)', (k, v))

    seed_products = [
        (
            'Epis Lakay', 'epis-lakay',
            'The all-purpose Haitian seasoning blend',
            "Our signature epis is a fresh blend of peppers, herbs, and aromatics — the base of every great Haitian dish. Marinate meats, season rice and beans, or stir into sauces for instant lakay flavor.",
            899, 'img/products/epis-lakay.svg', 1,
        ),
        (
            'Pikliz Lakay', 'pikliz-lakay',
            'Spicy pickled cabbage & scotch bonnet relish',
            "Crunchy cabbage, carrots, and fiery scotch bonnet peppers pickled to perfection. The classic Haitian condiment that adds a spicy kick to griot, fried plantains, and everything in between.",
            999, 'img/products/pikliz-lakay.svg', 1,
        ),
        (
            'Chanmchanm Lakay', 'chanmchanm-lakay',
            'Bold Haitian hot sauce',
            "A fiery, tangy hot sauce built on scotch bonnet peppers and island spices. A few drops of Chanmchanm Lakay wake up any plate.",
            799, 'img/products/chanmchanm-lakay.svg', 1,
        ),
    ]
    for i, (name, slug, tagline, desc, price, img, active) in enumerate(seed_products):
        existing = db.execute('SELECT id FROM products WHERE slug = ?', (slug,)).fetchone()
        if not existing:
            db.execute(
                'INSERT INTO products (name, slug, tagline, description, price_cents, image_filename, is_active, sort_order) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (name, slug, tagline, desc, price, img, active, i)
            )

    db.commit()
    db.close()


def get_setting(key, default=''):
    db = get_db()
    row = db.execute('SELECT value FROM site_settings WHERE key = ?', (key,)).fetchone()
    return row['value'] if row else default


def get_all_settings():
    db = get_db()
    return {row['key']: row['value'] for row in db.execute('SELECT * FROM site_settings').fetchall()}


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session or not session.get('is_admin'):
            flash('Please log in to access the admin area.', 'warning')
            return redirect(url_for('login', next=request.path))
        return f(*args, **kwargs)
    return decorated


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_IMAGE_EXT


# ---------------------------------------------------------------------------
# Cart helpers (session-based)
# ---------------------------------------------------------------------------

def get_cart():
    return session.get('cart', {})


def save_cart(cart):
    session['cart'] = cart
    session.modified = True


def cart_details():
    db = get_db()
    cart = get_cart()
    items = []
    subtotal = 0
    for product_id, qty in cart.items():
        product = db.execute('SELECT * FROM products WHERE id = ?', (product_id,)).fetchone()
        if not product:
            continue
        line_total = product['price_cents'] * qty
        subtotal += line_total
        items.append({
            'product': product,
            'quantity': qty,
            'line_total_cents': line_total,
        })
    return items, subtotal


def format_price(cents):
    symbol = get_setting('currency_symbol', '$')
    return f"{symbol}{cents / 100:.2f}"


app.jinja_env.filters['price'] = format_price


@app.context_processor
def inject_globals():
    settings = get_all_settings()
    cart_count = sum(get_cart().values())
    return {
        'site': settings,
        'cart_count': cart_count,
        'status_labels': STATUS_LABELS,
    }


# ---------------------------------------------------------------------------
# Notifications (in-site + best-effort email)
# ---------------------------------------------------------------------------

def send_email(to_email, subject, body):
    host = os.environ.get('SMTP_HOST')
    if not host or not to_email:
        return False
    try:
        port = int(os.environ.get('SMTP_PORT', '587'))
        user = os.environ.get('SMTP_USER', '')
        password = os.environ.get('SMTP_PASSWORD', '')
        sender = os.environ.get('SMTP_FROM', user or 'no-reply@haitianspice.com')
        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['From'] = sender
        msg['To'] = to_email
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.starttls()
            if user:
                server.login(user, password)
            server.sendmail(sender, [to_email], msg.as_string())
        return True
    except Exception as exc:
        app.logger.warning(f"Email send failed: {exc}")
        return False


def send_sms(to_phone, body):
    """Best-effort SMS via Twilio. No-ops silently if not configured so the
    site tracking page + email remain the source of truth either way."""
    account_sid = os.environ.get('TWILIO_ACCOUNT_SID')
    from_number = os.environ.get('TWILIO_FROM_NUMBER')
    messaging_service_sid = os.environ.get('TWILIO_MESSAGING_SERVICE_SID')
    api_key_sid = os.environ.get('TWILIO_API_KEY_SID')
    api_key_secret = os.environ.get('TWILIO_API_KEY_SECRET')
    auth_token = os.environ.get('TWILIO_AUTH_TOKEN')

    if not TwilioClient or not to_phone or not account_sid:
        return False
    if not (from_number or messaging_service_sid):
        return False

    try:
        if api_key_sid and api_key_secret:
            client = TwilioClient(api_key_sid, api_key_secret, account_sid)
        elif auth_token:
            client = TwilioClient(account_sid, auth_token)
        else:
            return False

        kwargs = {'to': to_phone, 'body': body}
        if messaging_service_sid:
            kwargs['messaging_service_sid'] = messaging_service_sid
        else:
            kwargs['from_'] = from_number
        client.messages.create(**kwargs)
        return True
    except Exception as exc:
        app.logger.warning(f"SMS send failed: {exc}")
        return False


def notify_admin(order_id, message):
    db = get_db()
    db.execute('INSERT INTO admin_notifications (order_id, message) VALUES (?, ?)', (order_id, message))
    db.commit()
    admin_email = get_setting('notify_admin_email')
    if admin_email:
        send_email(admin_email, f"Haitian Spice — {message}", message)


def add_status_history(order_id, status, note=''):
    db = get_db()
    db.execute('INSERT INTO order_status_history (order_id, status, note) VALUES (?, ?, ?)',
               (order_id, status, note))
    db.execute('UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?', (status, order_id))
    db.commit()


def notify_customer_status(order, status):
    label = STATUS_LABELS.get(status, status)
    subject = f"Your Haitian Spice order {order['order_number']} — {label}"
    body = (
        f"Hi {order['customer_name']},\n\n"
        f"Your order {order['order_number']} is now: {label}.\n"
    )
    if order['estimated_delivery_date']:
        body += f"Estimated delivery: {order['estimated_delivery_date']}\n"
    body += (
        f"\nTrack your order any time at: {url_for('track_order', _external=True)}\n\n"
        f"Thank you for choosing Haitian Spice!"
    )
    send_email(order['customer_email'], subject, body)

    sms_body = f"Haitian Spice: order {order['order_number']} is now {label}."
    if order['estimated_delivery_date']:
        sms_body += f" Est. delivery: {order['estimated_delivery_date']}."
    sms_body += f" Track: {url_for('track_order', _external=True)}"
    send_sms(order['customer_phone'], sms_body)


def generate_order_number():
    return 'HS-' + secrets.token_hex(5).upper()


def compute_estimated_delivery():
    days_range = get_setting('delivery_days', '3-5')
    try:
        max_days = int(days_range.split('-')[-1].strip())
    except (ValueError, IndexError):
        max_days = 5
    eta = datetime.utcnow() + timedelta(days=max_days)
    return eta.strftime('%B %d, %Y')


# ---------------------------------------------------------------------------
# Public routes
# ---------------------------------------------------------------------------

@app.route('/')
def home():
    db = get_db()
    products = db.execute(
        'SELECT * FROM products WHERE is_active = 1 ORDER BY sort_order ASC'
    ).fetchall()
    return render_template('home.html', products=products)


@app.route('/products')
def products_page():
    db = get_db()
    products = db.execute(
        'SELECT * FROM products WHERE is_active = 1 ORDER BY sort_order ASC'
    ).fetchall()
    return render_template('products.html', products=products)


@app.route('/product/<slug>')
def product_detail(slug):
    db = get_db()
    product = db.execute('SELECT * FROM products WHERE slug = ? AND is_active = 1', (slug,)).fetchone()
    if not product:
        flash('Product not found.', 'danger')
        return redirect(url_for('products_page'))
    return render_template('product_detail.html', product=product)


@app.route('/cart/add/<int:product_id>', methods=['POST'])
def cart_add(product_id):
    db = get_db()
    product = db.execute('SELECT * FROM products WHERE id = ? AND is_active = 1', (product_id,)).fetchone()
    if not product:
        flash('Product not found.', 'danger')
        return redirect(url_for('products_page'))
    qty = max(1, int(request.form.get('quantity', 1)))
    cart = get_cart()
    key = str(product_id)
    cart[key] = cart.get(key, 0) + qty
    save_cart(cart)
    flash(f'{product["name"]} added to your cart.', 'success')
    return redirect(request.referrer or url_for('products_page'))


@app.route('/cart/update/<int:product_id>', methods=['POST'])
def cart_update(product_id):
    cart = get_cart()
    key = str(product_id)
    qty = int(request.form.get('quantity', 1))
    if qty <= 0:
        cart.pop(key, None)
    else:
        cart[key] = qty
    save_cart(cart)
    return redirect(url_for('view_cart'))


@app.route('/cart/remove/<int:product_id>', methods=['POST'])
def cart_remove(product_id):
    cart = get_cart()
    cart.pop(str(product_id), None)
    save_cart(cart)
    flash('Item removed from cart.', 'success')
    return redirect(url_for('view_cart'))


@app.route('/cart')
def view_cart():
    items, subtotal = cart_details()
    return render_template('cart.html', items=items, subtotal=subtotal)


@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    items, subtotal = cart_details()
    if not items:
        flash('Your cart is empty.', 'warning')
        return redirect(url_for('products_page'))

    if request.method == 'POST':
        name = request.form.get('customer_name', '').strip()
        email = request.form.get('customer_email', '').strip()
        phone = request.form.get('customer_phone', '').strip()
        address = request.form.get('customer_address', '').strip()
        payment_method = request.form.get('payment_method', 'zelle')

        if not name or not email or not address:
            flash('Please fill in your name, email, and delivery address.', 'danger')
            return render_template('checkout.html', items=items, subtotal=subtotal)

        db = get_db()
        order_number = generate_order_number()
        estimated_delivery = compute_estimated_delivery()
        cur = db.execute(
            'INSERT INTO orders (order_number, customer_name, customer_email, customer_phone, '
            'customer_address, payment_method, payment_status, subtotal_cents, status, estimated_delivery_date) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (order_number, name, email, phone, address, payment_method, 'pending',
             subtotal, 'pending', estimated_delivery)
        )
        order_id = cur.lastrowid
        for item in items:
            db.execute(
                'INSERT INTO order_items (order_id, product_id, product_name, unit_price_cents, quantity) '
                'VALUES (?, ?, ?, ?, ?)',
                (order_id, item['product']['id'], item['product']['name'],
                 item['product']['price_cents'], item['quantity'])
            )
        db.commit()
        add_status_history(order_id, 'pending', 'Order placed by customer.')
        notify_admin(order_id, f"New order {order_number} received ({format_price(subtotal)}, {payment_method}).")

        if payment_method == 'card':
            if not stripe or not stripe.api_key:
                flash('Card payments are not configured yet. Please choose Zelle instead, or contact us directly.', 'danger')
                return render_template('checkout.html', items=items, subtotal=subtotal)
            try:
                line_items = [{
                    'price_data': {
                        'currency': 'usd',
                        'product_data': {'name': item['product']['name']},
                        'unit_amount': item['product']['price_cents'],
                    },
                    'quantity': item['quantity'],
                } for item in items]
                checkout_session = stripe.checkout.Session.create(
                    payment_method_types=['card'],
                    line_items=line_items,
                    mode='payment',
                    customer_email=email,
                    success_url=url_for('checkout_success', order_number=order_number, _external=True)
                    + '?session_id={CHECKOUT_SESSION_ID}',
                    cancel_url=url_for('checkout_cancel', order_number=order_number, _external=True),
                    metadata={'order_number': order_number, 'order_id': str(order_id)},
                )
                db.execute('UPDATE orders SET stripe_session_id = ? WHERE id = ?', (checkout_session.id, order_id))
                db.commit()
                return redirect(checkout_session.url, code=303)
            except Exception as exc:
                app.logger.error(f"Stripe error: {exc}")
                flash('We could not start the card payment. Please try Zelle or try again shortly.', 'danger')
                return render_template('checkout.html', items=items, subtotal=subtotal)

        # Zelle: clear cart, show instructions on confirmation page
        save_cart({})
        return redirect(url_for('order_confirmation', order_number=order_number))

    return render_template('checkout.html', items=items, subtotal=subtotal,
                            stripe_enabled=bool(stripe and stripe.api_key),
                            stripe_publishable_key=STRIPE_PUBLISHABLE_KEY)


@app.route('/checkout/success/<order_number>')
def checkout_success(order_number):
    db = get_db()
    order = db.execute('SELECT * FROM orders WHERE order_number = ?', (order_number,)).fetchone()
    if not order:
        flash('Order not found.', 'danger')
        return redirect(url_for('products_page'))

    session_id = request.args.get('session_id')
    if stripe and stripe.api_key and session_id and order['payment_status'] != 'paid':
        try:
            checkout_session = stripe.checkout.Session.retrieve(session_id)
            if checkout_session.payment_status == 'paid':
                db.execute("UPDATE orders SET payment_status = 'paid' WHERE id = ?", (order['id'],))
                db.commit()
                add_status_history(order['id'], 'confirmed', 'Card payment confirmed via Stripe.')
                order = db.execute('SELECT * FROM orders WHERE id = ?', (order['id'],)).fetchone()
                notify_customer_status(order, 'confirmed')
                notify_admin(order['id'], f"Payment confirmed for order {order['order_number']} ({format_price(order['subtotal_cents'])}).")
        except Exception as exc:
            app.logger.error(f"Stripe verify error: {exc}")

    save_cart({})
    return redirect(url_for('order_confirmation', order_number=order_number))


@app.route('/checkout/cancel/<order_number>')
def checkout_cancel(order_number):
    flash('Card payment was cancelled. You can try again or choose Zelle.', 'warning')
    return redirect(url_for('checkout'))


@app.route('/order/<order_number>/confirmation')
def order_confirmation(order_number):
    db = get_db()
    order = db.execute('SELECT * FROM orders WHERE order_number = ?', (order_number,)).fetchone()
    if not order:
        flash('Order not found.', 'danger')
        return redirect(url_for('products_page'))
    items = db.execute('SELECT * FROM order_items WHERE order_id = ?', (order['id'],)).fetchall()
    return render_template('order_confirmation.html', order=order, items=items)


@app.route('/track', methods=['GET', 'POST'])
def track_order():
    order = None
    items = []
    history = []
    if request.method == 'POST':
        order_number = request.form.get('order_number', '').strip().upper()
        email = request.form.get('email', '').strip().lower()
        db = get_db()
        order = db.execute(
            'SELECT * FROM orders WHERE order_number = ? AND LOWER(customer_email) = ?',
            (order_number, email)
        ).fetchone()
        if not order:
            flash("We couldn't find an order with that number and email.", 'danger')
        else:
            items = db.execute('SELECT * FROM order_items WHERE order_id = ?', (order['id'],)).fetchall()
            history = db.execute(
                'SELECT * FROM order_status_history WHERE order_id = ? ORDER BY created_at ASC',
                (order['id'],)
            ).fetchall()
    return render_template('track_order.html', order=order, items=items, history=history)


# ---------------------------------------------------------------------------
# Stripe webhook (optional, best-effort)
# ---------------------------------------------------------------------------

@app.route('/webhook/stripe', methods=['POST'])
def stripe_webhook():
    if not stripe or not stripe.api_key:
        return jsonify({'error': 'stripe not configured'}), 400
    payload = request.data
    sig_header = request.headers.get('Stripe-Signature', '')
    try:
        if STRIPE_WEBHOOK_SECRET:
            event = stripe.Webhook.construct_event(payload, sig_header, STRIPE_WEBHOOK_SECRET)
        else:
            event = stripe.Event.construct_from(request.get_json(force=True), stripe.api_key)
    except Exception as exc:
        app.logger.warning(f"Webhook error: {exc}")
        return jsonify({'error': 'invalid payload'}), 400

    if event['type'] == 'checkout.session.completed':
        obj = event['data']['object']
        order_number = obj.get('metadata', {}).get('order_number')
        if order_number:
            db = get_db()
            order = db.execute('SELECT * FROM orders WHERE order_number = ?', (order_number,)).fetchone()
            if order and order['payment_status'] != 'paid':
                db.execute("UPDATE orders SET payment_status = 'paid' WHERE id = ?", (order['id'],))
                db.commit()
                add_status_history(order['id'], 'confirmed', 'Card payment confirmed via Stripe webhook.')
                order = db.execute('SELECT * FROM orders WHERE id = ?', (order['id'],)).fetchone()
                notify_customer_status(order, 'confirmed')
                notify_admin(order['id'], f"Payment confirmed for order {order['order_number']}.")
    return jsonify({'received': True})


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        if user and check_password(user['password'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['is_admin'] = bool(user['is_admin'])
            flash('Welcome back!', 'success')
            next_url = request.args.get('next')
            return redirect(next_url or url_for('admin_dashboard'))
        flash('Incorrect username or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'success')
    return redirect(url_for('home'))


# ---------------------------------------------------------------------------
# Admin routes
# ---------------------------------------------------------------------------

@app.route('/admin')
@admin_required
def admin_dashboard():
    db = get_db()
    revenue = db.execute(
        "SELECT COALESCE(SUM(subtotal_cents), 0) as total FROM orders WHERE payment_status = 'paid'"
    ).fetchone()['total']
    stats = {
        'revenue_cents': revenue,
        'total_orders': db.execute('SELECT COUNT(*) as c FROM orders').fetchone()['c'],
        'pending_orders': db.execute("SELECT COUNT(*) as c FROM orders WHERE status = 'pending'").fetchone()['c'],
        'preparing_orders': db.execute("SELECT COUNT(*) as c FROM orders WHERE status IN ('confirmed','preparing')").fetchone()['c'],
        'out_for_delivery': db.execute("SELECT COUNT(*) as c FROM orders WHERE status = 'out_for_delivery'").fetchone()['c'],
        'delivered_orders': db.execute("SELECT COUNT(*) as c FROM orders WHERE status = 'delivered'").fetchone()['c'],
        'products': db.execute('SELECT COUNT(*) as c FROM products').fetchone()['c'],
    }
    recent_orders = db.execute('SELECT * FROM orders ORDER BY created_at DESC LIMIT 8').fetchall()
    notifications = db.execute(
        'SELECT * FROM admin_notifications ORDER BY created_at DESC LIMIT 10'
    ).fetchall()
    return render_template('admin/dashboard.html', stats=stats, recent_orders=recent_orders,
                            notifications=notifications, active_page='dashboard')


@app.route('/admin/notifications/read/<int:notif_id>', methods=['POST'])
@admin_required
def admin_mark_notification_read(notif_id):
    db = get_db()
    db.execute('UPDATE admin_notifications SET is_read = 1 WHERE id = ?', (notif_id,))
    db.commit()
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/products')
@admin_required
def admin_products():
    db = get_db()
    products = db.execute('SELECT * FROM products ORDER BY sort_order ASC').fetchall()
    return render_template('admin/products.html', products=products, active_page='products')


@app.route('/admin/products/new', methods=['GET', 'POST'])
@admin_required
def admin_product_new():
    if request.method == 'POST':
        return _save_product(None)
    return render_template('admin/product_form.html', product=None, active_page='products')


@app.route('/admin/products/<int:product_id>/edit', methods=['GET', 'POST'])
@admin_required
def admin_product_edit(product_id):
    db = get_db()
    product = db.execute('SELECT * FROM products WHERE id = ?', (product_id,)).fetchone()
    if not product:
        flash('Product not found.', 'danger')
        return redirect(url_for('admin_products'))
    if request.method == 'POST':
        return _save_product(product_id)
    return render_template('admin/product_form.html', product=product, active_page='products')


def _save_product(product_id):
    db = get_db()
    name = request.form.get('name', '').strip()
    tagline = request.form.get('tagline', '').strip()
    description = request.form.get('description', '').strip()
    price = request.form.get('price', '0').strip()
    is_active = 1 if request.form.get('is_active') else 0

    if not name or not price:
        flash('Name and price are required.', 'danger')
        return redirect(request.referrer)

    try:
        price_cents = int(round(float(price) * 100))
    except ValueError:
        flash('Invalid price.', 'danger')
        return redirect(request.referrer)

    slug = secure_filename(name.lower().replace(' ', '-'))

    image_filename = None
    file = request.files.get('image')
    if file and file.filename:
        if allowed_file(file.filename):
            ext = file.filename.rsplit('.', 1)[1].lower()
            unique_name = f"{slug}-{secrets.token_hex(4)}.{ext}"
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], unique_name))
            image_filename = f"uploads/products/{unique_name}"
        else:
            flash('Unsupported image format. Use PNG, JPG, GIF, WEBP, or SVG.', 'danger')

    if product_id:
        if image_filename:
            db.execute(
                'UPDATE products SET name=?, slug=?, tagline=?, description=?, price_cents=?, '
                'image_filename=?, is_active=? WHERE id=?',
                (name, slug, tagline, description, price_cents, image_filename, is_active, product_id)
            )
        else:
            db.execute(
                'UPDATE products SET name=?, slug=?, tagline=?, description=?, price_cents=?, is_active=? WHERE id=?',
                (name, slug, tagline, description, price_cents, is_active, product_id)
            )
        db.commit()
        flash('Product updated.', 'success')
    else:
        db.execute(
            'INSERT INTO products (name, slug, tagline, description, price_cents, image_filename, is_active, sort_order) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM products))',
            (name, slug, tagline, description, price_cents, image_filename or '', is_active)
        )
        db.commit()
        flash('Product created.', 'success')
    return redirect(url_for('admin_products'))


@app.route('/admin/products/<int:product_id>/delete', methods=['POST'])
@admin_required
def admin_product_delete(product_id):
    db = get_db()
    db.execute('DELETE FROM products WHERE id = ?', (product_id,))
    db.commit()
    flash('Product deleted.', 'success')
    return redirect(url_for('admin_products'))


@app.route('/admin/orders')
@admin_required
def admin_orders():
    db = get_db()
    status_filter = request.args.get('status', 'all')
    if status_filter != 'all':
        orders = db.execute(
            'SELECT * FROM orders WHERE status = ? ORDER BY created_at DESC', (status_filter,)
        ).fetchall()
    else:
        orders = db.execute('SELECT * FROM orders ORDER BY created_at DESC').fetchall()
    return render_template('admin/orders.html', orders=orders, status_filter=status_filter, active_page='orders')


@app.route('/admin/orders/<int:order_id>')
@admin_required
def admin_order_detail(order_id):
    db = get_db()
    order = db.execute('SELECT * FROM orders WHERE id = ?', (order_id,)).fetchone()
    if not order:
        flash('Order not found.', 'danger')
        return redirect(url_for('admin_orders'))
    items = db.execute('SELECT * FROM order_items WHERE order_id = ?', (order_id,)).fetchall()
    history = db.execute(
        'SELECT * FROM order_status_history WHERE order_id = ? ORDER BY created_at ASC', (order_id,)
    ).fetchall()
    return render_template('admin/order_detail.html', order=order, items=items, history=history,
                            status_flow=STATUS_FLOW, active_page='orders')


@app.route('/admin/orders/<int:order_id>/status', methods=['POST'])
@admin_required
def admin_order_update_status(order_id):
    db = get_db()
    order = db.execute('SELECT * FROM orders WHERE id = ?', (order_id,)).fetchone()
    if not order:
        flash('Order not found.', 'danger')
        return redirect(url_for('admin_orders'))
    new_status = request.form.get('status')
    note = request.form.get('note', '').strip()
    eta = request.form.get('estimated_delivery_date', '').strip()
    if eta:
        db.execute('UPDATE orders SET estimated_delivery_date = ? WHERE id = ?', (eta, order_id))
        db.commit()
    if new_status and new_status in STATUS_LABELS:
        add_status_history(order_id, new_status, note)
        order = db.execute('SELECT * FROM orders WHERE id = ?', (order_id,)).fetchone()
        notify_customer_status(order, new_status)
        flash(f'Order marked as "{STATUS_LABELS[new_status]}" and customer notified.', 'success')
    return redirect(url_for('admin_order_detail', order_id=order_id))


@app.route('/admin/orders/<int:order_id>/mark-paid', methods=['POST'])
@admin_required
def admin_order_mark_paid(order_id):
    db = get_db()
    order = db.execute('SELECT * FROM orders WHERE id = ?', (order_id,)).fetchone()
    if not order:
        flash('Order not found.', 'danger')
        return redirect(url_for('admin_orders'))
    db.execute("UPDATE orders SET payment_status = 'paid' WHERE id = ?", (order_id,))
    db.commit()
    add_status_history(order_id, 'confirmed', 'Zelle payment confirmed by admin.')
    order = db.execute('SELECT * FROM orders WHERE id = ?', (order_id,)).fetchone()
    notify_customer_status(order, 'confirmed')
    flash('Payment marked as received. Customer notified.', 'success')
    return redirect(url_for('admin_order_detail', order_id=order_id))


@app.route('/admin/settings', methods=['GET', 'POST'])
@admin_required
def admin_settings():
    db = get_db()
    if request.method == 'POST':
        fields = ['business_name', 'tagline', 'about_text', 'phone', 'email', 'address',
                   'instagram', 'facebook', 'zelle_email', 'zelle_phone', 'zelle_name',
                   'currency_symbol', 'delivery_days', 'notify_admin_email']
        for field in fields:
            val = request.form.get(field, '').strip()
            db.execute('INSERT OR REPLACE INTO site_settings (key, value) VALUES (?, ?)', (field, val))
        db.commit()
        flash('Settings updated.', 'success')
    settings = get_all_settings()
    return render_template('admin/settings.html', settings=settings,
                            stripe_configured=bool(stripe and stripe.api_key),
                            smtp_configured=bool(os.environ.get('SMTP_HOST')),
                            sms_configured=bool(TwilioClient and os.environ.get('TWILIO_ACCOUNT_SID')),
                            active_page='settings')


@app.route('/admin/change-password', methods=['GET', 'POST'])
@admin_required
def admin_change_password():
    if request.method == 'POST':
        current = request.form.get('current_password', '')
        new = request.form.get('new_password', '')
        confirm = request.form.get('confirm_password', '')
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
        if not user or not check_password(user['password'], current):
            flash('Current password is incorrect.', 'danger')
        elif len(new) < 8:
            flash('New password must be at least 8 characters.', 'danger')
        elif new != confirm:
            flash('New passwords do not match.', 'danger')
        else:
            db.execute('UPDATE users SET password = ? WHERE id = ?', (hash_password(new), user['id']))
            db.commit()
            flash('Password updated successfully.', 'success')
            return redirect(url_for('admin_dashboard'))
    return render_template('admin/change_password.html', active_page='password')


init_db()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(debug=True, port=port)
