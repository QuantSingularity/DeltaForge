# Scripts Reference

DeltaForge ships shell helpers in `scripts/`. Each one resolves the project root
itself, so it works from any directory. Every script accepts `-h` or `--help`,
which prints its usage and exits without doing anything else.

| Script              | Purpose                                            | Extra arguments go to |
| :------------------ | :------------------------------------------------- | :-------------------- |
| `setup.sh`          | One-time dependency and config setup.              | Not used              |
| `dev.sh`            | API and Vite dev server together, with hot reload. | Not used              |
| `run_sandbox.sh`    | Paper-trading bot.                                 | `python3 -m backend`  |
| `run_bot.sh`        | Live trading bot.                                  | `python3 -m backend`  |
| `run_backtest.sh`   | Walk-forward backtest on configured pairs.         | `python3 -m backend`  |
| `retrain_ml.sh`     | Retrain the signal scorer from trade history.      | `python3 -m backend`  |
| `run_dashboard.sh`  | Serve the dashboard API and built frontend.        | `uvicorn`             |
| `build_frontend.sh` | Production build into `frontend/dist`.             | Not used              |
| `test.sh`           | Backend and AI model test suites.                  | `pytest`              |
| `lint.sh`           | Python and frontend checks (`--fix` to format).    | Not used              |
| `docker_up.sh`      | Build and start the Docker stack.                  | `docker compose up`   |
| `docker_down.sh`    | Stop and remove the Docker stack.                  | `docker compose down` |

## Usage

```bash
./scripts/setup.sh                 # first time
./scripts/dev.sh                   # develop with hot reload
./scripts/test.sh -k risk          # run a subset of the tests
./scripts/lint.sh --fix            # auto-format Python
./scripts/run_sandbox.sh           # paper-trade headless
./scripts/docker_up.sh -d          # full stack, detached
```

## Environment variables

| Variable              | Used by                         | Default      |
| :-------------------- | :------------------------------ | :----------- |
| `DELTAFORGE_EXCHANGE` | `run_bot.sh`, `run_backtest.sh` | config value |
| `DELTAFORGE_PORT`     | `run_dashboard.sh`, `dev.sh`    | `8000`       |
