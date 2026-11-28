variable "project_id" {
  description = "Projet GCP de l'environnement."
  type        = string
}

variable "environnement" {
  description = "dev, preprod ou prod."
  type        = string
  validation {
    condition     = contains(["dev", "preprod", "prod"], var.environnement)
    error_message = "environnement doit valoir dev, preprod ou prod."
  }
}

variable "region" {
  description = "Région GCP (UE obligatoire, §16)."
  type        = string
  default     = "europe-west9"
  validation {
    condition     = startswith(var.region, "europe-")
    error_message = "Les données doivent rester dans l'UE."
  }
}

variable "image_jobs" {
  description = "Image des jobs Python (Artifact Registry)."
  type        = string
}

variable "email_alertes_ops" {
  description = "Adresse qui reçoit les alertes d'exploitation (échec de lot, retard > 48 h)."
  type        = string
}

variable "schemas_dir" {
  description = "Répertoire des schémas BigQuery (warehouse/schemas)."
  type        = string
}

variable "retention_brut_jours" {
  description = "Durée de verrouillage des objets bruts (immuabilité)."
  type        = number
  default     = 30
}

variable "planification" {
  description = "Horaires Cloud Scheduler (fuseau Europe/Paris)."
  type        = map(string)
  default = {
    corpus  = "0 6 * * *" # quotidien
    alertes = "0 8 * * *" # quotidien, après le corpus
    crawl   = "0 3 * * 1" # hebdomadaire
    sync    = "*/15 * * * *"
  }
}

variable "jobs_actifs" {
  description = "Cloud Run Jobs à créer et planifier (doivent exister dans la CLI vli)."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for j in var.jobs_actifs : contains(["corpus", "alertes", "crawl", "sync"], j)])
    error_message = "Job inconnu dans jobs_actifs."
  }
}
