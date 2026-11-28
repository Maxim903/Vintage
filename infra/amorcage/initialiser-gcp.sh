#!/usr/bin/env bash
# Préparation d'un projet Google Cloud, à lancer UNE fois dans Cloud Shell.
# Crée : le bucket d'état Terraform, le registre d'images, le compte de service de
# déploiement et l'accès sans clé de GitHub Actions (Workload Identity Federation).
# Aucun secret n'est créé ni affiché. Relançable sans risque (étapes déjà faites ignorées).
#
# Usage : bash initialiser-gcp.sh <id-du-projet> [depot-github]
set -euo pipefail

PROJET="${1:?Usage : bash initialiser-gcp.sh ID_DU_PROJET}"
DEPOT="${2:-Maxim903/Vintage}"
REGION="europe-west9"
SA="vli-deploiement@${PROJET}.iam.gserviceaccount.com"

gcloud config set project "$PROJET" >/dev/null
NUMERO=$(gcloud projects describe "$PROJET" --format='value(projectNumber)')

echo "1/5 Activation des API nécessaires…"
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  cloudresourcemanager.googleapis.com serviceusage.googleapis.com storage.googleapis.com \
  artifactregistry.googleapis.com run.googleapis.com

echo "2/5 Bucket d'état Terraform (UE, versionné)…"
gcloud storage buckets describe "gs://${PROJET}-tfstate" >/dev/null 2>&1 ||
  gcloud storage buckets create "gs://${PROJET}-tfstate" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://${PROJET}-tfstate" --versioning >/dev/null

echo "3/5 Registre d'images Docker…"
gcloud artifacts repositories describe vli --location="$REGION" >/dev/null 2>&1 ||
  gcloud artifacts repositories create vli --repository-format=docker --location="$REGION"

echo "4/5 Compte de service de déploiement…"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 ||
  gcloud iam service-accounts create vli-deploiement --display-name="Déploiement GitHub Actions"
# Terraform crée comptes de service, droits, clés KMS, BigQuery… : rôle propriétaire du projet
# (projet dédié à l'environnement ; à restreindre plus tard si besoin).
gcloud projects add-iam-policy-binding "$PROJET" --member="serviceAccount:${SA}" \
  --role=roles/owner --condition=None >/dev/null

echo "5/5 Accès sans clé depuis GitHub Actions (dépôt ${DEPOT} uniquement)…"
gcloud iam workload-identity-pools describe github --location=global >/dev/null 2>&1 ||
  gcloud iam workload-identity-pools create github --location=global --display-name="GitHub"
gcloud iam workload-identity-pools providers describe depot --location=global \
  --workload-identity-pool=github >/dev/null 2>&1 ||
  gcloud iam workload-identity-pools providers create-oidc depot --location=global \
    --workload-identity-pool=github --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
    --attribute-condition="assertion.repository=='${DEPOT}'"
gcloud iam service-accounts add-iam-policy-binding "$SA" --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${NUMERO}/locations/global/workloadIdentityPools/github/attribute.repository/${DEPOT}" \
  >/dev/null

echo
echo "Terminé. Valeurs à reporter dans GitHub (variables de l'environnement) :"
echo "  GCP_PROJECT        = ${PROJET}"
echo "  TF_ETAT_BUCKET     = ${PROJET}-tfstate"
echo "  GCP_SA_DEPLOIEMENT = ${SA}"
echo "  GCP_WIF_PROVIDER   = projects/${NUMERO}/locations/global/workloadIdentityPools/github/providers/depot"
