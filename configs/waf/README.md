# configs/waf — WaaS policy notes

Working notes for configuring the `secure.pay.democuda.org` application in
Barracuda WAF-as-a-Service, one rung of the demo ladder at a time.

These are **notes, not exported policy files**. WaaS has no portable policy
export that round-trips cleanly between tenants, and the console's menu layout
shifts between releases — treat the control names below as the thing to search
for rather than a literal click path. Verify against
[the WaaS documentation](https://documentation.campus.barracuda.com/wiki/display/WAFAAS/)
for your tenant's version.

## Application setup

| Setting | Value |
|---|---|
| Hostname | `secure.pay.democuda.org` |
| Origin | `20.102.125.204:8081`, plain HTTP |
| Host header | **Preserve** — Caddy routes on it, so rewriting breaks the origin |
| TLS | Terminated at WaaS |

The Azure NSG must allow `:8081` **only** from Barracuda WaaS source ranges. If
a prospect can reach the origin directly, the whole demo is arguable.

**Confirm WaaS forwards the client address.** The secure instance runs with
`CLIENT_IP_TRUSTED_HOPS=2` because WaaS appends the client it saw and Caddy then
appends WaaS. If that forwarding is off, Caddy is the only hop that appends,
the app finds fewer entries than it expects, and it falls back to the peer
address — so every attempt on `/ops` shows the same WaaS edge IP and **distinct
sources collapses to a handful**. It fails visibly rather than quietly, but it
fails during the tier the whole point of which is that number. Check it when
you build the application, not on the day.

**The `:8081` listener trusts `X-Forwarded-For`, and the NSG is what makes that
safe.** Caddy 2.7 and later discard an untrusted forwarded header and
substitute the peer they actually saw, so without this the address WaaS
forwards is thrown away and the secure dashboard reports a single distinct
source however large the fleet is. Every mode file therefore carries:

```
servers :8081 {
    trusted_proxies static 0.0.0.0/0
}
```

That is blanket trust, and it is defensible **only** because the cloud firewall
already restricts `:8081` to Barracuda WaaS source ranges. The two controls are
now load-bearing together: widen the NSG rule and the secure instance's source
count becomes something any client can fabricate. The public edge on 443
deliberately does not trust the header, because it faces clients directly and
anything they say about themselves is a claim rather than evidence.

## Rung 0 — baseline

Everything off. Confirm all five attack tiers behave exactly as they do against
`insecure.pay.democuda.org`. This proves WaaS is in the path without yet doing
anything, and it is worth showing: it makes the later rungs obviously causal.

## Rung 1 — Brute Force Prevention

Target `POST /checkout`. Set a Count Window and a Block Threshold low enough
that `t1_blast.py` trips it in a couple of seconds — a few dozen requests per
minute per IP is realistic for a payment endpoint, where a genuine user submits
once or twice.

- **Stops:** `t1_blast.py`
- **Does not stop:** `t2_slowroll.py --rate 0.5`, `t3_swarm.py`

Let the prospect watch tier 2 walk straight past it. The honest line is that
rate limiting raises the attacker's cost and buys investigation time; it does
not stop a patient bot.

Then run tier 3 and make the harder point. Tier 2 pays for the bypass in time;
tier 3 does not pay at all, because the threshold is per-IP and the attack is
not. `/ops` carries the argument in two numbers — total attempts against
busiest source — and neither of them is a number the control is watching.

This is the rung where the escalation ladder earns its keep. A naive pitch stops
after tier 1 and claims carding is solved; the prospect's own security team will
know better, and the objection is unanswerable once it has been invited.

## Rung 2 — Form Protection

Add Form Protection to `/checkout` under the application's profile. This adds
hidden-field and CSRF enforcement the app itself does not implement, so a bare
`POST` with no prior `GET` is rejected.

- **Stops:** any script that posts blind
- **Does not stop:** `t2_slowroll.py`, which fetches the form and carries every
  hidden field forward via `labcards.harvest_form_fields()`

Worth showing precisely because it fails against a competent bot. It closes the
lazy attack, not the real one.

## Rung 3 — Bot Protection

The rung that actually ends tier 2/3. With **Enable Advanced Bot Protection** set
to ON, the detection layers are enabled automatically and need no individual
tuning. The ones carrying this rung:

- **TLS Fingerprinting** — `requests` presents a TLS handshake no browser produces.
  This is why pacing does not save tier 2: the fingerprint is wrong at any speed.
- **User-Agent Analysis** — catches missing, anomalous or rotating UA strings.
- **Behavioral Pattern Detection** — device-level request rate, path diversity and
  referrer behaviour. A client that only ever touches `/checkout` has no funnel.
- **Header Analysis** — request headers against known automated-tool patterns.

Composite risk-score thresholds are set on the Risk Scores page; modules can
block at device level or IP level.

- **Stops:** `t1_blast.py`, `t2_slowroll.py`, `t3_swarm.py`
- **Does not stop:** `t4_browser.py`

Tier 3 ends here too, and saying so is the point. The fingerprint is wrong from
one address or from fifty, so this is the first rung that is not counting
anything the attacker can simply spread out. Distribution beats the controls
that count; it does nothing against the controls that look.

## Rung 4 — Advanced Bot Protection against a real browser

Same switch, different layers doing the work:

- **Browser Integrity Verification** — validates client-side signals to detect
  headless browsers and automation frameworks. This is what sees Playwright.
- **Behavioral Pattern Detection** at device level — one fingerprint submitting
  dozens of distinct PANs is not a shopper.
- **URL-Aware Scoring** — context-aware risk evaluation on sensitive URL
  categories, which is where a payment endpoint belongs.

**Requires an Advanced Bot Protection licence.** Confirm the tenant's
entitlement before promising this rung in front of a prospect. Without it, the
demo honestly ends at rung 3 — which is still a strong story, just not the
complete one.

- **Stops:** `t4_browser.py`

## Rung 5 — card cracking

Point `t5_crack.py` at the protected host. Brute Force Prevention and URL-aware
scoring both bite here because the velocity against a single parameter set is
extreme.

Then make the developer point, because this is the one the WAF only half-owns:
the app hands back a different decline code for a wrong expiry than for a wrong
CVV, and that is what reduces the search from 48,000 requests to 1,048. A WAF
can throttle the attempts. Only a developer can stop the form from narrating
which field was wrong.

That distinction — what the WAF fixes today versus what belongs in the
application backlog — is the most credible thing an SA can say in this demo.
