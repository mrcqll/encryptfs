# Encryptfs on AWS EC2

The Milestone 2 reviewer deployment is on AWS. Create a disposable account from the [public registration page](https://18-191-154-198.sslip.io/register/) and use synthetic files. See the [submission checklist and demo outline](milestone-2.md).

## Hosting layout

This guide uses one Ubuntu EC2 instance with an EBS root volume. Caddy terminates HTTPS and proxies to Gunicorn bound to loopback. Django stores encrypted file objects, metadata, share digests, and activity in SQLite in a private directory on EBS.

```mermaid
flowchart LR
    Browser -->|HTTPS| Caddy
    subgraph EC2
        Caddy -->|127.0.0.1:8000| Gunicorn
        Gunicorn --> Django
        Django -->|Private EBS directory| SQLite
    end
```

## Provision a fresh instance

1. In **EC2 → Launch instances**, choose Ubuntu Server 24.04 LTS (x86-64), an instance type marked **Free Tier eligible** if using a Free account, and an EBS root disk. Select the default VPC or a public subnet with internet access. Enable an automatically assigned public IPv4 address and create or select an SSH key pair.
2. Allow SSH on TCP 22 from your IP and HTTP/HTTPS on TCP 80/443 from the internet. [AWS security group rules](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/security-group-rules-reference.html)
3. Copy the instance's public IPv4 address. Choose an existing DNS name pointing to it or use the IP-derived name `A-B-C-D.sslip.io` for IPv4 address `A.B.C.D`. [sslip.io hostname format](https://sslip.io/)
4. For a class demo, check your AWS plan and credit balance and leave the instance available through grading. An automatically assigned public IPv4 can change after a stop/start. If it changes, update the Caddy site hostname, `DJANGO_ALLOWED_HOSTS`, and the submitted URL together. [AWS Free Tier FAQ](https://aws.amazon.com/free/free-tier-faqs/) · [EC2 public IP behavior](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/using-instance-addressing.html)

## Install and configure Encryptfs

SSH into the new Ubuntu instance as `ubuntu`. Replace `your-hostname.example` with the exact DNS name. Run these commands in the same SSH session.

```bash
export SITE_HOST='your-hostname.example'
sudo apt update
sudo apt install -y git python3.12-venv caddy

cd ~
git clone --depth 1 --branch main https://github.com/mrcqll/encryptfs.git
cd ~/encryptfs
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

sudo install -d -m 700 -o ubuntu -g ubuntu /var/lib/encryptfs
(
  umask 077
  .venv/bin/python - <<'PY'
import base64
import os
import secrets
from pathlib import Path

with Path(".env").open("x") as config:
    print(f"DJANGO_SECRET_KEY={secrets.token_hex(32)}", file=config)
    print(f"FILE_ENCRYPTION_KEY={base64.b64encode(secrets.token_bytes(32)).decode()}", file=config)
    print(f"DJANGO_ALLOWED_HOSTS={os.environ['SITE_HOST']}", file=config)
    print("LOCAL_HTTP=0", file=config)
    print("TRUST_HTTPS_PROXY=1", file=config)
    print("DATABASE_PATH=/var/lib/encryptfs/db.sqlite3", file=config)
PY
)

.venv/bin/python manage.py check
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py collectstatic --noinput
```

The setup creates `.env` once. Keep a restricted backup of the SQLite database and a separate protected backup of its original encryption key. The key is needed to decrypt files after a restore.

## Run the services

The commands below assume a new instance dedicated to Encryptfs. Create a systemd unit for Gunicorn, then set Caddy's site to the hostname. Keep Gunicorn bound to loopback so Caddy is the only public entry point. Caddy sets the original HTTPS scheme for Django and manages the certificate. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

```bash
sudo tee /etc/systemd/system/encryptfs.service >/dev/null <<'EOF_UNIT'
[Unit]
Description=Encryptfs Django app
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/encryptfs
ExecStart=/home/ubuntu/encryptfs/.venv/bin/gunicorn --bind 127.0.0.1:8000 --workers 1 config.wsgi:application
Restart=on-failure
UMask=0077

[Install]
WantedBy=multi-user.target
EOF_UNIT

sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF_CADDY
$SITE_HOST {
    reverse_proxy 127.0.0.1:8000
}
EOF_CADDY

sudo systemctl daemon-reload
sudo systemctl enable --now encryptfs caddy
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Verify the HTTPS registration page from another device or browser profile. Use a synthetic upload to test download, signed-out sharing, and revocation. If a service fails, inspect `sudo journalctl -u encryptfs -u caddy -n 60 --no-pager`. Share the public site URL for review.

## Update an existing deployment

From the existing EC2 checkout on `main`, preserve `.env` and back up the private database before applying a release that changes the schema.

```bash
cd ~/encryptfs
git pull --ff-only
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart encryptfs
```
