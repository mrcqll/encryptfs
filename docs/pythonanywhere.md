# Alternate hosting with PythonAnywhere

The Milestone 2 reviewer deployment is on [AWS EC2](aws.md). Use this guide for a separate PythonAnywhere installation.

Use PythonAnywhere's managed WSGI server and Python 3.12. SQLite stores both the records and encrypted file contents in a private directory in your account. This setup is meant for a low-traffic class demo using synthetic data. PythonAnywhere recommends a server database for higher-traffic apps. [PythonAnywhere Django setup](https://help.pythonanywhere.com/pages/DeployExistingDjangoProject/) · [Database options](https://help.pythonanywhere.com/pages/KindsOfDatabases/)

## 1. Create a web app

In PythonAnywhere's **Web** tab, choose **Add a new web app → Manual configuration → Python 3.12**. Copy the exact hostname shown there. On some accounts, the hostname ends in `.eu.pythonanywhere.com`. If Python 3.12 is missing, check your account's system image. [Supported Python versions](https://help.pythonanywhere.com/pages/PythonVersions/)

## 2. Install and initialize

Open a PythonAnywhere **Bash** console. Replace `yourname.pythonanywhere.com` with the hostname from the Web tab.

```bash
cd ~
git clone --depth 1 --branch main https://github.com/mrcqll/encryptfs.git
cd encryptfs
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python deploy/pythonanywhere_setup.py yourname.pythonanywhere.com
```

The setup command creates a private `.env` and a database at `~/.encryptfs/<hostname>/db.sqlite3`, applies migrations, and collects static assets. Rerunning it with the same configuration preserves the secrets and existing data. Keep the database and a separate copy of the encryption key in restricted backups.

## 3. Connect the web app

In **Web**, enter the full **Virtualenv** path `/home/YOUR_USERNAME/encryptfs/.venv`. Open the **WSGI configuration file** linked on that tab and replace its contents with this snippet. The checked-out app supplies the WSGI callable and serves collected assets via WhiteNoise.

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / "encryptfs"))
from deploy.pythonanywhere_wsgi import application
```

Turn on **Force HTTPS**, then click **Reload**. Open `https://<hostname>/register/`. Register a synthetic account, upload a sample file, download it, then open a generated HTTPS share link in a signed-out browser window. Revoke it and verify that the recipient can no longer download. Map only `/static/` if you later choose to serve assets directly from PythonAnywhere. [Force HTTPS](https://help.pythonanywhere.com/pages/ForcingHTTPS/)

PythonAnywhere supplies the WSGI scheme and the immediate client address. The deployment wrapper uses the platform's `X-Real-IP` for rate limits. Keep `TRUST_HTTPS_PROXY` unset and leave the private database directory outside web mappings. [PythonAnywhere request IP handling](https://help.pythonanywhere.com/pages/WebAppClientIPAddresses/)

## Update the deployed code

Run the following in a PythonAnywhere Bash console, then click **Reload** in the Web tab.

```bash
cd ~/encryptfs
git pull --ff-only
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python deploy/pythonanywhere_setup.py yourname.pythonanywhere.com
```
