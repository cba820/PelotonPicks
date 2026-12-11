# Deployment

The production instance runs on a single AWS EC2 instance (free tier) with
Amazon Linux 2023. Pushing to `main` deploys automatically through GitHub Actions.
This guide covers the first installation, HTTPS, continuous deployment and the
day-to-day operations. Placeholders are written as `<like-this>`.

## Topology

```
Internet ──► Caddy (:80 redirects to :443, :443 serves HTTPS)
                └──► gunicorn on 127.0.0.1:8000 ──► wsgi:app (Flask)
                                                     └──► instance/tdf.db (SQLite)
```

* gunicorn runs with **one worker** and four threads. The results poller runs inside
  the app process, so more workers would run duplicate pollers.
* Caddy obtains and renews the TLS certificate automatically.
* The public domain is a DuckDNS subdomain kept up to date by a cron job
  (see [Stable URL without an Elastic IP](#stable-url-without-an-elastic-ip)).

## 1. Prepare the instance

* Amazon Linux 2023, user `ec2-user`. A `t2.micro`/`t3.micro` is enough.
* Security group inbound rules:
  * **SSH (22)** restricted to your own IP;
  * **HTTP (80)** and **HTTPS (443)** from anywhere.

Connect with the key pair chosen at launch:

```bash
ssh -i <key.pem> ec2-user@<server-host>
```

On Windows, if OpenSSH complains about `UNPROTECTED PRIVATE KEY FILE`:

```powershell
icacls "<key.pem>" /inheritance:r /grant:r "$($env:USERNAME):R"
```

Never commit the `.pem` file; `*.pem` is in `.gitignore`.

## 2. Install the application

```bash
sudo dnf install -y git
git clone https://github.com/cba820/Tour-De-France-Apuestas.git TDF_apuestas
cd TDF_apuestas
bash deploy/setup.sh
```

The project directory must be `/home/ec2-user/TDF_apuestas`: `deploy/setup.sh`,
`deploy/tdf.service` and the deploy workflow use that path.

`deploy/setup.sh` installs Python 3 and pip with `dnf`, creates `.venv`, installs
`requirements.txt`, copies `deploy/tdf.service` to `/etc/systemd/system/` and enables
and starts the `tdf` service.

## 3. Configure secrets

All configuration is read from environment variables set in the systemd unit
(the full list is in the [README](../README.md#configuration)). At least set
`SECRET_KEY` and `ADMIN_PASSWORD`:

```bash
sudo nano /etc/systemd/system/tdf.service      # edit the Environment= lines
sudo systemctl daemon-reload
sudo systemctl restart tdf
```

On the first start the app creates the database, the 21 stages, the start list, the
default scoring and the initial admin. If the scraping sources are unreachable it
starts anyway with the data embedded in `vuelta/seed.py`.

## 4. HTTPS with Caddy

The unit file in the repository binds gunicorn to `0.0.0.0:80`, which serves plain
HTTP with no proxy. To put Caddy in front:

1. Install the Caddy binary and its system user:

   ```bash
   curl -fsSL "https://caddyserver.com/api/download?os=linux&arch=amd64" -o caddy
   sudo mv caddy /usr/bin/caddy && sudo chmod +x /usr/bin/caddy
   sudo groupadd --system caddy 2>/dev/null || true
   sudo useradd --system --gid caddy --home-dir /var/lib/caddy \
        --shell /usr/sbin/nologin caddy 2>/dev/null || true
   ```

2. In `/etc/systemd/system/tdf.service` change gunicorn to `--bind 127.0.0.1:8000`,
   then `sudo systemctl daemon-reload && sudo systemctl restart tdf`.

3. Create `/etc/caddy/Caddyfile`:

   ```
   <your-subdomain>.duckdns.org {
       reverse_proxy 127.0.0.1:8000
   }
   ```

4. Run Caddy as a service:

   ```bash
   sudo tee /etc/systemd/system/caddy.service >/dev/null <<'EOF'
   [Unit]
   Description=Caddy
   After=network.target
   [Service]
   User=caddy
   Group=caddy
   ExecStart=/usr/bin/caddy run --config /etc/caddy/Caddyfile
   Restart=always
   AmbientCapabilities=CAP_NET_BIND_SERVICE
   [Install]
   WantedBy=multi-user.target
   EOF
   sudo systemctl daemon-reload && sudo systemctl enable --now caddy
   ```

The unit has no `ExecReload`; to apply Caddyfile changes without downtime run
`sudo caddy reload --config /etc/caddy/Caddyfile`.

Because Caddy answers on port 80 with a redirect, a health check against `:80` would
succeed even if gunicorn were down. Check the app on `127.0.0.1:8000` instead; the
deploy workflow already does.

## 5. Continuous deployment

[`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml) runs on every push
to `main` and can also be started by hand (**Actions → Deploy to EC2 → Run workflow**).
Pushes that only change documentation, tests, CI or tool configuration are skipped
through `paths-ignore`.

Repository secrets:

| Secret | Value |
|---|---|
| `EC2_SSH_KEY` | Private key (PEM, including the `BEGIN`/`END` lines) authorised on the server |
| `EC2_HOST` | Public host name or IP of the instance |
| `EC2_USER` | `ec2-user` |

Steps:

1. Validate the private key and print its fingerprint (safe to show; it identifies the
   key without revealing it).
2. Check that port 22 answers within 20 seconds; if not, fail with a short list of
   likely causes (instance stopped, public IP changed, security group).
3. Over SSH, in the project directory:
   * back up the database to `instance/tdf.db.bak` plus a timestamped copy, keeping
     the 10 most recent;
   * `git fetch` and `git reset --hard origin/main`;
   * `pip install -r requirements.txt` inside `.venv`;
   * `sudo systemctl restart tdf`;
   * poll `http://127.0.0.1:8000/login` and `:80/login` for up to 30 seconds and fail
     unless the app itself returns 200;
   * run `scripts/diagnostico.py` (informational, never fails the deploy).

A concurrency group prevents overlapping deploys.

### What happens on restart

No manual migration step exists. `create_app()` runs, in order:

1. `db.create_all()`, which creates missing tables only;
2. `tdf.migrations.run_migrations()`, idempotent `ALTER TABLE` statements;
3. `tdf.seed.run_seed()`, Tour data, initial admin and `ADMIN_EMAILS` promotion;
4. `vuelta.seed.run_seed()`, stages, start list and default scoring.

Every step is idempotent. Once the data exists, a restart makes no HTTP requests.

## Diagnostics

```bash
cd /home/ec2-user/TDF_apuestas && .venv/bin/python scripts/diagnostico.py
```

It checks the database (admins, stages, riders, scoring, integrity of the Tour
archive), the scraping sources (including whether procyclingstats blocks the server
IP) and the configuration. `[XX]` lines are failures, `[!!]` lines are warnings. It
only reads the database and performs GET requests.

Useful service commands:

```bash
sudo systemctl status tdf
sudo journalctl -u tdf -f
sudo systemctl restart tdf
```

The unit does not set `PYTHONUNBUFFERED`, so startup messages may not appear in
`journalctl` immediately. Rely on the diagnostic script for the real state.

## Backups

The deploy workflow backs up the database before each deploy. For an off-server
copy:

```bash
scp -i <key.pem> ec2-user@<server-host>:/home/ec2-user/TDF_apuestas/instance/tdf.db ./backup.db
```

## When the public IP changes

Without an Elastic IP, stopping and starting the instance assigns a new public IP
(a reboot does not). Three things depend on it:

| What breaks | Fix |
|---|---|
| Automatic deploys | Update the `EC2_HOST` repository secret |
| The public URL | The DuckDNS updater fixes it within minutes (below) |
| Links inside emails | `SITE_URL` in the systemd unit (irrelevant while emails are disabled) |

The permanent fix is an **Elastic IP** (EC2 → Elastic IPs → Allocate → Associate),
free while attached to a running instance.

### Stable URL without an Elastic IP

`scripts/duckdns-update.sh` tells DuckDNS the server's current public IP. The
subdomain is set in the script (`DOMAIN`); the token is read from
`~/duckdns/token`. Get the token from the DuckDNS dashboard, then:

```bash
cd /home/ec2-user/TDF_apuestas
mkdir -p ~/duckdns && cp scripts/duckdns-update.sh ~/duckdns/
chmod +x ~/duckdns/duckdns-update.sh
printf '%s' '<duckdns-token>' > ~/duckdns/token && chmod 600 ~/duckdns/token
( crontab -l 2>/dev/null; \
  echo '*/5 * * * * $HOME/duckdns/duckdns-update.sh'; \
  echo '@reboot sleep 30 && $HOME/duckdns/duckdns-update.sh' ) | crontab -
~/duckdns/duckdns-update.sh && tail -2 ~/duckdns/duck.log
```

The log should say `OK <subdomain>.duckdns.org actualizado`. The script runs every
five minutes and at boot. While the token file is empty it does nothing and logs it,
so it can be installed before the token is available. It rotates its own log.

Verify with:

```bash
nslookup <your-subdomain>.duckdns.org
curl -sI https://<your-subdomain>.duckdns.org/login | head -1
```

As a fallback hostname, [sslip.io](https://sslip.io) resolves any IP embedded in the
name (`<a-b-c-d>.sslip.io`), and Caddy can issue a certificate for it. It changes
whenever the IP changes.

## Rotating the deploy SSH key

Creating a key pair in AWS does **not** install it on a running instance. If you put
a new key in `EC2_SSH_KEY`, the deploy fails with `Permission denied (publickey)`
until its public key is authorised. Using a key that already works:

```bash
ssh-keygen -y -f <new-key.pem> > new.pub
scp -i <old-key.pem> new.pub ec2-user@<server-host>:/tmp/new.pub
ssh -i <old-key.pem> ec2-user@<server-host> \
  'cat /tmp/new.pub >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && rm /tmp/new.pub'
```

Keep the previous key authorised as a backup. To compare keys, run
`ssh-keygen -lf ~/.ssh/authorized_keys` on the server and match it with the
fingerprint the workflow prints.

## Costs

* One `t2.micro`/`t3.micro` running 24/7 fits in the 12-month free tier (750 h/month).
* AWS bills public IPv4 addresses separately; the free tier covers one during the
  first year.
* After the race the instance can be **stopped** (data kept) or **terminated**
  (everything deleted, including the Tour and Vuelta history).

## Switching rounds: from the Tour to La Vuelta

The switch needed no migration and deleted nothing:

1. The Vuelta tables (`vuelta_*`) are new and were created by `db.create_all()`; the
   Tour tables and `users` were left untouched.
2. On that first start the app scraped the route and the start list (the server needs
   outbound internet access) or fell back to the embedded data.
3. The Tour screens moved under `/archivo/tdf2026/` and are visible to admins only.
4. Email reminders stay disabled with `REMINDERS_ENABLED=0` in the unit file. To
   re-enable them set `REMINDERS_ENABLED=1`, a Gmail App Password in `MAIL_PASSWORD`,
   and restart.

After such a deploy, the seed output can be checked with:

```bash
sudo journalctl -u tdf -n 50 --no-pager | grep vuelta
```

which should show `[vuelta/seed] 21 etapas creadas.` and
`[vuelta/seed] N corredores cargados.`
