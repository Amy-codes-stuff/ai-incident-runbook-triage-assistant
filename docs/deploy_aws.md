# Deploying to AWS EC2 (`t3.small`) + SSM Parameter Store + CloudWatch

> **Safety note:** None of these commands are run automatically. Review each step and watch AWS free-tier/billing carefully.

## 1. Local Docker Build & RAM Check (Before Touching AWS)

A `t3.small` has **2 GB RAM**. Test memory usage locally with a hard cap (`1.5g`) first:

```powershell
# Build CPU-only image
docker build -t triage-assistant:latest .

# Run locally with mounted indexes + memory cap
docker run --rm --name triage-test --memory="1.5g" -p 127.0.0.1:8000:8000 `
  -e GEMINI_API_KEY="your-key-here" `
  -e GEMINI_MODEL="gemini-4-hydrogen" `
  -e ENABLE_RERANKER="false" `
  -v "${PWD}\data\chroma:/app/data/chroma" `
  -v "${PWD}\data\bm25.pkl:/app/data/bm25.pkl" `
  triage-assistant:latest
```

In a second terminal, inspect actual RAM & CPU usage while sending `/ask` and `/triage` requests:

```powershell
docker stats triage-test --no-stream
```

- Check idle RAM + peak RAM after the first `/ask` (when `BAAI/bge-small-en-v1.5` loads).
- Keep `ENABLE_RERANKER=false` on `t3.small` unless `docker stats` shows comfortable headroom (< 1.4 GB peak).

---

## 2. Store `GEMINI_API_KEY` in SSM Parameter Store (Standard Tier)

Use the AWS Console or AWS CLI (Standard tier is free):

```bash
aws ssm put-parameter \
  --name "/triage-assistant/GEMINI_API_KEY" \
  --type "SecureString" \
  --tier "Standard" \
  --value "YOUR_REAL_GEMINI_API_KEY" \
  --region ap-south-1
```

Store `/triage-assistant/ALERT_WEBHOOK_TOKEN` and `/triage-assistant/APPROVAL_TOKEN` the same way, using two different random values. Pass the first one to Terraform as `alert_webhook_token`. The API returns 503 on alert and approval endpoints until these are set.

---

## 3. IAM Role for the EC2 Instance

Create an IAM role (e.g. `triage-assistant-ec2-role`) with trusted entity **EC2**, attaching:
1. `CloudWatchAgentServerPolicy` (for CloudWatch Logs & metrics).
2. The read-only telemetry policy created by Terraform (output `readonly_policy_arn`), so the API can read CloudWatch metrics and logs.
3. An inline least-privilege policy allowing reading **only** the app's parameters:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["ssm:GetParameter"],
      "Resource": "arn:aws:ssm:ap-south-1:YOUR_ACCOUNT_ID:parameter/triage-assistant/*"
    }
  ]
}
```

---

## 4. Launch EC2 `t3.small`

- **AMI:** Ubuntu 24.04 LTS (x86_64)
- **Instance type:** `t3.small` (2 vCPU, 2 GB RAM)
- **Storage:** 20 GB gp3
- **IAM instance profile:** `triage-assistant-ec2-role`
- **Security Group inbound rules:**
  - TCP `22` from **My IP** only
  - TCP `8000` from **My IP** (or put a reverse proxy/HTTPS on 443 if sharing publicly)

---

## 5. Install Docker & AWS CLI on EC2, Then Run

```bash
sudo apt-get update && sudo apt-get install -y docker.io awscli git
sudo usermod -aG docker ubuntu
newgrp docker

# Optional: add 1 GB swap as a safety cushion on t3.small
sudo fallocate -l 1G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile

# Clone your repo and copy pre-built data/chroma & data/bm25.pkl (via scp)
git clone https://github.com/YOUR_USERNAME/ai-incident-runbook-triage-assistant.git
cd ai-incident-runbook-triage-assistant
docker build -t triage-assistant:latest .

# Create CloudWatch log group once
aws logs create-log-group --log-group-name /triage-assistant/api --region ap-south-1

# Fetch secrets from SSM at runtime (never written to disk or committed)
get_secret() {
  aws ssm get-parameter --name "/triage-assistant/$1" --with-decryption \
    --query "Parameter.Value" --output text --region ap-south-1
}
export GEMINI_API_KEY=$(get_secret GEMINI_API_KEY)
export ALERT_WEBHOOK_TOKEN=$(get_secret ALERT_WEBHOOK_TOKEN)
export APPROVAL_TOKEN=$(get_secret APPROVAL_TOKEN)

docker run -d --restart unless-stopped \
  --name triage-assistant \
  -p 8000:8000 \
  --log-driver=awslogs \
  --log-opt awslogs-region=ap-south-1 \
  --log-opt awslogs-group=/triage-assistant/api \
  --log-opt awslogs-create-group=true \
  -e GEMINI_API_KEY \
  -e ALERT_WEBHOOK_TOKEN \
  -e APPROVAL_TOKEN \
  -e AWS_DEFAULT_REGION="ap-south-1" \
  -e GEMINI_MODEL="gemini-4-hydrogen" \
  -e ENABLE_RERANKER="false" \
  -e ABSTENTION_THRESHOLD="0.70" \
  -v "$PWD/data:/app/data" \
  triage-assistant:latest

unset GEMINI_API_KEY ALERT_WEBHOOK_TOKEN APPROVAL_TOKEN
```

Verify:
```bash
curl http://localhost:8000/health
```

---

## 6. One CloudWatch Alarm (Error Spike or High CPU)

**Option A — High CPU alarm (zero extra agent setup):**

```bash
aws cloudwatch put-metric-alarm \
  --alarm-name "triage-assistant-high-cpu" \
  --namespace AWS/EC2 \
  --metric-name CPUUtilization \
  --dimensions Name=InstanceId,Value=i-YOUR_INSTANCE_ID \
  --statistic Average \
  --period 300 \
  --threshold 85 \
  --comparison-operator GreaterThanThreshold \
  --evaluation-periods 2 \
  --region ap-south-1
```

**Option B — HTTP 5xx log metric filter:**
Create a metric filter on `/triage-assistant/api` matching `"ERROR"` or `"500 Internal Server Error"`, publish to custom namespace `TriageAssistant/API`, and alert when sum > 5 in 5 minutes.

---

## 7. Teardown Checklist (Avoid Unexpected Charges)

1. Terminate the EC2 instance (deletes its root EBS volume if configured).
2. Delete the CloudWatch alarm (`triage-assistant-high-cpu`) and log group (`/triage-assistant/api`).
3. Delete `/triage-assistant/GEMINI_API_KEY` from SSM Parameter Store if retiring the project.
