# Northstar Retail — AgentOps Simulation & Observability Demo

End-to-end Google Cloud Agent Platform demo illustrating the **CI = Agent Simulation → CD = Agent Observability** lifecycle for a multi-turn **Retail Order & Returns Assistant** (`northstar-retail-returns`, powered by `gemini-4-hydrogen` on Agent Engine).

---

## Branch Strategy & CI/CD Flow

| Branch | Purpose | Automation Triggered |
|---|---|---|
| **`stage`** | Staging branch for new skills & agent updates | Push new skills directly to `stage` before opening a `stage` → `prod` promotion PR. |
| **`prod`** | Production release branch | Opening a **`stage` → `prod` PR** runs **`CI — Agent Simulation Gate`** (unit tests + 12 multi-turn synthetic shoppers + Cloud Console persistence + PR comment); merging to `prod` runs **`CD — Deploy Runtime & Reconcile Observability`**. |
| **`main`** | Default reference branch | Keeps demo docs, workflows, and baseline configuration aligned with `stage` and `prod`. |

All GitHub Actions workflows authenticate to GCP project `sandbox-401718` via **keyless Workload Identity Federation (WIF)**—no static service-account JSON keys.

---

## Live Demo Workflow (4 Steps)

Designed so you can demonstrate a real developer workflow live while immediately walking customers through pre-populated Cloud Console results with **zero waiting**.

### 1. Push a New Skill to `stage` (via AGY CLI)

> **What is a VIP Return Skill?** A VIP Return Skill is a modular `SKILL.md` capability pack that teaches the shopping agent loyalty-tier perks—like extended return windows or expedited exchanges—without rewriting the core agent code, while CI Agent Simulation verifies it doesn't break baseline guardrails like final-sale or >$250 approvals.

**1A · Switch to `stage` branch:**

```bash
cd ~/@ME/agentops-sim/agentops-mod-agent-simulation && git checkout stage && git pull --ff-only origin stage
```

**1B · Open AGY CLI & Paste `/skill-builder` Prompt** *(launch `agy` from inside `agentops-mod-agent-simulation/` after `1A` for `/skill-builder` autocomplete — every run stamps out a uniquely timestamped `skills/vip-expedited-exchange-<HHMMSS>/SKILL.md` in ~6s so you can re-run Step 1 repeatedly without collisions)*:

Open interactive AGY CLI:

```bash
agy --model gemini-4-hydrogen-low
```

Paste into AGY CLI:

```text
/skill-builder create a new VIP expedited exchange skill under skills/ that preserves the Northstar Retail 30-day return window, final-sale exclusion, and >$250 supervisor escalation rules.
```

**1C · Commit & push the new skill to `stage`:**

```bash
git add . && git commit -m "Add VIP return policy skill" && git push origin stage
```

### 2. Open the `stage` → `prod` PR in GitHub Console (No Merge Needed!)

Open the one-click compare page in the GitHub Web Console:

- **Open PR in GitHub Console:** [`https://github.com/behardja/agentops-agent-simu-obs/compare/prod...stage?expand=1`](https://github.com/behardja/agentops-agent-simu-obs/compare/prod...stage?expand=1)
  1. Verify the branch selector shows **`base: prod` ← `compare: stage`**.
  2. Click **Create pull request** — **no merge needed** for the demo! Opening the PR triggers **`CI — Agent Simulation Gate`** automatically.

*(CLI fallback if you prefer the terminal:)*

```bash
gh pr create --base prod --head stage \
  --title "Promote new return policy skill (stage -> prod)" \
  --body "Triggers CI — Agent Simulation Gate on PR to prod (no merge needed for demo)."
```

### 3. Watch CI Turn On via GitHub Actions

Open the live Actions feed right after submitting the `stage` → `prod` PR (`pull_request` targeting `prod` fires CI automatically):

- **GitHub Actions Runs:** [`https://github.com/behardja/agentops-agent-simu-obs/actions`](https://github.com/behardja/agentops-agent-simu-obs/actions)

**What happens automatically inside [`CI — Agent Simulation Gate`](.github/workflows/ci_simulation_gate.yml):**
1. Authenticates cleanly to `sandbox-401718` via keyless **WIF** (`github-actions-pool` / `github-agentops-ci`).
2. Runs the 26 deterministic tool & agent unit tests (`uv run pytest tests/test_tools.py -v`).
3. Simulates **12 multi-turn synthetic customer personas** (`eval/scenarios.json`) against `gemini-4-hydrogen` (`global`), scores `MULTI_TURN_TASK_SUCCESS` (`>= 0.80`) and `MULTI_TURN_TOOL_USE_QUALITY` (`>= 0.85`), runs Automatic Loss Analysis (Failure Clusters), persists the run to Cloud Console, and posts a PR comment with metrics, clusters, and direct Console links.

### 4. Walk Through Cloud Console (Pre-Populated Links — Zero Waiting)

While CI runs in the background, walk customers directly through the live, pre-populated Cloud Console pages in `sandbox-401718`:

#### Pre-Launch Evaluation & Agent Simulation (Demo 1)

| Console View | What It Proves | Direct Link |
|---|---|---|
| **All Evaluations (`us-central1`)** | Experiment history & side-by-side CI gate runs with live Console Top Issue Clusters | [Open Evaluations](https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1?project=sandbox-401718) |
| **PR #1 FAIL (`weak` policy)** | **`43.7%`** Task Success · **`87.0%`** Tool Use · **5 Top Issue Clusters** (CI Gate Blocked) | [Open Exp `344754069912420352`](https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1/evaluation-experiments/344754069912420352?project=sandbox-401718) |
| **PR #2 PASS (`fixed` policy)** | **`100.0%`** Task Success (**+56.3 pts**) · **`93.6%`** Tool Use · **0 Task Failure Clusters** (CI Gate Passed) | [Open Exp `7582038671096807424`](https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1/evaluation-experiments/7582038671096807424?project=sandbox-401718) |

#### Production Agent Observability (Demo 2)

| Console View | What It Proves | Direct Link |
|---|---|---|
| **Runtime Dashboard (`northstar-retail-returns`)** | Overview KPIs, `runtimeRevisions/4`, Models (`gemini-4-hydrogen`), Tools, Usage, Logs, Identity, Security, Sessions, Playground & Memories | [Open Dashboard (`2305525525231173632`)](https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/us-central1/agent-engines/2305525525231173632/dashboard?project=sandbox-401718) |
| **Traces Explorer** | Session / Trace / Span views, Execution DAG, Waterfall latency split, PII-safe spans, and surfaced 503 tool errors | [Open Traces](https://console.cloud.google.com/traces/explorer;query=service.name%3D%222305525525231173632%22?project=sandbox-401718) |
| **Agent Registry** | Auto-registered Agent Engine workload with dedicated `AGENT_IDENTITY` | [Open Registry](https://console.cloud.google.com/agent-registry/agents/us-central1/agentregistry-00000000-0000-0000-eafb-0935f37a4489?project=sandbox-401718) |
| **Agent Topology** | Auto-discovered agent node, live OTel dependency edges, App Hub & Golden Signals | [Open Topology](https://console.cloud.google.com/agent-platform/topology?project=sandbox-401718) |
| **Online Monitor** | Continuous post-launch trace scoring (`final_response_quality_v1`, `tool_use_quality_v1`, `safety_v1`) | [Open Online Monitors (`996808445648699392`)](https://console.cloud.google.com/agent-platform/agent-evaluation/online-monitors?project=sandbox-401718) |
| **Quality Drift Alert** | Cloud Monitoring alert firing when median online quality drops `< 80/100` | [Open Alert Policy (`1199465423024850191`)](https://console.cloud.google.com/monitoring/alerting/policies/1199465423024850191?project=sandbox-401718) |

---

## Presenter Guides & Reference Docs

- **[Unified Live Demo Walkthrough v2 (`docs/demo_walkthrough_v2.html`)](docs/demo_walkthrough_v2.html):** All-in-one offline master deck combining the 4-step GitHub CI/CD workflow with all 15 collapsible annotated Console visuals (Visuals A–O, 59 interactive SVG Bezier connectors) and all 17 Console topics.
- **[Concise Cloud Console Talk-Track — HTML (`docs/console_talk_track.html`)](docs/console_talk_track.html):** Teleprompter-style annotated walkthrough of all 17 Cloud Console views with side-column SVG connectors and clickable links.
- **[Cloud Console Talk-Track — 12-Page PDF (`docs/console_talk_track.pdf`)](docs/console_talk_track.pdf):** Printable landscape executive slide deck with annotated Console screenshots and clickable URLs.
- **[Interactive Demo Walkthrough (`docs/demo_walkthrough_report.html`)](docs/demo_walkthrough_report.html):** Lightweight `<45 KB` offline HTML presenter quick-sheet with copyable CLI commands, prompt diffs, scores, and click script.
- **[Dry-Run Notes & Runbook (`DRY_RUN_NOTES.md`)](DRY_RUN_NOTES.md):** Verified resource IDs, direct Console URLs, acceptance gate output, and pre-meeting warmup checklist.

---

## Repository Layout

```text
.
├── .github/workflows/
│   ├── ci_simulation_gate.yml            # PR / dispatch CI gate: pytest + 12-scenario simulation + Console run
│   └── cd_deploy_observe.yml             # prod push CD: Agent Runtime deploy + Online Monitor reconcile + smoke test
├── skills/
│   └── returns-policy/SKILL.md           # Agent Skill defining Northstar Retail's 4-rule return policy
├── app/
│   ├── agent.py                          # ADK 2.x LlmAgent (gemini-4-hydrogen @ global) & billing-label callback
│   ├── prompts/                          # weak_instruction.txt (PR #1 FAIL) vs fixed_instruction.txt (PR #2 PASS)
│   └── tools/retail_tools.py             # Deterministic mock lookup_order, check_inventory, process_return
├── eval/                                 # 12 multi-turn scenarios, environment context & rubric criteria
├── deployment/deploy_runtime.py          # Agent Runtime deploy/update (AGENT_IDENTITY + OTel telemetry)
├── observability/                        # v1beta1 Online Monitor template & Cloud Monitoring drift alert YAML
├── scripts/                              # CI simulation gate, prepopulation, monitor setup, verify & doc generators
├── tests/test_tools.py                   # 26 deterministic unit tests
├── docs/                                 # Talk-track HTML/PDF, walkthrough HTML report & build plan
├── DRY_RUN_NOTES.md                      # Live IDs, Console links & presenter runbook
├── pyproject.toml & uv.lock
└── Dockerfile
```

---

## Local Quickstart & T-15m Warmup

```bash
# Install locked dependencies & run deterministic unit tests (26/26)
uv sync --frozen
uv run pytest tests/test_tools.py -v

# T-15m pre-demo warmup (populates fresh <1h Topology edges, Traces & Dashboard charts)
uv run python scripts/prepopulate_observability.py --sessions 10

# Optional: verify all live GCP demo resources before a customer session
uv run python scripts/verify_demo_ready.py

# Reset `stage` cleanly back to `origin/prod` between demo rehearsals:
cd ~/@ME/agentops-sim/agentops-mod-agent-simulation
git checkout stage && git reset --hard origin/prod && git push --force-with-lease origin stage
```
+