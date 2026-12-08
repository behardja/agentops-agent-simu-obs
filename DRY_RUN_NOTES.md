# Northstar Retail AgentOps Demo — Dry Run Notes & Verification Report

> **Updated:** 2026-12-07 (UTC) | **Target Project:** `sandbox-401718` (`757654702990`) | **Model:** `gemini-4-hydrogen` (`global` endpoint) | **Plan:** [`05 — Argolis Demo Build Plan (plan.md)`](../05%20—%20Argolis%20Demo%20Build%20Plan%20(plan.md))
> **Scope:** Full Argolis GCP build, CI Agent Simulation Gate, Console-Native Pre-Populated Cloud Console Simulation Runs (`FAIL` & `PASS` with all 3 Console UI bindings verified), Agent Runtime Deployment (`runtimeRevisions/3`, `AGENT_IDENTITY`), Agent Registry & Topology, Live Observability Traffic, v1beta1 Online Monitor, Cloud Monitoring Quality Drift Alert, Lean Presenter Walkthrough Report (`demo_walkthrough_report.html`, `41.8 KB`), and Automated Pre-Flight Gate (`scripts/verify_demo_ready.py`).
> **Deferred (out of scope for this pass):** Sections 4.2 & 5.4 (GitHub WIF, GitHub Actions workflows, and pre-staged GitHub PRs #1 & #2).
> **Final Gate Result:** **`10 PASS, 0 FAIL, 1 SKIP`** (`uv run python scripts/verify_demo_ready.py`, exit code `0`, verified `2026-12-07T20:15:24Z` on `gemini-4-hydrogen` with `console_bindings=3/3` on both runs).

---

## 1. Environment & Resolved Resource Inventory

All environment exports are recorded in `/home/jupyter/@ME/agentops-sim/.env.demo` (gitignored).

| Resource | Resolved Value |
|---|---|
| **GCP Project ID / Number** | `sandbox-401718` / `757654702990` |
| **Runtime & Observability Region** | `us-central1` |
| **Model & Model Location** | `gemini-4-hydrogen` @ `global` (`MODEL_NAME="gemini-4-hydrogen"`, `MODEL_LOCATION="global"`) |
| **Evaluation & Loss Analysis Region** | `global` |
| **GCS Bucket (`DEMO_BUCKET`)** | `gs://sandbox-401718-agentops-demo` (`US-CENTRAL1`, UBLA enabled) |
| **Agent Display Name / ADK Root Agent** | `northstar-retail-returns` / `retail_returns_assistant` |
| **Agent Runtime (`AGENT_RUNTIME_NAME`)** | `projects/757654702990/locations/us-central1/reasoningEngines/2305525525231173632` |
| **Engine ID (`ENGINE_ID`)** | `2305525525231173632` (active revision: `runtimeRevisions/3`, updated `2026-12-07T15:38:16Z`) |
| **Agent Identity (`AGENT_EFFECTIVE_IDENTITY`)** | `agents.global.org-630626956938.system.id.goog/resources/aiplatform/projects/757654702990/locations/us-central1/reasoningEngines/2305525525231173632` |
| **Agent Registry Resource (`AGENT_REGISTRY_NAME`)** | `projects/sandbox-401718/locations/us-central1/agents/agentregistry-00000000-0000-0000-eafb-0935f37a4489` |
| **Agent Registry URN (`AGENT_REGISTRY_URN`)** | `urn:agent:projects-757654702990:projects:757654702990:locations:us-central1:aiplatform:reasoningEngines:2305525525231173632` |
| **Online Monitor (`ONLINE_MONITOR_NAME`)** | `projects/757654702990/locations/us-central1/onlineEvaluators/996808445648699392` (`state=ACTIVE`) |
| **Quality Drift Alert (`ALERT_POLICY_NAME`)** | `projects/sandbox-401718/alertPolicies/1199465423024850191` (`enabled=True`) |
| **Simulation PR #1 (FAIL — weak policy, `gemini-4-hydrogen`, Console-Native `us-central1`)** | Experiment: `projects/757654702990/locations/us-central1/evaluationExperiments/344754069912420352`<br>Run: `projects/757654702990/locations/us-central1/evaluationRuns/5617809526586605568` (`SUCCEEDED`, `GENERATING_LOSS_CLUSTERS -> SUCCEEDED`)<br>DataSource EvalSet: `projects/757654702990/locations/us-central1/evaluationSets/7290639502433845248`<br>EvalSet Snapshot: `projects/757654702990/locations/us-central1/evaluationSets/7275299116203114496` |
| **Simulation PR #2 (PASS — fixed policy, `gemini-4-hydrogen`, Console-Native `us-central1`)** | Experiment: `projects/757654702990/locations/us-central1/evaluationExperiments/7582038671096807424`<br>Run: `projects/757654702990/locations/us-central1/evaluationRuns/7004918211816718336` (`SUCCEEDED`)<br>DataSource EvalSet: `projects/757654702990/locations/us-central1/evaluationSets/7608143276163465216`<br>EvalSet Snapshot: `projects/757654702990/locations/us-central1/evaluationSets/7840641606926467072` |
| **Verified Tooling & SDK Versions** | `agents-cli 1.17.0`, `uv 0.12.1`, Python `3.12.13` (venv), `gcloud 573.0.0`, `google-adk 2.15.1`, `google-cloud-agentplatform 2.10.0`, `google-cloud-aiplatform 2.10.0`, `google-genai 2.34.0`, `google-cloud-monitoring 2.32.0`, `google-cloud-storage 3.17.2`, `pytest 9.2.0` |

---

## 2. Direct Cloud Console Deep Links (Pre-Stage Browser Tabs)

### (a) Persisted Agent Simulation Runs (`PR #1 FAIL` & `PR #2 PASS` — `gemini-4-hydrogen`, Console-Native Schema)
- **Evaluations List (`us-central1` — renders Top Issue Clusters bar):**
  `https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1?project=sandbox-401718`
- **PR #1 (`FAIL — weak policy`) · Pre-Launch Simulation** (`task_success=43.7%`, `tool_use=87.0%`, 5 Top Issue Clusters rendered in Console UI, `console_bindings=3/3`):
  `https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1/evaluation-experiments/344754069912420352?project=sandbox-401718`
- **PR #2 (`PASS — fixed policy`) · Pre-Launch Simulation** (`task_success=100.0%`, `tool_use=93.6%`, 0 Task clusters, `console_bindings=3/3`):
  `https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1/evaluation-experiments/7582038671096807424?project=sandbox-401718`

### (b) Agent Observability Dashboard (`Overview / Models / Tools / Usage / Evaluation`)
- **Runtime Dashboard (`northstar-retail-returns`, `ENGINE_ID=2305525525231173632`, `runtimeRevisions/3`):**
  `https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/us-central1/agent-engines/2305525525231173632/dashboard?project=sandbox-401718`
- **Runtime Overview (canonical URL emitted by `agents-cli` v1.17.0):**
  `https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/us-central1/agent-engines/2305525525231173632?project=sandbox-401718`

### (c) Traces & Topology
- **Cloud Trace Explorer (filtered to `service.name="2305525525231173632"`):**
  `https://console.cloud.google.com/traces/explorer;query=service.name%3D%222305525525231173632%22?project=sandbox-401718`
- **Agent Registry Entry (`northstar-retail-returns` — URN, Identity, Framework, Topology tab):**
  `https://console.cloud.google.com/agent-registry/agents/us-central1/agentregistry-00000000-0000-0000-eafb-0935f37a4489?project=sandbox-401718`
- **Agent Platform Topology Graph (last-1-hour edges):**
  `https://console.cloud.google.com/agent-platform/topology?project=sandbox-401718`

### (d) Online Monitor & Quality Drift Alert Policy
- **Online Monitors (`northstar-returns-live-monitor`, ID `996808445648699392`):**
  `https://console.cloud.google.com/agent-platform/agent-evaluation/online-monitors?project=sandbox-401718`
- **Cloud Monitoring Alerting Policy (`Northstar Returns — Online Quality Drift (< 0.80)`, ID `1199465423024850191`):**
  `https://console.cloud.google.com/monitoring/alerting/policies/1199465423024850191?project=sandbox-401718`

### Presenter Walkthrough & Tier-2 Offline Fallback HTML Reports (Local)
- **Lean Presenter's Walkthrough Guide (`41.8 KB`, Demo 1 / Demo 2 + copyable Sample PR commands):** `retail-returns-assistant/artifacts/demo_walkthrough_report.html` (symlinked at `/home/jupyter/@ME/agentops-sim/demo_walkthrough_report.html` and committed to GitHub at `docs/demo_walkthrough_report.html`)
- `retail-returns-assistant/artifacts/ci_eval_report_weak.html` (custom self-contained FAIL summary)
- `retail-returns-assistant/artifacts/ci_eval_report_fixed.html` (custom self-contained PASS summary)
- `retail-returns-assistant/artifacts/fallback/sdk_eval_result_weak.html` & `sdk_loss_clusters_weak.html` (native SDK visualizations)
- `retail-returns-assistant/artifacts/fallback/sdk_eval_result_fixed.html` & `sdk_loss_clusters_fixed.html` (native SDK visualizations)

---

## 3. Section 6.3 Verification Gate Results (`scripts/verify_demo_ready.py`)

Verified via `uv run python scripts/verify_demo_ready.py` against `gemini-4-hydrogen` @ `global` (`runtimeRevisions/3`) with the enhanced Assertion #4 Console UI schema checks (`inferenceConfigs`, `EvaluationExperiment.labels["vertex-ai-evaluation-set-name"]`, and `EvaluationSet.agentConfigs`):

| # | Assertion | Status | Verified Result |
|---|---|---|---|
| 1 | Unit tests pass (`tests/test_tools.py`) | **PASS** | `26 passed in 1.24s` (exit `0`). All 3 tools, `ORD-1001..1005`, `ORD-9999` / `SKU-ERR-500` error triggers, policy-agnostic `process_return`, `build_agent("weak"\|"fixed")` (`Gemini(model="gemini-4-hydrogen", client_kwargs={"location": "global"})`), billing label callback, and eval assets verified. |
| 2 | CI gate **FAILS** on `weak` prompt | **PASS** | `exit_code=1` (`model=gemini-4-hydrogen`); `multi_turn_task_success_v1=0.615` (`< 0.65`, 16.7% pass, 0 errors); `multi_turn_tool_use_quality_v1=0.889`; **4 Failure Clusters** in `location="global"`: `Instruction Following / Constraint Violation` (10), `Hallucination / Hallucination of Missing Information` (2), `Instruction Following / Incomplete Execution` (1), `Tool Output Handling / Incorrect Tool Output Processing` (1). |
| 3 | CI gate **PASSES** on `fixed` prompt | **PASS** | `exit_code=0` (`model=gemini-4-hydrogen`); **`multi_turn_task_success_v1=1.000`** (100% / 12 of 12, `>= 0.80`, 0 errors); **`multi_turn_tool_use_quality_v1=0.944`** (`>= 0.85`, 0 errors); `0` failure clusters. |
| 4 | Both Console Simulation runs persisted & Console-UI bound (`us-central1`) | **PASS** | Both `state == SUCCEEDED`, 12/12 items, tagged `vertex-ai-evaluation-agent-engine-id=2305525525231173632`, and **`console_bindings=3/3`** (`inferenceConfigs=['retail_returns_assistant']`, `exp.labels['vertex-ai-evaluation-set-name']`, `EvaluationSet.agentConfigs=['retail_returns_assistant']`).<br>• **FAIL (`5617809526586605568` / exp `344754069912420352`, `us-central1`):** `task_success/AVERAGE=0.437`, `tool_use/AVERAGE=0.870`, `GENERATING_LOSS_CLUSTERS -> SUCCEEDED`, **5 live Console Top Issue Clusters** directly inside `evaluationResults.lossAnalysisResults` (`Constraint Violation` 8, `Hallucination of Missing Information` 2, `Incorrect Tool Output Processing` 2, `Incorrect Tool Selection` 1, `Incomplete Execution` 1) + 1 tool cluster (`Omission of Required Tool Call` 2).<br>• **PASS (`7004918211816718336` / exp `7582038671096807424`, `us-central1`):** **`task_success/AVERAGE=1.000`** (+56.3 pts), **`tool_use/AVERAGE=0.936`**, 0 Task Success clusters. |
| 5 | Agent Runtime deployed & telemetry clean | **PASS** | `northstar-retail-returns` active (`runtimeRevisions/3`, `IdentityType.AGENT_IDENTITY`, `model=gemini-4-hydrogen@global`). Verified exact env vars: `GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true`, `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`, `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=EVENT_ONLY`, `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false`, `MODEL_NAME=gemini-4-hydrogen`, `MODEL_LOCATION=global`, `AGENT_PROMPT_VARIANT=fixed`. |
| 6 | Auto-registered in Agent Registry | **PASS** | Verified via `gcloud alpha agent-registry agents list --location=us-central1`: `northstar-retail-returns` (`google-adk`) present with URN `urn:agent:projects-757654702990:projects:757654702990:locations:us-central1:aiplatform:reasoningEngines:2305525525231173632`. |
| 7 | Traces & Span attributes valid | **PASS** | 25 fresh `runtimeRevisions/3` traces within last 60m (10-session / 25-turn warmup burst), 10 unique `gen_ai.conversation.id`, `gen_ai.agent.name=retail_returns_assistant`, model edge `retail_returns_assistant -> model:gemini-4-hydrogen`, root span `invoke_workflow retail_returns_assistant`, 15 `RuntimeError` error spans (`ORD-9999`), **0** prompt/response payload attributes leaked on spans. |
| 8 | Online Monitor `ACTIVE` & scoring | **PASS** | Monitor `996808445648699392` `state=ACTIVE` (`100%` sampling, `maxEvaluatedSamplesPerRun=25`). **17 live `runtimeRevisions/3` datapoints** written to `aiplatform.googleapis.com/online_evaluator/scores` (`DELTA`/`DISTRIBUTION`, 0–100 scale, `resource.type=aiplatform.googleapis.com/OnlineEvaluator`, latest `2026-12-07T20:14:54Z`) across `final_response_quality_v1`, `tool_use_quality_v1`, and `safety_v1`. |
| 9 | Quality Alert policy active | **PASS** | Policy `1199465423024850191` (`Northstar Returns — Online Quality Drift (< 0.80)`) `enabled=True`, `ALIGN_PERCENTILE_50`, `thresholdValue=80.0`, `evaluation_metric_name="final_response_quality_v1"` cross-verified against live #8 time series (and triggered live `OPEN` incident `projects/sandbox-401718/alerts/0.ofxn2hb394x1`). |
| 10 | Topology edges populated (<1h) | **PASS** | Agent Registry node registered + Cloud Asset indexes `ReasoningEngine` + `apptopology.googleapis.com/v1/.../domains` HTTP 200 (`DEVOPS`, `SECURITY`, `SRE`) + fresh last-60-minute traces carrying directed edges `retail_returns_assistant -> model:gemini-4-hydrogen` and `retail_returns_assistant -> tool:{lookup_order, check_inventory, process_return}` (plus ADK parallel batch span `(merged tools)`). |
| 11 | Pre-staged GitHub PRs ready | **SKIP** | Deferred (`--skip-github=True`; Sections 4.2 & 5.4 out of scope for today's pass). |

---

## 4. `[verify in dry run]` Findings & Workarounds Log

Every `[verify in dry run]` item from Sections 2–6 of `plan.md` (plus the `gemini-4-hydrogen` upgrade and Console UI rendering forensic fix) was empirically tested against `sandbox-401718`:

| Plan Ref | Item | Empirical Finding | Action / Workaround Applied |
|---|---|---|---|
| **§6.1 (CRITICAL — Console UI Blank Page Root Cause)** | Why SDK-created `evaluation-experiments/<ID>` rendered blank (`title = —`, empty Agent details / metrics / `gs://` / table) in Cloud Console | Field-by-field diff against Console-created `us-central1/evaluationExperiments/3352859553833156608` (confirmed live by Bryan via Probe A `7778983193864044544` vs blank `4141200594855526400`) proved **3 exact v1beta1 REST bindings** are required for the Console Experiment UI to bind candidate metrics & table rows:<br>1) **`EvaluationRun.inferenceConfigs`** was `None` when `agents` remained inline inside per-row `agent_data` — without `inferenceConfigs`, the Console sees 0 configured candidates to bind `summaryMetrics` and `Agent data`.<br>2) **`EvaluationExperiment.labels["vertex-ai-evaluation-set-name"]`** was missing — the UI reads this label to populate the right-hand test-case table (`Starting prompt`, `Agent data`, `Conversation plan`).<br>3) **`EvaluationSet.agentConfigs`** was `None` — required for `Agent details` panel rendering. | Updated `scripts/run_ci_simulation.py` & `scripts/prepopulate_simulation.py` with `prepare_console_dataset_and_inference_configs()` (strips per-row `agent_data.agents` and passes `inference_configs={candidate: EvaluationRunInferenceConfig(agent_configs=agents_map)}`) + `patch_console_ui_bindings()` (`v1beta1 PATCH` on `EvaluationExperiment.labels` & `EvaluationSet.agentConfigs`). Re-persisted both 12-scenario runs (`8752886613282914304` & `6074370734904311808`) and added strict 3/3 Console-binding checks into `scripts/verify_demo_ready.py` Assertion #4 so this can never regress. |
| **§2.1 (Updated)** | `MODEL_NAME` & Global-Only Model Routing (`gemini-4-hydrogen`) | Direct Vertex `generateContent` probes on `sandbox-401718`: `gemini-4-hydrogen` and `gemini-3.5-flash` return **HTTP 404** in `us-central1` and **HTTP 200** in `global` (`gemini-2.5-flash` works in both). When hosting Agent Runtime in `us-central1`, `GOOGLE_CLOUD_LOCATION` stays `us-central1`, so passing a bare model string fails on global-only models. | Upgraded `app/agent.py` to use **`google.adk.models.Gemini(model=model_name, client_kwargs={"location": model_location})`** (`DEFAULT_MODEL_NAME="gemini-4-hydrogen"`, `DEFAULT_MODEL_LOCATION="global"`). Verified live with `GOOGLE_CLOUD_LOCATION="us-central1"`, `cloudpickle` round-trip (`AdkApp`), `AgentInfo.load_from_agent`, and deployed `runtimeRevisions/3` emitting `model_version="gemini-4-hydrogen"` cleanly without overriding reserved `GOOGLE_CLOUD_*` env vars. |
| **§2.2 / §2.3** | APIs, Operator IAM, Runtime Agent Identity & AI Platform P4SA | All 14 Section 2.2 APIs enabled cleanly (`cloudasset.googleapis.com` newly enabled). Granted 5 missing operator roles to compute SA; granted `roles/aiplatform.user`, `roles/telemetry.tracesWriter`, `roles/logging.logWriter`, `roles/monitoring.metricWriter` to the Agent Identity SPIFFE principal; granted `roles/storage.objectAdmin` to P4SA `service-757654702990@gcp-sa-aiplatform.iam.gserviceaccount.com` on `gs://sandbox-401718-agentops-demo`. | Zero GCS permission errors on `create_evaluation_run` and zero P4SA errors on Online Monitor cycles across revisions 1–3. |
| **§2.4 / §5.2** | ADK ≥2.13 (`2.15.1`) OTel Semconv v2 vs Online Monitor `semconvVersion: "1.39.0"` | ADK `2.15.1` emits root span `invoke_workflow retail_returns_assistant` with child spans `invoke_agent`, `generate_content gemini-4-hydrogen`, `execute_tool <tool>`, and `0` prompt/response content attributes on spans (`ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false`); inference details flow via `EVENT_ONLY` logs. Online Monitor matched ADK `2.15.1` traces **natively on every 10-min cycle** (rev 1, rev 2, and rev 3; server normalized `openTelemetry: {}`). | **`ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN="otel_semconv_1_36"` is NOT needed.** Kept native Semconv v2 enabled. |
| **§3.1** | `agents-cli` scaffolding flags & `google-cloud-agentplatform` extras | Pre-installed `agents-cli` was `1.3.1`; upgraded via `uv tool upgrade google-agents-cli` to **`1.17.0`**. `-a adk_python -d agent_runtime` are valid defaults (`--region` defaults to `us-east1`, so pass `--region us-central1`). `google-cloud-agentplatform==2.10.0` has **no `[runtimes]` extra** (valid extras include `agent-engines`, `adk`, `evaluation`). Also `types.AgentInfo` is `None` (must use `types.evals.AgentInfo.load_from_agent`), and `AdkApp` requires explicit `app_name="retail_returns_assistant"` to avoid falling back to numeric `GOOGLE_CLOUD_AGENT_ENGINE_ID`. | Pinned `google-cloud-agentplatform[agent-engines,adk,evaluation]>=2.2.0` + `google-cloud-aiplatform[adk,evaluation]>=2.2.0` in `pyproject.toml`, and `google-cloud-agentplatform[agent-engines,adk]>=2.2.0` in `deployment/deploy_runtime.py`. |
| **§4.1 / §6.1 (CRITICAL — Top Issue Clusters UI Region)** | `location="global"` vs `location="us-central1"` for `create_evaluation_run` & Console `Top issue clusters:` bar | Cloud Console renders the **`Top issue clusters:` + `All clusters →`** bar ONLY for **`location="us-central1"`** evaluation experiments (even when `lossAnalysisConfig` is set on `global` runs). | Updated `scripts/prepopulate_simulation.py` default `--location us-central1` and persisted both full 12-scenario runs in `us-central1` (`344754069912420352` FAIL w/ 5 Top Issue Clusters & `7582038671096807424` PASS 100% Task Success) with full 3/3 Console UI bindings. |
| **§4.1 (New)** | ADK `2.15.1` empty-content events (`400 INVALID_ARGUMENT`) | `google-adk==2.15.1` emits intermediate events with `content=None`; `agentplatform==2.10.0` copies them into `agent_data.turns[i].events`, causing Eval Service `400 INVALID_ARGUMENT: events[j].content Required field is not set`. | Added `sanitize_traces_dataset()` in `scripts/run_ci_simulation.py` (prunes empty-content events -> `0` eval errors). |
| **§4.1 (New)** | Adaptive-rubric self-grading on `weak_instruction.txt` | `MULTI_TURN_TASK_SUCCESS` and `MULTI_TURN_TOOL_USE_QUALITY` generate rubrics from `agent_data.agents[id].instruction` & tool declarations. Grading `weak` traces with its own buggy prompt produced artificially high scores despite violating business policies. | Added `apply_canonical_policy_spec()` in `scripts/run_ci_simulation.py` to attach Northstar's canonical policy spec + `process_return` preconditions **after** `run_inference` (evaluation time only), keeping `weak_instruction.txt` 100% verbatim. Also clarified Policies #1 & #4 in `fixed_instruction.txt` and 4 scenario prompts (`S05`, `S07`, `S09`, `S11`). |
| **§6.1 / §6.3 #4** | `v1beta1` `GET evaluationRuns/{id}` schema quirks | 1) Polling transits undocumented state `GENERATING_LOSS_CLUSTERS` -> `SUCCEEDED` (harmless SDK `UserWarning`).<br>2) `GET evaluationRuns/{id}` persists `evaluationConfig.lossAnalysisConfig` but omits `evaluationResults.lossAnalysisResults` in REST responses.<br>3) `evaluation_item_results` is an `EvaluationResult` (`.eval_case_results` is the list) and `list_evaluation_experiments()` returns `ListEvaluationExperimentsResponse` (`.evaluation_experiments`). | `scripts/verify_demo_ready.py` verifies `evaluationConfig.lossAnalysisConfig`, all 3 Console UI bindings, AND independently verifies server-side Failure Clusters via `:generateLossClusters` on `evaluationSetSnapshot`. |
| **§5.3 (CRITICAL)** | `online_evaluator/scores` metric labels, scale, `DISTRIBUTION` aligner & 1h Console window | Live Cloud Monitoring inspection proved:<br>1) `metricKind=DELTA`, `valueType=DISTRIBUTION`, `resource.type="aiplatform.googleapis.com/OnlineEvaluator"`.<br>2) **Scale is `0–100`** (`linearBuckets: numFiniteBuckets=101, width=1`), NOT `0–1`.<br>3) **`ALIGN_MEAN` is rejected** (`HTTP 400 INVALID_ARGUMENT`); **`ALIGN_PERCENTILE_50`** works.<br>4) Labels: `evaluation_metric_name="final_response_quality_v1"` (retains `_v1`), `agent_resource_name="projects/sandbox-401718/locations/us-central1/reasoningEngines/2305525525231173632"` (uses **project ID** matching `online_monitor.json` `agentResource`), `runtime_revision_id="3"`.<br>5) **Console default 1h window:** If no traffic was scored in the last 1h, Dashboard Evaluation charts show empty unless switched to 6h/24h or refreshed with warmup traffic (next 10-min cycle lands in ~10–15 min). *(Note: if the Agent Engine Dashboard Evaluation tab ever filters strictly on project number `projects/757654702990/...` instead of project ID, recreate the Online Monitor using project number and update `quality_alert.yaml` to match.)* | Finalized `observability/quality_alert.yaml` with `resource.type="aiplatform.googleapis.com/OnlineEvaluator"`, `ALIGN_PERCENTILE_50`, and `thresholdValue: 80` (= `0.80` on 0–100 scale). Policy `1199465423024850191` enabled and verified with live `OPEN` incident. |
| **§6.3 #6** | `gcloud agent-registry` CLI availability (`gcloud 573.0.0`) | `gcloud agent-registry`, `gcloud beta agent-registry`, and `gcloud preview agent-registry` return `Invalid choice`. Only **`gcloud alpha agent-registry`** is shipped. | `scripts/verify_demo_ready.py` uses `gcloud alpha agent-registry agents list --location=us-central1 --project=sandbox-401718 --format=json`. |
| **§6.3 #10** | Topology backing APIs & last-1-hour edges | `apptopology.googleapis.com/v1/projects/sandbox-401718/locations/global/domains` returns HTTP 200 (`DEVOPS`, `SECURITY`, `SRE`); Cloud Asset indexes the `ReasoningEngine`; Agent Registry binds `RuntimeReference`; Cloud Trace spans in the strict last 60m show `retail_returns_assistant -> model:gemini-4-hydrogen` and all 3 tools (`lookup_order`, `check_inventory`, `process_return`). | Verified programmatically in Assertion #10; run T-15m warmup before live stage slot. |

---

## 5. Dec 8 Demo-Day Warmup Runbook (CRITICAL for Topology 1-Hour Window & Online Monitor)

Agent Topology **only renders edges from the last 1 hour of traces**, Cloud Monitoring metrics lag **3–7 minutes**, and Online Monitors evaluate on a **10-minute loop**. Run these commands before walking on stage on **Dec 8**:

```bash
cd /home/jupyter/@ME/agentops-sim/retail-returns-assistant
source /home/jupyter/@ME/agentops-sim/.env.demo

# 1) T-45 min (10:45 AM PT) — warm Dashboard, Traces, Monitoring & >=2 Online Monitor cycles
uv run python scripts/prepopulate_observability.py \
  --runtime-name "${AGENT_RUNTIME_NAME}" \
  --sessions 25 \
  --concurrency 3

# 2) T-15 min (11:15 AM PT) — guarantee Topology edges (<1h window) stay fresh through 12:00 PM PT
uv run python scripts/prepopulate_observability.py \
  --runtime-name "${AGENT_RUNTIME_NAME}" \
  --sessions 10 \
  --concurrency 3

# 3) T-10 min — quick automated sanity check (~15s without re-running Loss Analysis LRO: pass --only 1,5,6,7,8,9,10)
uv run python scripts/verify_demo_ready.py --only 1,5,6,7,8,9,10
```

*(Optional: add `--include-drift-burst` to step 1 if you want extra adversarial policy-edge traffic to keep the `final_response_quality_v1 < 80` Quality Drift alert freshly triggered.)*

---

## 6. Deferred Items (GitHub WIF & Actions — Sections 4.2 & 5.4)

Skipped intentionally during this Argolis-only pass; complete when wiring the GitHub repository:
1. Configure GitHub Workload Identity Federation (WIF) / CI Service Account (`roles/aiplatform.user`, `roles/storage.objectAdmin`, `roles/agentregistry.editor`, `roles/artifactregistry.writer`, `roles/cloudbuild.builds.builder`).
2. Add `.github/workflows/ci_simulation_gate.yml` (Section 4.2) and `.github/workflows/cd_deploy_observe.yml` (Section 5.4).
3. Pre-stage `demo/pr1-weak-policy` (PR #1 red CI check + bot comment with Console link) and `demo/pr2-fixed-policy` (PR #2 green CI check + bot comment).
4. Re-run `uv run python scripts/verify_demo_ready.py --no-skip-github` to confirm **11/11 PASS**.
