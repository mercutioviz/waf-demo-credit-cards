output "nodes" {
  description = "Node key => { ip, shard, region }. Keyed to match the root module."
  value = {
    for key, instance in aws_instance.node : "aws-${var.region}-${key}" => {
      ip     = instance.public_ip
      shard  = var.nodes[key].shard
      region = var.region
    }
  }
}
