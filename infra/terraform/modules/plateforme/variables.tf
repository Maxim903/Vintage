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
    trafic  = "30 4 * * *" # quotidien, avant le job d'alertes
    rgpd    = "0 2 * * *"  # quotidien : purge des tenants résiliés depuis plus de 30 jours
  }
}

variable "jobs_actifs" {
  description = "Cloud Run Jobs à créer et planifier (doivent exister dans la CLI vli)."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for j in var.jobs_actifs : contains(["corpus", "alertes", "crawl", "sync", "trafic", "rgpd"], j)])
    error_message = "Job inconnu dans jobs_actifs."
  }
}

variable "supabase_url" {
  description = "URL du projet Supabase (région UE)."
  type        = string
}

variable "llm" {
  description = "Configuration du LLM (VLI_LLM_MODELE, VLI_LLM_REGION, VLI_LLM_PRIX_ENTREE_1M, VLI_LLM_PRIX_SORTIE_1M)."
  type        = map(string)
  default     = {}
  validation {
    condition     = startswith(lookup(var.llm, "VLI_LLM_REGION", "europe-west9"), "europe-")
    error_message = "Le LLM doit être appelé dans une région de l'UE."
  }
}

variable "llm_appels_payants" {
  description = "Autorise les appels LLM payants dans les jobs planifiés (sinon : estimation seule)."
  type        = bool
  default     = false
}

variable "url_app" {
  description = "URL publique de l'application (liens des e-mails d'alerte)."
  type        = string
  default     = ""
}

variable "email_expediteur" {
  description = "Adresse d'expédition des e-mails d'alerte (domaine vérifié chez Brevo)."
  type        = string
  default     = ""
}

variable "google_oauth_client_id" {
  description = "Identifiant client OAuth Google (public ; le secret est dans Secret Manager)."
  type        = string
  default     = ""
}

variable "image_web" {
  description = "Image de l'application Next.js (vide : service non déployé)."
  type        = string
  default     = ""
}

variable "supabase_anon_key" {
  description = "Clé publique « anon » Supabase (publique par nature, protégée par la RLS)."
  type        = string
  default     = ""
}

variable "stripe_prix_veille" {
  description = "Identifiant du prix Stripe de l'offre Veille (price_…)."
  type        = string
  default     = ""
}
