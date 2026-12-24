# swarm — distributed tier 3 fleet

Terraform for a short-lived fleet of spot instances across AWS, Azure and GCP,
each running one shard of `attack/t3_swarm.py`.

## Running it

```bash
set -a; . ~/.config/waf-demo-swarm/credentials.env; set +a

make swarm-plan     # read-only; shows the 86 resources and the shard split
make swarm-up       # build the fleet
make swarm-ips      # every node's address and shard, sorted by shard
make swarm-down     # the one that stops the bill
```

`terraform plan` is genuinely read-only, so it is the right first move on any
new account — it exercises every image lookup and data source without creating
anything.

**Rebuild the lab images before the first run after a pull.** `make up` reuses
whatever image is already built, so a stale one keeps serving the old `/ops`
without the busiest-source tile and without a `busiest_ip` field in
`/ops/snapshot`. There is no error; the number is simply absent. Run
`make build` after pulling, then `make up`.

Set `tls_insecure = true` if the lab runs `TLS_MODE=internal`, where Caddy
issues from its own local CA. Without it every node fails TLS and the whole
fleet reports `error:conn` — all-or-nothing, and easy to misread as mitigation.

**`make swarm-down` is not optional.** The cloud-init timer shuts each node
down, which stops the attack, but on Azure that only deallocates and on GCP it
only stops the instance. Disks and addresses bill until the state is destroyed.
`swarm-up` prints the reminder as its last line for that reason.

## Prerequisites

The section below was written on the assumption that spot quota requests would
be the long pole and would need filing days ahead. They are not: **all three
clouds are verified clear, and no quota request is needed anywhere.**

Every figure below was read from the live API rather than taken from a
published default, which is the only reason that is known. The defaults were
wrong in both directions — AWS far above the documented starting point, Azure's
spot quota filed under a name the portal does not use — and trusting them would
have meant either a pointless support ticket or a fleet that silently came up
short on the day.

## What it builds

86 resources: 24 nodes, plus the network each cloud needs to reach them.

**Every cloud brings its own network, and none of them borrow a default.** The
first version used the AWS default VPC and failed on `eu-west-2`, which has
none — plenty of organisations delete them by policy, and AWS no longer creates
them everywhere. GCP's default network is worse than absent: it carries
permissive allow rules including `default-allow-ssh`, which would apply to
these nodes. So each cloud gets a purpose-built network with **no inbound rules
at all**. Nothing reaches these hosts, including us; debugging goes through
serial console output.

Azure insists on an admin credential even for a VM nothing will connect to, so
one throwaway SSH key is generated per apply and its private half is never
written anywhere.

**Shard assignment is positional and therefore stable.** Node keys come from the
region lists in a fixed order, so re-planning with the same inputs gives the
same node the same shard. Verified against a real plan: shards 0-23, each
exactly once, eight per cloud.

## The shape

Twenty-four nodes over twelve regions, two per region. Twelve regions rather
than three big ones because the demo value is in the spread: distinct ASNs,
distinct countries, distinct latencies, and a map a prospect recognises.

| Cloud | Instance | vCPU each | Regions |
|---|---|---|---|
| AWS | `t4g.nano` | 2 | `us-east-1`, `eu-west-2`, `ap-southeast-1`, `sa-east-1` |
| Azure | `Standard_B1s` | 1 | `eastus`, `westeurope`, `southeastasia`, `brazilsouth` |
| GCP | `e2-micro` | 2 | `us-central1`, `europe-west2`, `asia-northeast1`, `australia-southeast1` |

Per region that is 4 spot vCPUs on AWS, 2 on Azure, 4 on GCP.

## Quota checklist

### AWS — nothing to do

Verified against this account on 2026-12-22: **1,152 spot vCPUs in every
candidate region**, against the 4 the plan needs. This is a mature account, not
the 5-vCPU default a fresh one gets. No request required.

Re-check if the account ever changes:

```bash
aws service-quotas get-service-quota \
    --service-code ec2 --quota-code L-34B43A08 \
    --region eu-west-2 --query 'Quota.Value' --output text
```

`L-34B43A08` is "All Standard (A, C, D, H, I, M, R, T, Z) Spot Instance
Requests", measured in vCPUs. The T family covers `t4g`, and `t4g.nano` is
2 vCPU — both confirmed against the API rather than assumed.

`t4g.nano` is offered in all four chosen regions, at spot prices of $0.0016
(`us-east-1`, `eu-west-2`), $0.0018 (`sa-east-1`) and $0.0019
(`ap-southeast-1`) per hour. Graviton coverage is worth checking before adding
a region, since it is not universal.

**One constraint this does impose on the Terraform.** Elastic IPs are at the
default of 5 per region, so the harness must take auto-assigned public IPv4 via
`associate_public_ip_address = true` and must **not** create `aws_eip`
resources. Auto-assigned addresses do not count against the EIP quota;
Elastic IPs would cap us at five nodes per region for no benefit, since nothing
here needs a stable address.

### Azure — nothing to do either

Verified against subscription `SEs - Public Cloud ( M Collins New)` on
2026-12-24. This was expected to be the blocker and is not: **350 low-priority
vCPUs in every target region, none in use**, against the 2 per region the plan
needs. `Standard_B1s` is available in all four.

| Quota | Needed per region | Limit | Used |
|---|---|---|---|
| Total Regional Low-priority vCPUs | 2 | 350 | 0 |
| Total Regional vCPUs | 2 | 350 | 0-8 |
| Standard BS Family vCPUs | 2 | 350 | 0-2 |
| Public IPv4 Addresses - Standard | 2 | 1000 | 0-3 |

Two names in that table are worth copying exactly, because searching for the
obvious wording finds nothing:

- The spot quota is **"Total Regional Low-priority vCPUs"**. The portal says
  "Spot"; the usage API does not, and a filter on `Spot` silently returns an
  empty list rather than an error — which reads exactly like a permissions
  failure when it is nothing of the kind.
- It is **"Public IPv4 Addresses - Standard"**, with the `v4`.

To re-check later:

```bash
set -a; . ~/.config/waf-demo-swarm/credentials.env; set +a
az login --service-principal --username "$ARM_CLIENT_ID" \
    --password "$ARM_CLIENT_SECRET" --tenant "$ARM_TENANT_ID" --output none

for r in eastus westeurope southeastasia brazilsouth; do
    echo "== $r"
    az vm list-usage --location "$r" -o table | grep -iE "Low-priority|Total Regional vCPUs"
    az network list-usages --location "$r" -o table | grep -i "Public IPv4 Addresses - Standard"
done
```

**The principal is Owner scoped to one resource group**, `rgWAF-Lab`, and that
turns out to be enough to read subscription-level usage — contrary to what this
file previously assumed. Role assignment listing shows only the resource-group
grant, so do not rely on an explanation of why the read works; rely on the fact
that it was tested and does. Terraform still builds into that group rather than
creating one.

### GCP — nothing to do

Verified against project `plucky-plexus-405117` on 2026-12-24. Clear by a wide
margin in all four regions, with nothing in use:

| Quota | Needed per region | Limit | Used |
|---|---|---|---|
| `PREEMPTIBLE_CPUS` | 4 | 10000 | 0 |
| `CPUS` | 4 | 3000-5000 | 0 |
| `IN_USE_ADDRESSES` | 2 | 2300 | 0 |

Spot VMs draw on `PREEMPTIBLE_CPUS` rather than a separate spot metric.
`e2-micro` is available in every zone of all four regions:

| Region | Zones |
|---|---|
| `us-central1` | `a`, `b`, `c`, `f` |
| `europe-west2` | `a`, `b`, `c` |
| `asia-northeast1` | `a`, `b`, `c` |
| `australia-southeast1` | `a`, `b`, `c` |

Spreading the two nodes per region across different zones costs nothing and
removes a single zone's capacity as a reason for the fleet to come up short.

To re-check later:

```bash
set -a; . ~/.config/waf-demo-swarm/credentials.env; set +a
gcloud auth activate-service-account --key-file="$GOOGLE_APPLICATION_CREDENTIALS"

for r in us-central1 europe-west2 asia-northeast1 australia-southeast1; do
    gcloud compute regions describe "$r" --format=json | python3 -c "
import json,sys
d=json.load(sys.stdin)
print(d['name'])
for q in d['quotas']:
    if q['metric'] in {'CPUS','PREEMPTIBLE_CPUS','IN_USE_ADDRESSES'}:
        print('  %-18s %g/%g' % (q['metric'], q['usage'], q['limit']))
"
done
```

Note that `--format="table(quotas.metric,...)"` silently prints nothing here;
parsing the JSON is the reliable route. Billing must be enabled and the Compute
Engine API switched on — both already true for this project.

## Everything else to have ready

- **Terraform and the cloud CLIs.** Installed on this host: Terraform 1.17.3,
  Google Cloud SDK 596.0.2, `aws` 2.9.19, `az` 2.94.1. The `aws`, `azurerm` and
  `google` providers all resolve and verify from the registry.
- **Credentials for all three clouds**, as non-interactive principals rather
  than user logins. Copy `credentials.env.example` to
  `~/.config/waf-demo-swarm/credentials.env`, fill it in, `chmod 600`, and
  source it. All three are in place: AWS from `~/.aws/credentials`, Azure as a
  service principal, GCP as a service account key.

  GCP currently holds `roles/compute.viewer`, which covers every quota check
  above but **cannot create anything**. It needs `roles/compute.admin` before
  the first `terraform apply`. Azure already holds Owner on `rgWAF-Lab`, so it
  needs no change. Nodes get no attached GCP service account, so
  `roles/iam.serviceAccountUser` is not required.
- **`LAB_SECRET` reachable by Terraform**, exported as `TF_VAR_lab_secret` from
  the repository's `.env`. It is a lab secret for a fake issuer, but it will
  land in instance metadata and in Terraform state, so **state stays local and
  gitignored** and the secret gets rotated after demo season.
- **A target that is actually up.** Nodes reach `$INSECURE_HOST` or
  `$SECURE_HOST` over the public internet, so the lab has to be running and
  resolvable before the fleet starts, not after.

## Costs

Compute is almost free; the public addresses cost more than the instances. AWS
has charged for public IPv4 since early 2024, and Azure and GCP bill external
addresses similarly.

| | Per node/hour | 24 nodes, 2 hours |
|---|---|---|
| Spot compute | $0.0016 - $0.004 | ~$0.15 |
| Public IPv4 | ~$0.004 - $0.005 | ~$0.25 |
| Egress | negligible | negligible |

The AWS compute figures are live spot prices read on 2026-12-22; Azure and GCP
are estimates until their CLIs are authenticated. Note that the address costs
more than the machine on every cloud, which is the opposite of the usual
intuition and the reason node count, not node size, drives this bill.

Call it **under a dollar per demo**. The risk is not the hourly rate, it is
forgetting the fleet exists. `shutdown -h` stops the attack, but on Azure it
only deallocates and on GCP it only stops the instance — **only `terraform
destroy` stops the bill**, and `make swarm-up` will print that command as its
last line for exactly this reason.

## Authorised use

Every node runs the same attack scripts under the same rules: `preflight()`
prints the banner, `guard_target()` enforces the `LAB_DOMAINS` allowlist, and
`--force` still demands `--authorization`. Twenty-four nodes make that more
important, not less. See the repository `NOTICE`.

A carding run is low-volume by design — each node stays under a threshold
written for one shopper — so it comes nowhere near the rates that would make
this a stress test under any provider's acceptable use policy. Keep the per-node
`--rate` honest and it stays that way.
