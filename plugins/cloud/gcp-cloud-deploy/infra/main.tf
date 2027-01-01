terraform {
  required_version = ">= 1.6.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# The Billing Budgets API refuses a person's login (403) unless the request
# names a project to count against. Only the budget needs it (docs/adr/0159 §3).
provider "google" {
  alias                 = "billing"
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}

locals {
  apis = toset([
    "run.googleapis.com",
    "clouddeploy.googleapis.com",
    "cloudbuild.googleapis.com", # Cloud Deploy runs its render and deploy jobs on it
    "storage.googleapis.com",
    "artifactregistry.googleapis.com",
    "iamcredentials.googleapis.com",
    "billingbudgets.googleapis.com",
    "monitoring.googleapis.com",
  ])
}

resource "google_project_service" "enabled" {
  for_each           = local.apis
  service            = each.value
  disable_on_destroy = false
}

resource "google_billing_budget" "monthly_guard" {
  provider        = google.billing
  billing_account = var.billing_account
  display_name    = "${var.service_name}-lights-out-budget"

  budget_filter {
    projects = ["projects/${var.project_id}"]
  }

  amount {
    specified_amount {
      currency_code = var.budget_currency
      units         = tostring(var.monthly_budget_amount)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }

  threshold_rules {
    threshold_percent = 1.0
  }

  depends_on = [google_project_service.enabled]
}

resource "google_service_account" "runtime" {
  account_id   = "${var.service_name}-runtime"
  display_name = "lights-out Cloud Run runtime identity"
}

resource "google_service_account" "deployer" {
  account_id   = "${var.service_name}-deployer"
  display_name = "lights-out keyless OIDC deployer"
}

resource "google_project_iam_member" "deployer_roles" {
  for_each = toset([
    "roles/clouddeploy.releaser",
    "roles/run.developer",
    "roles/artifactregistry.writer",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.deployer.email}"
}

resource "google_service_account_iam_member" "deployer_act_as_runtime" {
  service_account_id = google_service_account.runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer.email}"
}

# verify/slo.sh runs as the deployer and reads Cloud Run's request metrics
# (docs/adr/0157 §4).
resource "google_project_iam_member" "deployer_reads_metrics" {
  project = var.project_id
  role    = "roles/monitoring.viewer"
  member  = "serviceAccount:${google_service_account.deployer.email}"
}

# What Cloud Deploy runs as (docs/adr/0157 §7): not the project's default
# Compute Engine account, which has no role here, and not the deployer, which
# starts a release and never applies one.
resource "google_service_account" "executor" {
  account_id   = "${var.service_name}-executor"
  display_name = "lights-out Cloud Deploy execution identity"
}

resource "google_project_iam_member" "executor_roles" {
  for_each = toset([
    "roles/clouddeploy.jobRunner",
    "roles/run.developer",
    "roles/artifactregistry.reader",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.executor.email}"
}

resource "google_service_account_iam_member" "executor_act_as_runtime" {
  service_account_id = google_service_account.runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.executor.email}"
}

resource "google_service_account_iam_member" "deployer_act_as_executor" {
  service_account_id = google_service_account.executor.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer.email}"
}

resource "google_artifact_registry_repository" "images" {
  repository_id = var.artifact_repository
  location      = var.region
  format        = "DOCKER"
  description   = "Images lights-out builds, signs and releases"
  depends_on    = [google_project_service.enabled]
}

# Where deploy.sh uploads a release's two manifests. Without it gcloud creates
# a bucket of its own, for which the deployer would need a storage role on the
# whole project.
resource "google_storage_bucket" "release_source" {
  name                        = "${var.project_id}-${var.service_name}-releases"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  depends_on                  = [google_project_service.enabled]
}

# legacyBucketReader is the narrowest role with storage.buckets.get, which
# gcloud calls before it uploads.
resource "google_storage_bucket_iam_member" "deployer_release_source" {
  for_each = toset([
    "roles/storage.objectCreator",
    "roles/storage.legacyBucketReader",
  ])
  bucket = google_storage_bucket.release_source.name
  role   = each.value
  member = "serviceAccount:${google_service_account.deployer.email}"
}

# The read-only investigation of an incident (docs/adr/0141 §4): its own
# identity, never the deployer, with three viewer roles and nothing else —
# no roles/viewer, no monitoring role, no private logs, and no key. It is
# reached by a short-lived token: impersonated by investigator_members, or
# through the repository's keyless OIDC login below.
resource "google_service_account" "investigator" {
  account_id   = "${var.service_name}-investigator"
  display_name = "lights-out read-only incident investigator"
}

resource "google_project_iam_member" "investigator_roles" {
  for_each = toset([
    "roles/logging.viewer",
    "roles/run.viewer",
    "roles/clouddeploy.viewer",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.investigator.email}"
}

resource "google_service_account_iam_member" "investigator_token_creators" {
  for_each           = toset(var.investigator_members)
  service_account_id = google_service_account.investigator.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = each.value
}

resource "google_iam_workload_identity_pool" "ci" {
  workload_identity_pool_id = "${var.service_name}-ci-pool"
  display_name              = "lights-out CI OIDC Pool"
  depends_on                = [google_project_service.enabled]
}

resource "google_iam_workload_identity_pool_provider" "github_oidc" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.ci.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-oidc"
  display_name                       = "GitHub Actions OIDC"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }

  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
  }

  attribute_condition = "assertion.repository == '${var.github_repository}'"
}

resource "google_service_account_iam_member" "github_wif_binding" {
  service_account_id = google_service_account.deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.ci.name}/attribute.repository/${var.github_repository}"
}

resource "google_service_account_iam_member" "github_wif_investigator" {
  service_account_id = google_service_account.investigator.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.ci.name}/attribute.repository/${var.github_repository}"
}

resource "google_cloud_run_v2_service" "app" {
  name                = var.service_name
  location            = var.region
  deletion_protection = var.deletion_protection
  depends_on          = [google_billing_budget.monthly_guard]

  template {
    service_account = google_service_account.runtime.email
    containers {
      image = var.initial_image
      ports {
        container_port = var.container_port
      }
      env {
        name  = "APP_VERSION"
        value = "0.1.0"
      }
    }
  }

  # From the first release on, the revisions and the traffic are the
  # pipeline's: an apply must not put initial_image back.
  lifecycle {
    ignore_changes = [template, traffic, client, client_version]
  }
}

# Off unless the person applying says so (docs/adr/0157 §7). An organisation
# with domain-restricted sharing refuses this grant.
resource "google_cloud_run_v2_service_iam_member" "public" {
  count    = var.public_service ? 1 : 0
  name     = google_cloud_run_v2_service.app.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_clouddeploy_target" "prod" {
  name     = var.target_name
  location = var.region

  run {
    location = "projects/${var.project_id}/locations/${var.region}"
  }

  execution_configs {
    usages          = ["RENDER", "DEPLOY"]
    service_account = google_service_account.executor.email
  }

  depends_on = [google_project_iam_member.executor_roles]
}

resource "google_clouddeploy_delivery_pipeline" "pipeline" {
  name     = var.pipeline_name
  location = var.region

  serial_pipeline {
    stages {
      target_id = google_clouddeploy_target.prod.name
      strategy {
        canary {
          runtime_config {
            cloud_run {
              automatic_traffic_control = true
              canary_revision_tags      = ["canary"]
            }
          }
          # The phases canary-0, canary-5 and canary-25, then stable, which
          # is implicit (docs/adr/0157 §1). 0 is the staging the launchpad
          # expects of deploy.sh; 5 and 25 are its stages.
          canary_deployment {
            percentages = [0, 5, 25]
          }
        }
      }
    }
  }
}
