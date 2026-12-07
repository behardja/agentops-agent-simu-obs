# Northstar Retail — AgentOps Simulation & Observability Demo

End-to-end Google Cloud Agent Platform demo illustrating the **CI = Agent Simulation → CD = Agent Observability** lifecycle for a multi-turn **Retail Order & Returns Assistant** (**Northstar Retail** — fictional brand, synthetic deterministic mock data).

## Overview

- **Agent (`app/`):** ADK 2.x `LlmAgent` (`gemini-4-hydrogen` routed via the `global` endpoint with `Gemini(client_kwargs={"location": "global"})`) with 3 deterministic mock tools (`lookup_order`, `check_inventory`, `process_return`) and a deliberate `weak` vs `fixed` prompt policy contrast (`app/prompts/`).
- **CI — Agent Simulation Gate (`scripts/run_ci_simulation.py`, `scripts/prepopulate_simulation.py`):** Evaluates 12 multi-turn customer personas (`eval/scenarios.json`, max 5 turns) via the `agentplatform` SDK (`run_inference`, `evaluate`, `generate_loss_clusters`, `create_evaluation_run`) with `MULTI_TURN_TASK_SUCCESS` (`>= 0.80`) and `MULTI_TURN_TOOL_USE_QUALITY` (`>= 0.85`) gates, Automatic Loss Analysis (Failure Clusters), and Cloud Console persistence.
- **CD — Agent Runtime & Observability (`deployment/`, `observability/`, `scripts/`):** Deploys to Agent Runtime (`identity_type=AGENT_IDENTITY`) with OpenTelemetry GenAI instrumentation (`EVENT_ONLY`, `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false`), auto-registers in Agent Registry + Topology, configures a `v1beta1` Online Monitor (`final_response_quality_v1`, `tool_use_quality_v1`, `safety_v1`), creates a Cloud Monitoring Quality Drift Alert (`ALIGN_PERCENTILE_50` on `aiplatform.googleapis.com/online_evaluator/scores`), and warms multi-turn traffic (healthy, policy-edge, and deliberate `ORDER_SERVICE_503` / `INVENTORY_503` tool-error sessions).

## Repository Layout

```text
.
├── app/
│   ├── agent.py                          # Root LlmAgent, build_agent() factory & billing-label callback
│   ├── prompts/
│   │   ├── weak_instruction.txt          # Deliberate buggy policy (PR #1 -> CI FAIL)
│   │   └── fixed_instruction.txt         # Strict verified policy (PR #2 -> CI PASS)
│   └── tools/
│       └── retail_tools.py               # lookup_order, check_inventory, process_return + mock DB
├── eval/
│   ├── environment_context.txt           # Ground-truth orders, SKUs, inventory & return policy rules
│   ├── scenarios.json                    # 12 deterministic multi-turn customer personas
│   └── criteria.json                     # Metric definitions & CI pass thresholds
├── tests/
│   ├── test_tools.py                     # Deterministic unit tests (26 tests)
│   └── eval/eval_config.yaml             # Evaluation metrics & gate thresholds
├── deployment/
│   ├── deploy_runtime.py                 # agentplatform.Client().runtimes.create/update (AGENT_IDENTITY)
│   └── terraform/                        # Scaffolded Terraform deployment modules
├── observability/
│   ├── online_monitor.json               # v1beta1 onlineEvaluators request template
│   └── quality_alert.yaml                # Cloud Monitoring alert policy (ALIGN_PERCENTILE_50, 0-100 scale)
├── scripts/
│   ├── run_ci_simulation.py              # CI gate: simulate -> grade -> Failure Clusters -> Console run
│   ├── prepopulate_simulation.py         # Persist FAIL + PASS runs to Cloud Console (Path A & Path B)
│   ├── setup_online_monitor.py           # Idempotent v1beta1 Online Monitor + Alert Policy setup
│   ├── prepopulate_observability.py      # Multi-turn live traffic generator (healthy / edge / error)
│   ├── verify_demo_ready.py              # Automated 10-point acceptance verification gate
│   └── generate_walkthrough_report.py    # Offline interactive HTML walkthrough report generator
├── docs/
│   ├── demo_build_plan.md                # Full architecture & demo build plan
│   └── demo_walkthrough_report.html      # Self-contained offline interactive demo walkthrough report
├── DRY_RUN_NOTES.md                      # Live dry-run findings, resource IDs, Console URLs & runbook
├── pyproject.toml
├── uv.lock
└── Dockerfile
```

## Documentation & Reports

- **[Interactive Demo Walkthrough (`docs/demo_walkthrough_report.html`)](docs/demo_walkthrough_report.html):** Self-contained offline HTML report with architecture diagrams, prompt diffs, weak vs fixed simulation scores and multi-turn transcripts, real Cloud Trace waterfalls, Agent Topology graph, live Online Monitor metrics, and click script.
- **[Dry-Run Notes & Runbook (`DRY_RUN_NOTES.md`)](DRY_RUN_NOTES.md):** Verified GCP resource IDs, direct Cloud Console links, empirical dry-run findings, acceptance gate results, and live warmup schedule.
- **[Build Plan (`docs/demo_build_plan.md`)](docs/demo_build_plan.md):** End-to-end architecture, environment prerequisites, CI/CD design, and 12-minute live click script.

## Quickstart

### 1. Install Dependencies & Run Unit Tests

```bash
uv sync
uv run pytest tests/test_tools.py -v
```

### 2. Configure Environment Variables

Export the required project variables (or source a local gitignored `.env.demo`):

```bash
export GCP_PROJECT_ID="<YOUR_GCP_PROJECT_ID>"
export GCP_REGION="us-central1"
export EVAL_REGION="global"
export GOOGLE_CLOUD_PROJECT="${GCP_PROJECT_ID}"
export GOOGLE_CLOUD_LOCATION="${GCP_REGION}"
export GOOGLE_GENAI_USE_ENTERPRISE="True"
export DEMO_BUCKET="gs://${GCP_PROJECT_ID}-agentops-demo"
export AGENT_DISPLAY_NAME="northstar-retail-returns"
export MODEL_NAME="gemini-4-hydrogen"
export MODEL_LOCATION="global"
```

### 3. Run Local CI Simulation Gate (FAIL vs PASS)

```bash
# Weak policy (expected exit 1 + Failure Clusters)
uv run python scripts/run_ci_simulation.py \
  --prompt-variant weak \
  --min-task-success 0.80 \
  --min-tool-use 0.85

# Fixed policy (expected exit 0)
uv run python scripts/run_ci_simulation.py \
  --prompt-variant fixed \
  --min-task-success 0.80 \
  --min-tool-use 0.85
```

### 4. Deploy to Agent Runtime, Setup Observability & Warm Traffic

```bash
# Deploy fixed agent with OTel GenAI telemetry + AGENT_IDENTITY
uv run python deployment/deploy_runtime.py

# Persist FAIL & PASS simulation runs to Cloud Console
uv run python scripts/prepopulate_simulation.py

# Create / reconcile v1beta1 Online Monitor and Quality Drift Alert
uv run python scripts/setup_online_monitor.py --reconcile

# Warm live multi-turn observability traffic (healthy + policy-edge + error sessions)
uv run python scripts/prepopulate_observability.py --sessions 25 --concurrency 3

# Run automated acceptance gate
uv run python scripts/verify_demo_ready.py
```
