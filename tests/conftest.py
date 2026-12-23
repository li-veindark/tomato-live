"""Test settings. Set before the app is imported, so no real secrets are needed."""

import os

os.environ.setdefault("JWT_SECRET", "test-jwt-secret")
os.environ.setdefault("WEBHOOK_SECRET", "whsec_aiopen_r2_test")
