variable "region" {
  description = "Only for naming and tagging; the region itself comes from the provider"
  type        = string
}

variable "nodes" {
  description = "Ordinal => { shard, cloud_init }"
  type = map(object({
    shard      = number
    cloud_init = string
  }))
}

variable "instance_type" {
  type = string
}

variable "name_prefix" {
  type = string
}

variable "tags" {
  type = map(string)
}
