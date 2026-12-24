# Cloud Run deployment — v0.4.2

Run from the directory containing `main.py` and `Procfile`. Requires an active billing account and permission to create resources/IAM bindings in `aidtnp-w10`. No quota increase, GPU, Docker installation or Dockerfile is requested. Cloud Build and Artifact Registry are used automatically and can incur charges. Keep the existing bucket private.

## 1. Test locally

```bash
pip install -r requirements.txt
# If .env is absent: cp .env.example .env
python check_storage.py --write
uvicorn main:app --reload --port 8001
```

Verify the rotation feature on a real receipt with 90°, 180° and 270° rotation, plus a correctly oriented receipt. Auto-save or manually save and open the stored receipt. Stop Uvicorn when finished.

## 2. Project and services

```bash
gcloud auth login
gcloud config set project aidtnp-w10
PROJECT=aidtnp-w10
REGION=asia-southeast1
SA=smart-expense-run@$PROJECT.iam.gserviceaccount.com
BUCKET=smart-expense-tracker-bucket
SECRET=smart-expense-demo-password

gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com \
  vision.googleapis.com language.googleapis.com storage.googleapis.com \
  --project "$PROJECT"
```

## 3. Runtime service account and permissions (one time)

```bash
gcloud iam service-accounts create smart-expense-run \
  --display-name='Smart Expense Cloud Run' --project "$PROJECT"

gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
  --member="serviceAccount:$SA" --role=roles/storage.objectUser

gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:$SA" --role=roles/serviceusage.serviceUsageConsumer
```

If the account already exists, skip creation. The deployer needs `iam.serviceAccounts.actAs` on the runtime account (e.g. role `roles/iam.serviceAccountUser`). Runtime account uses attached ADC, not downloaded keys. The deployer also needs source-deploy permissions, API enablement and IAM/secret admin permissions for setup. If needed, ask the project administrator to grant only those permissions.

## 4. Cloud Build identity

```bash
gcloud builds get-default-service-account --project "$PROJECT" --region "$REGION"
```

Check the returned email. For Cloud Run source builds, grant `roles/run.builder` to the build account actually used (typically the Compute Engine default service account in newer projects, not the runtime service account). Replace the placeholder below with its email; if already granted, skip.

```bash
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member='serviceAccount:BUILD_ACCOUNT_EMAIL' --role=roles/run.builder
```

## 5. Demo password

Do not use your personal Google account password. Use a long random password and save it privately. In bash, the following prompts without echo or putting the password in shell history:

```bash
read -rsp 'New demo password: ' DEMO_PASS; echo
printf '%s' "$DEMO_PASS" | gcloud secrets create "$SECRET" \
  --replication-policy=automatic --data-file=- --project "$PROJECT"
unset DEMO_PASS

gcloud secrets add-iam-policy-binding "$SECRET" --project "$PROJECT" \
  --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor
```

If the secret already exists, reuse it (skip `create`) or add a new version intentionally. Do not commit a password or credentials file. The application refuses to start on Cloud Run without `DEMO_PASSWORD` and GCP storage.

## 6. Deploy

```bash
gcloud run deploy smart-expense-tracker \
  --source . --project "$PROJECT" --region "$REGION" \
  --service-account "$SA" --allow-unauthenticated \
  --cpu 1 --memory 1Gi --concurrency 1 --timeout 180 \
  --min-instances 0 --max-instances 1 \
  --set-env-vars GOOGLE_CLOUD_PROJECT=aidtnp-w10,DATA_BACKEND=gcp,GCS_BUCKET=smart-expense-tracker-bucket,NLP_ENABLED=true,NLP_MIN_CONFIDENCE=0.55 \
  --set-secrets DEMO_PASSWORD=smart-expense-demo-password:latest
```

The public HTTPS URL is reachable without Google IAM login, but the app requires HTTP Basic (`demo` + your secret) for pages and APIs. Static assets contain no data. If org policy blocks public invocation, do not try to bypass organization policy: ask administrator or keep private. Cloud Run is not a multi-user isolation system; use demo receipts only and share the password privately. Scale-to-zero and instance limits are not a spending cap; configure budget alerts and monitor API usage. Set secret versions explicitly for repeatable production deployments; latest is used here for a simple demo.

Get the actual URL and logs:

```bash
gcloud run services describe smart-expense-tracker --project "$PROJECT" \
  --region "$REGION" --format='value(status.url)'
gcloud run services logs read smart-expense-tracker --project "$PROJECT" \
  --region "$REGION" --limit=50
```

Open URL; sign in with demo/password. Check `/api/status`, upload a rotated receipt, verify preview, ledger and dashboard, and check the bucket. Try a private/incognito window without password to verify protected API returns 401. Do not publish receipt data or credentials in screenshots. The data in the existing bucket remains available; deployment does not migrate SQLite or overwrite old objects.

Docs: https://docs.cloud.google.com/run/docs/deploying-source-code ; https://docs.cloud.google.com/run/docs/configuring/services/secrets ; https://docs.cloud.google.com/vision/docs/authentication

## 7. Upgrade existing service to v0.4.2

Keep the existing service, bucket, service account, secret, and region. From the new source directory, run:

```bash
gcloud run deploy smart-expense-tracker --source . \
  --project aidtnp-w10 --region asia-southeast1 \
  --update-env-vars PREPROCESS_ENABLED=true
```

Existing service configuration is retained unless explicitly changed. Verify `/api/status` reports `0.4.2`, Cloud Storage connection, and the existing auth prompt. Check crop/denoise and a clean receipt. To disable only new preprocessing without changing image rotation:

```bash
gcloud run services update smart-expense-tracker \
  --project aidtnp-w10 --region asia-southeast1 \
  --update-env-vars PREPROCESS_ENABLED=false
```

If deployment fails, inspect logs and keep the old serving revision, or roll traffic back to it from Cloud Run > Revisions. No bucket migration needed. OpenCV headless and NumPy are installed from requirements.txt by the buildpack.
