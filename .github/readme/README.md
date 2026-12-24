# CI/CD Pipeline

DeltaForge uses a single GitHub Actions workflow, [`cicd.yml`](../workflows/cicd.yml), to validate every change. It contains seven jobs: one formatting gate followed by six jobs that run in parallel and cover the trading backend, the AI models, the web dashboard, the documentation, the shell scripts, and the infrastructure. See the [root README](../../README.md) for the project overview.

## Triggers

| Trigger             | Scope                          | Purpose                                         |
| :------------------ | :----------------------------- | :---------------------------------------------- |
| `push`              | `main` and `develop`           | Validate every commit that lands on a main line |
| `pull_request`      | Targeting `main` and `develop` | Block merges that fail any check                |
| `workflow_dispatch` | Any branch, run manually       | On-demand execution                             |

## Pipeline Overview

```mermaid
flowchart LR
    cq["1. Code Quality Checks"] --> be["2. Backend Test & Build"]
    cq --> ai["3. AI Models Test & Validation"]
    cq --> fe["4. Frontend Test & Build"]
    cq --> dv["5. Docs Validation"]
    cq --> sv["6. Scripts Validation"]
    cq --> iv["7. Infrastructure Validation"]
```

| #   | Job ID                      | Display name                | Depends on     | Timeout    | Runtime                        |
| :-- | :-------------------------- | :-------------------------- | :------------- | :--------- | :----------------------------- |
| 1   | `code_quality`              | Code Quality Checks         | None           | Default    | Python 3.11, Node 20           |
| 2   | `backend_test_build`        | Backend Test & Build        | `code_quality` | 45 minutes | Python 3.11, Docker            |
| 3   | `ai_models_test`            | AI Models Test & Validation | `code_quality` | 45 minutes | Python 3.11                    |
| 4   | `frontend_test_build`       | Frontend Test & Build       | `code_quality` | Default    | Node 20                        |
| 5   | `docs_validation`           | Docs Validation             | `code_quality` | 10 minutes | Python 3.11, Node 20           |
| 6   | `scripts_validation`        | Scripts Validation          | `code_quality` | 10 minutes | Python 3.11                    |
| 7   | `infrastructure_validation` | Infrastructure Validation   | `code_quality` | 30 minutes | Python 3.11, Terraform, Docker |

If Code Quality Checks fails, none of the other six jobs start, so formatting problems fail the run before any heavy dependencies are installed.

## Job 1: Code Quality Checks

| Stage                 | Control area          | Detail                                                                                                                                 |
| :-------------------- | :-------------------- | :------------------------------------------------------------------------------------------------------------------------------------- |
| Source integrity      | Checkout              | Full repository checkout with complete Git history (`fetch-depth: 0`)                                                                  |
| Python runtime        | Standardization       | Python 3.11 with `autoflake` and `black==25.11.0` installed; Black is pinned so a new release cannot change formatting unexpectedly    |
| Python hygiene        | Unused code           | `autoflake --remove-all-unused-imports --remove-unused-variables --recursive --check .`                                                |
| Python style          | Formatting            | `black . --check` across the whole repository, covering the backend and AI models                                                      |
| Node runtime          | Standardization       | Node.js 20 with `prettier` and `prettier-plugin-solidity` installed globally                                                           |
| Repository formatting | Prettier              | Checks `js`, `jsx`, `ts`, `tsx`, `json`, `html`, `css`, `md`, `sol`, `yml`, and `yaml` files, including this workflow and both READMEs |
| Version note          | Prettier              | Prettier is not pinned, so the job uses the latest release at run time; a new Prettier release can change formatting results           |
| Compliance gate       | Fail on any deviation | Both checks are non-mutating, so a formatting difference fails the job instead of rewriting code                                       |

## Job 2: Backend Test & Build

| Stage                | Control area      | Detail                                                                                                                                                                                                                                                                                                                                                            |
| :------------------- | :---------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Environment          | Dependencies      | Python 3.11 with pip caching keyed on `code/backend/requirements.txt` and `infrastructure/docker/requirements-api.txt`; installs both files (the Docker image does too) plus `pytest` and `pytest-cov`                                                                                                                                                            |
| Tests                | Backend suite     | `pytest code/backend/tests --cov=backend` with a terminal report that skips fully covered files and an XML report, run from the repository root so `pytest.ini` (`pythonpath = code`, `--strict-markers`) and `code/conftest.py` apply; the suite includes end-to-end tests that start uvicorn on a free local port and exercise the `/api/ea/*` routes over HTTP |
| Reporting            | Coverage          | Uploads `backend-coverage-report` (`code/backend/coverage.xml`) on every run, kept for 30 days                                                                                                                                                                                                                                                                    |
| Image build          | Docker Buildx     | Builds `infrastructure/docker/Dockerfile.backend` with the repository root as context as `deltaforge-backend:ci`, loaded locally and not pushed, with the GitHub Actions layer cache                                                                                                                                                                              |
| Image hardening      | Non-root user     | Runs `id -u` in the image and fails the job if the user id is `0`                                                                                                                                                                                                                                                                                                 |
| Runtime verification | Container smoke   | Starts the image detached on port 8000 with `DELTAFORGE_MODE=sandbox` and a throwaway auth secret, then polls `/api/health` every 2 seconds for up to 60 seconds                                                                                                                                                                                                  |
| Runtime verification | Health assertion  | The health response must contain `"status":"ok"`; otherwise the job prints the container logs and fails                                                                                                                                                                                                                                                           |
| Diagnostics          | Failure logs      | Prints container logs whenever an earlier step fails                                                                                                                                                                                                                                                                                                              |
| Cleanup              | Container removal | Always removes the container, even when the smoke test fails                                                                                                                                                                                                                                                                                                      |

## Job 3: AI Models Test & Validation

| Stage             | Control area        | Detail                                                                                                                                                                                             |
| :---------------- | :------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Environment       | Import path         | `PYTHONPATH` points at `code/` because `ai_models` is imported as a top-level package; `AI_MODELS_DIR` is `code/ai_models`                                                                         |
| Dependencies      | Backend stack       | Python 3.11 with pip caching keyed on `code/backend/requirements.txt`; installs it plus `pytest` and `pytest-cov`, because `ai_models` has no requirements file of its own                         |
| Static validation | Byte-compile        | `python -m compileall -q code/ai_models`, which also covers files the tests never import                                                                                                           |
| Static validation | Import verification | Resolves every name in `ai_models.__all__` and imports five modules: `anomaly.anomaly_detector`, `features.feature_extractor`, `learning.online_learner`, `scoring.signal_scorer`, and `ml_engine` |
| Tests             | AI models suite     | `pytest code/ai_models/tests --cov=ai_models` with a terminal report that skips fully covered files and an XML report                                                                              |
| Reporting         | Coverage            | Uploads `ai-models-coverage-report` (`code/ai_models/coverage.xml`) on every run, kept for 30 days                                                                                                 |

## Job 4: Frontend Test & Build

All steps run in `frontend`.

| Stage        | Control area   | Detail                                                                                                                                                       |
| :----------- | :------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Environment  | Node runtime   | Node.js 20 with npm caching keyed on `frontend/package-lock.json`                                                                                            |
| Dependencies | Locked install | `npm ci`, which installs exactly what `package-lock.json` pins                                                                                               |
| Static check | Lint           | `npm run lint` (ESLint over `src`)                                                                                                                           |
| Tests        | Vitest         | `npm run test:coverage` runs the jsdom suite for format helpers, the REST client, auth context, route guards, the sign in and sign up pages, and app routing |
| Reporting    | Coverage       | Uploads `frontend-coverage-report` (`frontend/coverage/`) on every run, kept for 30 days                                                                     |
| Build        | Production     | `npm run build` (Vite) writes the bundle to `frontend/dist`                                                                                                  |
| Reporting    | Artifact       | Uploads `frontend-dist` on success, kept for 7 days                                                                                                          |

## Job 5: Docs Validation

| Stage        | Control area        | Detail                                                                                                                             |
| :----------- | :------------------ | :--------------------------------------------------------------------------------------------------------------------------------- |
| Markdown     | Lint                | `markdownlint-cli2@0.24.0` over `docs/` and the root README, with line length off and a short list of inline HTML elements allowed |
| Links        | Internal            | `lychee` 0.24.2 checks relative links and anchors offline in `docs/` and every README                                              |
| Code samples | Syntax              | Parses `python`, `bash` and `json` blocks in `docs/` and the root README without running them                                      |
| Consistency  | Scripts             | Every `scripts/*.sh` must be listed in `docs/CLI.md`, and every script listed there must exist                                     |
| Consistency  | Index               | Every page under `docs/` must be linked from `docs/README.md`                                                                      |
| Size         | Warning only        | Flags files in `docs/` larger than 5 MB                                                                                            |
| Links        | External (advisory) | Checks external links in `docs/` and the root README; a failure does not fail the job                                              |

## Job 6: Scripts Validation

| Stage           | Control area    | Detail                                                                                                              |
| :-------------- | :-------------- | :------------------------------------------------------------------------------------------------------------------ |
| Static analysis | ShellCheck      | `shellcheck-py==0.11.0.1` on all tracked `*.sh` files; warnings and errors fail the job, info findings are advisory |
| Static analysis | Syntax          | `bash -n` and a shebang check                                                                                       |
| Repository      | Executable bit  | Every tracked script must be mode `100755` in Git                                                                   |
| Runtime         | Help smoke test | Runs each script in `scripts/` with `--help`, requires a usage message, and fails if the working tree changes       |

## Job 7: Infrastructure Validation

Python tools are pinned in `infrastructure/requirements-ci.txt`. The `kubeconform` and `hadolint` downloads are checked against SHA-256 digests.

| Stage       | Control area            | Detail                                                                                                                                                                                            |
| :---------- | :---------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Terraform   | Static checks           | Terraform 1.6.6 `fmt -check`, `init -backend=false`, `validate`, and TFLint 0.65.0; every declared variable must be used                                                                          |
| Kubernetes  | Schemas                 | `kubeconform -strict` against the version set in `kubernetes_version` in `variables.tf`                                                                                                           |
| Consistency | References              | Service selectors and ports, Ingress backends, the autoscaler target, ConfigMap references, the namespace, no inline secrets, and `nginx.conf` upstreams resolving in both Kubernetes and Compose |
| YAML        | Lint                    | `yamllint` on the manifests and the Compose file                                                                                                                                                  |
| Docker      | Compose and Dockerfiles | `docker compose config`, then `hadolint` failing on errors                                                                                                                                        |
| Docker      | Frontend image          | Builds the image without pushing it, then runs `nginx -t` inside it                                                                                                                               |
| Secrets     | Scan                    | Searches Terraform, Kubernetes, Docker and MQL sources for literal credentials and private keys                                                                                                   |

## Artifacts

| Artifact                    | Produced by                 | Contents                      | Retention |
| :-------------------------- | :-------------------------- | :---------------------------- | :-------- |
| `backend-coverage-report`   | Backend Test & Build        | `code/backend/coverage.xml`   | 30 days   |
| `ai-models-coverage-report` | AI Models Test & Validation | `code/ai_models/coverage.xml` | 30 days   |
| `frontend-coverage-report`  | Frontend Test & Build       | `frontend/coverage/`          | 30 days   |
| `frontend-dist`             | Frontend Test & Build       | `frontend/dist/`              | 7 days    |

Coverage reports are uploaded even when tests fail, so they remain available for debugging. Only the advisory external link and ShellCheck style steps are marked `continue-on-error`; every other failure fails its job.

## Not Covered by CI

The workflow does not compile the MQL4 and MQL5 Expert Advisors (MetaEditor is not available on the runner), although the backend test job does check them statically against the API through `test_mql_bridge_contract.py`. It also does not run `terraform plan` or `apply`, which need AWS credentials, or deploy to a cluster.

## Reproducing the Checks Locally

```bash
# Job 1: formatting (from the repository root)
pip install autoflake black==25.11.0
autoflake --remove-all-unused-imports --remove-unused-variables --recursive --check .
black . --check
npm install -g prettier prettier-plugin-solidity
prettier --plugin="$(npm root -g)/prettier-plugin-solidity/dist/index.js" \
  --check "**/*.{js,jsx,ts,tsx,json,html,css,md,sol,yml,yaml}"

# Job 2: backend tests and image (from the repository root)
pip install -r code/backend/requirements.txt -r infrastructure/docker/requirements-api.txt pytest pytest-cov
pytest code/backend/tests --cov=backend
docker build -f infrastructure/docker/Dockerfile.backend -t deltaforge-backend:ci .

# Job 3: AI models tests (from the repository root)
pytest code/ai_models/tests --cov=ai_models

# Job 4: frontend (from frontend)
npm ci && npm run lint && npm run test:coverage && npm run build

# Job 5: docs (from the repository root, with lychee installed)
echo '{"config":{"MD013":false,"MD033":false}}' > /tmp/markdownlint.jsonc
npx markdownlint-cli2@0.24.0 --config /tmp/markdownlint.jsonc "docs/**/*.md" README.md
lychee --offline --include-fragments "docs/**/*.md" README.md

# Job 6: scripts (from the repository root)
pip install shellcheck-py==0.11.0.1
git ls-files -z '*.sh' | xargs -0 shellcheck --severity=warning

# Job 7: infrastructure (from the repository root)
terraform -chdir=infrastructure/terraform init -backend=false
terraform -chdir=infrastructure/terraform validate
kubeconform -strict infrastructure/k8s/
docker compose -f infrastructure/docker/docker-compose.yml config --quiet
```
