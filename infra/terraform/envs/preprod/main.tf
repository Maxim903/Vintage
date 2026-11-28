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

variable "url_app" {
  type = string
  validation {
    condition     = startswith(var.url_app, "https://")
    error_message = "url_app doit être une URL https absolue (liens des e-mails)."
  }
}

variable "email_expediteur" {
  type = string
  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[a-z]{2,}$", var.email_expediteur))
    error_message = "email_expediteur doit être une adresse vérifiée chez Brevo."
  }
}

variable "google_oauth_client_id" {
  type    = string
  default = ""
}

variable "image_web" {
  type    = string
  default = ""
}

variable "supabase_anon_key" {
  type    = string
  default = ""
}

variable "stripe_prix_veille" {
  type    = string
  default = ""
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
  url_app           = var.url_app
  email_expediteur  = var.email_expediteur

  google_oauth_client_id = var.google_oauth_client_id
  image_web              = var.image_web
  supabase_anon_key      = var.supabase_anon_key
  stripe_prix_veille     = var.stripe_prix_veille
  jobs_actifs            = ["corpus", "crawl", "alertes", "sync", "trafic", "rgpd"]
  schemas_dir            = "${path.root}/../../../../warehouse/schemas"
}

output "plateforme" {
  value = module.plateforme
}
