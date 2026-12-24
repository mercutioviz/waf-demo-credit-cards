locals {
  node_report = merge(
    module.aws_r0.nodes,
    module.aws_r1.nodes,
    module.aws_r2.nodes,
    module.aws_r3.nodes,
    {
      for key, vm in azurerm_linux_virtual_machine.node : key => {
        ip     = azurerm_public_ip.node[key].ip_address
        shard  = local.shard_of[key]
        region = local.azure_node_map[key].region
      }
    },
    {
      for key, instance in google_compute_instance.node : key => {
        ip     = instance.network_interface[0].access_config[0].nat_ip
        shard  = local.shard_of[key]
        region = local.gcp_node_map[key].region
      }
    },
  )
}

output "node_count" {
  description = "Nodes in the fleet, which is also the shard count"
  value       = local.shards
}

output "cards_per_node" {
  description = "Cards each node tests, out of card_count across the fleet"
  value       = floor(var.card_count / local.shards)
}

output "aggregate_rate" {
  description = "Requests per second across the fleet, against var.rate per node"
  value       = var.rate * local.shards
}

output "nodes" {
  description = "Every node: address, shard and region"
  value       = local.node_report
}

output "source_addresses" {
  description = "Just the addresses, for cross-checking /ops distinct sources"
  value       = sort([for node in local.node_report : node.ip])
}

# The cloud-init timer stops the attack. It does not stop the bill: on Azure a
# shutdown only deallocates, and on GCP it only stops the instance. Disks and
# addresses keep billing until the state is destroyed, so the reminder is an
# output rather than a line in a README nobody rereads at 18:00 on a Friday.
output "teardown" {
  description = "Run this when the demo is over"
  value       = "make swarm-down   # or: terraform -chdir=swarm destroy"
}
