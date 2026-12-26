"""Pretends to be the payment provider, for testing on your laptop.

Usage: python -m scripts.send_payment <order_id> <amount> [event_id]
"""

import hashlib
import hmac
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
import os
from app.config import get_settings

URL = os.environ.get("API_URL", "http://localhost:8000") + "/api/payments/webhook"

if len(sys.argv) < 3:
    sys.exit(__doc__)

order_id, amount = int(sys.argv[1]), float(sys.argv[2])
event_id = sys.argv[3] if len(sys.argv) > 3 else f"evt_{uuid.uuid4().hex[:12]}"

body = json.dumps(
    {
        "id": event_id,
        "type": "payment.succeeded",
        "data": {"order_id": order_id, "amount": amount},
    }
).encode()
t = str(int(time.time()))
secret = get_settings().payment_webhook_secret.encode()
v1 = hmac.new(secret, t.encode() + b"." + body, hashlib.sha256).hexdigest()

request = urllib.request.Request(
    URL,
    data=body,
    headers={"Content-Type": "application/json", "X-Signature": f"t={t},v1={v1}"},
)
print("event id:", event_id)
try:
    with urllib.request.urlopen(request) as response:
        print(response.status, response.read().decode())
except urllib.error.HTTPError as error:
    print(error.code, error.read().decode())
