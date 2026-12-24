"""Test settings. Set before the app is imported, so no real secrets are needed."""

import os

# At least 32 bytes, or PyJWT warns (InsecureKeyLengthWarning, RFC 7518 3.2).
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-at-least-32-bytes-long")
os.environ.setdefault("WEBHOOK_SECRET", "whsec_aiopen_r2_test")
