"""Loads the local settings files. Variables already in the environment always win."""
import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_env_files() -> None:
    # .env.local holds the local development database, .env holds Neon, so .env.local is read first
    load_dotenv(REPO_ROOT / ".env.local")
    if os.environ.get("DATABASE_URL"):
        # The direct URL in .env belongs to the database in .env, not to the one already chosen
        os.environ.setdefault("DATABASE_URL_UNPOOLED", "")
    load_dotenv(REPO_ROOT / ".env")
