param([Parameter(Mandatory)][string]$Project, [string]$Region = "asia-south1")
$ErrorActionPreference = "Stop"
function g { gcloud @args; if ($LASTEXITCODE) { throw "gcloud failed: $args" } }
g config set project $Project
g services enable run.googleapis.com sqladmin.googleapis.com aiplatform.googleapis.com secretmanager.googleapis.com storage.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com iam.googleapis.com

$sa = "cloudrag@$Project.iam.gserviceaccount.com"
$bucket = "$Project-cloudrag-docs"
$pw = [guid]::NewGuid().ToString("N")
g iam service-accounts create cloudrag
g sql instances create cloudrag-db --database-version=POSTGRES_16 --edition=enterprise --tier=db-f1-micro --region=$Region
g sql databases create cloudrag --instance=cloudrag-db
g sql users create cloudrag --instance=cloudrag-db "--password=$pw"
g storage buckets create "gs://$bucket" --location=$Region --uniform-bucket-level-access --public-access-prevention

function Secret($name, $value) {
  $f = New-TemporaryFile
  Set-Content $f $value -NoNewline -Encoding ascii
  g secrets create $name "--data-file=$f"
  Remove-Item $f
  g secrets add-iam-policy-binding $name "--member=serviceAccount:$sa" --role=roles/secretmanager.secretAccessor
}
Secret "database-url" "postgresql+psycopg://cloudrag:$pw@/cloudrag?host=/cloudsql/${Project}:${Region}:cloudrag-db"
Secret "jwt-secret" ([guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N"))

foreach ($role in "roles/aiplatform.user", "roles/cloudsql.client") {
  g projects add-iam-policy-binding $Project "--member=serviceAccount:$sa" "--role=$role" --condition=None
}
g storage buckets add-iam-policy-binding "gs://$bucket" "--member=serviceAccount:$sa" --role=roles/storage.objectAdmin
$num = g projects describe $Project "--format=value(projectNumber)"
g projects add-iam-policy-binding $Project "--member=serviceAccount:$num-compute@developer.gserviceaccount.com" --role=roles/run.builder --condition=None

g run deploy cloudrag --source . --region=$Region "--service-account=$sa" --allow-unauthenticated --memory=1Gi --max-instances=2 --timeout=600 "--add-cloudsql-instances=${Project}:${Region}:cloudrag-db" "--set-secrets=DATABASE_URL=database-url:latest,JWT_SECRET_KEY=jwt-secret:latest" "--set-env-vars=GOOGLE_CLOUD_PROJECT=$Project,GCS_BUCKET_NAME=$bucket,VERTEX_LOCATION=global"
