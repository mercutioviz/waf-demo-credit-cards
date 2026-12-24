# The node list, and the shard each node takes.
#
# Sharding needs no control channel. labcards.build_dump() is deterministic in
# (count, secret, seed), so every node generates the identical dump and takes
# dump[shard::shards] -- a disjoint slice, with nothing to coordinate and
# nothing to beacon home. All this file has to do is hand out a stable index.
#
# "Stable" is the operative word: the index comes from position in a list built
# from the region variables in a fixed order, so re-running plan with the same
# inputs assigns the same shard to the same node. Shuffling it would silently
# re-test cards another node already covered.

locals {
  aws_nodes = flatten([
    for region_index, region in var.aws_regions : [
      for i in range(var.nodes_per_region) : {
        key          = "aws-${region}-${i}"
        cloud        = "aws"
        region       = region
        region_index = region_index
        ordinal      = i
      }
    ]
  ])

  azure_nodes = flatten([
    for region in var.azure_regions : [
      for i in range(var.nodes_per_region) : {
        key     = "azure-${region}-${i}"
        cloud   = "azure"
        region  = region
        ordinal = i
      }
    ]
  ])

  # One zone per node rather than one per region: a region's capacity for a
  # given machine type is per zone, so spreading removes a single zone as a
  # reason for the fleet to come up short.
  gcp_nodes = flatten([
    for region in var.gcp_regions : [
      for i in range(var.nodes_per_region) : {
        key     = "gcp-${region}-${i}"
        cloud   = "gcp"
        region  = region
        zone    = "${region}-${substr("abc", i, 1)}"
        ordinal = i
      }
    ]
  ])

  all_nodes = concat(local.aws_nodes, local.azure_nodes, local.gcp_nodes)
  shards    = length(local.all_nodes)
  shard_of  = { for index, node in local.all_nodes : node.key => index }

  cloud_init = {
    for node in local.all_nodes : node.key => templatefile(
      "${path.module}/cloud-init.yaml.tftpl",
      {
        repo_url          = var.repo_url
        target            = var.target
        lab_secret        = var.lab_secret
        lab_domains       = var.lab_domains
        card_count        = var.card_count
        seed              = var.seed
        rate              = var.rate
        cards_per_session = var.cards_per_session
        insecure_flag     = var.tls_insecure ? " \\\n        --insecure" : ""
        ttl_minutes       = var.ttl_minutes
        shard             = local.shard_of[node.key]
        shards            = local.shards
      }
    )
  }

  tags = {
    project   = "waf-demo-credit-cards"
    component = "tier3-swarm"
    managedby = "terraform"
  }
}
