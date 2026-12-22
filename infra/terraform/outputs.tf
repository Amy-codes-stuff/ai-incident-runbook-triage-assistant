output "sns_topic_arn" {
  description = "SNS topic ARN receiving CloudWatch alarms."
  value       = aws_sns_topic.triage_alerts.arn
}

output "lambda_function_name" {
  description = "Alarm forwarder Lambda function name."
  value       = aws_lambda_function.forwarder.function_name
}

output "readonly_policy_arn" {
  description = "Attach this read-only IAM policy to the FastAPI EC2 instance role."
  value       = aws_iam_policy.triage_readonly_telemetry.arn
}

output "forwarder_dlq_url" {
  description = "SQS queue holding alarms the forwarder could not deliver."
  value       = aws_sqs_queue.forwarder_dlq.url
}
