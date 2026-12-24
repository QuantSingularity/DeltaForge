# DeltaForge

[![CI/CD Status](https://img.shields.io/github/actions/workflow/status/quantsingularity/DeltaForge/cicd.yml?branch=main&label=CI%2FCD&logo=github)](https://github.com/quantsingularity/DeltaForge/actions/workflows/cicd.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node 20](https://img.shields.io/badge/Node-20-339933?logo=nodedotjs&logoColor=white)

DeltaForge is a multi-strategy agentic trading system for crypto (direct exchange APIs via ccxt, plus a native Bitflex adapter) and forex (MT4 and MT5 Expert Advisors, driven by the same API). A Python trading core runs 26 strategies across 6 categories through a confluence-voting engine, scores each candidate with a hand-implemented logistic-regression scorer, and manages risk with hot-reloadable limits. The core is exposed through a FastAPI service that drives a React dashboard, serves trade decisions to the MetaTrader Expert Advisors, and runs headless as a terminal bot, so every interface shares one implementation of every calculation.

<div align="center">
  <img src="docs/images/homepage.bmp" alt="DeltaForge HomePage" width="100%">
</div>

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Feature Status](#feature-status)
- [Technology Stack](#technology-stack)
- [Installation and Setup](#installation-and-setup)
- [Running the Stack](#running-the-stack)
- [API Surface](#api-surface)
- [Testing](#testing)
- [CI/CD Pipeline](#cicd-pipeline)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)

## Overview

DeltaForge demonstrates a trading workflow across a real, runnable codebase, and the emphasis throughout is on correct, well-tested trading logic over a large surface of unverifiable claims.

| Topic                  | Summary                                                                                                                                                                                                                                                      |
| :--------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Deployment model       | One Python trading core. The FastAPI service serves the REST API, a live WebSocket stream, and (when built) the React dashboard from the same process. The same core also runs headless as a terminal bot.                                                   |
| Venues                 | Crypto through ccxt or the native Bitflex adapter. Forex through MQL4 and MQL5 Expert Advisors that send closed bars to the API, execute its decisions, and report closed trades back. Without the API they fall back to built-in strategies.                |
| Simulated data         | The sandbox feed that drives the dashboard is a synthetic random walk, and backtest fills use bar-close prices with no order book.                                                                                                                           |
| AI scorer              | A from-scratch logistic regression rather than a deep model. Its default weights are handcrafted, and training on real trade history overwrites them.                                                                                                        |
| Access control         | The dashboard gates its pages behind sign in, but its data and control routes do not check tokens, and CORS allows any origin. The MetaTrader routes (`/api/ea/*`) need an EA key. Run the API on a trusted network or behind your own authenticating proxy. |
| Persisted runtime data | User accounts, the auth secret, and the EA key are written to `users.json`, `.auth_secret`, and `.ea_key` in `DELTAFORGE_DATA_DIR` (default `code/backend`).                                                                                                 |

## Architecture

```mermaid
flowchart TD
    ui["frontend (React, Vite, Tailwind, Recharts)"] -->|"REST + WebSocket"| api
    api["FastAPI service<br/>/api/*, /api/auth/*, /ws"] --> core
    bot["Terminal bot<br/>python -m backend"] --> core
    core["DeltaForge trading core (Python)<br/>strategies, risk, backtest, execution,<br/>AI scorer, notifications"] --> ex["Exchanges<br/>ccxt + Bitflex adapter"]
    ea["MT4 / MT5 Expert Advisors (MQL)<br/>send bars, execute decisions, report trades"] -->|"HTTP /api/ea/*"| api
```

| Component    | Local port | Responsibilities                                                                      |
| :----------- | :--------- | :------------------------------------------------------------------------------------ |
| FastAPI      | 8000       | REST API, WebSocket stream, auth, and the built dashboard when `frontend/dist` exists |
| Vite dev     | 5173       | Dashboard with hot reload; proxies `/api` and `/ws` to port 8000                      |
| Docker nginx | 8080       | Serves the built dashboard in Docker Compose and forwards API calls to the backend    |

See [docs/architecture.md](docs/architecture.md) for detail.

## Project Structure

| Path                          | Purpose                                                                                                           |
| :---------------------------- | :---------------------------------------------------------------------------------------------------------------- |
| `code/backend/api`            | FastAPI server, PBKDF2-HMAC auth, live feed engine, and app state                                                 |
| `code/backend/strategies`     | 26 strategies in 6 category classes, plus the confluence-voting engine and shared indicators                      |
| `code/backend/risk`           | Position sizing, 5 trailing-stop types, and the risk manager                                                      |
| `code/backend/backtest`       | Walk-forward engine and metrics                                                                                   |
| `code/backend/exchanges`      | ccxt manager and the native Bitflex adapter                                                                       |
| `code/backend/trading`        | Portfolio and trade manager                                                                                       |
| `code/backend/bridge`         | MetaTrader EA bridge: shared decision pipeline, `/api/ea/*` routes, and the EA key                                |
| `code/backend/notifications`  | Telegram and webhook notifiers                                                                                    |
| `code/backend/core`           | Hot-reloading config and logging                                                                                  |
| `code/backend/main.py`        | Terminal bot entry point (`python -m backend`)                                                                    |
| `code/ai_models`              | Logistic-regression signal scorer, feature extraction, online learning, and anomaly detection                     |
| `frontend`                    | React (Vite) dashboard: pages, auth context and route guards, components, live-state hook, and REST client        |
| `infrastructure/docker`       | Dockerfiles, Compose file, nginx config, and the API requirements file                                            |
| `infrastructure/k8s`          | Kubernetes manifest (namespace, config, deployments, services, ingress, autoscaler)                               |
| `infrastructure/terraform`    | AWS infrastructure as code (ECR, VPC, EKS, and a Secrets Manager secret)                                          |
| `infrastructure/mql4`, `mql5` | MetaTrader Expert Advisors and their shared API bridge include; not compiled in CI, but checked by contract tests |
| `scripts`                     | Setup, run, backtest, dev, build, test, lint, and Docker helpers                                                  |
| `docs`                        | Documentation index, architecture notes and script reference                                                      |
| `.github`                     | CI/CD workflow and its documentation                                                                              |

The `code/backend` directory also holds small backward-compatibility shims (`backtest.py`, `display.py`, `exchange_manager.py`, `risk_manager.py`, `strategies.py`, `trade_manager.py`) that re-export from the packages above.

## Feature Status

| Component                      | Details                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| :----------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Market data**                | OHLCV via ccxt or the native Bitflex adapter. A sandbox feed drives the dashboard with a synthetic random-walk series when no exchange is connected.                                                                                                                                                                                                                                                                                                                                                              |
| **Strategies**                 | 26 strategy methods across 6 category classes (advanced 6, trend 7, momentum 4, volume 4, price action 3, volatility 2), voting into a single direction and confluence score, with higher-timeframe trend confirmation before entry.                                                                                                                                                                                                                                                                              |
| **AI scoring**                 | A from-scratch logistic-regression scorer (NumPy, no scikit-learn) rating each signal 0 to 100 percent, learning online from outcomes, and auto-stopping on anomalies. Its weights are handcrafted defaults, overwritten by training on trade history via `scripts/retrain_ml.sh`.                                                                                                                                                                                                                                |
| **Risk**                       | Per-trade loss caps, order and position limits, and five trailing-stop types (ATR, percentage, dollar, time, volatility), all hot-reloaded from `config.json`.                                                                                                                                                                                                                                                                                                                                                    |
| **Execution**                  | Portfolio and trade manager tracking positions, average cost, and realized and unrealized PnL.                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Backtesting**                | A walk-forward engine reporting win rate, net PnL, max drawdown, Sharpe ratio, and profit factor.                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Auth**                       | Standard-library only: PBKDF2-HMAC-SHA256 password hashing (200,000 rounds, per-user salt, 8 character minimum) and HMAC-SHA256 signed tokens that expire after 7 days. The secret comes from `DELTAFORGE_AUTH_SECRET`, or is generated and persisted if unset.                                                                                                                                                                                                                                                   |
| **Web dashboard**              | React (Vite) app with Tailwind CSS and Recharts, covering Home, Sign In, Sign Up, Dashboard, Trades, Strategies, Backtest, and Settings. It talks to the API over REST and a live WebSocket stream, with a REST fallback.                                                                                                                                                                                                                                                                                         |
| **Terminal bot**               | `python -m backend` runs the same core headless, with `--sandbox`, `--backtest`, `--retrain`, `--exchange`, and `--config` options.                                                                                                                                                                                                                                                                                                                                                                               |
| **MetaTrader Expert Advisors** | MQL5 (modular includes) and MQL4 (single file) EAs that act as API clients: they send closed bars, positions, and the symbol specification, execute the returned decision (direction, stop, target, lot size), keep trailing stops on every tick, send heartbeats, and report closed trades so they train the shared ML scorer. Trailing-stop settings, pausing, and the anomaly stop come from the server. Without the API they fall back to built-in strategies (23 in MQL4, 26 in MQL5) and an on-chart panel. |

## Technology Stack

| Area           | Technology                                                                                                                    |
| :------------- | :---------------------------------------------------------------------------------------------------------------------------- |
| Trading core   | Python (3.11 in CI, 3.12 in the Docker image), FastAPI, Uvicorn, ccxt, pandas, NumPy                                          |
| AI / scoring   | A hand-implemented logistic-regression scorer (NumPy only, no scikit-learn)                                                   |
| Auth           | Python standard library only: PBKDF2-HMAC-SHA256 and HMAC-signed tokens                                                       |
| Forex          | MQL4 and MQL5 (MetaTrader Expert Advisors, calling the API through `WebRequest`)                                              |
| Web frontend   | React 18, Vite, Tailwind CSS, Recharts, React Router                                                                          |
| Infrastructure | Docker, Docker Compose, nginx, Kubernetes, Terraform (ECR, VPC, EKS)                                                          |
| CI/CD          | GitHub Actions                                                                                                                |
| Testing        | pytest (309 test functions, many parametrized, collecting to 516 test cases); Vitest and Testing Library (101 frontend tests) |

## Installation and Setup

Prerequisites: Python 3.11+ and Node.js 20+. Docker is optional.

```bash
git clone https://github.com/quantsingularity/DeltaForge.git
cd DeltaForge

# Backend
pip install -r code/backend/requirements.txt -r infrastructure/docker/requirements-api.txt pytest

# Frontend
cd frontend && npm install && cd ..
```

For an automated setup:

```bash
bash scripts/setup.sh
```

Every helper script is executable and prints its usage with `--help`, for example `./scripts/dev.sh --help`.

## Running the Stack

Development, with API and UI hot reload (two processes):

```bash
PYTHONPATH=code uvicorn backend.api.server:app --reload --port 8000
cd frontend && npm run dev      # http://localhost:5173
```

Single origin, where one process serves the API and the built dashboard:

```bash
cd frontend && npm run build && cd ..
PYTHONPATH=code uvicorn backend.api.server:app --port 8000   # http://localhost:8000
```

Terminal bot:

```bash
PYTHONPATH=code python -m backend --sandbox     # paper trading
PYTHONPATH=code python -m backend --backtest    # walk-forward backtest
```

Full stack in containers:

```bash
docker compose -f infrastructure/docker/docker-compose.yml up --build
# Dashboard: http://localhost:8080   API docs: http://localhost:8000/docs
```

MetaTrader Expert Advisors (MT4 and MT5) connect to the running API:

1. Get the EA key from `DELTAFORGE_EA_KEY`, from `code/backend/.ea_key`, or from `GET /api/ea/key` with a bearer token.
2. In MetaTrader, add the API URL under **Tools > Options > Expert Advisors > Allow WebRequest for listed URL**.
3. Attach `DeltaForge_EA` to a chart and set `InpApiKey` (and `InpApiUrl` if the API is not on `http://127.0.0.1:8000`).

The EA then appears in `GET /api/ea/status` and the dashboard. See [infrastructure/README.md](infrastructure/README.md) for the inputs and for installing the EA files.

| Script                                    | What it does                                      |
| :---------------------------------------- | :------------------------------------------------ |
| `scripts/setup.sh`                        | One-time dependency and config setup              |
| `scripts/dev.sh`                          | API and Vite dev server together (hot reload)     |
| `scripts/run_sandbox.sh`                  | Paper-trading bot                                 |
| `scripts/run_bot.sh`                      | Live trading bot                                  |
| `scripts/run_backtest.sh`                 | Walk-forward backtest                             |
| `scripts/run_dashboard.sh`                | Serve the dashboard API (and built UI if present) |
| `scripts/build_frontend.sh`               | Production build of the dashboard                 |
| `scripts/retrain_ml.sh`                   | Retrain the AI scorer from trade history          |
| `scripts/test.sh`                         | Run the backend and AI test suite                 |
| `scripts/docker_up.sh` / `docker_down.sh` | Start or stop the full stack in Docker            |
| `scripts/lint.sh`                         | Python and frontend lint (`--fix` to auto-format) |

Runtime configuration (strategies, risk, trailing stops, ML thresholds, symbols) lives in `code/backend/config.json` and hot-reloads on save.

| Variable                 | Read by                         | Purpose                                                                                          |
| :----------------------- | :------------------------------ | :----------------------------------------------------------------------------------------------- |
| `DELTAFORGE_AUTH_SECRET` | The API                         | Token signing secret (generated and persisted if unset)                                          |
| `DELTAFORGE_DATA_DIR`    | The API                         | Where `users.json` and `.auth_secret` are stored (default `code/backend`)                        |
| `DELTAFORGE_EA_KEY`      | The API                         | Key MetaTrader EAs send as `X-DeltaForge-EA-Key` (generated and persisted to `.ea_key` if unset) |
| `DELTAFORGE_EXCHANGE`    | `run_bot.sh`, `run_backtest.sh` | Passed to the bot as `--exchange`                                                                |
| `DELTAFORGE_PORT`        | `run_dashboard.sh`, `dev.sh`    | API port for the helper scripts (default 8000)                                                   |

Docker Compose, the Kubernetes manifest, and CI also set `DELTAFORGE_MODE=sandbox`, but the Python code does not read it. The API always starts the sandbox feed.

## API Surface

Base URL `http://localhost:8000`.

| Method    | Path                               | Notes                                             |
| :-------- | :--------------------------------- | :------------------------------------------------ |
| GET       | `/api/health`                      | Liveness probe and bot running state              |
| POST      | `/api/auth/register`               | Create an account                                 |
| POST      | `/api/auth/login`                  | Sign in and receive a token                       |
| GET       | `/api/auth/me`                     | Current user for a bearer token                   |
| GET       | `/api/state`                       | Full dashboard snapshot                           |
| GET       | `/api/signals`                     | Signal matrix (symbol x timeframe)                |
| GET       | `/api/trades`                      | Open and recent closed trades                     |
| GET       | `/api/risk`                        | Risk dashboard                                    |
| GET       | `/api/strategies`                  | Confluence heatmap across the 26 strategies       |
| GET / PUT | `/api/config`                      | Read, or patch and hot-reload, configuration      |
| POST      | `/api/bot/start` / `/api/bot/stop` | Start or stop the sandbox feed                    |
| POST      | `/api/backtest`                    | Run an on-demand walk-forward backtest            |
| WS        | `/ws`                              | Live snapshot stream (about 1 Hz)                 |
| POST      | `/api/ea/register`                 | EA handshake and server settings (EA key)         |
| POST      | `/api/ea/heartbeat`                | EA account, positions, and anomaly check (EA key) |
| POST      | `/api/ea/signal`                   | Closed bars in, trade decision out (EA key)       |
| POST      | `/api/ea/trades`                   | Closed trades in, feeds online learning (EA key)  |
| GET       | `/api/ea/status`                   | Connected EAs, read-only, accounts masked         |
| GET       | `/api/ea/key`                      | The EA key (bearer token required)                |
| POST      | `/api/ea/control`                  | Pause or resume every EA (bearer token required)  |

Interactive docs are auto-generated at `/docs` once the API is running. When `frontend/dist` exists, any other path serves the dashboard.

## Testing

```bash
# Backend and AI models (from the repository root)
pytest

# Frontend (from frontend)
npm test
```

`pytest.ini` configures `PYTHONPATH`, so the suite runs from the repository root. It collects 516 test cases from 309 test functions (39 in `code/ai_models`, 477 in `code/backend`).

| Area            | What is covered                                                                                                                                  |
| :-------------- | :----------------------------------------------------------------------------------------------------------------------------------------------- |
| Config          | Load, validate, hot-reload, and typed accessors                                                                                                  |
| Strategies      | The engine, indicator helpers, and confluence aggregation                                                                                        |
| Risk            | Position sizing, stop and target calculation, trailing-stop engine                                                                               |
| Portfolio       | Average-cost accounting, realized and unrealized PnL                                                                                             |
| Backtest        | Walk-forward engine and every metric (win rate, drawdown, Sharpe, profit factor)                                                                 |
| Exchanges       | Exchange manager behavior and the Bitflex adapter                                                                                                |
| Notifications   | Telegram and webhook notifiers                                                                                                                   |
| Display         | Terminal dashboard and event log                                                                                                                 |
| AI layer        | Feature extraction, signal scoring, online learning, anomaly detection                                                                           |
| Auth            | Registration, duplicate and weak-password rejection, login, token round-trip, tamper, expiry                                                     |
| API regressions | The scorer feature-vector crash and the strategies serialization fix are locked in                                                               |
| EA bridge       | Decision pipeline and sizing, every `/api/ea/*` route over real HTTP, learning from closed trades, and static contract checks of the MQL sources |

### Frontend tests

The dashboard has its own Vitest suite of 101 tests across 8 files, run with `npm test` from the `frontend` directory (`npm run test:coverage` adds a coverage report):

| Test file                                            | Test count |
| :--------------------------------------------------- | :--------- |
| `src/lib/format.test.js` (display helpers)           | 31         |
| `src/api/client.test.js` (REST client, auth, errors) | 22         |
| `src/auth/AuthContext.test.jsx` (session, sign in)   | 11         |
| `src/auth/ProtectedRoute.test.jsx` (route guard)     | 3          |
| `src/auth/PublicOnlyRoute.test.jsx` (guest routes)   | 3          |
| `src/pages/SignIn.test.jsx` (sign in form)           | 6          |
| `src/pages/SignUp.test.jsx` (registration form)      | 7          |
| `src/App.test.jsx` (routing and redirects)           | 18         |

One of them (`surfaces a plain-text error body`) is marked with `it.fails` as an expected failure: the API client reads error bodies with `res.json()` first, which consumes the body, so its `res.text()` fallback can never return the server's plain-text message.

## CI/CD Pipeline

GitHub Actions (`.github/workflows/cicd.yml`) runs on pushes and pull requests to `main` and `develop`, and on manual dispatch. Every job after the first depends on **Code Quality Checks**, so the other six run in parallel once formatting passes.

| #   | Job                         | Depends on          | What it does                                                                                                                                                                   |
| :-- | :-------------------------- | :------------------ | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Code Quality Checks         | None                | `autoflake` and `black --check` on Python; repository-wide Prettier check (JS, TS, JSON, HTML, CSS, Markdown, Solidity, YAML)                                                  |
| 2   | Backend Test & Build        | Code Quality Checks | Runs the backend pytest suite with coverage, builds the backend Docker image, verifies it runs as a non-root user, and smoke tests the running container against `/api/health` |
| 3   | AI Models Test & Validation | Code Quality Checks | Byte-compiles the AI models, verifies the public API and sub-packages import cleanly, and runs their pytest suite with coverage                                                |
| 4   | Frontend Test & Build       | Code Quality Checks | `npm ci`, ESLint, the Vitest suite with coverage, the production Vite build, and upload of the `frontend-dist` bundle                                                          |
| 5   | Docs Validation             | Code Quality Checks | Markdown lint, internal link and anchor checks, code sample syntax, docs consistency, and advisory external links                                                              |
| 6   | Scripts Validation          | Code Quality Checks | ShellCheck, syntax and shebang checks, executable bit, and a `--help` smoke test                                                                                               |
| 7   | Infrastructure Validation   | Code Quality Checks | Terraform, Kubernetes, Compose and Dockerfile checks, the frontend image build, and a secret scan                                                                              |

Coverage reports (`backend-coverage-report`, `ai-models-coverage-report`, `frontend-coverage-report`) are kept for 30 days, and the build bundle for 7 days. The MQL Expert Advisors are not compiled in CI (the backend tests check them statically against the API), and nothing is deployed: Terraform is validated without `plan` or `apply`. The step-by-step breakdown of each job is in [.github/readme/README.md](.github/readme/README.md).

## Documentation

| Document                                             | Contents                                           |
| :--------------------------------------------------- | :------------------------------------------------- |
| [docs/README.md](docs/README.md)                     | Documentation index                                |
| [docs/architecture.md](docs/architecture.md)         | System architecture notes                          |
| [docs/CLI.md](docs/CLI.md)                           | Script reference, checked against `scripts/` in CI |
| [code/README.md](code/README.md)                     | Backend and AI models overview                     |
| [frontend/README.md](frontend/README.md)             | Frontend structure                                 |
| [infrastructure/README.md](infrastructure/README.md) | Docker, Kubernetes, Terraform, and MQL EAs         |
| [scripts/README.md](scripts/README.md)               | What each helper script does                       |

## Contributing

Open a pull request. CI runs on pull requests to `main` and `develop`, so run `bash scripts/lint.sh` and `bash scripts/test.sh` locally first.

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
