import ipaddress
import uuid

from flask import (Blueprint, abort, current_app, render_template, request,
                   session)

from .issuer import MESSAGES, digits_only, mask_pan

bp = Blueprint("shop", __name__)


def _valid_ip(value):
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def client_ip():
    """The peer that connected to the outermost trusted proxy.

    Every proxy in the chain appends the address it saw, so the real client sits
    CLIENT_IP_TRUSTED_HOPS entries from the RIGHT of X-Forwarded-For. Anything a
    client injects itself arrives to the left of that and cannot shift a
    right-anchored index, which is what makes the count honest.

    It has to be honest now. The distributed tier puts "distinct sources" and
    "busiest source" on screen as the argument that per-IP rate limiting never
    saw the attack coming, and a number a prospect can spoof from curl is worse
    than no number at all.

    CLIENT_IP_TRUSTED_HOPS=0 restores the old leftmost read, which trusts the
    header completely. That remains available because header trust is itself a
    thing a WAF is asked to settle, but it is no longer the default.
    """
    hops = current_app.config["CLIENT_IP_TRUSTED_HOPS"]
    forwarded = [part.strip() for part in
                 request.headers.get("X-Forwarded-For", "").split(",") if part.strip()]

    if hops <= 0:
        return forwarded[0] if forwarded else (request.remote_addr or "unknown")

    if len(forwarded) >= hops and _valid_ip(forwarded[-hops]):
        return forwarded[-hops]

    # Fewer hops than configured means the request did not arrive the expected
    # way -- a direct hit on the container, or a proxy that strips the header.
    return request.remote_addr or "unknown"


def products():
    return current_app.config["PRODUCTS"]


@bp.get("/healthz")
def healthz():
    return {"status": "ok", "instance": current_app.config["INSTANCE_NAME"]}


@bp.get("/")
def index():
    return render_template("index.html", products=products())


@bp.get("/product/<sku>")
def product(sku):
    for item in products():
        if item["sku"] == sku:
            return render_template("product.html", product=item)
    abort(404)


@bp.get("/checkout")
def checkout_form():
    session.setdefault("sid", uuid.uuid4().hex)
    sku = request.args.get("sku")
    selected = next((p for p in products() if p["sku"] == sku), products()[0])
    return render_template("checkout.html", product=selected)


@bp.post("/checkout")
def checkout_submit():
    issuer = current_app.config["ISSUER"]
    telemetry = current_app.config["TELEMETRY"]

    pan = digits_only(request.form.get("card_number"))
    approved, code = issuer.authorize(
        pan,
        request.form.get("exp_month", ""),
        request.form.get("exp_year", ""),
        request.form.get("cvv", ""),
    )

    telemetry.record(
        pan=pan,
        masked=mask_pan(pan),
        approved=approved,
        code=code,
        client_ip=client_ip(),
        user_agent=request.headers.get("User-Agent", ""),
        session_id=session.get("sid"),
    )

    # Both outcomes return 200. Real payment pages do, and differentiating by
    # status code would hand defenders an easy mitigation that sidesteps the
    # bot-detection story this lab exists to tell.
    return render_template(
        "result.html",
        approved=approved,
        code=code,
        message=MESSAGES.get(code, "Declined"),
        masked=mask_pan(pan),
        order_ref=uuid.uuid4().hex[:10].upper() if approved else None,
    )
