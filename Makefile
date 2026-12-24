.PHONY: up down build logs ps reset swarm-plan swarm-up swarm-ips swarm-down

# Compose v2 plugin where available, v1 binary otherwise.
COMPOSE := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

# Hostnames come from .env when it exists, so moving the lab to another domain
# is a one-file change. Sourced in a shell rather than `include`d so arbitrary
# values in .env (quotes, spaces, '$') cannot break the Makefile parse.
INSECURE_HOST ?= $(shell . ./.env 2>/dev/null; echo $${INSECURE_HOST:-insecure.pay.democuda.org})
SECURE_HOST   ?= $(shell . ./.env 2>/dev/null; echo $${SECURE_HOST:-secure.pay.democuda.org})

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

build:
	$(COMPOSE) build

logs:
	$(COMPOSE) logs -f

ps:
	$(COMPOSE) ps

# Zero both dashboards between demo runs. --resolve keeps the correct SNI and
# Host header while still connecting to the local Caddy.
reset:
	@curl -fsS -k -X POST "https://$(INSECURE_HOST)/ops/reset" \
	  --resolve "$(INSECURE_HOST):443:127.0.0.1" > /dev/null && echo "insecure: reset"
	@curl -fsS -X POST "http://$(SECURE_HOST):8081/ops/reset" \
	  --resolve "$(SECURE_HOST):8081:127.0.0.1" > /dev/null && echo "secure:   reset"

# ── Tier 3 swarm ────────────────────────────────────────────────────────────
# Credentials and TF_VAR_* come from a file outside the repo. See swarm/README.
SWARM_ENV ?= $(HOME)/.config/waf-demo-swarm/credentials.env
TF        := terraform -chdir=swarm

swarm-plan:
	@set -a; . "$(SWARM_ENV)"; set +a; $(TF) init -input=false >/dev/null && $(TF) plan

swarm-up:
	@set -a; . "$(SWARM_ENV)"; set +a; $(TF) init -input=false >/dev/null && $(TF) apply
	@echo
	@echo "Fleet is up. The nodes stop attacking on their own timer, but disks and"
	@echo "addresses keep billing until the state is destroyed:"
	@echo "    make swarm-down"

swarm-ips:
	@set -a; . "$(SWARM_ENV)"; set +a; $(TF) output -json nodes \
	  | python3 -c "import json,sys; [print('%-28s shard %-3s %s' % (v['ip'], v['shard'], k)) \
	    for k, v in sorted(json.load(sys.stdin).items(), key=lambda i: i[1]['shard'])]"

swarm-down:
	@set -a; . "$(SWARM_ENV)"; set +a; $(TF) destroy
