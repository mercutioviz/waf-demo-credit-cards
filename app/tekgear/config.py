import os

INSTANCE_NAME = os.environ.get("INSTANCE_NAME", "local")
LAB_SECRET = os.environ.get("LAB_SECRET", "dev-only-insecure-default")
LIVE_RATE = float(os.environ.get("LIVE_RATE", "2"))

# How many proxies sit in front of this instance, each appending the address it
# saw to X-Forwarded-For. 1 behind Caddy alone, 2 behind WaaS and Caddy. See
# views_shop.client_ip; 0 restores the naive leftmost read.
CLIENT_IP_TRUSTED_HOPS = int(os.environ.get("CLIENT_IP_TRUSTED_HOPS", "1"))
