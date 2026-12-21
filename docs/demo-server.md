# The server: DocuMind on one cloud machine, with HTTPS

Since 2026-12-21 DocuMind runs on a cloud machine at Microsoft Azure. It is the production
stack of [deployment.md](deployment.md) with one thing on top: a Caddy container that
speaks HTTPS, for a free name. No domain was bought.

This file has three parts:

1. [The server as it runs](#the-server-as-it-runs): the facts, and where they come from.
2. [The steps](#before-you-start): how to build such a server again.
3. [What was checked, and what was not](#what-was-checked-and-what-was-not).

**No login is written in this repository, in the README or in this file.** Not the email
of an account and not a password. The public address of the server is not written here
either: the owner decides where it is published. `NAME.duckdns.org` stands for it below.

## The server as it runs

Reported by the owner on 2026-12-21:

| | |
|---|---|
| Host | Microsoft Azure, subscription "Azure for Students" |
| Machine | Ubuntu 24.04, 2 vCPU, 4 GB memory, 2 GB swap |
| Stack | `docker-compose.prod.yml` with `docker-compose.demo.yml` on top |
| Containers | All seven long-running ones healthy: `caddy`, `frontend`, `api`, `worker`, `postgres`, `redis`, `chroma`. `migrate` runs once and ends |
| HTTPS | Caddy, with a free DuckDNS name |
| Switched on | Registration, Google sign-in, the agent, web search with Tavily |
| Tried by hand | Upload and processing of documents, questions answered from documents, an image, a report of the agent |

Seen from outside on 2026-12-21, with requests that only read:

| Request | Answer |
|---|---|
| `GET https://NAME/` | 200, with a certificate that `curl` trusts. `Strict-Transport-Security` for one year, the Content-Security-Policy and the other page headers are there |
| `GET http://NAME/` | 308 to `https://NAME/` |
| `GET /api/v1/health` | 200: database `ok`, Redis `ok` |
| `GET /api/v1/auth/providers` | Google is offered, and `"registration":true` |
| `GET /api/v1/docs` | 404: the API description is closed |
| `GET /api/v1/auth/me` without a login | 401 |
| Port 8080 of the machine | No answer: nginx is not open to the internet |

**Not recorded here**, because nobody reported it: the name of the machine size and its
region, whether its processor is x86 or ARM, the values of the two spending limits on the
server, whether the OpenAI key has prepaid credit without auto-recharge, whether a backup
runs on a timer, and who may reach port 22.

### It is an open server, not the closed demo

Steps 10.3a and 10.3b prepared a **closed** demo: nobody can register, the owner makes one
read-only account for reviewers, and the agent, the web search and Google sign-in are
off. That is what `.env.demo.example` holds.

The server runs **open** instead. Compared with `.env.demo.example`:

| Setting | In `.env.demo.example` | On the server |
|---|---|---|
| `REGISTRATION_ENABLED` | `false` | `true` |
| `GOOGLE_AUTH_ENABLED`, `GOOGLE_CLIENT_ID` | `false`, empty | on, with the client ID |
| `AGENT_ENABLED` | `false` | `true` |
| `WEB_SEARCH_ENABLED` | `false` | `true`, with the key in `secrets/tavily_api_key` |
| `DAILY_COST_LIMIT_USD`, `DAILY_COST_LIMIT_TOTAL_USD` | `0.025`, `0.05` | not recorded here |

What that changes:

- **Anybody who finds the address can make an account** and use the owner's OpenAI key,
  up to the limits. The two daily limits and the limits of the OpenAI project are now the
  only things between a stranger and the bill. See [Money](#money).
- **The agent and the web search can spend more per question** than a plain answer:
  `AGENT_MAX_COST_USD` per run, and web searches count against the Tavily plan
  (`WEB_SEARCHES_PER_USER_PER_DAY`, `WEB_SEARCHES_PER_MONTH`).
- **Visitors can upload their own files**, so the server may hold personal data of other
  people. And a user cannot delete their account: blocker 1 of
  [deployment.md](deployment.md#phase-103-the-server-and-the-blockers) is open again.
- **`make demo-smoke` ends with one failed line**: "registration is open on the demo
  server". The script was written for the closed demo. Every line before it must be `ok`.
- The read-only `demo` role and the separate chat history of each of its logins are still
  in the app. They are not needed while everybody has an account of their own.

To make the server closed again: set the four switches back, `make demo-up`, and make the
accounts with [step 7](#step-7-accounts-and-samples).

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
| Server | **Paid from student credit** | Azure for Students gives a fixed credit for 12 months. A machine with 2 vCPU and 4 GB is not one of its free services, so every hour takes from the credit |
| Name | 0 | A free name of DuckDNS |
| Certificate | 0 | Let's Encrypt, got and renewed by Caddy |
| OpenAI | at most `DAILY_COST_LIMIT_TOTAL_USD` per day, if it is set | See [Money](#money) |
| Tavily | the searches of the owner's plan | Limited per user per day and per month by the app |

**The server is not free for ever.** When the credit is used up, or after the 12 months,
Azure switches the subscription and its machines off. To go on, the owner must renew the
student offer (only while still a student, and only at the yearly date) or move to a plan
that is paid with a card. Microsoft describes this in "Frequently asked questions about
the Azure Education Hub" and "Reactivate a disabled Azure for Students subscription" on
learn.microsoft.com. Read the current terms there: they can change.

What to do about it:

- Look at **Cost Management** in the Azure portal in the first week. It shows what the
  machine, its disk and its public address really take per day. No figure is written here,
  because nobody has read it yet.
- Set a **budget alert** on the subscription.
- When no reviewer is expected for weeks, **stop (deallocate)** the machine in the portal.
  A machine that is only shut down from inside still costs. The disk and a fixed public
  address go on costing a little also when it is deallocated.

Oracle Cloud "Always Free" was the first choice of the plan and would cost nothing. It was
not used. The Oracle notes are kept [at the end](#oracle-always-free-not-used).

## Before you start

1. **An OpenAI key of its own for this server.** Make a new project in the OpenAI
   dashboard, give it a small prepaid amount, switch **auto-recharge off**, and set a
   monthly budget for the project. Then the worst case is known, whatever happens on the
   server. On an open server this matters most of all.
2. **A DuckDNS account** and one free name.
3. **An Azure account** with the student offer.
4. Only if you want Google sign-in: a client ID
   ([google-sign-in.md](google-sign-in.md)). Only if you want web search: a Tavily key.

## Step 1: the machine

In the Azure portal, create a virtual machine:

- Image: Ubuntu Server 24.04 LTS.
- Size: 2 vCPU and 4 GB memory. The idle containers of this stack use about 0.35 GB
  together (measured in Phase 10.1 on a developer's machine, not on the server). The rest
  is for builds, uploads and videos.
- Authentication: your SSH **public** key. No password login.
- A public IPv4 address.

Check the processor once, because it decides which images Docker builds:
`uname -m` says `x86_64` or `aarch64`. Both work. CI builds and starts the stack on x86 on
every change, and the workflow "ARM images" did the same on ARM on 2026-12-21 (run
50725324353).

## Step 2: the firewall

A visitor must reach ports 80 and 443, and nothing else.

In the Azure portal, open the machine > **Networking** (the network security group) and
add two inbound rules: TCP, destination port 80 and 443, source "Any". Port 22 is there
from the creation of the machine. If you can, limit port 22 to your own address.

The Ubuntu image of Azure has no second firewall switched on: `sudo ufw status` says
"inactive". Leave it so, or know this: a port that Docker publishes does **not** obey
`ufw`. That is why only Caddy publishes ports to everybody here, and nginx stays on
`127.0.0.1`.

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
(`PasswordAuthentication no` in `/etc/ssh/sshd_config`).

## Step 4: the name

In DuckDNS, set the address of your name to the public IPv4 address of the machine.
Check from your own computer: `nslookup NAME.duckdns.org` must show that address.

The name only helps while it points at the machine. In the Azure portal, look at the
public IP address of the machine: if its assignment is "Static", it stays. If it is
"Dynamic", it can change when the machine is stopped, and the name must then be set again
by hand. The DuckDNS token is not on the server, and it should stay that way.

## Step 5: code, settings, secrets

```
git clone https://github.com/Nitesh0164/DocuMind.git documind
cd documind
cp .env.demo.example .env.demo
nano .env.demo                                  # set DEMO_DOMAIN=NAME.duckdns.org
python3 backend/tools/make_secrets.py secrets   # new random secrets, one file each
nano secrets/openai_api_key                     # paste the key of this server's project
```

- Type the key into the editor. Not into a command: commands stay in the history.
- `.env.demo` and `secrets/` are ignored by Git. Never copy the files of your
  development machine here: the server has its own secrets and its own empty data.
- [Settings and secrets](deployment.md#settings-and-secrets) explains the files.

`.env.demo.example` is the **closed** demo:

| Setting | Value | Meaning |
|---|---|---|
| `REGISTRATION_ENABLED` | `false` | No account by the form, and none by a first login with Google |
| `DAILY_COST_LIMIT_TOTAL_USD` | `0.05` | All accounts together, per day (UTC) |
| `DAILY_COST_LIMIT_USD` | `0.025` | One account per day |
| `AGENT_ENABLED`, `WEB_SEARCH_ENABLED`, `GOOGLE_AUTH_ENABLED` | `false` | Nothing that can spend more, or that needs the name in a setting at Google |
| `HSTS_ENABLED` | `true` | Visitors always come by HTTPS |

For an **open** server, as it runs now, change this in `.env.demo`:

| What | How |
|---|---|
| Registration | `REGISTRATION_ENABLED=true` |
| Google sign-in | `GOOGLE_AUTH_ENABLED=true` and `GOOGLE_CLIENT_ID=...`. In the Google Cloud Console, add `https://NAME.duckdns.org` to the "Authorized JavaScript origins" of the client. The page headers already allow Google's addresses |
| Agent | `AGENT_ENABLED=true` |
| Web search | `WEB_SEARCH_ENABLED=true`, and the Tavily key in `secrets/tavily_api_key`. The agent must be on too |
| Limits | **Keep `DAILY_COST_LIMIT_TOTAL_USD` set.** Empty means no limit for the server as a whole |

## Step 6: build and start

```
make demo-build      # four images, built on the machine itself
make demo-up         # opens the app to the internet. Waits until every container is healthy
make demo-ps
make demo-smoke      # asks nginx on the machine itself
```

`make demo-build` builds the four images at the same time. If that fails on a small
machine, build them one after the other:

```
for s in caddy chroma frontend api; do
  docker compose --env-file .env.demo -f docker-compose.prod.yml -f docker-compose.demo.yml build $s
done
```

On an open server, `make demo-smoke` stops at its line about registration (see
[above](#it-is-an-open-server-not-the-closed-demo)).

At the first start Caddy asks Let's Encrypt for the certificate. That needs the name to
point at the machine and ports 80 and 443 open. Then, from your own computer:

```
curl -sI https://NAME.duckdns.org/ | grep -i -e '^HTTP' -e strict-transport
curl -s  https://NAME.duckdns.org/api/v1/auth/providers      # shows what is switched on
curl -sI http://NAME.duckdns.org/ | grep -i -e '^HTTP' -e location   # 308 to https
```

**Never run `docker compose down --volumes` here.** The volume `caddy_data` holds the
certificate, and Let's Encrypt gives only 5 certificates per week for the same name.
`make demo-down` keeps all volumes.

## Step 7: accounts and samples

The stack must be running. Each command asks for the password twice and does not show
it. The password is never part of the command.

```
make demo-account email=YOUR-ADDRESS name="Your Name" role=admin
make demo-account email=THE-DEMO-ADDRESS name="Demo Reviewer" role=demo    # closed demo only
make demo-seed email=THE-DEMO-ADDRESS                                      # closed demo only
```

- **Your admin account** can do everything that the app offers, and sees the admin page.
  On an open server you can also register in the browser, but only this command can give
  the role `admin`.
- **A demo account** can read, search, ask and summarise. It cannot upload or delete:
  the server answers 403, and the page shows those buttons greyed out with the reason.
- `demo-seed` gives the three made-up PDFs of `sample_data/` to an account, each once.
  **This costs a little:** the worker reads them and asks OpenAI for embeddings.
- The address of a demo account does not have to receive mail. Do not use a private
  address for it: reviewers will see it.

## Giving access to reviewers

**Open server:** send the link privately. A reviewer registers and uploads their own
files, or the samples of `sample_data/` from the repository.

**Closed demo:**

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

Limits that a visitor can meet:

| Limit | Value | What a visitor sees |
|---|---|---|
| New accounts from one address | 3 per hour | "Too many requests", with the seconds to wait |
| Logins to one account | 10 in 15 minutes | the same |
| Questions of one account | 20 per minute | the same |
| Money of one account | `DAILY_COST_LIMIT_USD` per day | "You have reached your daily limit" |
| Money of all accounts | `DAILY_COST_LIMIT_TOTAL_USD` per day | "This server has reached its limit for today" |

All visitors of a shared demo account share its three limits. Somebody who knows its
address can use up the 10 logins on purpose and lock others out for 15 minutes. That is
accepted: the limit also stops guessing the password.

## Money

What stands between a visitor and the OpenAI bill, from the outside in:

1. **Who can log in.** On the closed demo only people who got a login from the owner. On
   the open server: everybody. Then this line protects nothing.
2. **The limit per account**, `DAILY_COST_LIMIT_USD`. On an open server one person can
   make several accounts (3 per hour from one address), so this alone is not enough.
3. **The limit for all accounts together**, `DAILY_COST_LIMIT_TOTAL_USD`. Before every
   paid call, the server reserves the highest cost that the call can have. If the
   reservations and costs of the day would pass the limit, the call is refused. Calls at
   the same moment wait for each other, so two of them cannot both take the last room.
   When it is reached, nobody can ask anything until the next day (UTC), also not the
   owner.
4. **The OpenAI project**: prepaid credit, no auto-recharge, a budget. This holds even if
   everything above had a fault.

The reservation of one question is a few tenths of a cent (worked out from the price
table in `backend/src/app/llm/pricing.py`, not measured on the server). A run of the agent
may cost up to `AGENT_MAX_COST_USD`.

## Backups

`make demo-backup` writes the database, the vectors and the files to `backups/`. The app
is down for the seconds that it takes, and comes back with Caddy in front.

On the closed demo the data is only the samples, which `make demo-seed` can bring back.
**On an open server it is the files and chats of real visitors**, so a regular backup is
worth more, and a backup must be kept as safe as the secrets. A timer of systemd is
enough:

```
# /etc/systemd/system/documind-backup.service
[Unit]
Description=Back up DocuMind
[Service]
Type=oneshot
User=YOUR-USER
WorkingDirectory=/home/YOUR-USER/documind
ExecStart=/usr/bin/make demo-backup
# Keep two weeks.
ExecStartPost=/usr/bin/find backups -maxdepth 1 -name "documind-*" -mtime +14 -exec rm -rf {} +

# /etc/systemd/system/documind-backup.timer
[Unit]
Description=Back up DocuMind every night
[Timer]
OnCalendar=*-*-* 03:30:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
```

Then `sudo systemctl daemon-reload && sudo systemctl enable --now documind-backup.timer`.
These backups stay on the same machine. They help after a mistake, not after the machine
is gone. Whether a timer runs on the server today is not recorded here.

## Updating and stopping

```
git pull
make demo-build
make demo-up          # runs new migrations first, then replaces the containers
make demo-smoke
```

`make demo-down` stops the containers and keeps the data. The machine still costs credit
then. To stop the cost of the machine, stop (deallocate) it in the Azure portal.

To remove the server for good: delete its resource group in the Azure portal (the
machine, its disk, its address and its network), delete the name in DuckDNS, delete the
OpenAI key of its project, and remove the address from the Google client. Visitors'
files and chats are gone with the disk.

## What was checked, and what was not

**On the server, by the owner (2026-12-21), by hand:**

- All seven long-running containers were healthy.
- A document was uploaded and processed, and questions about documents were answered.
- An image was processed.
- The agent wrote a report.

"By hand" means: used once and seen to work. Nothing was measured or repeated.

**On the server, from outside (2026-12-21):** the seven lines of the table
[at the top](#the-server-as-it-runs).

**Before the deployment, on a developer's machine, with stand-ins and made-up secrets:**

- The image of Caddy builds, runs as user 10003 with no capability, and its settings are
  valid.
- The chain Caddy → nginx → API: an `X-Forwarded-For` that the visitor forges is thrown
  away, `https` is believed only from Caddy, HSTS is sent for the page and the API, plain
  HTTP gets a 308 to HTTPS, and a streamed answer arrives piece by piece.
- The two Compose files merge as meant: nginx trusts `10.91.0.2`, and with the values of
  `.env.demo.example` registration is off and the total limit is 0.05.
- The rules: `uv --directory backend run pytest tests/test_demo_stack.py tests/test_arm_workflow.py`.
- The whole closed demo stack once, with its own project name, made-up secrets and the
  name `localhost`: all containers healthy, the migration applied, the smoke check green
  (12 lines), HSTS over HTTPS, 308 from plain HTTP. An admin and a demo account made with
  `app.manage` inside the image. Registration answered 403. Two logins of the demo account
  had two different visitor numbers, and the admin had none. Upload and delete as demo
  answered 403, upload as admin 201. `prod-seed` uploaded the three samples, and said
  "already there" the second time. After a backup, Caddy was still in front and nginx
  still trusted `10.91.0.2`. Then everything of that test was removed.

**On GitHub:** the workflow "ARM images" built the four images and started the closed demo
stack on an ARM machine (run 50725324353, 2026-12-21).

**Not verified on the server:**

- Videos, deleting a document, the chat history and the admin page.
- A login with a real Google account, and a web search of the agent. Both are switched
  on. No hand test is recorded.
- That a spending limit refuses a real call, and what the two limits are set to.
- That the rate limits count the real address of a visitor. On Linux it should arrive.
  Check it: `make demo-logs`, then open the page from your phone and compare the address
  in the lines of `frontend`.
- The renewal of the certificate. Caddy does it by itself, well before the certificate
  ends. Nobody has seen it happen yet.
- `make demo-backup` and a restore.
- Memory and disk use under real use, and what the machine takes from the credit per day.
- A restart of the machine: do all containers come back by themselves?

## Oracle Always Free (not used)

The plan named Oracle first, because its free machines cost nothing for ever. The server
went to Azure instead. For whoever tries Oracle later, what is different there:

- Shape `VM.Standard.A1.Flex` with 2 OCPU and 4 GB, image Ubuntu 24.04 "aarch64". The
  processor is ARM. The workflow "ARM images" has shown that the stack builds and starts
  on ARM.
- Oracle may take back a free machine that is idle for 7 days. One of its three signs is
  memory use under 20%, so do not take more memory than the stack uses.
- "Out of host capacity" is a common answer for free machines. Try another availability
  domain, or later. Do not upgrade the account to get one.
- **Two firewalls.** The security list of the subnet in the console, and `iptables` on the
  machine, which refuses everything but SSH in Oracle's Ubuntu image:

  ```
  sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
  sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
  sudo netfilter-persistent save
  ```

None of this was tried.
