output "bucket_brut" {
  value = google_storage_bucket.brut.name
}

output "comptes_de_service" {
  value = { for k, sa in google_service_account.sa : k => sa.email }
}

output "tables_bigquery" {
  value = sort(keys(google_bigquery_table.t))
}

output "cle_kms_jetons_oauth" {
  value = google_kms_crypto_key.jetons_oauth.id
}

output "bucket_clients" {
  value = google_storage_bucket.clients.name
}

output "url_service_app" {
  value = try(google_cloud_run_v2_service.app[0].uri, null)
}
