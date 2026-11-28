locals {
  datasets = ["raw", "staging", "marts", "client", "ops"]

  schemas = {
    for f in fileset(var.schemas_dir, "*/*.json") :
    "${dirname(f)}.${trimsuffix(basename(f), ".json")}" => merge(
      jsondecode(file("${var.schemas_dir}/${f}")),
      { dataset = dirname(f), table = trimsuffix(basename(f), ".json") }
    )
  }

  labels = { application = "vli", environnement = var.environnement }

  apis = [
    "bigquery.googleapis.com",
    "storage.googleapis.com",
    "run.googleapis.com",
    "cloudscheduler.googleapis.com",
    "secretmanager.googleapis.com",
    "cloudkms.googleapis.com",
    "artifactregistry.googleapis.com",
    "aiplatform.googleapis.com",
    "monitoring.googleapis.com",
    "logging.googleapis.com",
    "iam.googleapis.com",
  ]

  # Comptes de service distincts (§14.2).
  comptes = {
    ingestion = "Jobs d'ingestion du corpus et de calcul des alertes"
    app       = "Application Next.js : lecture seule des agrégats"
    crawl     = "Crawl des sites clients et rattachement"
    sync      = "Synchronisation Supabase <-> BigQuery et Search Console"
    scheduler = "Déclenchement des Cloud Run Jobs"
  }
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "sa" {
  for_each     = local.comptes
  project      = var.project_id
  account_id   = "vli-${each.key}-${var.environnement}"
  display_name = each.value
}

# ---------------------------------------------------------------------------
# Stockage brut immuable (GCS, UE)
# ---------------------------------------------------------------------------
resource "google_storage_bucket" "brut" {
  project                     = var.project_id
  name                        = "${var.project_id}-vli-brut"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = local.labels

  versioning {
    enabled = true
  }

  retention_policy {
    retention_period = var.retention_brut_jours * 86400
  }
}

# Pages HTML des clients : bucket séparé, SANS verrou de rétention, pour pouvoir les
# effacer à la résiliation (RGPD). Les versions remplacées disparaissent après 30 jours.
resource "google_storage_bucket" "clients" {
  project                     = var.project_id
  name                        = "${var.project_id}-vli-clients"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = local.labels

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      days_since_noncurrent_time = 30
    }
    action {
      type = "Delete"
    }
  }
}

resource "google_storage_bucket_iam_member" "clients_crawl" {
  for_each = toset(["roles/storage.objectCreator", "roles/storage.objectViewer"])
  bucket   = google_storage_bucket.clients.name
  role     = each.value
  member   = "serviceAccount:${google_service_account.sa["crawl"].email}"
}

resource "google_storage_bucket_iam_member" "clients_purge" {
  bucket = google_storage_bucket.clients.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.sa["sync"].email}"
}

resource "google_storage_bucket_iam_member" "brut_ecriture" {
  for_each = toset(["ingestion"])
  bucket   = google_storage_bucket.brut.name
  role     = "roles/storage.objectCreator"
  member   = "serviceAccount:${google_service_account.sa[each.key].email}"
}

resource "google_storage_bucket_iam_member" "brut_lecture" {
  for_each = toset(["ingestion"])
  bucket   = google_storage_bucket.brut.name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.sa[each.key].email}"
}

# ---------------------------------------------------------------------------
# BigQuery (europe-west9)
# ---------------------------------------------------------------------------
resource "google_bigquery_dataset" "ds" {
  for_each                   = toset(local.datasets)
  project                    = var.project_id
  dataset_id                 = each.value
  location                   = var.region
  labels                     = local.labels
  delete_contents_on_destroy = false
  depends_on                 = [google_project_service.apis]
}

resource "google_bigquery_table" "t" {
  for_each            = local.schemas
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.ds[each.value.dataset].dataset_id
  table_id            = each.value.table
  description         = each.value.description
  schema              = jsonencode(each.value.fields)
  clustering          = lookup(each.value, "clustering", null)
  deletion_protection = var.environnement == "prod"
  labels              = local.labels

  dynamic "time_partitioning" {
    for_each = contains(keys(each.value), "partition") ? [each.value.partition] : []
    content {
      type  = "DAY"
      field = time_partitioning.value
    }
  }
}

locals {
  # Droits BigQuery par compte de service et par dataset (moindre privilège).
  droits_bq = {
    "ingestion-raw-editor"     = { sa = "ingestion", ds = "raw", role = "roles/bigquery.dataEditor" }
    "ingestion-staging-editor" = { sa = "ingestion", ds = "staging", role = "roles/bigquery.dataEditor" }
    "ingestion-marts-editor"   = { sa = "ingestion", ds = "marts", role = "roles/bigquery.dataEditor" }
    "ingestion-client-editor"  = { sa = "ingestion", ds = "client", role = "roles/bigquery.dataEditor" }
    "ingestion-ops-editor"     = { sa = "ingestion", ds = "ops", role = "roles/bigquery.dataEditor" }
    "crawl-client-editor"      = { sa = "crawl", ds = "client", role = "roles/bigquery.dataEditor" }
    "crawl-marts-viewer"       = { sa = "crawl", ds = "marts", role = "roles/bigquery.dataViewer" }
    "crawl-ops-editor"         = { sa = "crawl", ds = "ops", role = "roles/bigquery.dataEditor" }
    "sync-client-editor"       = { sa = "sync", ds = "client", role = "roles/bigquery.dataEditor" }
    "sync-ops-editor"          = { sa = "sync", ds = "ops", role = "roles/bigquery.dataEditor" }
    "app-marts-viewer"         = { sa = "app", ds = "marts", role = "roles/bigquery.dataViewer" }
    "app-client-viewer"        = { sa = "app", ds = "client", role = "roles/bigquery.dataViewer" }
  }
}

resource "google_bigquery_dataset_iam_member" "droits" {
  for_each   = local.droits_bq
  project    = var.project_id
  dataset_id = google_bigquery_dataset.ds[each.value.ds].dataset_id
  role       = each.value.role
  member     = "serviceAccount:${google_service_account.sa[each.value.sa].email}"
}

resource "google_project_iam_member" "bq_job_user" {
  for_each = toset(["ingestion", "crawl", "sync", "app"])
  project  = var.project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.sa[each.key].email}"
}

resource "google_project_iam_member" "vertex_user" {
  for_each = toset(["ingestion", "crawl"])
  project  = var.project_id
  role     = "roles/aiplatform.user"
  member   = "serviceAccount:${google_service_account.sa[each.key].email}"
}

# ---------------------------------------------------------------------------
# Secrets et chiffrement des jetons OAuth
# ---------------------------------------------------------------------------
locals {
  # Les valeurs sont saisies hors Terraform (console ou gcloud), jamais dans Git.
  secrets = {
    "supabase-service-role-key"  = ["app", "sync", "ingestion", "crawl"]
    "stripe-secret-key"          = ["app"]
    "stripe-webhook-secret"      = ["app"]
    "brevo-api-key"              = ["ingestion"]
    "google-oauth-client-secret" = ["app", "sync"]
    "secret-cookie"              = ["app"]
  }
  acces_secrets = merge([
    for s, comptes in local.secrets : { for c in comptes : "${s}-${c}" => { secret = s, sa = c } }
  ]...)
}

resource "google_secret_manager_secret" "s" {
  for_each  = local.secrets
  project   = var.project_id
  secret_id = each.key
  labels    = local.labels
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
  depends_on = [google_project_service.apis]
}

# Version provisoire de chaque secret : l'application et les jobs lisent « latest » dès
# leur démarrage, un secret sans version ferait échouer le déploiement. La valeur réelle est
# ajoutée ensuite hors de Terraform (gcloud secrets versions add) et devient « latest » ;
# Terraform ne la lit ni ne la modifie jamais.
resource "google_secret_manager_secret_version" "provisoire" {
  for_each    = local.secrets
  secret      = google_secret_manager_secret.s[each.key].id
  secret_data = "a-renseigner"
  lifecycle {
    ignore_changes = [secret_data, enabled]
  }
}

resource "google_secret_manager_secret_iam_member" "acces" {
  for_each  = local.acces_secrets
  project   = var.project_id
  secret_id = google_secret_manager_secret.s[each.value.secret].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.sa[each.value.sa].email}"
}

resource "google_kms_key_ring" "jetons" {
  project    = var.project_id
  name       = "vli-jetons-${var.environnement}"
  location   = var.region
  depends_on = [google_project_service.apis]
}

resource "google_kms_crypto_key" "jetons_oauth" {
  name            = "jetons-oauth"
  key_ring        = google_kms_key_ring.jetons.id
  rotation_period = "7776000s" # 90 jours
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_kms_crypto_key_iam_member" "jetons" {
  for_each      = toset(["app", "sync"])
  crypto_key_id = google_kms_crypto_key.jetons_oauth.id
  role          = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
  member        = "serviceAccount:${google_service_account.sa[each.key].email}"
}

# ---------------------------------------------------------------------------
# Cloud Run Jobs + Cloud Scheduler
# ---------------------------------------------------------------------------
locals {
  # Jobs connus ; seuls ceux listés dans var.jobs_actifs sont créés et planifiés,
  # pour ne jamais déclencher une commande que l'image ne sait pas encore exécuter.
  jobs_connus = {
    corpus = { sa = "ingestion", args = ["corpus", "quotidien"], timeout = "3600s", secrets = {} }
    alertes = {
      sa      = "ingestion"
      args    = ["alertes", "generer"]
      timeout = "1800s"
      secrets = {
        SUPABASE_SERVICE_ROLE_KEY = "supabase-service-role-key"
        BREVO_API_KEY             = "brevo-api-key"
      }
    }
    crawl = {
      sa      = "crawl"
      args    = concat(["crawl", "hebdomadaire"], var.llm_appels_payants ? ["--autoriser-appels-payants"] : [])
      timeout = "21600s"
      secrets = { SUPABASE_SERVICE_ROLE_KEY = "supabase-service-role-key" }
    }
    trafic = {
      sa      = "sync"
      args    = ["sync", "search-console"]
      timeout = "1800s"
      secrets = {
        SUPABASE_SERVICE_ROLE_KEY  = "supabase-service-role-key"
        GOOGLE_OAUTH_CLIENT_SECRET = "google-oauth-client-secret"
      }
    }
    rgpd = {
      sa      = "sync"
      args    = ["rgpd", "purger"]
      timeout = "3600s"
      secrets = { SUPABASE_SERVICE_ROLE_KEY = "supabase-service-role-key" }
    }
    sync = {
      sa      = "sync"
      args    = ["sync", "statuts"]
      timeout = "600s"
      secrets = { SUPABASE_SERVICE_ROLE_KEY = "supabase-service-role-key" }
    }
  }
  jobs = { for k, v in local.jobs_connus : k => v if contains(var.jobs_actifs, k) }
}

resource "google_cloud_run_v2_job" "job" {
  for_each            = local.jobs
  project             = var.project_id
  name                = "vli-${each.key}"
  location            = var.region
  deletion_protection = var.environnement == "prod"
  labels              = local.labels

  template {
    task_count = 1
    template {
      service_account = google_service_account.sa[each.value.sa].email
      timeout         = each.value.timeout
      max_retries     = 1
      containers {
        image   = var.image_jobs
        command = ["vli"]
        args    = each.value.args
        env {
          name  = "VLI_ENV"
          value = var.environnement
        }
        env {
          name  = "VLI_PROJECT"
          value = var.project_id
        }
        env {
          name  = "VLI_BUCKET_BRUT"
          value = google_storage_bucket.brut.name
        }
        env {
          name  = "VLI_BUCKET_CLIENTS"
          value = google_storage_bucket.clients.name
        }
        env {
          name  = "SUPABASE_URL"
          value = var.supabase_url
        }
        env {
          name  = "VLI_URL_APP"
          value = var.url_app
        }
        env {
          name  = "VLI_EMAIL_EXPEDITEUR"
          value = var.email_expediteur
        }
        env {
          name  = "GOOGLE_OAUTH_CLIENT_ID"
          value = var.google_oauth_client_id
        }
        env {
          name  = "KMS_CLE_JETONS"
          value = google_kms_crypto_key.jetons_oauth.id
        }
        # Secrets propres à chaque job : un compte de service ne reçoit que ceux qu'il lit.
        dynamic "env" {
          for_each = each.value.secrets
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = google_secret_manager_secret.s[env.value].secret_id
                version = "latest"
              }
            }
          }
        }
        dynamic "env" {
          for_each = var.llm
          content {
            name  = env.key
            value = env.value
          }
        }
        resources {
          # Le chargement initial de la base LEGI (archive de 1,3 Go, disque en mémoire)
          # demande plus de mémoire que les autres traitements.
          limits = { cpu = each.key == "corpus" ? "2" : "1", memory = each.key == "corpus" ? "4Gi" : "2Gi" }
        }
      }
    }
  }
  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.acces,
    google_secret_manager_secret_version.provisoire,
  ]
}

resource "google_cloud_run_v2_job_iam_member" "invocation" {
  for_each = local.jobs
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.job[each.key].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.sa["scheduler"].email}"
}

resource "google_cloud_scheduler_job" "declencheur" {
  for_each  = local.jobs
  project   = var.project_id
  region    = var.region
  name      = "vli-${each.key}"
  schedule  = var.planification[each.key]
  time_zone = "Europe/Paris"

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.job[each.key].name}:run"
    oauth_token {
      service_account_email = google_service_account.sa["scheduler"].email
    }
  }
}

# ---------------------------------------------------------------------------
# Observabilité : échec de lot et retard de détection > 48 h
# ---------------------------------------------------------------------------
resource "google_monitoring_notification_channel" "ops" {
  project      = var.project_id
  display_name = "Ops VLI ${var.environnement}"
  type         = "email"
  labels       = { email_address = var.email_alertes_ops }
}

resource "google_logging_metric" "echec_lot" {
  project = var.project_id
  name    = "vli_echec_lot"
  filter  = "resource.type=\"cloud_run_job\" AND jsonPayload.evenement=\"lot_echec\""
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
  }
}

resource "google_logging_metric" "retard_detection" {
  project = var.project_id
  name    = "vli_retard_detection"
  filter  = "resource.type=\"cloud_run_job\" AND jsonPayload.evenement=\"retard_detection_48h\""
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
  }
}

resource "google_monitoring_alert_policy" "alertes" {
  for_each = {
    echec_lot        = google_logging_metric.echec_lot.name
    retard_detection = google_logging_metric.retard_detection.name
  }
  project      = var.project_id
  display_name = "VLI ${var.environnement} : ${each.key}"
  combiner     = "OR"
  conditions {
    display_name = each.key
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${each.value}\" AND resource.type=\"cloud_run_job\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
  notification_channels = [google_monitoring_notification_channel.ops.id]
}

# Le registre d'images « vli » est créé par infra/amorcage/initialiser-gcp.sh : il doit
# exister avant le premier déploiement (les images y sont poussées avant terraform apply).

# ---------------------------------------------------------------------------
# Jetons Search Console : un secret par connexion, nommé « gsc-<id> ».
# L'application les crée et les supprime ; le job de trafic les lit. Les droits sont
# restreints par condition IAM aux seuls secrets « gsc- » (aucun accès aux autres secrets).
# ---------------------------------------------------------------------------
# Création de secret : Google la vérifie sur le PROJET (le secret n'existe pas encore), donc
# une condition sur le nom du secret ne peut pas s'appliquer. Rôle personnalisé limité à la
# seule permission de création ; lecture, ajout de version et suppression restent
# conditionnés au préfixe « gsc- » (rôle ci-dessous).
resource "google_project_iam_custom_role" "createur_secrets" {
  project     = var.project_id
  role_id     = "vliCreateurSecrets${title(var.environnement)}"
  title       = "VLI - création de secrets (jetons Search Console)"
  permissions = ["secretmanager.secrets.create"]
}

resource "google_project_iam_member" "gsc_app_creation" {
  project = var.project_id
  role    = google_project_iam_custom_role.createur_secrets.id
  member  = "serviceAccount:${google_service_account.sa["app"].email}"
}

resource "google_project_iam_member" "gsc_app" {
  project = var.project_id
  role    = "roles/secretmanager.admin"
  member  = "serviceAccount:${google_service_account.sa["app"].email}"
  condition {
    title      = "secrets-gsc-uniquement"
    expression = "resource.name.startsWith(\"projects/${data.google_project.courant.number}/secrets/gsc-\")"
  }
}

resource "google_project_iam_member" "gsc_sync" {
  project = var.project_id
  role    = "roles/secretmanager.admin" # lecture (trafic) et suppression (purge RGPD)
  member  = "serviceAccount:${google_service_account.sa["sync"].email}"
  condition {
    title      = "secrets-gsc-uniquement"
    expression = "resource.name.startsWith(\"projects/${data.google_project.courant.number}/secrets/gsc-\")"
  }
}

data "google_project" "courant" {
  project_id = var.project_id
}

# ---------------------------------------------------------------------------
# Application Next.js (Cloud Run, UE). Public : les pages exigent une session Supabase,
# le webhook Stripe est vérifié par signature. Aucune clé n'est passée en clair.
# ---------------------------------------------------------------------------
locals {
  secrets_app = {
    SUPABASE_SERVICE_ROLE_KEY  = "supabase-service-role-key"
    STRIPE_SECRET_KEY          = "stripe-secret-key"
    STRIPE_WEBHOOK_SECRET      = "stripe-webhook-secret"
    GOOGLE_OAUTH_CLIENT_SECRET = "google-oauth-client-secret"
    SECRET_COOKIE              = "secret-cookie"
  }
  env_app = {
    GCP_PROJECT                   = var.project_id
    NEXT_PUBLIC_SUPABASE_URL      = var.supabase_url
    NEXT_PUBLIC_SUPABASE_ANON_KEY = var.supabase_anon_key
    URL_APP                       = var.url_app
    STRIPE_PRIX_VEILLE            = var.stripe_prix_veille
    GOOGLE_OAUTH_CLIENT_ID        = var.google_oauth_client_id
    KMS_CLE_JETONS                = google_kms_crypto_key.jetons_oauth.id
  }
}

resource "google_cloud_run_v2_service" "app" {
  count               = var.image_web == "" ? 0 : 1
  project             = var.project_id
  name                = "vli-app"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = var.environnement == "prod"
  labels              = local.labels

  template {
    service_account = google_service_account.sa["app"].email
    scaling {
      min_instance_count = var.environnement == "prod" ? 1 : 0
      max_instance_count = 10
    }
    containers {
      image = var.image_web
      ports {
        container_port = 8080
      }
      dynamic "env" {
        for_each = local.env_app
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.secrets_app
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.s[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
      resources {
        limits = { cpu = "1", memory = "1Gi" }
      }
    }
  }
  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.acces,
    google_secret_manager_secret_version.provisoire,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "public" {
  count    = var.image_web == "" ? 0 : 1
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app[0].name
  role     = "roles/run.invoker"
  member   = "allUsers"
}
