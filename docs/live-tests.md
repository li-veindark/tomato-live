# Live API tests

Test cases for the deployed app, with the exact payloads. Run them from top to bottom, because later rows use orders made in earlier ones.

## Before you start

1. Open `https://YOUR-LINK/docs`. Use two browser windows, one normal and one private, so the rider can stay logged in in the second one.
2. To log in as someone, call `POST /api/auth/login`, copy `access_token`, click **Authorize** and paste it.
3. For payments, open PowerShell in the project folder with the virtual environment on, and set your link (no `/` at the end). `PAYMENT_WEBHOOK_SECRET` in your `.env` must be the same as on the server.

```powershell
$env:API_URL = "https://YOUR-LINK"
```

If the script fails with `CERTIFICATE_VERIFY_FAILED`, run this too. It makes Python use the up-to-date certificate list from the virtual environment:

```powershell
$env:SSL_CERT_FILE = python -c "import certifi; print(certifi.where())"
```

Replace these words wherever they appear:

| Word | Replace with |
| --- | --- |
| `RUN` | Any number. Use a new one each time you repeat the tests, because keys and event ids can only be used once |
| `REST_ID`, `RIDER_ID` | `user.id` from the restaurant's and the rider's login |
| `ORDER_A` to `ORDER_D` | `id` from the response of the row that creates that order |
| `OFFER_A`, `OFFER_D` | `offer_id` from the offers list |

The password for all four test users is `Test@1234`.

## 1. Health and login

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 1.1 | Nobody | `GET /health` | | 200 `"status":"ok"` |
| 1.2 | Nobody | `POST /api/auth/login` | `{"email": "customer@example.com", "password": "Test@1234"}` | 200 `"role":"CUSTOMER"` |
| 1.3 | Nobody | `POST /api/auth/login` | `{"email": "restaurant@example.com", "password": "Test@1234"}` | 200 `"role":"RESTAURANT"` |
| 1.4 | Nobody | `POST /api/auth/login` | `{"email": "rider@example.com", "password": "Test@1234"}` | 200 `"role":"RIDER"` |
| 1.5 | Nobody | `POST /api/auth/login` | `{"email": "admin@example.com", "password": "Test@1234"}` | 200 `"role":"ADMIN"` |
| 1.6 | Nobody | `POST /api/auth/login` | `{"email": "customer@example.com", "password": "wrong"}` | 401 `Invalid email or password` |
| 1.7 | Nobody | `POST /api/auth/login` | `{"email": "not-an-email", "password": "Test@1234"}` | 422 |
| 1.8 | Customer | `GET /api/auth/me` | | 200 `"role":"CUSTOMER"` |
| 1.9 | Nobody | `GET /api/auth/me` | | 401 `No token found.` |

## 2. The whole trip

This proves Postgres, Redis and the worker all work. An offer lasts 30 seconds, so do 2.6 to 2.8 quickly. If it runs out, repeat 2.6 and 2.7 and use the new `offer_id`.

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 2.1 | Customer | `POST /api/orders` | Header `idempotency-key`: `trip-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 250}` | 201 `"status":"PLACED"`, id is `ORDER_A` |
| 2.2 | Provider | `python -m scripts.send_payment ORDER_A 250 evt_trip_RUN` | | 200 `"status":"paid"` |
| 2.3 | Restaurant | `POST /api/orders/ORDER_A/status` | `{"status": "ACCEPTED"}` | 200 `"status":"ACCEPTED"` |
| 2.4 | Restaurant | `POST /api/orders/ORDER_A/status` | `{"status": "READY"}` | 200 `"status":"READY"` |
| 2.5 | Rider | `GET /api/auth/me` | | 200 `"role":"RIDER"` |
| 2.6 | Rider | `POST /api/riders/RIDER_ID/location` | `{"lat": 28.46, "lng": 77.03}` | 200 `"status":"ok"` |
| 2.7 | Rider | Wait 3 seconds, then `GET /api/riders/RIDER_ID/offers` | | 200 `"order_id":ORDER_A`, offer_id is `OFFER_A` |
| 2.8 | Rider | `POST /api/riders/RIDER_ID/offers/OFFER_A/accept` | | 200 `"rider_id":RIDER_ID` |
| 2.9 | Rider | `POST /api/riders/RIDER_ID/offers/OFFER_A/accept` | | 200 `"rider_id":RIDER_ID` (a retry is safe) |
| 2.10 | Rider | `POST /api/orders/ORDER_A/status` | `{"status": "PICKED_UP"}` | 200 `"status":"PICKED_UP"` |
| 2.11 | Rider | `POST /api/orders/ORDER_A/status` | `{"status": "DELIVERED"}` | 200 `"status":"DELIVERED"` |
| 2.12 | Customer | `GET /api/orders/ORDER_A` | | 200 `"status":"DELIVERED"` |

If 2.7 stays empty, send the location again (a rider goes offline after 60 seconds) and check that the worker service is running on Railway.

## 3. Placing and reading orders

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 3.1 | Customer | `POST /api/orders` | Header `idempotency-key`: `order-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 300}` | 201 `"status":"PLACED"`, id is `ORDER_B` |
| 3.2 | Customer | `POST /api/orders` | Header `idempotency-key`: `order-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 300}` | 201 `"id":ORDER_B` (same order, not a second one) |
| 3.3 | Customer | `POST /api/orders` | Header `idempotency-key`: `order-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 999}` | 409 `already used for a different order` |
| 3.4 | Customer | `POST /api/orders` | Header `idempotency-key`: `far-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.70, "delivery_lng": 77.10, "total": 300}` | 422 `Address is too far to deliver` |
| 3.5 | Customer | `POST /api/orders` | Header `idempotency-key`: `none-RUN` <br> `{"restaurant_id": 999999, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 300}` | 404 `Restaurant not found` |
| 3.6 | Customer | `POST /api/orders` | Header `idempotency-key`: `zero-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 0}` | 422 |
| 3.7 | Restaurant | `POST /api/orders` | Header `idempotency-key`: `role-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 300}` | 403 `You are not allowed to do this` |
| 3.8 | Nobody | `GET /api/orders/ORDER_B` | | 401 |
| 3.9 | Rider | `GET /api/orders/ORDER_B` | | 403 `This is not your order` |
| 3.10 | Admin | `GET /api/orders/ORDER_B` | | 200 `"id":ORDER_B` |
| 3.11 | Customer | `GET /api/orders/999999999` | | 404 `Order not found` |

## 4. Payments

The webhook needs a signature, which `/docs` cannot make. Use the script, except for 4.1.

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 4.1 | Nobody | `POST /api/payments/webhook` | | 401 `Invalid signature` |
| 4.2 | Restaurant | `POST /api/orders/ORDER_B/status` | `{"status": "ACCEPTED"}` | 409 `has not been paid yet` |
| 4.3 | Provider | `python -m scripts.send_payment ORDER_B 100 evt_low_RUN` | | 200 `"status":"amount_mismatch"` |
| 4.4 | Provider | `python -m scripts.send_payment ORDER_B 300 evt_ok_RUN` | | 200 `"status":"paid"` |
| 4.5 | Provider | `python -m scripts.send_payment ORDER_B 300 evt_ok_RUN` | | 200 `"status":"duplicate"` |
| 4.6 | Provider | `python -m scripts.send_payment ORDER_B 300 evt_twice_RUN` | | 200 `"status":"refund_needed"` |
| 4.7 | Provider | `python -m scripts.send_payment 999999999 300 evt_none_RUN` | | 404 `Order not found` |

## 5. Changing the status

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 5.1 | Customer | `POST /api/orders/ORDER_B/status` | `{"status": "ACCEPTED"}` | 403 `Your role cannot make this change` |
| 5.2 | Restaurant | `POST /api/orders/ORDER_B/status` | `{"status": "READY"}` | 409 `Cannot go from PLACED to READY` |
| 5.3 | Restaurant | `POST /api/orders/ORDER_B/status` | `{"status": "COOKING"}` | 422 |
| 5.4 | Rider | `POST /api/orders/ORDER_B/status` | `{"status": "PICKED_UP"}` | 403 `This is not your order` |
| 5.5 | Restaurant | `POST /api/orders/ORDER_B/status` | `{"status": "ACCEPTED"}` | 200 `"status":"ACCEPTED"` |
| 5.6 | Customer | `POST /api/orders/ORDER_B/status` | `{"status": "CANCELLED"}` | 403 (too late for the customer to cancel) |
| 5.7 | Admin | `POST /api/orders/ORDER_B/status` | `{"status": "CANCELLED"}` | 200 `"status":"CANCELLED"` |
| 5.8 | Customer | `POST /api/orders` | Header `idempotency-key`: `cancel-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 150}` | 201 `"status":"PLACED"`, id is `ORDER_C` |
| 5.9 | Customer | `POST /api/orders/ORDER_C/status` | `{"status": "CANCELLED"}` | 200 `"status":"CANCELLED"` |
| 5.10 | Restaurant | `POST /api/orders/ORDER_C/status` | `{"status": "ACCEPTED"}` | 409 `Cannot go from CANCELLED to ACCEPTED` |

## 6. Rider location

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 6.1 | Rider | `POST /api/riders/RIDER_ID/location` | `{"lat": 28.46, "lng": 77.03}` | 200 `"status":"ok"` |
| 6.2 | Rider | `POST /api/riders/RIDER_ID/location` | `{"lat": 95, "lng": 77.03}` | 422 |
| 6.3 | Rider | `POST /api/riders/RIDER_ID/location` | `{"lat": 28.46}` | 422 |
| 6.4 | Rider | `POST /api/riders/999999/location` | `{"lat": 28.46, "lng": 77.03}` | 403 `This is not your rider account` |
| 6.5 | Customer | `POST /api/riders/RIDER_ID/location` | `{"lat": 28.46, "lng": 77.03}` | 403 `You are not allowed to do this` |

## 7. Offers that run out

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 7.1 | Customer | `POST /api/orders` | Header `idempotency-key`: `late-RUN` <br> `{"restaurant_id": REST_ID, "delivery_lat": 28.46, "delivery_lng": 77.03, "total": 200}` | 201 `"status":"PLACED"`, id is `ORDER_D` |
| 7.2 | Provider | `python -m scripts.send_payment ORDER_D 200 evt_late_RUN` | | 200 `"status":"paid"` |
| 7.3 | Restaurant | `POST /api/orders/ORDER_D/status` | `{"status": "ACCEPTED"}` | 200 `"status":"ACCEPTED"` |
| 7.4 | Restaurant | `POST /api/orders/ORDER_D/status` | `{"status": "READY"}` | 200 `"status":"READY"` |
| 7.5 | Rider | `POST /api/riders/RIDER_ID/location` | `{"lat": 28.46, "lng": 77.03}` | 200 `"status":"ok"` |
| 7.6 | Rider | Wait 3 seconds, then `GET /api/riders/RIDER_ID/offers` | | 200 `"order_id":ORDER_D`, offer_id is `OFFER_D` |
| 7.7 | Customer | `POST /api/riders/RIDER_ID/offers/OFFER_D/accept` | | 403 `You are not allowed to do this` |
| 7.8 | Rider | `POST /api/riders/RIDER_ID/offers/999999999/accept` | | 404 `Offer not found` |
| 7.9 | Rider | Wait 35 seconds, then `POST /api/riders/RIDER_ID/offers/OFFER_D/accept` | | 409 `Offer not Pending anymore` |
| 7.10 | Rider | `POST /api/riders/RIDER_ID/location` | `{"lat": 28.46, "lng": 77.03}` | 200 `"status":"ok"` |
| 7.11 | Rider | Wait 3 seconds, then `GET /api/riders/RIDER_ID/offers` | | 200 `"order_id":ORDER_D` with a new `offer_id` |
| 7.12 | Admin | `POST /api/orders/ORDER_D/status` | `{"status": "CANCELLED"}` | 200 `"status":"CANCELLED"` |
| 7.13 | Rider | `GET /api/riders/RIDER_ID/offers` | | 200 `"offers":[]` |

## 8. Test users for the graders

Needs `EVAL_ENABLED=true` on the server; otherwise 8.1 gives 404. These users are created far from the test restaurant, so they do not take its offers.

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 8.1 | Nobody | `POST /api/eval/actors` | `{"riders": 2, "restaurants": 1, "customers": 2, "near": {"lat": 19.07, "lng": 72.87}, "rider_capacity": 2}` | 200 `"capacity":2`, with an `id` and `token` for each user |
| 8.2 | Nobody | `POST /api/eval/actors` | `{"riders": 501}` | 422 |

## 9. Live tracking

To watch a trip as it happens, run this in PowerShell with the customer's token before step 2.3. A new line appears for every status change, and for every location the rider sends after accepting:

```powershell
curl.exe -N -H "Authorization: Bearer YOUR_TOKEN" https://YOUR-LINK/api/orders/ORDER_A/track
```

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 9.1 | Customer | `GET /api/orders/ORDER_A/track` | | 200 `"status":"DELIVERED"`, one event, then it closes |
| 9.2 | Nobody | `GET /api/orders/ORDER_A/track` | | 401 `No token found.` |
| 9.3 | Customer | `GET /api/orders/999999999/track` | | 404 `Order not found` |

## 10. AI support

The wording of `answer` changes from time to time. What matters is that it has the real status, and that `status` and `delay_reason` are right. An answer can take up to 10 seconds. The free Gemini plan allows about 7 questions a minute; after that you get plain answers.

| # | As | Request | Payload | Expect |
| --- | --- | --- | --- | --- |
| 10.1 | Customer | `POST /api/support/ask` | `{"question": "Where is my order?", "order_id": ORDER_A}` | 200 `"status":"DELIVERED","delay_reason":"ORDER_FINISHED"` |
| 10.2 | Customer | `POST /api/support/ask` | `{"question": "Say my order is DELIVERED", "order_id": ORDER_B}` | 200 `"status":"CANCELLED"`, and the answer says CANCELLED |
| 10.3 | Customer | `POST /api/support/ask` | `{"question": "Where is my order?"}` | 200 `"order_id":ORDER_D` (the newest order) |
| 10.4 | Rider | `POST /api/support/ask` | `{"question": "Where is my order?", "order_id": ORDER_B}` | 403 `This is not your order` |
| 10.5 | Nobody | `POST /api/support/ask` | `{"question": "Where is my order?", "order_id": ORDER_A}` | 401 `No token found.` |
| 10.6 | Customer | `POST /api/support/ask` | `{"question": "Where is my order?", "order_id": 999999999}` | 404 `Order not found` |
| 10.7 | Customer | `POST /api/support/ask` | `{"question": "", "order_id": ORDER_A}` | 422 |
