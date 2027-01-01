variable "project_id" {
  type        = string
  description = "GCP project ID for Cloud Run and Cloud Deploy"
}

variable "region" {
  type        = string
  default     = "europe-west1"
  description = "GCP region"
}

variable "billing_account" {
  type        = string
  description = "GCP billing account ID (required to enforce billing budget)"
}

variable "monthly_budget_amount" {
  type        = number
  default     = 50
  description = "Monthly budget alert threshold in var.budget_currency"
}

variable "budget_currency" {
  type        = string
  default     = "USD"
  description = "ISO currency code for billing budget"
}

variable "service_name" {
  type        = string
  default     = "backend"
  description = "Cloud Run service name"
}

variable "pipeline_name" {
  type        = string
  default     = "backend-pipeline"
  description = "Cloud Deploy delivery pipeline name"
}

variable "target_name" {
  type        = string
  default     = "prod"
  description = "Cloud Deploy target name"
}

variable "github_repository" {
  type        = string
  description = "GitHub repository allowed via OIDC (owner/repo)"
}

variable "initial_image" {
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
  description = "Initial Cloud Run container image before first lights-out deploy"
}

variable "container_port" {
  type        = number
  default     = 8000
  description = "Port the application listens on: WORKLOAD_PORT in its workload.env, 8000 when that is not set. Cloud Run also passes it as PORT"
}

variable "public_service" {
  type        = bool
  description = "Whether the Cloud Run service answers anyone on the internet, with no login. No default: say it. With false, lights-out's probes need an APP_URL they can reach (docs/adr/0157 §7)"
}

variable "artifact_repository" {
  type        = string
  default     = "lights-out"
  description = "Artifact Registry repository for the images lights-out releases"
}

variable "deletion_protection" {
  type        = bool
  default     = true
  description = "Refuse to destroy the Cloud Run service; set false and apply before terraform destroy"
}

variable "investigator_members" {
  type        = list(string)
  default     = []
  description = "Principals allowed to mint a short-lived token for the read-only investigator, e.g. [\"user:you@example.com\"] (docs/adr/0141 §4)"
}
