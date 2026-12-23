#!/usr/bin/env bash
# Commandes communes à GitHub Actions et à CodeBuild :
#   bash infra/ci.sh tests | creer | supprimer
set -euo pipefail
cd "$(dirname "$0")/.."

NOM=suivi-energie-demo
VERSION_TERRAFORM=1.17.3
SOMME_TERRAFORM=c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510
export AWS_REGION=eu-west-3 AWS_PAGER="" TF_IN_AUTOMATION=1 TF_INPUT=0

titre() { printf '\n=== %s ===\n' "$1"; }

installer_terraform() {
  local dossier="$HOME/.outils-ci" archive
  if [ ! -x "$dossier/terraform" ]; then
    titre "Installer Terraform $VERSION_TERRAFORM"
    mkdir -p "$dossier"
    archive="$dossier/terraform.zip"
    curl -fsSL -o "$archive" "https://releases.hashicorp.com/terraform/${VERSION_TERRAFORM}/terraform_${VERSION_TERRAFORM}_linux_amd64.zip"
    echo "$SOMME_TERRAFORM  $archive" | sha256sum -c -
    unzip -qo "$archive" terraform -d "$dossier"
    rm "$archive"
  fi
  export PATH="$dossier:$PATH"
}

installer_python() {
  titre "Installer les bibliothèques Python"
  python -m pip install --quiet --disable-pip-version-check \
    ".[dev]" -r requirements-lambda.txt -r streamlit/requirements.txt
}

ouvrir_etat() {
  COMPTE=$(aws sts get-caller-identity --query Account --output text)
  titre "Ouvrir l'état Terraform"
  terraform -chdir=infra/demo init -no-color -lockfile=readonly \
    -backend-config="bucket=${NOM}-etat-${COMPTE}"
}

tests() {
  installer_python
  titre "Tests Python"
  python -m pytest -q
  installer_terraform
  titre "Contrôles Terraform, sans compte AWS"
  terraform fmt -check -recursive infra
  local dossier
  for dossier in bootstrap demo; do
    terraform -chdir="infra/$dossier" init -no-color -backend=false -lockfile=readonly
    terraform -chdir="infra/$dossier" validate -no-color
    terraform -chdir="infra/$dossier" test -no-color
  done
  # Le vrai état s'ouvre ensuite sans trace de cette préparation.
  rm -rf infra/demo/.terraform
}

creer() {
  local commit version registre image
  commit=${GITHUB_SHA:-${CODEBUILD_RESOLVED_SOURCE_VERSION:-$(git rev-parse HEAD)}}
  version=${commit:0:12}
  installer_python
  installer_terraform
  ouvrir_etat
  registre="${COMPTE}.dkr.ecr.${AWS_REGION}.amazonaws.com"
  image="${registre}/${NOM}:${version}"

  if [ -n "$(aws ecr batch-get-image --repository-name "$NOM" --image-ids "imageTag=$version" --query 'images[].imageId.imageTag' --output text)" ]; then
    titre "L'image $version est déjà dans ECR"
  else
    titre "Construire et envoyer l'image $version"
    aws ecr get-login-password | docker login --username AWS --password-stdin "$registre"
    docker buildx build --platform linux/amd64 --provenance=false \
      -f Dockerfile.lambda -t "$image" --push .
  fi

  titre "Préparer les changements"
  terraform -chdir=infra/demo plan -no-color -lock-timeout=60s \
    -var="version_image=$version" -out=demo.tfplan
  # Créer ne doit jamais supprimer : les données seraient perdues sans accord.
  terraform -chdir=infra/demo show -json demo.tfplan | python -m scripts.controler_plan

  titre "Appliquer les changements"
  terraform -chdir=infra/demo apply -no-color -lock-timeout=60s demo.tfplan

  titre "Tester sur AWS"
  python -m scripts.verifier_aws

  titre "Terminé : version $version en place"
}

supprimer() {
  if [ "${CONFIRMATION:-}" != "SUPPRIMER" ]; then
    echo "Arrêt : écris SUPPRIMER en majuscules pour confirmer. Rien n'a été supprimé."
    exit 1
  fi
  installer_terraform
  ouvrir_etat
  titre "Supprimer l'application et ses données"
  terraform -chdir=infra/demo destroy -no-color -lock-timeout=60s -auto-approve \
    -var="version_image=suppression"
  local reste
  reste=$(terraform -chdir=infra/demo state list)
  if [ -n "$reste" ]; then
    printf 'Il reste des ressources :\n%s\n' "$reste"
    exit 1
  fi
  titre "Application supprimée"
  echo "Le socle reste en place : images, état, accès des deux chaînes et alerte."
  echo "Il se supprime depuis la page Streamlit, avec la case « Supprimer aussi le socle »."
}

case "${1:-}" in
  tests | creer | supprimer) "$1" ;;
  *)
    echo "Usage : bash infra/ci.sh tests | creer | supprimer"
    exit 2
    ;;
esac
