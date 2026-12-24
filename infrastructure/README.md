# DeltaForge - Infrastructure

MetaTrader platform integrations for Forex trading, connected to the DeltaForge API.

## How the EAs use the API

In API mode (`InpUseApi = true`, the default) each EA is a client of the Python
trading core: it sends closed bars, positions and the symbol specification, and the
API returns the decision (direction, stop, target and lot size) from the same
strategy, higher-timeframe, ML and risk code the terminal bot runs. The EA places
the order, trails the stop on every tick, sends a heartbeat, and reports closed
trades so they train the shared ML scorer. The strategy, risk, ML and HTF inputs
are not used in this mode; the server's `config.json` is the source of truth.
Protocol details are in [docs/architecture.md](../docs/architecture.md#metatrader-bridge).

### Connecting an EA

1. Start the API (`bash scripts/run_dashboard.sh`, or Docker Compose). Both EAs
   default to `http://127.0.0.1:8000`.
2. Get the EA key: set `DELTAFORGE_EA_KEY` before starting the API, or read
   `code/backend/.ea_key` (generated on first start), or call `GET /api/ea/key`
   with a dashboard bearer token.
3. In MetaTrader open **Tools > Options > Expert Advisors**, tick **Allow WebRequest
   for listed URL**, and add the API URL (for example `http://127.0.0.1:8000`).
4. Attach the EA to a chart and set `InpApiKey` (and `InpApiUrl` if the API is not
   local). The Experts log shows `connected to the API` and the EA appears under
   `GET /api/ea/status` and in the dashboard.

| Input                 | Default                 | Purpose                                                                                         |
| --------------------- | ----------------------- | ----------------------------------------------------------------------------------------------- |
| `InpUseApi`           | `true`                  | Use the API for decisions. Off, or in the Strategy Tester, the EA runs its built-in strategies. |
| `InpApiUrl`           | `http://127.0.0.1:8000` | API base URL. It must be in the WebRequest allow-list.                                          |
| `InpApiKey`           | empty                   | EA key sent as `X-DeltaForge-EA-Key`.                                                           |
| `InpApiTimeoutMs`     | `5000`                  | HTTP timeout.                                                                                   |
| `InpApiHeartbeatSecs` | `30`                    | Heartbeat interval (5 to 60 seconds).                                                           |
| `InpApiBars`          | `300`                   | Closed bars sent for the scan timeframe (the API needs 200).                                    |
| `InpApiHtfBars`       | `120`                   | Closed bars sent for each higher timeframe.                                                     |
| `InpApiFallbackLocal` | `true`                  | Use the built-in strategies while the API is unreachable.                                       |
| `InpApiSyncTrail`     | `true`                  | Take the trailing-stop type and parameters from `config.json`.                                  |

Notes:

- Pause or resume every EA with `POST /api/ea/control {"enabled": false}` (bearer
  token required), or set `bot_running` to `false` in `config.json`.
- MetaTrader 4 needs **Account History: All history** (or a range that covers the
  trades) so closed trades can be reported.
- One EA per symbol and magic number. Each is tracked separately, and the symbol
  must be one of the supported timeframes M15, H1, H4 or D1.
- The EA's local detectors and strategies are only a fallback. The MQL4 EA's fallback
  has 23 strategies, the MQL5 EA's has 26; in API mode both use the API's 26.
- The EA sources cannot be compiled in CI. If MetaEditor reports an error after
  you copy the files, check that the `Include` folder sits next to the EA file.

## MetaTrader 5 (MQL5)

```text
mql5/
├── DeltaForge_EA.mq5          # Main Expert Advisor
└── Include/
    ├── DeltaForgeBridge.mqh   # API bridge (HTTP, JSON, protocol), shared with MQL4
    ├── Strategies.mqh         # 26 strategy implementations (local fallback)
    ├── RiskManager.mqh        # Position sizing, SL/TP, trail stops
    ├── MLFilter.mqh           # ML signal scoring (local fallback)
    └── DisplayPanel.mqh       # On-chart display panel
```

**Setup:**

1. Copy `mql5/DeltaForge_EA.mq5` and the `mql5/Include` folder together → `<MT5 Data>/MQL5/Experts/`
   (the EA includes its headers with relative paths, so keep `Include` next to the EA)
2. Compile in MetaEditor (F7)
3. Allow the API URL for WebRequest, attach to a chart, and set `InpApiKey`

## MetaTrader 4 (MQL4)

```text
mql4/
├── DeltaForge_EA.mq4          # Single-file EA with 23 local fallback strategies inline
└── Include/
    └── DeltaForgeBridge.mqh   # API bridge, identical to the MQL5 copy
```

**Setup:**

1. Copy `mql4/DeltaForge_EA.mq4` and the `mql4/Include` folder together → `<MT4 Data>/MQL4/Experts/`
2. Compile in MetaEditor (F7)
3. Allow the API URL for WebRequest, attach to a chart, and set `InpApiKey`; the panel appears automatically

## Supported Timeframes

`M15` · `H1` · `H4` · `D1`

## Trail Stop Types (all 5 implemented in both EAs)

| Type            | MT5/MQL5           | MT4/MQL4         |
| --------------- | ------------------ | ---------------- |
| ATR             | `TRAIL_ATR`        | `InpTrailType=0` |
| Percentage      | `TRAIL_PERCENT`    | `InpTrailType=1` |
| Dollar          | `TRAIL_DOLLAR`     | `InpTrailType=2` |
| Time-tightening | `TRAIL_TIME`       | `InpTrailType=3` |
| Volatility      | `TRAIL_VOLATILITY` | `InpTrailType=4` |

## Containers & Orchestration

```text
docker/
├── Dockerfile.backend        # Trading engine + FastAPI API (python:3.12-slim)
├── Dockerfile.frontend       # Vite build served by nginx
├── nginx.conf                # SPA + /api + /ws reverse proxy
├── requirements-api.txt      # FastAPI / uvicorn / pydantic
└── docker-compose.yml        # Full local stack

k8s/
└── deltaforge.yaml           # Namespace, ConfigMap, Deployments, Services,
                              # Ingress, HorizontalPodAutoscaler

terraform/
├── main.tf                   # ECR repos + VPC + EKS cluster + Secrets Manager
├── variables.tf
├── outputs.tf
└── terraform.tfvars.example
```

### Local (Docker Compose)

```bash
docker compose -f infrastructure/docker/docker-compose.yml up --build
# Dashboard: http://localhost:8080
# API docs:  http://localhost:8000/docs
```

### Kubernetes

```bash
# Creates the namespace and everything in it
kubectl apply -f infrastructure/k8s/deltaforge.yaml

# Provide exchange credentials (never committed), then restart to pick them up
kubectl create secret generic deltaforge-secrets -n deltaforge \
  --from-literal=EXCHANGE_API_KEY=... --from-literal=EXCHANGE_API_SECRET=...
kubectl rollout restart deployment/deltaforge-backend -n deltaforge
```

The manifest defines a second Service named `backend` because the dashboard's
`nginx.conf` proxies to that host name, as it does under Docker Compose.

### Provisioning (Terraform)

```bash
cd infrastructure/terraform
cp terraform.tfvars.example terraform.tfvars   # edit for your account
terraform init
terraform plan
terraform apply
```
