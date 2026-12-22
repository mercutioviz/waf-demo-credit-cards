"""Where a run's packets leave from.

Distribution is a transport property, not a rung on the attacker ladder, so it
is a flag on every tier rather than a tier of its own. A tier describes how
cleverly the attacker behaves; egress describes how many places that behaviour
appears to come from. Keeping them separate is what lets the demo reach the one
configuration no single control answers -- a real browser, on a fresh device,
from an address nothing has seen before.

Every backend here tunnels TCP. A bound source address or a SOCKS proxy carries
the client's own TLS handshake end to end, so the fingerprint WaaS scores is
still the one the tier generated. That is the whole reason this module does not
offer a reverse-proxy backend: routing through something that terminates TLS
and re-originates it (an API-Gateway relay, a CDN worker) would hand the WAF a
pristine handshake belonging to the relay, Bot Protection would not fire, and
the demo would appear to show WaaS failing at a rung it actually passes.

AUTHORISED LABORATORY USE ONLY. See the NOTICE file at the repository root.

Copyright 2026 Barracuda Networks, Inc. Licensed under the Apache License 2.0.
"""

import random
from urllib.parse import urlparse, urlunparse

import requests

MODES = ("direct", "bind", "proxy", "tor", "spoof")

# One Tor daemon with `SocksPort 9050 IsolateSOCKSAuth` gives a separate circuit
# -- and so a separate exit IP -- for every distinct SOCKS credential. Rotating
# the username is the whole mechanism; no second daemon required.
TOR_TEMPLATE = "socks5h://iso{sid}:lab@{host}:{port}"


class EgressError(RuntimeError):
    """A transport that cannot do what the chosen tier needs."""


class _BindAdapter(requests.adapters.HTTPAdapter):
    """Pin every connection in a pool to one local source address."""

    def __init__(self, source_ip, **kwargs):
        self._source = (source_ip, 0)
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **kwargs):
        kwargs["source_address"] = self._source
        super().init_poolmanager(connections, maxsize, block, **kwargs)


class Egress:
    """The host's own address. What a fleet node uses."""

    mode = "direct"

    def rotate(self):
        """Move to the next identity. Called at each session boundary."""

    def describe(self):
        return "direct (the host's own address)"

    def apply(self, session):
        session.headers.update(self.extra_headers())
        return session

    def extra_headers(self):
        """Headers the transport adds to every request."""
        return {}

    def playwright_proxy(self):
        """Proxy settings for a Playwright context, or None for no proxy."""
        return None


class BindEgress(Egress):
    """One local source address per session, for a host holding several."""

    mode = "bind"

    def __init__(self, addresses):
        self._addresses = list(addresses)
        if not self._addresses:
            raise EgressError("--egress bind needs at least one --bind-ips address")
        self._index = 0

    def rotate(self):
        self._index = (self._index + 1) % len(self._addresses)

    @property
    def current(self):
        return self._addresses[self._index]

    def describe(self):
        return f"bind ({len(self._addresses)} local addresses, from {self.current})"

    def apply(self, session):
        super().apply(session)
        adapter = _BindAdapter(self.current)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    def playwright_proxy(self):
        raise EgressError(
            "--egress bind cannot drive tier 4: Chromium has no source-address "
            "option, so Playwright always leaves from the default route.\n"
            "Use --egress proxy, or run tier 4 on a node whose own address is "
            "the one you want."
        )


class ProxyEgress(Egress):
    """A forward proxy per session, rendered from one or more URL templates.

    `{sid}` in a template is replaced with a fresh random token on every
    rotation. That is the shape proxy pools use to express a sticky session --
    the exit address holds for as long as the token does -- and it is the
    realistic one here, because a shopper whose IP changes between the GET and
    the POST is an anomaly in its own right. Rotate the token where the tier
    rotates its cookie jar and each identity stays coherent.

    Credentials belong in the template, and the template belongs in an
    environment variable. Nothing here is ever written to the repository.
    """

    mode = "proxy"

    def __init__(self, templates, rng=None):
        self._templates = list(templates)
        if not self._templates:
            raise EgressError("--egress proxy needs --proxy-url or --proxy-list")
        for template in self._templates:
            _require_socks_support(template)
        self._rng = rng or random.Random()
        self._index = 0
        self._current = None
        self._render()

    def _render(self):
        template = self._templates[self._index]
        try:
            self._current = template.format(sid=f"{self._rng.randrange(16 ** 8):08x}")
        except (KeyError, IndexError, ValueError) as exc:
            # A brace in a password is the usual cause, and the message argparse
            # would otherwise produce names neither the template nor the fix.
            raise EgressError(
                f"could not render the proxy template {_redact(template)}: {exc}\n"
                f"'{{sid}}' is the only placeholder substituted. Any other brace "
                f"must be doubled -- '{{{{' for a literal '{{'."
            ) from None

    def rotate(self):
        self._index = (self._index + 1) % len(self._templates)
        self._render()

    @property
    def current(self):
        return self._current

    def describe(self):
        return f"{self.mode} ({len(self._templates)} endpoint(s), via {_redact(self._current)})"

    def apply(self, session):
        super().apply(session)
        session.proxies.update({"http": self._current, "https": self._current})
        return session

    def playwright_proxy(self):
        parsed = urlparse(self._current)
        scheme = "socks5" if parsed.scheme.startswith("socks5") else parsed.scheme

        if scheme == "socks5" and (parsed.username or parsed.password):
            raise EgressError(
                "Chromium cannot authenticate to a SOCKS5 proxy, so Playwright "
                "cannot use this endpoint.\n"
                "With --egress tor this also means tier 4 gets no per-circuit "
                "isolation, because isolation is carried by the SOCKS credential.\n"
                "Use an HTTP proxy endpoint for tier 4, or give each browser its "
                "own node."
            )

        server = urlunparse((scheme, f"{parsed.hostname}:{parsed.port}", "", "", "", ""))
        proxy = {"server": server}
        if parsed.username:
            proxy["username"] = parsed.username
        if parsed.password:
            proxy["password"] = parsed.password
        return proxy


class TorEgress(ProxyEgress):
    """Tor with stream isolation: one circuit, and one exit IP, per session.

    Cheap and genuinely diverse, but WaaS IP Reputation carries anonymiser and
    Tor categories, so expect this to die at rung 0 or rung 1 no matter how
    sophisticated the tier above it is. That is worth showing deliberately --
    it is exactly why real carding runs do not come from Tor -- but do not
    reach for it when the point is to defeat per-IP rate limiting.
    """

    mode = "tor"

    def __init__(self, host, port, rng=None):
        super().__init__([TOR_TEMPLATE.format(sid="{sid}", host=host, port=port)], rng=rng)

    def describe(self):
        return f"tor (stream-isolated circuits via {_redact(self._current)})"


class SpoofEgress(Egress):
    """Claimed addresses in X-Forwarded-For. A development aid, never a demo.

    This proves nothing. The packets all leave from one machine; only the header
    changes, so it exercises the dashboard's counting and nothing about the
    WAF's ingress. It exists because the app-side work -- distinct sources,
    busiest source -- can then be built and verified on a laptop before anyone
    files a spot-quota request or pays for an address.

    It only reaches the app when nothing trustworthy is in front of it: run it
    against Flask directly. Behind Caddy the header is appended to rather than
    believed, so CLIENT_IP_TRUSTED_HOPS resolves the real loopback address and
    these values are correctly ignored -- which is the system working, not a
    bug to route around. Do not set CLIENT_IP_TRUSTED_HOPS=0 to make this
    "work" on a host a prospect can see.
    """

    mode = "spoof"

    def __init__(self, addresses):
        self._addresses = list(addresses)
        if not self._addresses:
            raise EgressError("--egress spoof needs at least one --spoof-ips address")
        self._index = 0

    def rotate(self):
        self._index = (self._index + 1) % len(self._addresses)

    @property
    def current(self):
        return self._addresses[self._index]

    def describe(self):
        return (f"spoof ({len(self._addresses)} CLAIMED addresses, from {self.current}) "
                f"-- header only, local development use")

    def extra_headers(self):
        return {"X-Forwarded-For": self.current}


def _redact(url):
    """A proxy URL fit to print: host and port only, never the credential."""
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"


def _require_socks_support(template):
    if not urlparse(template).scheme.startswith("socks"):
        return
    try:
        import socks  # noqa: F401
    except ImportError:
        raise EgressError(
            "SOCKS proxy support needs PySocks:  pip install -r requirements.txt"
        ) from None


def _read_list(path):
    with open(path) as handle:
        return [line.strip() for line in handle
                if line.strip() and not line.startswith("#")]


def add_arguments(parser):
    """Attach the egress flags. Every tier gets them via labcards.base_parser."""
    group = parser.add_argument_group("egress (where the requests come from)")
    group.add_argument("--egress", choices=MODES, default="direct",
                       help="transport the run leaves by (default: direct)")
    group.add_argument("--bind-ips", default=None,
                       help="comma-separated local addresses for --egress bind")
    group.add_argument("--spoof-ips", default=None,
                       help="comma-separated addresses to CLAIM in X-Forwarded-For "
                            "for --egress spoof; local development only, and only "
                            "against the app with no proxy in front of it")
    group.add_argument("--proxy-url", default=None,
                       help="proxy URL template for --egress proxy; '{sid}' is "
                            "replaced with a fresh token on every rotation")
    group.add_argument("--proxy-list", default=None,
                       help="file of proxy URL templates, one per line")
    group.add_argument("--tor-host", default="127.0.0.1",
                       help="Tor SOCKS host (default: 127.0.0.1)")
    group.add_argument("--tor-port", type=int, default=9050,
                       help="Tor SOCKS port; needs IsolateSOCKSAuth (default: 9050)")
    return parser


def build(args, rng=None):
    """Construct the egress named on the command line."""
    mode = getattr(args, "egress", "direct")

    if mode == "direct":
        return Egress()

    if mode == "bind":
        raw = getattr(args, "bind_ips", None) or ""
        return BindEgress([ip.strip() for ip in raw.split(",") if ip.strip()])

    if mode == "proxy":
        templates = []
        if getattr(args, "proxy_url", None):
            templates.append(args.proxy_url)
        if getattr(args, "proxy_list", None):
            templates.extend(_read_list(args.proxy_list))
        return ProxyEgress(templates, rng=rng)

    if mode == "tor":
        return TorEgress(args.tor_host, args.tor_port, rng=rng)

    if mode == "spoof":
        raw = getattr(args, "spoof_ips", None) or ""
        return SpoofEgress([ip.strip() for ip in raw.split(",") if ip.strip()])

    raise EgressError(f"unknown egress mode {mode!r}")
