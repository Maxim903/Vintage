# Environnement preprod. État distant dans un bucket GCS dédié, fourni à l'init :
#   terraform init -backend-config="bucket=<bucket-etat-preprod>"
terraform {
  required_version = ">= 1.9"
  backend "gcs" {
    prefix = "vli/preprod"
  }
}

provider "google" {
  project = var.project_id
  region  = "europe-west9"
}

variable "project_id" {
  type = string
}

variable "image_jobs" {
  type = string
}

variable "email_alertes_ops" {
  type = string
}

variable "supabase_url" {
  type = string
}

variable "llm" {
  type    = map(string)
  default = {}
}

module "plateforme" {
  source            = "../../modules/plateforme"
  project_id        = var.project_id
  environnement     = "preprod"
  image_jobs        = var.image_jobs
  email_alertes_ops = var.email_alertes_ops
  supabase_url      = var.supabase_url
  llm               = var.llm
  jobs_actifs       = ["corpus", "alertes", "sync"]
  schemas_dir       = "${path.root}/../../../../warehouse/schemas"
}

output "plateforme" {
  value = module.plateforme
}
