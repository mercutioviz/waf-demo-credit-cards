# waf-demo-credit-cards

A carding attack lab for Barracuda WAF-as-a-Service demos. A deliberately
unprotected Tek Gear checkout form, four attacker tiers that escalate against
it, and a live dashboard showing the victim's side of the attack.

Built for the case where a customer's payment form is being abused by bots
testing stolen cards (OWASP OAT-001 Carding and OAT-010 Card Cracking).

---

> ## ⚠ Authorised use only
>
> **This repository contains working attack tooling and a deliberately
> vulnerable web application.**
>
> - Run the scripts in `attack/` **only** against systems you own or have
>   **explicit written permission** to test. Unauthorised access to a computer
>   system is a criminal offence in most jurisdictions, including under the US
>   Computer Fraud and Abuse Act and the UK Computer Misuse Act 1990. Testing a
>   third party's payment form without authorisation may additionally
>   constitute payment fraud.
> - **Never supply real cardholder data.** Every card here is synthetic and the
>   issuer is a local fake. The bundled app stores data in memory in the clear,
>   is not PCI-DSS compliant, and must never process genuine payments.
> - **Do not expose `app/` on a public network** without a WAF in front of it or
>   an ACL restricting access. It has no rate limiting, no bot detection and no
>   CSRF protection, by design.
> - This is demonstration material, **not a supported Barracuda product**. It is
>   not part of any Barracuda product and is not covered by any support
>   agreement or SLA. Please don't raise Support cases about it.
> - Provided **without warranty of any kind**. You are responsible for how you
>   use it.
>
> Full terms in [`NOTICE`](NOTICE) and [`LICENSE`](LICENSE).

---

## Why it is built as a ladder

A single on/off WAF toggle makes a weak carding demo, because the honest answer
is that **rate limiting alone does not stop carding**. Each tier here defeats the
control that stopped the one below it:

| Tier | Attacker | Stopped by |
|---|---|---|
| 1 | Blind POST flood, one IP | Brute Force Prevention |
| 2/3 | Session-aware, throttled, UA rotation | Bot Protection (TLS fingerprint, UA analysis) |
| 4 | Headless Chromium | Advanced Bot Protection (browser integrity, device velocity) |
| 5 | Card cracking against one PAN | Brute force + a developer fix the WAF does not own |

The prospect watches each control get defeated until bot fingerprinting ends it.
That structure is what makes the Advanced Bot Protection case, and it survives
the objection a one-toggle demo invites.

## Quick start

For a host that already has Docker and a populated `.env`:

```bash
make build
make up
```

Starting from a bare VM instead? Work through
[Standing it up from scratch](#standing-it-up-from-scratch) below.

The SA playbook is `docs/demo-script.md`. Read that before running a live demo.

## Prerequisites

### Host

| | Minimum | Notes |
|---|---|---|
| OS | Debian 12/13 or Ubuntu 22.04/24.04 | Anything that runs Docker Engine works; the commands below are apt-based |
| vCPU | 2 | |
| RAM | 2 GB to run, **4 GB to build** | `caddy/Dockerfile` compiles Caddy from source with xcaddy — a Go build is the memory peak, not the running stack, which idles around 400 MB |
| Disk | 20 GB | Images total roughly 2 GB; Chromium adds ~450 MB if you run tier 4 on the host |
| Public IP | static | An Elastic IP on AWS, a static public IP on Azure. A dynamic IP breaks the A record every time the instance stops |

A `t3.small` is enough to run the lab if you build elsewhere or accept swap
during the build; `t3.medium` is the comfortable choice.

### Software on the host

- Docker Engine 20.10+ with the Compose plugin (`docker compose`). The Makefile
  falls back to a legacy `docker-compose` binary if that is what you have.
- `git`, `make`, `curl`.

Nothing else. The app and Caddy build inside containers, so the host needs no
Python, Go or Node toolchain. Python on the host is needed only if you run the
attack scripts there — see step 7.

### Network

| Port | Protocol | Source | Why |
|---|---|---|---|
| 22 | TCP | your IP only | SSH |
| 80 | TCP | `0.0.0.0/0` | ACME HTTP-01 challenge and the HTTPS redirect. Required unless you use a `dns01-*` TLS mode |
| 443 | TCP | `0.0.0.0/0` | `$INSECURE_HOST` — public on purpose; this is the unprotected side of the demo |
| 443 | UDP | `0.0.0.0/0` | HTTP/3. Optional |
| 8081 | TCP | **Barracuda WaaS source ranges only** | the WaaS origin. See the warning in step 2 |

### Accounts and external setup

- A DNS zone you can create records in, for both hostnames.
- A Barracuda WaaS tenant, with the **Advanced Bot Protection entitlement** if
  you intend to demonstrate tier 4.
- DNS provider API credentials **only** if port 80 cannot be opened and you need
  a `dns01-*` TLS mode. The default `http01` needs none.

## Standing it up from scratch

Worked through on a fresh Debian 13 (trixie) instance on AWS. Azure differs only
in step 2.

### 1. Install Docker Engine and the Compose plugin

Debian's own `docker.io` package lags and ships no Compose plugin, so use
Docker's repository:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git make

sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg \
     -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io \
     docker-buildx-plugin docker-compose-plugin
```

Then let your user run Docker without `sudo`:

```bash
sudo usermod -aG docker $USER
newgrp docker          # or log out and back in
docker compose version # confirm the plugin is present
```

### 2. Open the firewall

Create the rules from the [Network](#network) table on the instance's security
group (AWS) or NSG (Azure).

**`:8081` must be restricted to Barracuda WaaS source ranges.** It is the origin
behind the WAF; if a prospect can reach it directly, the protected half of the
demo proves nothing. Do this in the cloud firewall, not with `ufw` — Docker
publishes ports through forwarding rules that never traverse the chain `ufw`
filters, so `ufw deny 8081` reports success while the port stays open to the
internet. `docs/deployment.md` has the `DOCKER-USER` rules to use if you have no
cloud firewall.

On AWS, attach an **Elastic IP** now, before creating DNS records.

### 3. Create the DNS records

| Record | Type | Points at |
|---|---|---|
| `$INSECURE_HOST` | A | the host's public IP |
| `$SECURE_HOST` | CNAME | your WaaS endpoint (`app######.prod.cudawaas.com`) |

The CNAME needs a value WaaS gives you in step 8, so create the A record now and
come back for the CNAME. Any provider can do both — they are ordinary records.

### 4. Clone and configure

```bash
git clone https://github.com/mercutioviz/waf-demo-credit-cards.git
cd waf-demo-credit-cards
cp .env.example .env
```

Edit `.env`. At a minimum set the four hostname values and a secret of your own:

```bash
INSECURE_HOST=insecure.pay.yourdomain.com
SECURE_HOST=secure.pay.yourdomain.com
ACME_EMAIL=you@yourdomain.com
LAB_DOMAINS=.yourdomain.com
LAB_SECRET=<any non-empty string, but keep it stable>
TLS_MODE=http01
```

`LAB_SECRET` seeds the fake issuer, so changing it changes which test cards
authorize. Pick one and leave it alone, or demos stop being repeatable.
`LAB_DOMAINS` is the allowlist the attack scripts refuse to run outside of — it
must cover `$INSECURE_HOST`.

Leave the `AWS_*`, `GODADDY_*` and `CLOUDFLARE_*` blocks empty unless you chose a
`dns01-*` mode. `.env` is gitignored; do not commit it.

### 5. Build and start

```bash
make build     # several minutes: this compiles Caddy from source
make up
make ps
```

### 6. Verify before going further

Compose reads `.env` on its own, but your shell does not, so load it before
using `$INSECURE_HOST` and `$SECURE_HOST` in commands:

```bash
set -a; . ./.env; set +a
```

```bash
curl -sS https://$INSECURE_HOST/healthz                          # public path
curl -sS -H "Host: $SECURE_HOST" http://localhost:8081/healthz   # WaaS origin
curl -sS http://localhost:8081/                                  # expect: Not found
```

The first proves DNS, the firewall and certificate issuance all worked. If it
fails, `make logs` and the certificate section of `docs/deployment.md` are the
place to start — a bad A record or a closed port 80 is the usual cause.

Then open `https://$INSECURE_HOST/ops` in a browser.

### 7. Install the attack tooling

**Run the attack scripts from your laptop where you can**, not from the demo
host. The traffic then actually traverses WaaS, and tier 4's headless Chromium
does not compete with the app for the instance's two cores mid-demo.

Either way, Debian 13 and Ubuntu 24.04 enforce PEP 668, so a plain
`pip install` into the system Python fails with `externally-managed-environment`.
Use a virtualenv:

```bash
sudo apt-get install -y python3-venv          # host only; skip on a laptop that has it
python3 -m venv ~/.venvs/carding
source ~/.venvs/carding/bin/activate
pip install -r attack/requirements.txt
```

All dependencies ship prebuilt wheels for Python 3.13, so no compiler is needed.
Remember to `source ~/.venvs/carding/bin/activate` in every new shell.

Tiers 1, 2/3 and 5 need nothing further. Tier 4 also needs a browser binary:

```bash
playwright install chromium
```

If Chromium then fails to launch for want of system libraries, try
`playwright install --with-deps chromium`. The pinned Playwright predates
Debian 13, so its dependency installer may not recognise trixie — if it refuses,
run tier 4 from a laptop rather than chasing the library list.

### 8. Create the WaaS application

In the WaaS console, create an application with origin `<host-ip>:8081` and
**preserve the Host header** — Caddy routes on it, and the origin returns
`Not found` to anything else. Take the endpoint hostname WaaS shows you and
create the `$SECURE_HOST` CNAME from step 3.

Configure the rungs **but leave them disabled**; the demo turns them on one at a
time. `configs/waf/README.md` has the per-rung policy notes.

### 9. First run

```bash
source ~/.venvs/carding/bin/activate
set -a; . ./.env; set +a      # exports LAB_SECRET and the hostnames
python3 attack/t1_blast.py --target https://$INSECURE_HOST --count 500
```

Attacking from a laptop, where there is no `.env`, set both values by hand.
`LAB_DOMAINS` matters as much as the secret: it defaults to `.democuda.org`, so
without it the scripts refuse your hostname as off-allowlist.

```bash
export LAB_SECRET=<same value as the host's .env>
export LAB_DOMAINS=.yourdomain.com
python3 attack/t1_blast.py --target https://insecure.pay.yourdomain.com --count 500
```

Watch `https://$INSECURE_HOST/ops` while it runs. `make reset` zeroes both
dashboards between attempts.

`LAB_SECRET` must match `.env` exactly — the scripts derive each card's expiry
and CVV the same way the issuer does, so a mismatch means every attempt returns
decline code 05 and the run looks broken.

## Topology

```
Internet
  ├─ insecure.pay.democuda.org ─ A ─→ host:443 ─ Caddy ─→ checkout-insecure  (no WAF)
  └─ secure.pay.democuda.org ─ CNAME ─→ Barracuda WaaS ─→ host:8081 ─ Caddy ─→ checkout-secure
```

Both instances run the same image and share `LAB_SECRET`, so a card that is live
on one is live on the other and the before/after comparison is like-for-like.
They differ only by `INSTANCE_NAME`, which `/ops` displays so two browser panes
are tellable apart.

All state is in-memory. There is no database and no volumes — `make reset` or
the dashboard button zeroes a run instantly, which is what you actually need
between demo attempts.

### Ports

| Port | Use |
|---|---|
| 80 | Caddy, redirects to HTTPS |
| 443 | Caddy, `insecure.pay.democuda.org` |
| 8081 | Caddy, WaaS origin for `secure.pay.democuda.org` |

Port 8081 rather than the usual 8080 because `waf-training-wordpress` already
holds 8080 and 8443 on this host. Caddy binds 80 and 443, so this stack and
`waf-firing-range` cannot run at the same time.

8081 is not free by default either: `waf-training-wordpress` also defines a
`phpmyadmin` service on `8081:80`. It is normally not running, so the clash only
appears if someone brings that stack fully up — check the port before `make up`.

## Deploying in your own environment

Nothing here requires AWS or a particular DNS provider. The hostnames and the
certificate strategy both come from `.env`:

```bash
TLS_MODE=http01
INSECURE_HOST=insecure.pay.yourdomain.com
SECURE_HOST=secure.pay.yourdomain.com
ACME_EMAIL=you@yourdomain.com
LAB_DOMAINS=.yourdomain.com
```

```bash
make down && make up
```

`TLS_MODE` picks how Caddy gets a certificate for the insecure hostname — the
secure side never needs one, since WaaS terminates TLS at its edge:

| Mode | Needs | Use when |
|---|---|---|
| `http01` | port 80 open, an A record | **most deployments** — no DNS API credentials, works with any provider including GoDaddy and Barracuda DNS Zones |
| `dns01-route53` | AWS API keys | port 80 cannot be opened |
| `dns01-godaddy` | GoDaddy API token | port 80 cannot be opened |
| `dns01-cloudflare` | Cloudflare scoped token | port 80 cannot be opened |
| `internal` | nothing | offline app work; **WaaS cannot reach the origin, so the secure half of the demo will not work** |

**[`docs/deployment.md`](docs/deployment.md) is the full guide** — per-provider
setup, a walkthrough for Barracuda WaaS DNS Zones, how to add a DNS provider
that isn't bundled, and how to verify issuance worked.

`localhost` and `127.0.0.1` stay permitted regardless of `LAB_DOMAINS`, so you
can always test a container directly. Example commands throughout these docs use
the `democuda.org` defaults.

## What cannot be automated

Four steps live outside the repo and have to be done by hand, whatever your
provider. They are steps 2, 3 and 8 of
[Standing it up from scratch](#standing-it-up-from-scratch):

1. **DNS** — the A record for `$INSECURE_HOST`, the CNAME for `$SECURE_HOST`.
2. **Cloud firewall** — `:443` from anywhere; `:8081` from Barracuda WaaS source
   ranges only.
3. **WaaS console** — the application, its origin, and Host header preservation.
4. **ABP entitlement** — confirm it if you intend to demonstrate tier 4.

See `configs/waf/README.md` for the per-rung policy notes.

## Safety

- Every card is synthetic, generated against published sandbox BIN ranges.
- The issuer is a local fake. Liveness, expiry and CVV derive from
  `HMAC-SHA256(LAB_SECRET, PAN)` — repeatable here, meaningless anywhere else.
- No payment network is involved and no real card data exists in this lab.
- `/ops` only ever displays a masked PAN (first six, last four).
- Every attack script prints an authorised-use banner before it does anything.
- The scripts refuse any host outside `*.democuda.org` and localhost. `--force`
  overrides the allowlist but **cannot be used alone** — it requires
  `--authorization '<engagement, ticket or permission reference>'`, which is
  echoed into the run's output. Stating who authorised the test is cheap; it
  makes an unconsidered run take a deliberate step.

`LAB_SECRET` is never committed. `.env` is gitignored.

## Layout

```
app/        Flask checkout, fake issuer, telemetry, /ops dashboard
attack/     The four attacker tiers plus shared card/dump helpers
brand/      Tek Gear assets, vendored from waf-firing-range
caddy/      Custom Caddy build (bundled DNS providers), one Caddyfile per TLS mode
configs/    WaaS policy notes, one section per demo rung
docs/       SA demo script
```

## Related

- `waf-firing-range` — deliberately vulnerable apps for kast regression testing.
  This repo borrows its conventions and Tek Gear brand, but is standalone.

## Licence

[Apache License 2.0](LICENSE). See [`NOTICE`](NOTICE) for the attribution and
security-tooling notice, which Apache-2.0 §4(d) requires redistributors to
carry — so the authorised-use terms travel with any fork.

Apache-2.0 rather than MIT for three reasons that matter to a public repository
of offensive tooling: an express patent grant, a trademark clause (§6) so a fork
cannot imply Barracuda endorsement, and a more explicit limitation of liability
(§§7–8) than MIT's single sentence.

Note that no OSI-approved licence can restrict *how* software is used — a
licence that did would not be open source. The licence here limits liability;
the `NOTICE`, the runtime banners, and the target allowlist are what address
misuse. They are separate layers doing separate jobs.
