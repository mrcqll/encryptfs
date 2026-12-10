# encryptfs

Encryptfs is a Django application for private file storage and time-limited sharing. It encrypts file contents before storage and records owner-visible file activity. See the [project proposal](docs/README.md) for user and misuser stories and the [milestone notes](docs/milestone-2.md) for verification and submission materials.

## Run locally with Docker

With Docker and Compose running, clone or open this repository on `milestone-2`. Run these commands in a POSIX shell (macOS, Linux, or WSL) with Python 3 available. Create `.env` once per installation. Keep both secrets stable across restarts.

```sh
git clone --branch milestone-2 https://github.com/mrcqll/encryptfs.git
cd encryptfs
cp -n .env.example .env
python3 - <<'PY'
import base64
import secrets
from pathlib import Path

path = Path(".env")
path.chmod(0o600)
text = path.read_text()
text = text.replace("DJANGO_SECRET_KEY=replace-me", "DJANGO_SECRET_KEY=" + secrets.token_hex(32))
text = text.replace("FILE_ENCRYPTION_KEY=replace-me",
                    "FILE_ENCRYPTION_KEY=" + base64.b64encode(secrets.token_bytes(32)).decode())
path.write_text(text)
PY
docker compose up --build
```

Open http://127.0.0.1:9000/register/ and register a synthetic reviewer account such as `reviewer@example.test` with your own generated password. Register a second account in a separate browser profile for isolation checks. Create a test file with `printf 'Synthetic reviewer file\n' > /tmp/encryptfs-demo.txt`. No shared credentials or seed data are required. Open the full share link in a signed-out browser window with JavaScript enabled and click **Download shared file**.

If port 9000 is in use, run `ENCRYPTFS_PORT=19002 docker compose up --build` and use port 19002 in the browser. Compose applies migrations and collects static assets before starting Gunicorn. The named `app_data` volume stores `/data/db.sqlite3`, including encrypted file objects, share digests, and activity. `docker compose down` keeps this volume.

## Run locally with Python

After preparing `.env` using the commands above, use Python 3.11 or 3.12.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput
gunicorn --bind 127.0.0.1:9000 --workers 1 config.wsgi:application
```

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

## Configuration and hosting

| Variable | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY` | Dedicated random signing secret of at least 50 characters. The setup command generates 64 hex characters. |
| `FILE_ENCRYPTION_KEY` | Separate base64-encoded random 32-byte AES key. The setup command generates it independently. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames. Set the exact public host when deploying. |
| `LOCAL_HTTP` | Set to `1` for loopback development. Omit it or set it to `0` on a host. Debug is always disabled. |
| `MAX_UPLOAD_BYTES` | Defaults to 10,485,760 bytes. Supported range is 1 byte through 100 MiB. |
| `DATABASE_PATH` | SQLite path. Set it on a private persistent mount for hosted use. |
| `STATIC_ROOT` | Collected static assets, served by WhiteNoise. |
| `LEGACY_MEDIA_ROOT` | Directory containing the prototype's `uploads/` directory. Defaults to the repository root. |
| `TRUST_HTTPS_PROXY` | Set to `1` only behind a trusted proxy that overwrites `X-Forwarded-Proto` and exclusively controls upstream access. |
| `ENCRYPTFS_PORT` | Optional host port for the local Compose stack. |

For hosting, supply the secrets through the provider, provision a private persistent volume, run migrations and `collectstatic`, and start Gunicorn behind HTTPS with an explicit public hostname. Production enables HTTPS redirects, secure cookies and HSTS. Keep host/proxy request body logging disabled and restrict proxy request size to the upload limit plus the multipart overhead. Gunicorn access logs are disabled by default. Behind a proxy the application limits the socket peer, so enforce complementary client limits at the proxy and avoid forwarding untrusted IP headers into app rate limits. Start with one worker and one replica for SQLite. The local Compose file binds to loopback and is configured for HTTP.

Keep a protected backup of the encryption key independently of the database. Restoring ciphertext requires its original key. Deployments must keep configuration stable unless a planned key migration is available. The old prototype committed its Django secret, so generate a new secret for this release, which invalidates old sessions.

## Upgrade a Milestone 1 installation

1. Stop the prototype. Back up its SQLite database and plaintext `uploads/` to restricted storage. Work on copies first. Point `DATABASE_PATH` at the existing database and `LEGACY_MEDIA_ROOT` at the directory containing `uploads/`.
2. Run `python manage.py migrate`. Existing user IDs, passwords, and file ownership remain intact. A unique valid legacy email becomes that account's sign-in address. An operator must confirm the account holder and assign an address for blank, invalid, or ambiguous email records using `python manage.py set_login_email EXISTING_USERNAME VERIFIED_EMAIL`. Where accounts share an address, resolve competing claims by assigning verified distinct addresses. Existing passwords continue to work after the transition.
3. While the application is still stopped, run `python manage.py convert_legacy_uploads`. It converts each readable file in a database transaction, preserves the owner, ID and upload timestamp, and uses the stored basename as the display name. The prototype saved no separate original filename. Missing, unsafe, or oversized paths leave their records intact, and the command reports affected IDs. Correct those issues and rerun. Legacy entries stay visible but unavailable for download or sharing until converted.
4. Sign in and verify converted downloads against the originals. The converter leaves source files and backups intact for recovery. After verifying completeness, move the source directory out of service and handle plaintext retention according to your backup policy. Restrict access to plaintext backups throughout the upgrade.
