terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

# 1. SNS topic receiving CloudWatch alarm notifications
resource "aws_sns_topic" "triage_alerts" {
  name = "${var.project_name}-alerts"
}

# 2. Least-privilege READ-ONLY IAM policy for the FastAPI triage service
resource "aws_iam_policy" "triage_readonly_telemetry" {
  name        = "${var.project_name}-readonly-telemetry"
  description = "Read-only CloudWatch metrics and logs access for incident triage (no write/mutate permissions)."

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadOnlyCloudWatchMetricsAndLogs"
        Effect = "Allow"
        Action = [
          "cloudwatch:GetMetricData",
          "logs:FilterLogEvents",
          "logs:DescribeLogGroups"
        ]
        Resource = "*"
      }
    ]
  })
}

# 3. Lambda execution role (write its own logs only)
resource "aws_iam_role" "lambda_forwarder" {
  name = "${var.project_name}-lambda-forwarder-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "lambda.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_basic_logs" {
  role       = aws_iam_role.lambda_forwarder.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Alarms that still fail after Lambda's automatic retries are kept here for 14 days
resource "aws_sqs_queue" "forwarder_dlq" {
  name                      = "${var.project_name}-alarm-forwarder-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_iam_role_policy" "lambda_dlq_send" {
  name = "${var.project_name}-forwarder-dlq-send"
  role = aws_iam_role.lambda_forwarder.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "sqs:SendMessage"
        Resource = aws_sqs_queue.forwarder_dlq.arn
      }
    ]
  })
}

# 4. Package and deploy the stdlib-only Lambda forwarder
data "archive_file" "forwarder_zip" {
  type        = "zip"
  source_file = "${path.module}/../lambda_forwarder.py"
  output_path = "${path.module}/lambda_forwarder.zip"
}

resource "aws_lambda_function" "forwarder" {
  function_name    = "${var.project_name}-alarm-forwarder"
  role             = aws_iam_role.lambda_forwarder.arn
  handler          = "lambda_forwarder.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.forwarder_zip.output_path
  source_code_hash = data.archive_file.forwarder_zip.output_base64sha256
  timeout          = 20
  memory_size      = 128

  dead_letter_config {
    target_arn = aws_sqs_queue.forwarder_dlq.arn
  }

  # Lambda validates DLQ permissions at creation time
  depends_on = [aws_iam_role_policy.lambda_dlq_send]

  environment {
    variables = {
      TRIAGE_API_URL      = var.triage_api_url
      ALERT_WEBHOOK_TOKEN = var.alert_webhook_token
      DEFAULT_LOG_GROUP   = var.default_log_group
    }
  }
}

resource "aws_lambda_permission" "allow_sns" {
  statement_id  = "AllowExecutionFromSNS"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.forwarder.function_name
  principal     = "sns.amazonaws.com"
  source_arn    = aws_sns_topic.triage_alerts.arn
}

resource "aws_sns_topic_subscription" "lambda_sub" {
  topic_arn = aws_sns_topic.triage_alerts.arn
  protocol  = "lambda"
  endpoint  = aws_lambda_function.forwarder.arn
}

# 5. Example CloudWatch alarm wired to SNS (optional instance_id)
resource "aws_cloudwatch_metric_alarm" "high_cpu" {
  count               = var.monitored_instance_id != "" ? 1 : 0
  alarm_name          = "${var.project_name}-ec2-high-cpu"
  alarm_description   = "EC2 CPUUtilization exceeded 85% for 5 minutes."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 5
  metric_name         = "CPUUtilization"
  namespace           = "AWS/EC2"
  period              = 60
  statistic           = "Average"
  threshold           = 85
  alarm_actions       = [aws_sns_topic.triage_alerts.arn]
  ok_actions          = [aws_sns_topic.triage_alerts.arn]

  dimensions = {
    InstanceId = var.monitored_instance_id
  }
}
