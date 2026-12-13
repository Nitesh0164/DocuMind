"""Shared test setup. pytest loads this file before any test module."""

import os

# app.worker reads settings on import, so this must be set first. Real environment
# variables beat the .env file, so tests never use the developer's own address.
os.environ["REDIS_URL"] = "redis://redis.test:6379/0"
