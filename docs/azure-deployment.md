# Azure deployment

How the production server runs on Azure: Postgres Flexible Server and Container Apps, created once by hand with the `az` CLI (no Bicep or Terraform: one person, one environment). Later deploys only change the container image, through GitHub Actions (`.github/workflows/cd.yml`).

```
Host (Claude Code, Claude Desktop)
  │ HTTPS + Descope token
  ▼
Container Apps: laburo-match (0.5 vCPU, 1 GiB, 0–2 replicas)
  │ TLS                         │ HTTPS
  ▼                             ▼
Postgres Flexible Server     OpenAI, Get on Board, SerpApi, Opik, Descope
(B1ms, Postgres 18)
```

## Choices

| Choice | Why |
|---|---|
| Region `brazilsouth` | Measured in spike 1.8 (cold start 23–26 s); the app and the database must share a region, since a tool makes many short queries. If B1ms is not offered there, use `eastus` for both. |
| Postgres Flexible Server, Burstable B1ms, 32 GB, Postgres 18 | Covered by the free services of the account (750 h a month for 12 months); the same major as local and CI. |
| Firewall: Azure services only (`--public-access 0.0.0.0`), TLS required | Container Apps' outbound IPs are not fixed, so a rule for them would break without warning; a private network (VNet) adds a subnet and a private DNS zone for one small server. What protects the port is a random 43-character password and TLS (`require_secure_transport` is on by default). |
| Container Apps, consumption, 0.5 vCPU / 1 GiB, 0–2 replicas | Scales to zero (no traffic, no cost; a wake-up costs ~25 s). 1 GiB because the CV parser's subprocess may use up to 512 MB. Two replicas at most: B1ms allows ~50 connections and Azure reserves part of them, while each replica opens up to 12 (`DB_POOL_SIZE` 10 + the checkpointer's 2) and one more while it starts. |
| Secrets in Container Apps, referenced as `secretref:` | Nothing secret in the repo or in the image; rotating one is one command. |
| A placeholder image first | Descope needs the app's URL, and the server in production refuses to start without Descope's: the placeholder gives the URL, the first CD deploy swaps in the real image. |

## Before you start

- The Azure budget alert exists (USD 20 a month).
- `az login` done; `az account show` names the subscription to use.
- Keep at hand, without pasting them anywhere: the production OpenAI key, the SerpApi key, the Opik key and workspace.

Written for Azure CLI 2.93: parameter names change between versions, so when one is refused, `--help` on that command gives today's name. Every command below runs in one bash session. Secrets are read with `read -rs` (nothing shown, nothing in the shell history: the history keeps `$OPENAI_KEY`, never its value).

## 1. Names

```bash
RG=laburo-match-rg
LOCATION=brazilsouth
PG=laburo-match-pg-CHANGE-ME   # globally unique: it becomes <name>.postgres.database.azure.com
ENV_NAME=laburo-match-env
APP=laburo-match

# Kept outside the repository for later sessions (no secrets in it).
mkdir -p ~/.config/laburo-match
printf 'RG=%s\nLOCATION=%s\nPG=%s\nENV_NAME=%s\nAPP=%s\n' \
  "$RG" "$LOCATION" "$PG" "$ENV_NAME" "$APP" > ~/.config/laburo-match/azure.env
```

A later session starts with `source ~/.config/laburo-match/azure.env`.

## 2. Providers and resource group

```bash
az provider register --namespace Microsoft.App --wait
az provider register --namespace Microsoft.OperationalInsights --wait
az provider register --namespace Microsoft.DBforPostgreSQL --wait
az group create --name "$RG" --location "$LOCATION"
```

## 3. Postgres

```bash
PG_PASSWORD=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")

az postgres flexible-server create \
  --resource-group "$RG" --name "$PG" --location "$LOCATION" \
  --tier Burstable --sku-name Standard_B1ms --storage-size 32 --version 18 \
  --admin-user laburo --admin-password "$PG_PASSWORD" \
  --public-access 0.0.0.0 --zonal-resiliency Disabled --backup-retention 7 --yes

az postgres flexible-server db create --resource-group "$RG" --server-name "$PG" --name laburo
```

Check what the privacy section of the README promises:

```bash
az postgres flexible-server parameter show --resource-group "$RG" --server-name "$PG" \
  --name require_secure_transport --query value -o tsv          # on
az postgres flexible-server show --resource-group "$RG" --name "$PG" \
  --query "{version:version, sku:sku.name, storageGb:storage.storageSizeGb, backupDays:backup.backupRetentionDays}"
```

The password lives only in the `database-url` secret of step 5. To keep it for `psql`, save it in a password manager now (`echo "$PG_PASSWORD"` prints it once; it is not in the history).

## 4. Container Apps environment and the placeholder app

```bash
az containerapp env create --resource-group "$RG" --name "$ENV_NAME" --location "$LOCATION"

az containerapp create --resource-group "$RG" --name "$APP" --environment "$ENV_NAME" \
  --image mcr.microsoft.com/k8se/quickstart:latest --target-port 80 --ingress external \
  --cpu 0.5 --memory 1.0Gi --min-replicas 0 --max-replicas 2

APP_URL=https://$(az containerapp show --resource-group "$RG" --name "$APP" \
  --query properties.configuration.ingress.fqdn -o tsv)
echo "APP_URL=$APP_URL" >> ~/.config/laburo-match/azure.env
curl -s -o /dev/null -w "%{http_code}\n" "$APP_URL"            # 200, the placeholder page
```

The environment creates a Log Analytics workspace for the container's logs (the first 5 GB a month are free).

## 5. Secrets

```bash
read -rs OPENAI_KEY && echo ok      # the production project's key
read -rs SERPAPI_KEY && echo ok
read -rs OPIK_KEY && echo ok
UPLOAD_SECRET=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")  # new, not the local one
DATABASE_URL="postgresql+psycopg://laburo:$PG_PASSWORD@$PG.postgres.database.azure.com:5432/laburo?sslmode=require"

az containerapp secret set --resource-group "$RG" --name "$APP" --secrets \
  database-url="$DATABASE_URL" openai-api-key="$OPENAI_KEY" serpapi-api-key="$SERPAPI_KEY" \
  opik-api-key="$OPIK_KEY" upload-signing-secret="$UPLOAD_SECRET"
```

## 6. Settings

Everything except `DESCOPE_CONFIG_URL`, which comes from Descope in step 7. The placeholder ignores them; the real image reads them from its first start.

```bash
read -r OPIK_WORKSPACE

az containerapp update --resource-group "$RG" --name "$APP" --set-env-vars \
  APP_ENV=production SERVER_HOST=0.0.0.0 PUBLIC_BASE_URL="$APP_URL" \
  LIVE_SOURCES=getonbrd,google_jobs \
  OPIK_PROJECT=laburo-match-production OPIK_WORKSPACE="$OPIK_WORKSPACE" \
  DATABASE_URL=secretref:database-url OPENAI_API_KEY=secretref:openai-api-key \
  SERPAPI_API_KEY=secretref:serpapi-api-key OPIK_API_KEY=secretref:opik-api-key \
  UPLOAD_SIGNING_SECRET=secretref:upload-signing-secret
```

Every other setting keeps its default (`.env.sample` lists them); `OBS_CAPTURE_PII` stays off, which the privacy section relies on. The SerpApi plan is shared with local development: the server reads what is left from the account before each search, whichever server spent it.

## 7. Login with Descope

The server is only an OAuth resource server: Descope runs login, sign-up and client registration. Without `DESCOPE_CONFIG_URL` the real image refuses to start in production, so this step comes before the first deploy.

1. In the [Descope console](https://app.descope.com/), create a project (the free plan is enough).
2. Turn on **Dynamic Client Registration** at the project level (**Project Settings → OIDC → Client Registration**; Descope moves menus, so search for it if it is not there). Every MCP host then registers itself, with no client id to hand out.
3. Create an **MCP Server** for the app (its URL is `$APP_URL/mcp`) and keep sign-up open, so anyone with the URL can create an account; the server's own `MAX_USERS` (10) caps how many.
4. Copy the MCP Server's **Discovery URL**, which ends in `/.well-known/openid-configuration`, and set it:

```bash
read -r DESCOPE_CONFIG_URL    # https://api.<region>.descope.com/v1/apps/<project id>/.well-known/openid-configuration
az containerapp update --resource-group "$RG" --name "$APP" --set-env-vars \
  DESCOPE_CONFIG_URL="$DESCOPE_CONFIG_URL"
```

After the first real login (once step 9 has deployed the real image), check two things: a 401 right after logging in means the token's audience is not what the server expects; and `users.email` empty means the access token does not carry `email` (add it to the token through a JWT template in Descope).

## 8. Check

```bash
az containerapp show --resource-group "$RG" --name "$APP" --query "{
  url: properties.configuration.ingress.fqdn,
  cpu: properties.template.containers[0].resources.cpu,
  memory: properties.template.containers[0].resources.memory,
  replicas: properties.template.scale,
  env: properties.template.containers[0].env[].name,
  secrets: properties.configuration.secrets[].name}"
```

## 9. Continuous deployment

`.github/workflows/cd.yml` runs when CI passes on a push to `main`: it builds the image, pushes it to GHCR tagged with the commit SHA, points the app at it and checks that `/health` answers 200 and that `/mcp` without a token answers 401.

GitHub reaches Azure with OIDC: for each run, GitHub signs a short-lived token saying "this is `paciniadriano/laburo-match` on `main`", and Azure exchanges it for access because a federated credential says to trust exactly that. No Azure key is stored in GitHub; a pull request, another branch or a fork gets a different token, which Azure refuses. GitHub writes the owner and repository with their numeric ids (`repo:paciniadriano@46379382/laburo-match@1465651613:ref:refs/heads/main`), so a repository deleted and created again under the same name gets a different token too; the subject is read from GitHub rather than typed.

The identity that deploys may change the app and its environment, nothing else (not the database, not the resource group):

```bash
source ~/.config/laburo-match/azure.env
az identity create --resource-group "$RG" --name laburo-match-deployer
CLIENT_ID=$(az identity show --resource-group "$RG" --name laburo-match-deployer --query clientId -o tsv)
PRINCIPAL_ID=$(az identity show --resource-group "$RG" --name laburo-match-deployer --query principalId -o tsv)

SUBJECT="$(gh api repos/paciniadriano/laburo-match/actions/oidc/customization/sub --jq .sub_claim_prefix):ref:refs/heads/main"
az identity federated-credential create --resource-group "$RG" --identity-name laburo-match-deployer \
  --name github-main --issuer https://token.actions.githubusercontent.com \
  --subject "$SUBJECT" --audiences api://AzureADTokenExchange

for scope in \
  "$(az containerapp show --resource-group "$RG" --name "$APP" --query id -o tsv)" \
  "$(az containerapp env show --resource-group "$RG" --name "$ENV_NAME" --query id -o tsv)"; do
  az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
    --role Contributor --scope "$scope" -o none
done

# Not secrets: they say which identity and subscription, and only the federated token opens them.
gh variable set AZURE_CLIENT_ID --body "$CLIENT_ID"
gh variable set AZURE_TENANT_ID --body "$(az account show --query tenantId -o tsv)"
gh variable set AZURE_SUBSCRIPTION_ID --body "$(az account show --query id -o tsv)"
```

The environment is in scope because updating an app also uses its environment (`managedEnvironments/join`).

**The first deploy only:** GHCR makes a new package private, and Azure pulls without credentials. If the first run fails pulling the image, open the package on GitHub (the repository's *Packages*, `laburo-match`), *Package settings* → *Change visibility* → *Public*, and re-run the failed job. The repository is public, so the image holds nothing that is not already there.

## Operations

- **Logs:** `az containerapp logs show --resource-group "$RG" --name "$APP" --follow` (the server logs JSON, never personal data).
- **Change a setting** (a new revision starts; a call in flight may be cut, which leases and claims recover from): `az containerapp update ... --set-env-vars NAME=value`.
- **Rotate a secret:** `az containerapp secret set ...`, then `az containerapp revision restart` on the active revision.
- **Open `psql`:** add your IP for the session (`az postgres flexible-server firewall-rule create --resource-group "$RG" --server-name "$PG" --name me --start-ip-address <ip> --end-ip-address <ip>`), connect with `sslmode=require`, and delete the rule afterwards.
- **Delete everything:** `az group delete --name "$RG"`.
