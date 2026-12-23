# Deployment and Configuration Notes

## Current supported local setup

The checked-in Docker Compose configuration starts:
- `db`: PostgreSQL with the pgvector extension.
- `web`: the FastAPI application.

Ollama is not a Docker Compose service in this repository. The documented Windows setup runs Ollama on the host and lets the application container reach it at `http://host.docker.internal:11434`.

## Google Cloud deployment script status

The repository contains `deploy.ps1`, which provisions Google Cloud resources such as Cloud Run, Cloud SQL, Secret Manager, and Cloud Storage. However, the current `app/rag.py` sends embedding and generation requests to Ollama using `OLLAMA_BASE_URL`. It does not call Vertex AI or Google GenAI.

Therefore, do not describe the current repository as a verified one-command Google Cloud deployment. Before using `deploy.ps1` for a real deployment, the project needs a deliberate cloud model-serving design, a reachable secured Ollama endpoint or a code change to a supported hosted model API, and a deployment configuration that supplies the matching environment variables. The deployment script should also be reviewed for costs and permissions.

## Cost warning

Cloud SQL instances and other provisioned cloud resources may incur charges even when idle. Review current cloud pricing, quotas, IAM permissions, network access, and security settings before creating resources. Delete resources you no longer need.

## Production checklist

- Use a managed secret store for credentials.
- Use HTTPS and a properly configured domain.
- Restrict database network access.
- Use a secured, private model-serving endpoint.
- Add rate limiting and stronger upload validation.
- Add automated tests and database migrations.
- Configure monitoring, backups, and budget alerts.
- Review user-data retention and deletion behavior.
