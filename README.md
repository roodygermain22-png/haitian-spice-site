# Haitian Spice — Website

A modern, dynamic e-commerce website for **Haitian Spice**, selling Epis Lakay, Pikliz Lakay, and Chanmchanm Lakay — with a full admin panel for managing products and orders.

## Features

- Sleek, animated storefront (hero, product catalog, product pages)
- Shopping cart + checkout
- **Zelle payment**: displays your Zelle info, order confirmed manually once you receive the payment
- **Card payment**: Stripe Checkout integration (test mode by default)
- Automatic delivery estimate on every order
- Order tracking page for customers (order number + email)
- Status timeline (Pending → Confirmed → Preparing → Out for Delivery → Delivered) with customer email notifications at each step
- Admin dashboard: revenue, order counts, recent orders, notifications
- Admin product management with photo upload
- Admin order management: mark Zelle payments as received, update status, set delivery ETA

## Getting Started

```bash
cd haitian-spice-site
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 app.py
```

Visit `http://localhost:5000`.

**Default admin login:** username `admin`, password `Spice@2026`.
Log in at `/login`, then go to **Admin → Password** immediately and change it.

## Connecting Real Payments (you do this yourself)

For your safety, no payment or bank credentials are entered by anyone but you, directly into Stripe's own dashboard — never through this app's admin panel or in chat with an AI assistant.

### Card payments (Stripe) → money to your bank account
1. Create a free account at [stripe.com](https://stripe.com) for your business.
2. In **Stripe Dashboard → Settings → Bank accounts and scheduling**, connect your business bank account. Stripe automatically pays out card revenue to that account on the schedule you choose.
3. Get your API keys from **Developers → API keys**. Start with the **test** keys to try the flow safely (test card `4242 4242 4242 4242`, any future date/CVC).
4. Put them in your `.env` file:
   ```
   STRIPE_SECRET_KEY=sk_test_...
   STRIPE_PUBLISHABLE_KEY=pk_test_...
   ```
5. When you're ready to accept real money, switch to your **live** keys (`sk_live_...` / `pk_live_...`) after Stripe finishes verifying your business.
6. (Recommended for production) Add a webhook endpoint in Stripe pointing to `https://yourdomain.com/webhook/stripe`, and put its signing secret in `STRIPE_WEBHOOK_SECRET`.

### Zelle payments → money to your bank account
Zelle has no public API — this is normal for how every small business uses it. In **Admin → Settings → Zelle Payment Info**, enter the Zelle email/phone that is *already linked to your bank account at your own bank*. When a customer sends a Zelle payment, it goes directly bank-to-bank; you just confirm receipt in **Admin → Orders → [order] → Mark Zelle Payment as Received**, which notifies the customer automatically.

### Email notifications (optional)
Without SMTP configured, customers still see full order status on the **Track Order** page — email is an extra layer. To enable it, fill in `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` in `.env` (works with Gmail App Passwords, SendGrid, Mailgun, etc.).

### SMS notifications (optional, Twilio)
Customers are always notified of order status through the **Track Order** page and email. SMS is an extra layer, and only sends if fully configured. In your Twilio Console you need:
- Your **Account SID** (`AC...`)
- An **API Key SID + Secret** (`SK...` + its secret, created under Account → API keys & tokens) — recommended over the Auth Token because it can be revoked independently
- A **Twilio phone number** or a **Messaging Service SID** to send from

Put these in `.env` as `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, and `TWILIO_FROM_NUMBER` (or `TWILIO_MESSAGING_SERVICE_SID`). Never paste real keys into a chat, doc, or commit — if one is ever exposed that way, regenerate it in the Twilio Console before using it here.

## Product Photos

The three products currently use custom-designed placeholder jar illustrations (`static/img/products/*.svg`) in the Haitian Spice color palette. Replace them any time with real photos: **Admin → Products → Edit → Photo**, upload a JPG/PNG, and it replaces the placeholder immediately.

## Project Structure

```
haitian-spice-site/
├── app.py                  # Flask app: routes, DB, Stripe, email
├── requirements.txt
├── .env.example
├── haitian_spice.db        # SQLite database (auto-created on first run)
├── templates/
│   ├── base.html, home.html, products.html, product_detail.html
│   ├── cart.html, checkout.html, order_confirmation.html, track_order.html
│   ├── login.html
│   └── admin/               # dashboard, products, orders, settings, password
└── static/
    ├── css/style.css
    ├── js/main.js
    ├── img/products/        # placeholder product art
    └── uploads/products/    # admin-uploaded product photos
```

## Deploying to www.haitianspice.com

This app is deployment-ready (`Procfile` + `gunicorn` included) for Render, Railway, Fly.io, PythonAnywhere, or a VPS. Registering the domain and paying for hosting are things only you can do (they involve your payment method), but here's the path once you've picked a host:

1. **Register the domain** `haitianspice.com` with any registrar (Namecheap, Google Domains successor Squarespace, GoDaddy, etc.) if you haven't already.
2. **Create a host** for the app, e.g. on Render: New → Web Service → connect this repo → Build command `pip install -r requirements.txt` → Start command `gunicorn app:app`.
3. **Set environment variables** on the host's dashboard (Stripe, SMTP, Twilio, and a long random `SECRET_KEY`) — never commit `.env` or type secrets into chat.
4. **Point the domain**: in your registrar's DNS settings, add the CNAME/A record your host gives you for a custom domain, for both `www.haitianspice.com` and `haitianspice.com`.
5. Most hosts (Render, Railway, Fly.io) issue a free HTTPS certificate automatically once the DNS record is verified.

The SQLite database (`haitian_spice.db`) works for a small shop; if you outgrow it, swapping to Postgres later is a schema-only change since all queries go through `get_db()`.
