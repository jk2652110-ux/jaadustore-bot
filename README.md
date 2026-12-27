# JaaduStore Bot

Telegram shop bot — JaaduStore type:
catalog + UPI payment + screenshot/UTR verification + **instant key delivery** + admin panel.

## Features
- 🛍 `/shop` — product catalog with live stock
- 🛒 `/orders` — order status
- 💳 UPI payment → customer sends screenshot or UTR → admin approves with one tap
- 🔑 Keys auto-assigned from stock and delivered instantly on approval
- 📣 `/broadcast`, `/stats`, `/pending`, `/stock`
- 🛠 Admin commands:
  - `/claim` — first user to send this becomes admin (or set `ADMIN_IDS`)
  - `/addproduct Name|Price|Description`
  - `/setprice id|new_price`
  - `/delproduct id`
  - `/addkeys product_id|key1,key2,key3`
  - `/upi newid@upi`

## Run
```bash
cp .env.example .env   # fill BOT_TOKEN etc.
./run.sh
```

## Deploy
Render web service: `pip install -r requirements.txt` then `python3 bot.py`.
A tiny HTTP health server runs on `$PORT` for the platform health check.
