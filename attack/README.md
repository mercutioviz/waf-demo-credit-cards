# attack — carding simulations

Five attacker tiers against the Tek Gear checkout. Each one defeats the control
that stopped the tier below it, which is what turns a single on/off WAF toggle
into a demo with a narrative.

Crossing all of them is `--egress`, which decides where the requests appear to
come from. That is a transport property rather than a rung on the ladder, so it
is a flag on every tier instead of a tier of its own — see
[Egress](#egress-where-the-requests-come-from).

## ⚠ Authorised use only

**These are working payment-fraud simulations.** Run them only against systems
you own, or for which you hold **explicit written permission** to conduct
security testing.

Unauthorised access to a computer system is a criminal offence in most
jurisdictions, including under the **US Computer Fraud and Abuse Act** and the
**UK Computer Misuse Act 1990**. Testing a third party's payment form without
authorisation may additionally constitute payment fraud. Having a copy of this
code is not a defence, and neither is "it was only a test".

Read [`../NOTICE`](../NOTICE) before using anything here.

## Why these are safe to publish

They are built to be useless outside a lab:

- **Synthetic cards only**, generated against published sandbox BIN ranges.
  No real PAN is ever handled, and none should ever be supplied.
- **The issuer is a local fake.** "Approved" means an HMAC of `LAB_SECRET`
  crossed a threshold. There is no payment network, and a verdict here means
  nothing anywhere else.
- **The target is allowlisted.** `labcards.guard_target()` refuses any host
  outside `LAB_DOMAINS` (default `.democuda.org`), plus `localhost` and
  `127.0.0.1`, which are always permitted because loopback cannot reach anyone
  else's system.
- **`--force` cannot be used alone.** Overriding the allowlist also requires
  `--authorization '<engagement, ticket or permission reference>'`, which is
  echoed into the run's output:

  ```
  python3 t1_blast.py --target https://shop.client.example \
      --force --authorization 'PENTEST-4412, scope signed 2026-11-01'
  ```

  This is friction, not security — anyone can type a string. The point is that
  it makes running against a non-lab host a deliberate act with a written
  reason, rather than a flag someone adds without thinking.
- **Every script prints an authorised-use banner** to stderr before it runs.

## Setup

```bash
pip install -r requirements.txt

# Tier 4 only. --with-deps installs the ~15 system libraries Chromium needs and
# so wants root; without it the browser downloads but will not start on a clean
# Debian or Ubuntu host.
playwright install --with-deps chromium

# Load the lab's settings: LAB_SECRET for the dump, LAB_DOMAINS for the
# target allowlist, LAB_TARGET to override the default --target.
set -a; . ../.env; set +a
```

`--secret` must match the target's `LAB_SECRET`. The dump generator uses it to
build *internally consistent* records — accurate expiry and CVV alongside each
PAN, the way a real stolen dump looks. It does not reveal which cards are live;
only submitting them tells you that, which is the entire point of carding.

## The tiers

| Script | Threat | Beats | Stopped by |
|---|---|---|---|
| `t1_blast.py` | OAT-001 | nothing | Brute Force Prevention |
| `t2_slowroll.py` | OAT-001 | rate limiting, form protection | Bot Protection (TLS fingerprint, UA analysis) |
| `t3_swarm.py` | OAT-001 | per-IP limits, at full speed | Bot Protection (same fingerprint, any number of addresses) |
| `t4_browser.py` | OAT-001 | JS challenges | Advanced Bot Protection (browser integrity, device velocity) |
| `t5_crack.py` | OAT-010 | — | Brute Force Prevention + URL-aware scoring |

### t1 — naive blast

No session, no referrer, maximum concurrency. What every unprotected form meets
first.

```bash
python3 t1_blast.py --target https://insecure.pay.democuda.org --count 500 --workers 16
```

### t2 — session-aware slow roll

Browses first, keeps cookies, carries forward every hidden field the server or
WAF injects, rotates User-Agent, jitters its pacing, and stays under a plausible
rate limit. Demonstrates that rate limiting buys time rather than safety.

```bash
python3 t2_slowroll.py --target https://secure.pay.democuda.org --count 200 --rate 0.5
```

### t3 — the swarm

The same patient bot, arriving from everywhere at once. Tier 2 defeats a per-IP
rate limit by being slow; tier 3 defeats it by being plural, and so gives up
nothing in speed. Twenty-four sources at 0.2/s each is 4.8/s in aggregate, while
no single source ever approaches a threshold written for one shopper.

Both belong in the demo because they fail the control for different reasons.
Tier 2 shows that rate limiting buys time. Tier 3 shows it was never measuring
the right thing.

```bash
# One host holding several addresses
python3 t3_swarm.py --target https://secure.pay.democuda.org \
    --egress bind --bind-ips 10.0.0.4,10.0.0.5,10.0.0.6

# Many hosts, one address each, no coordinator
python3 t3_swarm.py --target https://secure.pay.democuda.org \
    --count 480 --shards 24 --shard 7 --seed 11
```

**Sharding needs no control channel.** `build_dump()` is deterministic in
`(count, secret, seed)`, so every node generates the identical dump and takes a
disjoint slice of it. Give every node the same `--seed` and its own `--shard`.
Nothing beacons anywhere, and this repository contains no command-and-control.

`--count` is the size of the **whole** dump, not the node's share: `--count 480
--shards 24` gives each node twenty cards. `--rate` is likewise per node — the
run header prints the aggregate so there is no arithmetic to do on stage.

Watch `/ops` rather than the node logs. **Distinct sources** and **busiest
source** are the two numbers that carry this tier: 480 attempts against a
busiest-source count of 20 is the entire argument, and the dashboard is the
aggregator precisely so that no reporting channel has to exist.

Against Bot Protection this ends exactly where tier 2 ends, because a TLS
fingerprint is wrong from any number of addresses. Say so before a prospect
does — distribution beats the controls that count, not the controls that look,
and that is the honest setup for tier 4.

### t4 — headless browser

Real Chromium, so a JS challenge is solved automatically. What it cannot hide is
one device testing card after card.

```bash
python3 t4_browser.py --target https://secure.pay.democuda.org --count 50 --headed
```

Use `--headed` on a demo screen — watching the form fill itself lands better
than a scrolling log. `--cards-per-context 0` (the default) keeps a single
fingerprint for the whole run, which is the case device-level velocity should
catch.

### t5 — card cracking

One PAN, no expiry, no CVV. Because the app returns code 54 for a wrong expiry
and 82 for a wrong CVV, the search splits in two: at most 48 requests to find
the expiry, then at most 1,000 for the CVV. Roughly 520 on average against
48,000 for a naive sweep.

```bash
python3 t5_crack.py --target https://insecure.pay.democuda.org --pan 4111117066907437
```

Feed it a PAN that `t1_blast.py` already confirmed is live — a dead card returns
code 05 to everything and the script will say so and stop.

Unlike the other tiers, this one is a sequential search that reads meaning into
every answer, so it does not simply count a failure and carry on. A probe that
comes back as a reset, a timeout or a 5xx is retried up to three times; three in
a row means the endpoint has stopped answering, and the run halts, prints why,
and reports the tally it has. Anything found in phase 1 is still printed, so a
run cut off during the CVV search shows the recovered expiry.

## Egress — where the requests come from

`--egress` is available on every tier, because how many addresses an attack
arrives from is independent of how cleverly it behaves. Keeping the two separate
is what lets the demo reach the configuration no single control answers: a real
browser, on a fresh device, from an address nothing has seen before.

| Mode | Flags | What it is |
|---|---|---|
| `direct` | — | The host's own address. The default, and what a fleet node uses |
| `bind` | `--bind-ips` | One local source address per session, for a host holding several |
| `proxy` | `--proxy-url`, `--proxy-list` | A forward proxy per session |
| `tor` | `--tor-host`, `--tor-port` | Stream-isolated Tor circuits |
| `spoof` | `--spoof-ips` | Claimed `X-Forwarded-For`. Local development only |

The identity rotates where the tier rotates its cookie jar, never mid-checkout —
a shopper whose address changes between the `GET` and the `POST` is an anomaly
in its own right. Tier 1 never rotates at all; one identity and maximum noise is
what makes it tier 1.

**Every backend here tunnels TCP, and that is deliberate.** A bound source
address or a SOCKS proxy carries the tier's own TLS handshake end to end, so the
fingerprint WaaS scores is the one the tier generated. Routing through something
that terminates TLS and re-originates it — an API Gateway relay, a CDN worker —
would hand the WAF a pristine handshake belonging to the relay. Bot Protection
would not fire, and the demo would appear to show WaaS failing at a rung it
actually passes. There is no reverse-proxy backend for that reason.

### Tor

One daemon with `SocksPort 9050 IsolateSOCKSAuth` is all that is needed: a
distinct SOCKS credential gives a distinct circuit, and so a distinct exit
address. `--egress tor` rotates the credential for you.

Expect it to die at rung 0 or rung 1 regardless of the tier above it, because
WaaS IP Reputation carries anonymiser and Tor categories. That is worth thirty
seconds of airtime on its own — it is exactly why real carding runs do not come
from Tor — but do not reach for it when the point is to defeat per-IP rate
limiting. Use `bind`, or a fleet.

Tier 4 cannot use it: Chromium cannot authenticate to a SOCKS5 proxy, and the
isolation lives in the credential. The script says so and exits before launching
the browser rather than three contexts into a run.

### spoof is not a demo

`--egress spoof` changes a header and nothing else. Every packet still leaves
from one machine, so it exercises the dashboard's counting and nothing about the
WAF's ingress. It exists so the app-side work can be built and checked on a
laptop before anyone files a spot-quota request or pays for an address:

```bash
python3 t3_swarm.py --target http://127.0.0.1:5000 --count 60 --shards 3 --shard 0 \
    --egress spoof --spoof-ips 198.51.100.10,203.0.113.20,192.0.2.30
```

It only reaches the app when nothing trustworthy is in front of it, so point it
at Flask directly. Behind Caddy the header is appended to rather than believed
and these values are correctly ignored — that is the system working. Do not set
`CLIENT_IP_TRUSTED_HOPS=0` to make it "work" on a host a prospect can see.

## Reading the output

Every tier prints the same scoreboard. The outcome vocabulary is what matters
once a WAF is in the path:

- `approved` — a live card was found. The attacker won this request.
- `declined:NN` — the form answered honestly. The attacker learned something.
- `blocked` — the WAF rejected the request. The mitigation is working.
- `challenge` — neither marker was present, usually a JS challenge or an
  interstitial. Also a win for the defence against a non-browser client.

Each entry is `outcome=count`, so `declined:05=17` is seventeen attempts that
came back with decline code 05.

`NN` is the issuer's response code, and which one it is decides how much the
attacker learns:

| Code | Meaning | What it tells the attacker |
|---|---|---|
| `14` | Invalid card number | The PAN fails Luhn. Nothing. |
| `05` | Do not honour | The card is dead. The ordinary answer for most of a dump. |
| `54` | Expired card | The card is live, the expiry is wrong. |
| `82` | Invalid security code | The card is live, the expiry is right, the CVV is wrong. |

The gap between 54 and 82 is the oracle `t5_crack.py` exploits — see
`app/README.md`.

A failure with no usable response gets its own bucket, because "the edge dropped
the bot" and "the origin fell over" mean opposite things on a demo screen:

- `error:5xx` — the server answered, with a 500-class status. Suspect the app.
- `error:timeout` — no answer inside `--timeout`. Usually rate limiting or a
  tarpit at the edge.
- `error:conn` — the connection was refused, reset or failed TLS. Usually the
  WAF closing on the client, or the origin being unreachable.
- `error:proxy` — the egress failed, not the target. See below.
- `error:other` — anything else the transport raised.

On the secure host, `error:timeout` and `error:conn` count as mitigation; on the
insecure host they usually mean the lab itself is unhealthy.

Tier 4 reaches the same buckets by a different route. Chromium reports every
transport problem as a `net::ERR_*` name inside one generic error type, so the
name is read and mapped — `ERR_PROXY_CONNECTION_FAILED` to `error:proxy`,
`ERR_CONNECTION_REFUSED` to `error:conn`. The scoreboard reads identically
whichever tier produced it.

`error:proxy` never counts as mitigation, which is why it has its own bucket. A
proxy drops connections on its own account all day, and those failures arrive
looking exactly like `error:conn`. Without the split, a run through a flaky
egress would credit the WAF with blocks nothing ever made — in front of a
prospect, on a slide. If this bucket is filling up, fix the transport before
reading anything at all into the run.

A run that ends `blocked=500 approved=0` is the slide you want.
