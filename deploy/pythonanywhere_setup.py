"""Prepare a PythonAnywhere checkout using its installed virtual environment."""

import argparse
import base64
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

PROJECT = Path(__file__).resolve().parents[1]
HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.([a-z0-9-]+\.)*pythonanywhere\.com")


def prepare(hostname):
    if not HOSTNAME.fullmatch(hostname):
        raise SystemExit("Use the exact PythonAnywhere hostname from the Web tab, without https://.")

    data = Path.home() / ".encryptfs" / hostname
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    database = data / "db.sqlite3"
    env_file = PROJECT / ".env"
    if database.exists() and not env_file.exists():
        raise SystemExit("The database already exists. Restore its original .env before continuing.")
    try:
        fd = os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        existing = dotenv_values(env_file)
        if (
            existing.get("DJANGO_ALLOWED_HOSTS") != hostname
            or existing.get("LOCAL_HTTP") != "0"
            or existing.get("DATABASE_PATH") != str(database)
            or existing.get("TRUST_HTTPS_PROXY", "0") != "0"
        ):
            raise SystemExit(
                "Existing .env belongs to another configuration. Use a clean hosting checkout "
                "or update the existing settings without replacing either secret."
            ) from None
        env_file.chmod(0o600)
    else:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(
                f"DJANGO_SECRET_KEY={secrets.token_hex(32)}\n"
                f"FILE_ENCRYPTION_KEY={base64.b64encode(secrets.token_bytes(32)).decode('ascii')}\n"
                f"DJANGO_ALLOWED_HOSTS={hostname}\n"
                "LOCAL_HTTP=0\n"
                f'DATABASE_PATH="{database}"\n'
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hostname")
    hostname = parser.parse_args().hostname
    prepare(hostname)
    for arguments in (["check"], ["migrate", "--noinput"], ["collectstatic", "--noinput"]):
        subprocess.run([sys.executable, "manage.py", *arguments], cwd=PROJECT, check=True)


if __name__ == "__main__":
    main()
