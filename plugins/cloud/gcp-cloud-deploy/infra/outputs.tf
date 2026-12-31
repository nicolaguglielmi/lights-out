output "workload_identity_provider" {
  value       = google_iam_workload_identity_pool_provider.github_oidc.name
  description = "Workload Identity Provider resource name for OIDC workflows"
}

output "deployer_service_account" {
  value       = google_service_account.deployer.email
  description = "Least-privilege deployer service account email"
}

output "investigator_service_account" {
  value       = google_service_account.investigator.email
  description = "Read-only investigator service account email (docs/adr/0141 §4)"
}

output "cloud_run_url" {
  value       = google_cloud_run_v2_service.app.uri
  description = "Cloud Run service URL"
}

output "delivery_pipeline" {
  value       = google_clouddeploy_delivery_pipeline.pipeline.name
  description = "Cloud Deploy delivery pipeline name"
}

output "executor_service_account" {
  value       = google_service_account.executor.email
  description = "Service account Cloud Deploy runs its jobs as"
}

output "artifact_registry_repository" {
  value       = google_artifact_registry_repository.images.repository_id
  description = "ARTIFACT_REGISTRY_REPOSITORY for REGISTRY=artifact-registry"
}

output "release_source_bucket" {
  value       = google_storage_bucket.release_source.name
  description = "CLOUD_DEPLOY_SOURCE_BUCKET, where deploy.sh uploads a release's manifests"
}
