# Deploying in your own environment

This lab was built against Route53, but nothing about it requires AWS. This
guide covers standing it up with whatever DNS you already have.

## Prerequisites

This guide assumes the host is already built and the stack already starts. If
you are beginning from a bare VM, work through **Standing it up from scratch**
in the [README](../README.md#standing-it-up-from-scratch) first — it has the
Docker install, the firewall rules and the `.env` walkthrough, and does not
repeat them here.

In short, you need:

- A host with Docker Engine 20.10+ and the Compose plugin, plus `git`, `make`
  and `curl`. 2 vCPU and 4 GB RAM, the latter because `make build` compiles
  Caddy from source.
- A **static** public IP, reachable from the internet on 80, 443 and 8081.
- A DNS zone you can create an A record and a CNAME in.
- A Barracuda WaaS tenant. Advanced Bot Protection entitlement only if you
  intend to demonstrate tier 4.
- DNS provider API credentials **only** if you cannot open port 80 — see "Pick
  a TLS mode" below. The default `http01` needs none.

The host needs no Python, Go or Node toolchain: the app and Caddy both build
inside containers. Python on the host is needed only to run the attack scripts
there, which is not the recommended place to run them.

## The only hard requirement

**WaaS must be able to reach your origin over the public internet.** Everything
else is negotiable. If the origin is only reachable on your LAN or via a
`/etc/hosts` entry, you can develop against the app but you cannot demonstrate
the WAF, which is the entire point.

So you need:

| Record | Type | Points at | Who creates it |
|---|---|---|---|
| `$INSECURE_HOST` | A | your host's public IP | you, at your DNS provider |
| `$SECURE_HOST` | CNAME | the WaaS endpoint (`app######.prod.cudawaas.com`) | you, from the value WaaS shows you |

Any DNS provider can do both. They are ordinary records created in a web
console.

## Pick a TLS mode

The one thing that *can* need DNS API access is the certificate for
`$INSECURE_HOST`. Set `TLS_MODE` in `.env`.

**`$SECURE_HOST` never needs a certificate from you** — WaaS terminates TLS at
its edge and talks plain HTTP to your origin on `:8081`. So this decision only
ever concerns the insecure hostname.

```
Is port 80 reachable from the internet on your host?
├─ Yes  -> TLS_MODE=http01          <- the right answer for most people
└─ No   -> does your DNS provider have a Caddy module?
           ├─ Route53     -> TLS_MODE=dns01-route53
           ├─ GoDaddy     -> TLS_MODE=dns01-godaddy
           ├─ Cloudflare  -> TLS_MODE=dns01-cloudflare
           └─ anything else (incl. Barracuda DNS Zones)
                          -> open port 80 and use http01, or see
                             "Other DNS providers" below
```

A `dns01-*` mode must name the provider that actually hosts the zone, which is
not always the cloud the host runs in. Check before choosing:

```bash
dig +short NS yourdomain.com
```

Copying a `.env` from another lab is the usual way this goes wrong: the
hostnames get updated and `TLS_MODE` does not, leaving `dns01-route53` pointed
at a zone served by Azure DNS. No set of credentials fixes that.

### `http01` (default)

Caddy answers the ACME challenge over port 80. **No DNS API credentials at
all.** Works with GoDaddy, Barracuda WaaS DNS Zones, Namecheap, a registrar's
web console — anything, because Caddy never talks to your DNS provider.

Requirements:

- An A record for `$INSECURE_HOST` resolving to your host **before** `make up`.
  Caddy will fail issuance and retry if the name does not resolve yet.
- Inbound **port 80** open from the internet. Let's Encrypt validates from its
  own infrastructure, so an ACL restricted to your office IP will not work.
- Inbound **port 443** open, for the demo itself.

```bash
TLS_MODE=http01
INSECURE_HOST=insecure.pay.yourdomain.com
SECURE_HOST=secure.pay.yourdomain.com
ACME_EMAIL=you@yourdomain.com
LAB_DOMAINS=.yourdomain.com
```

### `dns01-godaddy`

Only worth it when port 80 cannot be opened. Create an API key at
<https://developer.godaddy.com/keys> and combine it as `KEY:SECRET`:

```bash
TLS_MODE=dns01-godaddy
GODADDY_API_TOKEN=dL9...:Uk3...
```

GoDaddy gates production API access on account tier, and keys from the OTE
(test) environment will not work against production DNS. If the key will not
authenticate, open port 80 and use `http01` rather than fighting it.

### `dns01-route53` / `dns01-cloudflare`

```bash
TLS_MODE=dns01-route53
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=us-east-1
```

```bash
TLS_MODE=dns01-cloudflare
# Scoped token with Zone:DNS:Edit. The legacy Global API Key will NOT work.
CLOUDFLARE_API_TOKEN=...
```

Either needs permission to write TXT records in the zone containing
`$INSECURE_HOST`.

### `internal`

Caddy issues from its own local CA. No public DNS, no ACME, no internet.

```bash
TLS_MODE=internal
INSECURE_HOST=insecure.pay.cudalab.test
SECURE_HOST=secure.pay.cudalab.test
LAB_DOMAINS=.cudalab.test
```

```
# /etc/hosts
127.0.0.1  insecure.pay.cudalab.test  secure.pay.cudalab.test
```

Attack scripts need `--insecure` to accept the local CA:

```bash
python3 t1_blast.py --target https://insecure.pay.cudalab.test --count 200 --insecure
```

**WaaS cannot reach an origin that only resolves on your laptop**, so the secure
half of the demo does not work in this mode. Use it to build, modify or rehearse
against the unprotected side, then switch to `http01` for anything a customer
will see.

## Using Barracuda WaaS DNS Zones

If you host the zone in WaaS itself, this gets simpler, not harder — you manage
both records in the same console as the application.

1. **DNS Zones > Add DNS Zone**, enter your domain.
2. Optionally import existing records.
3. At your registrar, **change the NS records** to the nameservers WaaS gives
   you. Propagation takes up to a few hours; nothing below works until it lands.
4. In the WaaS DNS zone, add an **A record** for `insecure.pay.<domain>`
   pointing at your host's public IP.
5. Create the WaaS **application** for `secure.pay.<domain>` with origin
   `<your-host-ip>:8081`. With the zone hosted in WaaS you can use an
   application pointer instead of hand-entering the CNAME.
6. Set `TLS_MODE=http01`. **There is no Caddy DNS module for Barracuda DNS
   Zones**, so DNS-01 is not available — but you do not need it.

Two caveats worth knowing in advance:

- **Record count is capped by your licence plan.** This lab needs two. Check
  your plan if the zone is already busy.
- Barracuda's documentation warns not to reuse a domain across multiple WaaS
  applications when its DNS is WaaS-managed, and not to import snapshots
  containing the same domain. Give the lab its own subdomain.

## Other DNS providers

Caddy has modules for most providers at <https://github.com/caddy-dns>. Caddy
has **no runtime plugin loading**, so a provider must be compiled in. Add a line
to `caddy/Dockerfile`:

```dockerfile
RUN xcaddy build \
    --with github.com/caddy-dns/route53 \
    --with github.com/caddy-dns/godaddy \
    --with github.com/caddy-dns/cloudflare \
    --with github.com/caddy-dns/YOURPROVIDER
```

Then copy `caddy/Caddyfile.dns01-godaddy` to
`caddy/Caddyfile.dns01-yourprovider`, change the `dns` line to match that
module's syntax, set `TLS_MODE=dns01-yourprovider`, and `make build && make up`.

Verify the module compiled in:

```bash
docker run --rm waf-demo-credit-cards_caddy:latest caddy list-modules | grep dns.providers
```

## Hosting the origin somewhere other than Azure

Nothing is Azure-specific; the stack is Docker Compose and needs a public IP
with ports 80, 443 and 8081 reachable. The only platform-specific step is the
firewall rule restricting `:8081` to Barracuda WaaS source ranges — an NSG on
Azure, a security group on AWS. Do not skip it: if a prospect can reach the
origin directly, the "protected" side of the demo is arguable.

Prefer a cloud firewall that sits in front of the VM. A host firewall is the
awkward case, because **`ufw` does not filter Docker-published ports**. Compose
publishing `8081:8081` makes Docker write its own DNAT and forwarding rules, and
that traffic is forwarded rather than delivered locally, so it never traverses
the `INPUT` chain where ufw's rules live. `ufw deny 8081` therefore reports
success while the origin stays reachable from the internet — the worst possible
failure mode for this particular port, since nothing looks wrong until a
prospect browses straight past the WAF.

On a bare VM, filter in the `DOCKER-USER` chain, which Docker consults before
its own forwarding rules. Insert the deny first; `-I` prepends, so the allow
ends up above it:

```bash
iptables -I DOCKER-USER -p tcp --dport 8081 -m conntrack --ctstate NEW -j DROP
iptables -I DOCKER-USER -s <waas-source-range> -p tcp --dport 8081 \
         -m conntrack --ctstate NEW -j ACCEPT    # repeat per range
```

These do not survive a reboot on their own — persist them with
`iptables-persistent` or a systemd unit, or the origin quietly reopens the next
time the host restarts. Verify from somewhere outside the allowed ranges, not
from the host:

```bash
curl -sS --max-time 5 -H "Host: $SECURE_HOST" http://<host-ip>:8081/healthz
```

A timeout is the correct result. A reply means the restriction is not in place,
whatever the firewall tool reports.

Port 8081 rather than 8080 is a local accident of the original host, where
another stack held 8080. If 8080 is free for you, change it in
`docker-compose.yml` and `caddy/origin.caddyfile` together.

On that original host 8081 is not uncontested either: `waf-training-wordpress`
defines a `phpmyadmin` service on `8081:80` with no profile guarding it, so
bringing that stack fully up claims the port. The container is usually absent,
which is why this surfaces as a demo-day failure rather than a build error.
Check the port is free before `make up`, not after.

## Checking it worked

```bash
make up
docker-compose logs caddy | grep -i "certificate obtained"   # TLS issuance
curl -s https://$INSECURE_HOST/healthz                        # public side
curl -s -H "Host: $SECURE_HOST" localhost:8081/healthz        # WaaS origin
curl -s localhost:8081/                                       # expect: Not found
```

## When the certificate never issues

The symptom is not an error page. Caddy aborts the handshake for a hostname it
holds no certificate for, so the failure looks like a broken TLS stack:

```
curl: (35) TLS connect error: ... tlsv1 alert internal error
```

with `ERR_SSL_PROTOCOL_ERROR` in a browser, while plain HTTP still answers a
308 redirect. That combination always means issuance failed. It is never a
cipher or protocol mismatch, and the app containers are not involved. The
reason is in the log:

```bash
docker compose logs caddy | grep -iE "obtain|challenge|error"
```

| Log signature | Cause |
|---|---|
| `InvalidClientTokenId` or `403` from a DNS API | credentials are wrong, or `TLS_MODE` names a provider that does not host the zone |
| `AccessDenied` from a DNS API | credentials are valid but cannot write TXT records in the zone |
| `Timeout during connect (likely firewall problem)` | using `http01` and Let's Encrypt cannot reach port 80 |
| `no such host` / NXDOMAIN | the A record does not resolve yet |

Two behaviours make this harder to read than it should be. Caddy falls back to
the Let's Encrypt **staging** CA after repeated failures to protect your
production rate limit, so a late success can yield a certificate browsers still
reject. And the retry backoff grows into hours — `retrying_in: 21600` is normal
after a day of failures. Restart Caddy once the cause is fixed rather than
waiting for the next attempt, which also returns it to the production CA:

```bash
docker compose up -d caddy
```

Test from outside every allowlist you maintain. If the host you curl from sits
in the security group and Let's Encrypt does not, your own probe succeeds while
validation times out, and the deployment looks healthy right up to the
handshake.
