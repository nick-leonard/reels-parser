# Running on a home server

`reels` runs in one container that serves the page, checks Keep every hour and archives finished notes. Caddy, in a second container, gives each app on the server a name with HTTPS. Tailscale lets only your own devices reach it. The page has no login, so don't publish it to the internet.

## 1. Tailscale and DNS

On the server:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale ip -4        # the 100.x.y.z address used below
```

Install Tailscale on your phone and laptops with the same account. In the Tailscale admin console, open the server's menu and choose **Disable key expiry**, so it doesn't drop off after a few months.

In Cloudflare DNS, add an `A` record named `*.home` that points to the `100.x.y.z` address, with proxy status **DNS only**. Then create an API token from the **Edit zone DNS** template, limited to your domain.

## 2. Instagram cookies

The server has no browser, so it needs an exported `cookies.txt`. While logged in to Instagram, export the cookies for instagram.com in Netscape format with a browser extension, and save the file as `data/cookies.txt`. It works like a password: anyone who has it can use your Instagram session.

When it expires, the page shows a warning. Export it again, replace the file, and press **Refresh from Keep**, which also retries failed Reels.

## 3. Copy the project

From this folder on your computer (stop any running `reels` command first, so the database is copied whole). This includes `.env` and `data/`:

```bash
rsync -av --exclude .venv --exclude .git --exclude __pycache__ ./ USER@SERVER:~/reels/
```

Copy `data/` this way only once. After that the server's copy is the current one, so add `--exclude data --exclude .env --exclude deploy/caddy/.env` when you send code updates.

## 4. Start it

On the server:

```bash
# Lets Docker bind the Tailscale address at boot, even before Tailscale is up
echo 'net.ipv4.ip_nonlocal_bind=1' | sudo tee /etc/sysctl.d/90-nonlocal-bind.conf
sudo sysctl --system

docker network create proxy

cd ~/reels
id -u; id -g                       # if not 1000, add PUID=... and PGID=... to .env
docker compose up -d --build
docker compose logs -f             # the first check starts right away; Ctrl+C stops watching

cd deploy/caddy
cp .env.example .env && chmod 600 .env && nano .env
docker compose up -d --build
docker compose logs -f             # wait for "certificate obtained successfully"
```

Open `https://reels.home.YOURDOMAIN` on a device with Tailscale on. On a phone, use **Add to Home Screen** to open it like an app.

## Adding another app

Copy the `@reels` block in `deploy/caddy/Caddyfile`, change the name and target, then:

```bash
cd ~/reels/deploy/caddy && docker compose restart
```

No DNS change is needed: the wildcard record already covers every name.

## Upkeep

```bash
docker compose exec reels reels status                       # counts and failures
docker compose build --pull --no-cache && docker compose up -d   # newer yt-dlp, when downloads break
```

If Keep login fails, run `reels keep-login` on your computer and copy the new `KEEP_MASTER_TOKEN` into the server's `.env`, then `docker compose up -d`.

Run the pipeline in one place only. If your computer and the server both run it, each has its own database, and the server may archive notes your computer hasn't processed.
