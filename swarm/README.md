# swarm — distributed tier 3 fleet

Terraform for a short-lived fleet of spot instances across AWS, Azure and GCP,
each running one shard of `attack/t3_swarm.py`.

**The harness is not built yet.** This file carries the prerequisites, which
were written on the assumption that spot quota requests would be the long pole.
They are not: **AWS and Azure are both verified clear with no request needed**,
and only GCP remains unchecked. Every quota figure below was read from the live
API rather than taken from a published default, because the defaults turned out
to be wrong in both directions.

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

### GCP — check, probably fine

`gcloud` is **not installed** on this host, so this is unverified too. Spot VMs
draw on the preemptible quota, which is usually generous enough already.

```bash
# install the SDK first, or use the Cloud console
gcloud auth login
gcloud config set project <PROJECT_ID>
gcloud services enable compute.googleapis.com

for r in us-central1 europe-west2 asia-northeast1 australia-southeast1; do
    echo "== $r"
    gcloud compute regions describe "$r" \
        --format="value(quotas.metric,quotas.limit,quotas.usage)" \
        | tr ';' '\n' | grep -E "PREEMPTIBLE_CPUS|IN_USE_ADDRESSES"
done
```

| Quota | Needed | Usual default |
|---|---|---|
| `PREEMPTIBLE_CPUS` | 4 | comfortable |
| `IN_USE_ADDRESSES` | 2 | 8 |

Billing must be enabled on the project, and the Compute Engine API switched on —
that API enablement is itself slow the first time, so do it alongside the quota
checks rather than discovering it during `terraform apply`.

## Everything else to have ready

- **Terraform >= 1.5.** Not installed on this host.
- **Credentials for all three clouds**, as non-interactive principals rather
  than user logins. Copy `credentials.env.example` to
  `~/.config/waf-demo-swarm/credentials.env`, fill it in, `chmod 600`, and
  source it. AWS is already authenticated from `~/.aws/credentials`; Azure
  needs a service principal and GCP a service account key.

  Start both read-only — `Reader` on the Azure subscription and
  `roles/compute.viewer` on the GCP project are enough for every quota check
  above. Widen to `Contributor` on one pre-created resource group and
  `roles/compute.admin` only when there is Terraform to apply. There is no
  reason to hold write credentials before anything can write.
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
