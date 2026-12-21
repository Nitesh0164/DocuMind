# The demo server: a free, closed copy for reviewers

Phase 10.3 puts DocuMind on one small cloud machine that costs nothing, so that a
recruiter can open a link and try it. It is the production stack of
[deployment.md](deployment.md) with three things on top:

- **HTTPS** from a Caddy container, with a free name. No domain is bought.
- **Closed registration.** Nobody can make an account. The owner makes two: an admin
  account for themselves, and one demo account for reviewers.
- **Tight limits on money.** One limit for all accounts together, per day.

**Nothing is deployed yet.** This file is the plan for the owner's own steps (Phase
10.3c). Every command that costs money or opens something to the internet is marked.

**No login is written in this repository, in the README or in this file.** Not the email
of an account and not a password. See [Giving the login to reviewers](#giving-the-login-to-reviewers).

## The picture

```
internet ──> 80, 443 ──> caddy (HTTPS, certificate from Let's Encrypt)
                           │  only this container has open ports
                           ▼
                        frontend (nginx) ──> api ──> postgres, redis, chroma
                                             worker
```

| | |
|---|---|
| Files | `docker-compose.prod.yml` and, on top, `docker-compose.demo.yml` |
| Settings | `.env.demo`, a copy of `.env.demo.example`. Git ignores it |
| Caddy | `deploy/caddy/`: the image and its `Caddyfile` |
| Commands | `make demo-...`: the `prod-` targets with the settings and both files |
| Rules | `backend/tests/test_demo_stack.py` fails if a file breaks one |

Caddy does one job: HTTPS. It runs as user 10003 with no capability and a read-only file
system, like every other container. It can reach nginx and nothing behind it. nginx
believes exactly the address of Caddy about who the visitor is and that they came by
HTTPS ([trusted proxy](deployment.md#who-the-visitor-is-trusted-proxy)).

## What it costs

| Thing | Cost | Note |
|---|---|---|
| Server | 0 | Oracle Cloud "Always Free". Sign-up needs a phone number and a card. Oracle says the card is not charged unless you upgrade the account. **Do not upgrade it.** |
| Name | 0 | A free name of DuckDNS, for example `something.duckdns.org` |
| Certificate | 0 | Let's Encrypt, got and renewed by Caddy |
| OpenAI | at most `DAILY_COST_LIMIT_TOTAL_USD` per day | 0.05 dollars in `.env.demo.example`. See [Money](#money) |

Azure for Students is the fallback if Oracle gives no machine. It is **not prepared in
this step**: its free machines have 1 GiB of memory, which is less than this stack needs
without lower limits and swap. Decide that only if Oracle fails.

## Before you start

1. **An OpenAI key of its own for the demo.** Make a new project in the OpenAI dashboard,
   give it a small prepaid amount, switch **auto-recharge off**, and set a monthly budget
   for the project. Then the worst case is known, whatever happens on the server.
2. **A DuckDNS account** and one free name.
3. **An Oracle Cloud account** in the "Always Free" state.
4. On GitHub: run the workflow **ARM images** once (`gh workflow run arm-images.yml`, then
   `gh run watch`). The free machine of Oracle has an ARM processor, and nothing has built
   or started our images on ARM before. It costs nothing: the repository is public.

## Step 1: the machine

In the Oracle console, create a compute instance:

- Image: Ubuntu 24.04 (the "aarch64" one).
- Shape: `VM.Standard.A1.Flex`, 2 OCPU and 4 GB memory.
- A public IPv4 address.
- Your SSH **public** key. No password login.

Why 4 GB and not everything that is free: Oracle may take back a free machine that is
idle for 7 days, and one of its three signs of "idle" is memory use under 20%. The
containers of the development stack use about 0.8 GB together on my machine. That is a
reading from development, not from the server: **read the real figure in the first week**
(`free -m`, `docker stats --no-stream`) and change the shape if needed.

"Out of host capacity" is a common answer for free machines. Try another availability
domain, or try again later. Do not upgrade the account to get one.

## Step 2: two firewalls

A visitor must reach ports 80 and 443, and nothing else. On Oracle there are two
firewalls, and both must allow it.

1. **In the Oracle console** (the security list of the subnet): add two ingress rules,
   source `0.0.0.0/0`, TCP, destination port 80 and 443. Port 22 is already there. If
   you can, limit port 22 to your own address.
2. **On the machine.** Oracle's Ubuntu image refuses everything but SSH in its own
   `iptables` rules:

   ```
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
   sudo netfilter-persistent save
   ```

Good to know: a port that Docker publishes does **not** obey `ufw`. That is why only
Caddy publishes ports to everybody here, and nginx stays on `127.0.0.1`.

## Step 3: the basics of a server

```
sudo apt update && sudo apt full-upgrade --yes
sudo apt install --yes git make unattended-upgrades
systemctl is-enabled unattended-upgrades          # must say: enabled

# Swap: a safety net if memory runs short. 2 GB.
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

Install Docker Engine with the Compose plugin from Docker's own package source: follow
"Install using the apt repository" on docs.docker.com for Ubuntu. Then:

```
sudo usermod -aG docker "$USER"     # log out and in again
docker run --rm hello-world
```

Whoever is in the group `docker` is as good as root on this machine. It is a machine
for this one purpose, so that is accepted. Keep SSH with keys only
(`PasswordAuthentication no` in `/etc/ssh/sshd_config`, the default of Oracle's image).

## Step 4: the name

In DuckDNS, set the address of your name to the public IPv4 address of the machine.
Check from your own computer: `nslookup NAME.duckdns.org` must show that address.

The address of an Oracle machine stays the same while the machine exists. So no program
that renews the name is needed, and the DuckDNS token never has to be on the server.

## Step 5: code, settings, secrets

```
git clone https://github.com/Nitesh0164/DocuMind.git documind
cd documind
cp .env.demo.example .env.demo
nano .env.demo                                  # set DEMO_DOMAIN=NAME.duckdns.org
python3 backend/tools/make_secrets.py secrets   # new random secrets, one file each
nano secrets/openai_api_key                     # paste the key of the demo project
```

- Type the key into the editor. Not into a command: commands stay in the history.
- `.env.demo` and `secrets/` are ignored by Git. Never copy the files of your
  development machine here: the demo has its own secrets and its own empty data.
- [Settings and secrets](deployment.md#settings-and-secrets) explains the files.

What makes the demo closed is already in `.env.demo.example`:

| Setting | Value | Meaning |
|---|---|---|
| `REGISTRATION_ENABLED` | `false` | No account by the form, and none by a first login with Google |
| `DAILY_COST_LIMIT_TOTAL_USD` | `0.05` | All accounts together, per day (UTC) |
| `DAILY_COST_LIMIT_USD` | `0.025` | One account per day. All visitors of the demo account share it |
| `AGENT_ENABLED`, `WEB_SEARCH_ENABLED`, `GOOGLE_AUTH_ENABLED` | `false` | Nothing that can spend more, or that needs the name in a setting at Google |
| `HSTS_ENABLED` | `true` | Visitors always come by HTTPS |

## Step 6: build and start

```
make demo-build      # four images, built on the machine itself
make demo-up         # opens the app to the internet. Waits until every container is healthy
make demo-ps
make demo-smoke      # asks nginx on the machine itself
```

`make demo-build` builds the four images at the same time. If that fails on a small
machine, build them one after the other. That is what worked on my machine under load:

```
for s in caddy chroma frontend api; do
  docker compose --env-file .env.demo -f docker-compose.prod.yml -f docker-compose.demo.yml build $s
done
```

At the first start Caddy asks Let's Encrypt for the certificate. That needs the name to
point at the machine and both firewalls open. Then, from your own computer:

```
curl -sI https://NAME.duckdns.org/ | grep -i -e '^HTTP' -e strict-transport
curl -s  https://NAME.duckdns.org/api/v1/auth/providers      # "registration":false
curl -sI http://NAME.duckdns.org/ | grep -i -e '^HTTP' -e location   # 308 to https
```

**Never run `docker compose down --volumes` here.** The volume `caddy_data` holds the
certificate, and Let's Encrypt gives only 5 certificates per week for the same name.
`make demo-down` keeps all volumes.

## Step 7: the two accounts, and the samples

The stack must be running. Each command asks for the password twice and does not show
it. The password is never part of the command.

```
make demo-account email=YOUR-ADDRESS name="Your Name" role=admin
make demo-account email=THE-DEMO-ADDRESS name="Demo Reviewer" role=demo
make demo-seed email=THE-DEMO-ADDRESS
```

- **Your admin account** can do everything that the app offers: upload, delete, ask,
  and the admin page.
- **The demo account** can read, search, ask and summarise. It cannot upload or delete:
  the server answers 403, and the page shows those buttons greyed out with the reason.
- `demo-seed` gives the three made-up PDFs of `sample_data/` to the demo account, each
  once. **This costs a little:** the worker reads them and asks OpenAI for embeddings.
  Watch the status on the Documents page until all three say "Ready".
- The address of the demo account does not have to receive mail. Do not use a private
  address for it: reviewers will see it.

## Giving the login to reviewers

- Send the link, the demo address and its password **privately**: in the application
  email or a direct message. Never in the README, the repository, a public CV or a post.
- Each login gets its own chat history. Two reviewers with the same password never see
  each other's questions. The server removes a history 7 days and 15 minutes after its
  last use.
- After a round of applications, change the password: `make demo-password email=...`.
  A browser that is logged in stays logged in until its tokens end (at most 7 days).
  To end those at once, close the account and open it again when you need it:

  ```
  docker compose --env-file .env.demo -f docker-compose.prod.yml -f docker-compose.demo.yml \
    exec api python -m app.manage set-active --email THE-DEMO-ADDRESS --active no
  ```

What all visitors of the demo account share, because they share the account:

| Limit | Value | What a visitor sees |
|---|---|---|
| Logins to one account | 10 in 15 minutes | "Too many requests", with the seconds to wait |
| Questions | 20 per minute | the same |
| Money of the account | `DAILY_COST_LIMIT_USD` per day | "You have reached your daily limit" |
| Money of all accounts | `DAILY_COST_LIMIT_TOTAL_USD` per day | "This server has reached its limit for today" |

Somebody who knows the demo address can use up the 10 logins on purpose and lock others
out for 15 minutes. That is accepted for a demo: the limit also stops guessing the
password.

## Money

Four things stand between a visitor and your OpenAI bill, from the outside in:

1. Only people with a login reach anything that costs money, and you make the logins.
2. `DAILY_COST_LIMIT_TOTAL_USD`: before every paid call, the server reserves the highest
   cost that the call can have. If the reservations and costs of the day would pass the
   limit, the call is refused. Calls at the same moment wait for each other, so two of
   them cannot both take the last room.
3. The agent and the web search are off.
4. The key belongs to an OpenAI project with prepaid credit, no auto-recharge and a
   budget. This holds even if everything above had a fault.

The reservation of one question is a few tenths of a cent (worked out from the price
table in `backend/src/app/llm/pricing.py`, not measured on the server). So a limit of
0.05 dollars leaves room for several questions at the same moment, and for many in a
day, because a finished call gives back what it did not use.

## Backups

`make demo-backup` writes the database, the vectors and the files to `backups/`. The app
is down for the seconds that it takes, and comes back with Caddy in front.

The demo holds only made-up samples, which `make demo-seed` can bring back. So a daily
backup is optional here. If you want one, a timer of systemd is enough:

```
# /etc/systemd/system/documind-backup.service
[Unit]
Description=Back up the DocuMind demo
[Service]
Type=oneshot
User=ubuntu
WorkingDirectory=/home/ubuntu/documind
ExecStart=/usr/bin/make demo-backup
# Keep two weeks.
ExecStartPost=/usr/bin/find backups -maxdepth 1 -name "documind-*" -mtime +14 -exec rm -rf {} +

# /etc/systemd/system/documind-backup.timer
[Unit]
Description=Back up the DocuMind demo every night
[Timer]
OnCalendar=*-*-* 03:30:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
```

Then `sudo systemctl daemon-reload && sudo systemctl enable --now documind-backup.timer`.
These backups stay on the same machine. They help after a mistake, not after the machine
is gone.

## Updating and stopping

```
git pull
make demo-build
make demo-up          # runs new migrations first, then replaces the containers
make demo-smoke
```

`make demo-down` stops everything and keeps the data. To remove the demo for good,
terminate the instance in the Oracle console and delete the name in DuckDNS. Then delete
the OpenAI key of the demo project.

## What was checked, and what was not

Checked on a developer's machine, with stand-ins and made-up secrets:

- The image of Caddy builds, runs as user 10003 with no capability, and its settings are
  valid.
- The chain Caddy → nginx → API: an `X-Forwarded-For` that the visitor forges is thrown
  away, `https` is believed only from Caddy, HSTS is sent for the page and the API, plain
  HTTP gets a 308 to HTTPS, and a streamed answer arrives piece by piece.
- The two Compose files merge as meant: nginx trusts `10.91.0.2`, registration is off,
  the total limit is 0.05.
- The rules: `uv --directory backend run pytest tests/test_demo_stack.py tests/test_arm_workflow.py`.
- The whole demo stack once, with its own project name, made-up secrets and the name
  `localhost`: all eight containers healthy, the new migration applied, the smoke check
  green (12 lines), HSTS over HTTPS, 308 from plain HTTP. An admin and a demo account
  made with `app.manage` inside the image. Registration answered 403. Two logins of the
  demo account had two different visitor numbers, and the admin had none. Upload and
  delete as demo answered 403, upload as admin 201. `prod-seed` uploaded the three
  samples, and said "already there" the second time. After a backup, Caddy was still in
  front and nginx still trusted `10.91.0.2`. Then everything of that test was removed.

Not checked, because it needs the real server or costs money:

- A real certificate from Let's Encrypt, and the name at DuckDNS.
- The two firewalls of Oracle, and that the address of a real visitor reaches the rate
  limits. On Docker Desktop every visitor looks like the gateway of Docker. On Linux the
  real address should arrive. Check it: `make demo-logs`, then open the page from your
  phone and compare the address in the lines of `frontend`.
- The build and start on ARM. The workflow **ARM images** does that on GitHub, once you
  start it.
- Memory use on the server, and whether Oracle counts the machine as idle.
- A real question to OpenAI on the demo, and the cost of `demo-seed`.
