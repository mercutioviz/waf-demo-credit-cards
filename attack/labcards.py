"""Shared helpers for the carding simulations.

AUTHORISED LABORATORY USE ONLY. These tools simulate payment card fraud. Run
them only against systems you own or have explicit written permission to test.
Unauthorised use is a criminal offence in most jurisdictions. See the NOTICE
file at the repository root before using anything here.

Every card is synthetic and every target is a lab checkout whose "issuer" is a
local fake. The dump generator mirrors the issuer's derivation of expiry and
CVV so records are internally consistent, which is what a real stolen dump
looks like. It deliberately does not reveal which cards are live -- only
submitting them tells you that, and that is exactly the question the checkout
form answers for free when it is left unprotected.

Copyright 2026 Barracuda Networks, Inc. Licensed under the Apache License 2.0.
"""

import argparse
import hashlib
import hmac
import os
import random
import re
import sys
from html.parser import HTMLParser
from urllib.parse import urlparse

import requests

import egress

# Well-known test BIN prefixes. These are the ranges payment processors publish
# for sandbox use; none of them route to a real issuer.
TEST_BINS = ("411111", "424242", "511111", "555555", "601111")

# Loopback is always permitted; it cannot reach anyone else's system. Everything
# else comes from LAB_DOMAINS so the allowlist follows the lab if it moves zone.
LOCAL_HOSTS = ("localhost", "127.0.0.1")
ALLOWED_HOST_SUFFIXES = LOCAL_HOSTS + tuple(
    suffix.strip()
    for suffix in os.environ.get("LAB_DOMAINS", ".democuda.org").split(",")
    if suffix.strip()
)

DEFAULT_TARGET = os.environ.get("LAB_TARGET", "https://insecure.pay.democuda.org")

APPROVED_MARKER = "Payment approved"
DECLINE_PATTERN = re.compile(r"code (\d{2})")
BLOCK_MARKERS = ("barracuda", "access denied", "request blocked", "blocked by")

# A request that never got an answer and one that got a 500 look identical in a
# tally that calls both "error", and they mean opposite things on a demo screen:
# the first is usually the edge dropping the bot, the second is the origin
# falling over. Keep them apart.
ERROR_5XX = "error:5xx"
ERROR_TIMEOUT = "error:timeout"
ERROR_CONN = "error:conn"
ERROR_OTHER = "error:other"

# Its own bucket because an egress that failed is not a defence that worked. A
# consumer-grade proxy drops connections on its own account all day, and those
# failures arrive looking exactly like error:conn -- which this lab reads as the
# WAF closing on the client. Without this split an SA stands in front of a
# prospect crediting the WAF with blocks nothing ever made.
ERROR_PROXY = "error:proxy"

BANNER = r"""
+--------------------------------------------------------------------------+
|  CARDING SIMULATION -- AUTHORISED LABORATORY USE ONLY                    |
|                                                                          |
|  This tool simulates payment card fraud (OWASP OAT-001 / OAT-010).       |
|  Run it only against a system you own, or for which you hold explicit    |
|  WRITTEN PERMISSION to conduct security testing. Unauthorised use is a   |
|  criminal offence in most jurisdictions, including under the US          |
|  Computer Fraud and Abuse Act and the UK Computer Misuse Act 1990.       |
|                                                                          |
|  All card numbers are synthetic. Never supply real cardholder data.      |
|  Provided WITHOUT WARRANTY OF ANY KIND -- see LICENSE and NOTICE.        |
+--------------------------------------------------------------------------+
"""


def luhn_ok(pan):
    digits = [int(c) for c in pan]
    checksum = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def generate_pan(rng, prefix=None, length=16):
    prefix = prefix or rng.choice(TEST_BINS)
    body = prefix + "".join(rng.choice("0123456789") for _ in range(length - len(prefix) - 1))
    for digit in "0123456789":
        if luhn_ok(body + digit):
            return body + digit
    raise RuntimeError("no valid check digit")


def derive_credentials(pan, secret):
    """Mirror of tekgear.issuer.Issuer.expected_credentials."""
    digest = hmac.new(secret.encode(), pan.encode(), hashlib.sha256).digest()
    month = digest[1] % 12 + 1
    year = 26 + digest[2] % 4
    cvv = int.from_bytes(digest[3:5], "big") % 1000
    return f"{month:02d}", f"{year:02d}", f"{cvv:03d}"


def build_dump(count, secret, seed=None):
    """A synthetic 'stolen dump': accurate records, unknown liveness."""
    rng = random.Random(seed)
    dump = []
    for _ in range(count):
        pan = generate_pan(rng)
        month, year, cvv = derive_credentials(pan, secret)
        dump.append({"pan": pan, "exp_month": month, "exp_year": year, "cvv": cvv})
    return dump


def classify(status, text):
    """Map a checkout response onto what the attacker actually learns.

    'blocked' and 'challenge' are the outcomes that matter once a WAF is in the
    path -- they are what a successful mitigation looks like from this side.
    """
    lowered = text.lower()
    if status in (401, 403, 406, 429) or any(m in lowered for m in BLOCK_MARKERS):
        return "blocked"
    if APPROVED_MARKER in text:
        return "approved"
    match = DECLINE_PATTERN.search(text)
    if match:
        return f"declined:{match.group(1)}"
    if status >= 500:
        return ERROR_5XX
    return "challenge"


def _proxy_failure(exc):
    """True when the egress itself broke, rather than anything at the target.

    requests raises ProxyError for an HTTP proxy, but a SOCKS failure surfaces
    as a plain ConnectionError wrapping a PySocks exception several links down
    the chain, so the chain has to be walked.
    """
    if isinstance(exc, requests.exceptions.ProxyError):
        return True

    seen = exc
    for _ in range(8):
        if seen is None:
            return False
        if type(seen).__module__.partition(".")[0] == "socks":
            return True
        seen = seen.__cause__ or seen.__context__
    return False


def classify_exception(exc):
    """Bucket a failure that arrived with no HTTP response at all.

    Proxy failures go first: ProxyError subclasses ConnectionError, and a
    broken egress must never be counted as the WAF blocking the run.

    Timeout is next because requests' ConnectTimeout subclasses both it and
    ConnectionError.
    """
    if _proxy_failure(exc):
        return ERROR_PROXY
    if isinstance(exc, requests.Timeout):
        return ERROR_TIMEOUT
    if isinstance(exc, requests.ConnectionError):
        return ERROR_CONN
    return ERROR_OTHER


# Chromium reports transport problems as net::ERR_* names inside one generic
# error type, so the name is the only thing there is to read.
_BROWSER_PROXY_ERRORS = ("err_proxy", "err_tunnel_connection_failed",
                         "err_no_supported_proxies")
_BROWSER_CONN_ERRORS = ("err_connection_refused", "err_connection_reset",
                        "err_connection_closed", "err_address_unreachable",
                        "err_ssl", "err_cert")


def classify_browser_exception(exc):
    """The same buckets as classify_exception, for a Playwright failure.

    Tier 4 has to reach the same vocabulary as every other tier, and for the
    same reason: a broken egress is not a defence that worked, and it must not
    arrive on the scoreboard looking like one.
    """
    text = str(exc).lower()
    if any(marker in text for marker in _BROWSER_PROXY_ERRORS):
        return ERROR_PROXY
    if any(marker in text for marker in _BROWSER_CONN_ERRORS):
        return ERROR_CONN
    return ERROR_OTHER


class _FormFields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        if tag != "input":
            return
        attrs = dict(attrs)
        if attrs.get("name"):
            self.fields[attrs["name"]] = attrs.get("value", "")


def harvest_form_fields(html):
    """Return every input name/value on the checkout page.

    Carrying these forward is what lets a session-aware bot survive hidden-field
    and CSRF protections that a WAF injects into the form.
    """
    parser = _FormFields()
    parser.feed(html)
    return parser.fields


def guard_target(url, force=False, authorization=None):
    """Refuse to run outside the lab unless authorisation is stated explicitly.

    The allowlist is the real control. --force exists because a lab is
    occasionally stood up on another domain, but it deliberately cannot be used
    on its own: pairing it with --authorization makes the operator write down
    who authorised the test, and puts that reference in the run's output.
    """
    host = (urlparse(url).hostname or "").lower()
    if any(host == s or host.endswith(s) for s in ALLOWED_HOST_SUFFIXES):
        return

    if not force:
        sys.exit(
            f"\nRefusing to run against {host!r}: not a recognised lab host.\n"
            f"Allowed: {', '.join(ALLOWED_HOST_SUFFIXES)}\n\n"
            f"If you are authorised to test this host, re-run with:\n"
            f"    --force --authorization '<engagement, ticket or client reference>'\n"
        )

    if not authorization:
        sys.exit(
            f"\n--force requires --authorization.\n\n"
            f"State the engagement, ticket or written permission that covers testing\n"
            f"{host!r}, for example:\n"
            f"    --force --authorization 'PENTEST-4412, scope signed 2026-11-01'\n"
        )

    sys.stderr.write(
        f"\n!! Running against {host!r}, which is NOT a lab host.\n"
        f"!! Asserted authorisation: {authorization}\n"
        f"!! You are responsible for ensuring this testing is lawful and in scope.\n\n"
    )


def preflight(args):
    """Print the use banner, then enforce the target guard. Call this first."""
    sys.stderr.write(BANNER)
    guard_target(args.target, args.force, getattr(args, "authorization", None))
    if getattr(args, "insecure", False):
        # Expected under TLS_MODE=internal; the per-request warning would drown
        # the scoreboard the demo is built around.
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def new_session(args, egress=None, **headers):
    """A requests Session carrying the run's TLS policy and egress."""
    session = requests.Session()
    session.verify = not getattr(args, "insecure", False)
    if headers:
        session.headers.update(headers)
    if egress is not None:
        egress.apply(session)
    return session


EgressError = egress.EgressError


def build_egress(args, rng=None):
    """The egress named on the command line. See egress.py.

    A misconfigured transport is an operator error, so it exits with the
    explanation rather than a traceback.
    """
    try:
        return egress.build(args, rng)
    except EgressError as exc:
        raise SystemExit(f"\n{exc}\n") from None


def base_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--target", default=DEFAULT_TARGET,
                        help=f"base URL of the checkout under test (default: {DEFAULT_TARGET})")
    parser.add_argument("--secret", default=os.environ.get("LAB_SECRET", "dev-only-insecure-default"),
                        help="LAB_SECRET of the target lab; seeds the synthetic dump")
    parser.add_argument("--count", type=int, default=200, help="number of cards to test")
    parser.add_argument("--seed", type=int, default=None, help="RNG seed for a reproducible dump")
    parser.add_argument("--timeout", type=float, default=10.0, help="per-request timeout in seconds")
    parser.add_argument("--out", default=None, help="write confirmed live cards to this JSON file")
    parser.add_argument("--insecure", action="store_true",
                        help="skip TLS verification; needed for TLS_MODE=internal, "
                             "where Caddy issues from its own local CA")
    parser.add_argument("--force", action="store_true",
                        help="run against a non-lab host; requires --authorization")
    parser.add_argument("--authorization", default=None,
                        help="engagement, ticket or written-permission reference "
                             "covering a --force run against a non-lab host")
    egress.add_arguments(parser)
    return parser


class Tally:
    """Running scoreboard printed by every tier."""

    def __init__(self):
        self.counts = {}
        self.live = []

    def add(self, outcome, record=None):
        self.counts[outcome] = self.counts.get(outcome, 0) + 1
        if outcome == "approved" and record:
            self.live.append(record)

    def summary(self, elapsed):
        parts = [f"{k}={v}" for k, v in sorted(self.counts.items())]
        total = sum(self.counts.values())
        rate = total / elapsed if elapsed > 0 else 0.0
        return (f"\n{total} attempts in {elapsed:.1f}s ({rate:.1f}/s)\n"
                f"  {'  '.join(parts)}\n"
                f"  live cards recovered: {len(self.live)}")


def save_live(path, live):
    if not path or not live:
        return
    import json
    with open(path, "w") as handle:
        json.dump(live, handle, indent=2)
    print(f"wrote {len(live)} live card(s) to {path}")
