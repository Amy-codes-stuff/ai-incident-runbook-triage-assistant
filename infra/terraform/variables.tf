variable "aws_region" {
  type        = string
  description = "AWS region for SNS, Lambda, and CloudWatch alarm."
  default     = "ap-south-1"
}

variable "project_name" {
  type        = string
  description = "Prefix for created AWS resources."
  default     = "ai-incident-triage"
}

variable "triage_api_url" {
  type        = string
  description = "Public HTTPS URL of the FastAPI POST /alerts/cloudwatch endpoint."
}

variable "alert_webhook_token" {
  type        = string
  description = "Shared secret sent in X-Alert-Token header (must match ALERT_WEBHOOK_TOKEN on the API, which rejects alarms when unset)."
  sensitive   = true
  default     = ""
}

variable "default_log_group" {
  type        = string
  description = "Optional CloudWatch Log Group name forwarded with alarms."
  default     = ""
}

variable "monitored_instance_id" {
  type        = string
  description = "Optional EC2 instance ID to attach the example High-CPU alarm."
  default     = ""
}
