#!/usr/bin/env python3
"""CI Agent Simulation Gate (Section 4.1).

Runs multi-turn User Simulation against the candidate Northstar Retail agent,
grades conversations with Multi-turn Adaptive-Rubric Autoraters, generates
Automatic Loss Analysis Failure Clusters (location="global"), writes local
JSON/HTML/Markdown artifacts, optionally persists the EvaluationExperiment &
EvaluationRun to Cloud Console, and exits 0 (PASS) or 1 (FAIL) on thresholds.
"""

from __future__ import annotations

import argparse
import base64
import copy
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def load_env_demo(env_path: Path | None = None) -> dict[str, str]:
    """Load export KEY=VALUE entries from ../.env.demo without overwriting os.environ."""
    candidates = [
        env_path,
        REPO_ROOT.parent / ".env.demo",
        REPO_ROOT / ".env.demo",
    ]
    loaded: dict[str, str] = {}
    for path in candidates:
        if path is None or not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            # Expand simple ${VAR} references using current env or loaded vars
            val = re.sub(
                r"\$\{([A-Za-z0-9_]+)\}",
                lambda m: os.environ.get(m.group(1), loaded.get(m.group(1), m.group(0))),
                val,
            )
            loaded[key] = val
            os.environ.setdefault(key, val)
        break
    return loaded


def ensure_enterprise_env() -> tuple[str, str, str]:
    """Ensure ADC / Enterprise GenAI env vars are populated and return (project, region, bucket)."""
    load_env_demo()
    os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "True")
    project = (
        os.environ.get("GCP_PROJECT_ID")
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
        or "sandbox-401718"
    )
    region = (
        os.environ.get("GCP_REGION")
        or os.environ.get("GOOGLE_CLOUD_LOCATION")
        or "us-central1"
    )
    os.environ.setdefault("GCP_PROJECT_ID", project)
    os.environ.setdefault("GCP_REGION", region)
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project)
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", region)
    bucket = os.environ.get("DEMO_BUCKET") or f"gs://{project}-agentops-demo"
    return project, region, bucket


def resolve_engine_id(explicit_engine_id: str | None = None) -> str | None:
    """Resolve Agent Runtime numeric ENGINE_ID from arg, env, or .env.demo."""
    if explicit_engine_id:
        return explicit_engine_id.strip().rsplit("/", 1)[-1]
    load_env_demo()
    for key in ("ENGINE_ID", "AGENT_ENGINE_ID"):
        val = os.environ.get(key)
        if val:
            return val.strip().rsplit("/", 1)[-1]
    runtime_name = os.environ.get("AGENT_RUNTIME_NAME")
    if runtime_name:
        return runtime_name.strip().rsplit("/", 1)[-1]
    return None


def load_scenarios_dataset(
    scenarios_path: Path,
) -> tuple[Any, pd.DataFrame]:
    """Load eval/scenarios.json into an EvaluationDataset with starting_prompt & conversation_plan."""
    from agentplatform import types

    rows = json.loads(scenarios_path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Expected non-empty JSON list in {scenarios_path}")
    df = pd.DataFrame(rows)
    for col in ("starting_prompt", "conversation_plan"):
        if col not in df.columns:
            raise ValueError(f"Missing required column {col!r} in {scenarios_path}")
    # Keep only the user-simulator schema columns on the EvaluationDataset DF
    sim_df = df[["starting_prompt", "conversation_plan"]].copy()
    return types.EvaluationDataset(eval_dataset_df=sim_df), df


def synthesize_scenarios_dataset(
    eval_client: Any,
    agent: Any,
    count: int,
    env_context_path: Path,
) -> Any:
    """Synthesize multi-turn retail scenarios via client.evals.generate_conversation_scenarios."""
    from agentplatform import types

    agent_info = types.evals.AgentInfo.load_from_agent(agent=agent)
    env_context = env_context_path.read_text(encoding="utf-8")
    instruction = (
        "Generate realistic multi-turn Northstar Retail customer return and exchange "
        "scenarios testing happy-path returns/exchanges, >30-day expired windows, "
        "final-sale rejections, out-of-stock exchange pivots, high-value >$250 damaged "
        "electronics supervisor escalation, and missing-order-ID clarification."
    )
    return eval_client.evals.generate_conversation_scenarios(
        agent_info=agent_info,
        config={
            "count": count,
            "generation_instruction": instruction,
            "environment_context": env_context,
        },
        allow_cross_region_model=True,
    )


def parse_summary_metrics(eval_result: Any) -> dict[str, dict[str, Any]]:
    """Extract per-metric statistics from EvaluationResult.summary_metrics."""
    parsed: dict[str, dict[str, Any]] = {}
    for item in getattr(eval_result, "summary_metrics", None) or []:
        name = str(getattr(item, "metric_name", "") or "")
        if not name:
            continue
        parsed[name] = {
            "metric_name": name,
            "mean_score": getattr(item, "mean_score", None),
            "stdev_score": getattr(item, "stdev_score", None),
            "pass_rate": getattr(item, "pass_rate", None),
            "num_cases_total": getattr(item, "num_cases_total", None),
            "num_cases_valid": getattr(item, "num_cases_valid", None),
            "num_cases_error": getattr(item, "num_cases_error", None) or 0,
        }
    return parsed


def lookup_metric_stats(
    summary_map: dict[str, dict[str, Any]], base_name: str
) -> dict[str, Any] | None:
    """Find a metric by exact name, versioned name (_v1), or prefix."""
    for candidate_key in (f"{base_name}_v1", base_name):
        if candidate_key in summary_map:
            return summary_map[candidate_key]
    for key, val in summary_map.items():
        if key.startswith(base_name):
            return val
    return None


def parse_loss_clusters(loss_response: Any) -> list[dict[str, Any]]:
    """Flatten GenerateLossClustersResponse or list[LossAnalysisResult] into JSON-serializable clusters."""
    if loss_response is None:
        return []
    if isinstance(loss_response, list):
        analysis_results = loss_response
    else:
        analysis_results = getattr(loss_response, "results", None) or []

    clusters_out: list[dict[str, Any]] = []
    for res in analysis_results:
        cfg = getattr(res, "config", None)
        metric_name = None
        candidate_name = None
        if cfg is not None:
            m = getattr(cfg, "metric", None)
            metric_name = getattr(m, "name", None) or (str(m) if m is not None else None)
            candidate_name = getattr(cfg, "candidate", None)
        for cluster in getattr(res, "clusters", None) or []:
            tax = getattr(cluster, "taxonomy_entry", None)
            l1 = getattr(tax, "l1_category", None) if tax else None
            l2 = getattr(tax, "l2_category", None) if tax else None
            desc = getattr(tax, "description", None) if tax else None
            examples = getattr(cluster, "examples", None) or []
            failed_rubrics: list[str] = []
            for ex in examples[:3]:
                for fr in getattr(ex, "failed_rubrics", None) or []:
                    title = getattr(fr, "rubric_title", None) or getattr(
                        fr, "description", None
                    ) or str(fr)
                    if title and title not in failed_rubrics:
                        failed_rubrics.append(str(title))
            clusters_out.append(
                {
                    "metric": metric_name,
                    "candidate": candidate_name,
                    "cluster_id": getattr(cluster, "cluster_id", None),
                    "l1_category": l1,
                    "l2_category": l2,
                    "name": " / ".join(p for p in (l1, l2) if p)
                    or str(getattr(cluster, "cluster_id", "Unnamed Cluster")),
                    "description": desc,
                    "item_count": getattr(cluster, "item_count", None) or len(examples),
                    "sample_failed_rubrics": failed_rubrics[:5],
                }
            )
    return clusters_out


def build_console_url(
    project: str,
    location: str,
    experiment_name: str | None = None,
    run_name: str | None = None,
) -> str:
    """Build the Cloud Console URL for an EvaluationExperiment (or fallback to Evaluations list)."""
    if experiment_name:
        exp_id = experiment_name.strip().rsplit("/", 1)[-1]
        return (
            f"https://console.cloud.google.com/agent-platform/agent-evaluation/"
            f"locations/{location}/evaluation-experiments/{exp_id}?project={project}"
        )
    if run_name:
        run_id = run_name.strip().rsplit("/", 1)[-1]
        return (
            f"https://console.cloud.google.com/agent-platform/agent-evaluation/"
            f"locations/{location}/evaluation-runs/{run_id}?project={project}"
        )
    return (
        f"https://console.cloud.google.com/agent-platform/agent-evaluation/"
        f"locations/{location}?project={project}"
    )


def _get_access_token() -> str:
    """Obtain a Google Cloud OAuth2 bearer token via ADC (or gcloud fallback)."""
    try:
        import google.auth
        import google.auth.transport.requests

        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        creds.refresh(google.auth.transport.requests.Request())
        if creds.token:
            return str(creds.token)
    except Exception:
        pass
    return subprocess.check_output(
        ["gcloud", "auth", "print-access-token"], text=True
    ).strip()


def _aiplatform_base_url(location: str) -> str:
    if location == "global":
        return "https://aiplatform.googleapis.com"
    return f"https://{location}-aiplatform.googleapis.com"


def prepare_console_dataset_and_inference_configs(
    traces_ds: Any,
) -> tuple[Any, dict[str, Any] | None, str]:
    """Move per-row `agent_data.agents` into top-level `inference_configs`.

    Cloud Console's Evaluation Experiment UI requires `EvaluationRun.inferenceConfigs`
    to bind candidate columns, `summaryMetrics`, and `Agent data` rows. Meanwhile,
    `_evals_utils._validate_dataset_agent_data` forbids supplying `agents` in BOTH
    per-row `agent_data` AND `inference_configs`. Returning a clean copy with
    `agent_data` containing `turns` only plus `inference_configs={candidate: ...}`
    satisfies both the SDK validator and the Cloud Console UI without triggering
    remote inference.
    """
    from agentplatform import types

    candidate = getattr(traces_ds, "candidate_name", None) or "Candidate 1"
    agents_map: dict[str, Any] | None = None

    df = getattr(traces_ds, "eval_dataset_df", None)
    if df is not None:
        df_copy = df.copy()
        if "agent_data" in df_copy.columns:

            def _strip_agents(ad: Any) -> Any:
                nonlocal agents_map
                if not isinstance(ad, dict):
                    return ad
                ad2 = copy.deepcopy(ad)
                if ad2.get("agents"):
                    if agents_map is None:
                        agents_map = ad2["agents"]
                    ad2.pop("agents", None)
                return ad2

            df_copy["agent_data"] = df_copy["agent_data"].apply(_strip_agents)
        console_ds = types.EvaluationDataset(
            eval_dataset_df=df_copy,
            candidate_name=candidate,
        )
    else:
        console_ds = copy.deepcopy(traces_ds)
        for case in getattr(console_ds, "eval_cases", None) or []:
            for resp in getattr(case, "responses", None) or []:
                ad = getattr(resp, "agent_data", None)
                if ad is not None and getattr(ad, "agents", None):
                    if agents_map is None:
                        agents_map = copy.deepcopy(ad.agents)
                    ad.agents = None

    inference_configs = (
        {
            candidate: types.EvaluationRunInferenceConfig(
                agent_configs=agents_map,
            )
        }
        if agents_map
        else None
    )
    return console_ds, inference_configs, candidate


def patch_console_ui_bindings(
    *,
    run_name: str,
    location: str = "global",
    engine_id: str | None = None,
) -> dict[str, Any]:
    """Patch EvaluationExperiment labels & EvaluationSet.agentConfigs for Cloud Console UI.

    Cloud Console's Evaluation Experiment view reads:
      1. `EvaluationExperiment.labels["vertex-ai-evaluation-set-name"]` to populate
         the `Test case | Starting prompt | Agent data | Conversation plan` table.
      2. `EvaluationSet.agentConfigs` to populate the left `Agent details` panel.
    """
    base = _aiplatform_base_url(location)
    token = _get_access_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    raw_run = requests.get(
        f"{base}/v1beta1/{run_name}", headers=headers, timeout=30
    )
    raw_run.raise_for_status()
    run_json = raw_run.json()

    exp_name = run_json.get("evaluationExperiment")
    ds_eval_set = (run_json.get("dataSource") or {}).get("evaluationSet")
    inf_cfgs = run_json.get("inferenceConfigs") or {}
    agents_cfg = None
    for cfg in inf_cfgs.values():
        if isinstance(cfg, dict) and cfg.get("agents"):
            agents_cfg = cfg["agents"]
            break

    bindings: dict[str, Any] = {
        "experiment_name": exp_name,
        "evaluation_set_name": ds_eval_set,
        "inference_configs_keys": list(inf_cfgs.keys()),
        "experiment_labels_patched": False,
        "agent_configs_patched": False,
    }

    if exp_name and ds_eval_set:
        exp_labels: dict[str, str] = {"vertex-ai-evaluation-set-name": ds_eval_set}
        if engine_id:
            exp_labels["vertex-ai-evaluation-agent-engine-id"] = engine_id
        r_exp = requests.patch(
            f"{base}/v1beta1/{exp_name}?updateMask=labels",
            headers=headers,
            json={"labels": exp_labels},
            timeout=30,
        )
        r_exp.raise_for_status()
        bindings["experiment_labels_patched"] = True
        bindings["experiment_labels"] = exp_labels
        print(
            f"[console] Patched experiment labels (vertex-ai-evaluation-set-name={ds_eval_set})",
            flush=True,
        )

    if ds_eval_set and agents_cfg:
        r_set = requests.patch(
            f"{base}/v1beta1/{ds_eval_set}?updateMask=agentConfigs",
            headers=headers,
            json={"agentConfigs": agents_cfg},
            timeout=30,
        )
        r_set.raise_for_status()
        bindings["agent_configs_patched"] = True
        print(
            f"[console] Patched EvaluationSet.agentConfigs on {ds_eval_set}",
            flush=True,
        )

    return bindings


def fetch_snapshot_loss_clusters(
    eval_client: Any,
    *,
    snapshot_name: str,
    candidate: str,
    location: str = "global",
    timeout_s: int = 180,
) -> list[dict[str, Any]]:
    """Invoke server-side `:generateLossClusters` on a persisted EvaluationSet snapshot."""
    from agentplatform import types

    op = eval_client.evals._generate_loss_clusters(
        evaluation_set=snapshot_name,
        configs=[
            types.LossAnalysisConfig(
                metric="multi_turn_task_success_v1",
                candidate=candidate,
                max_top_cluster_count=5,
            )
        ],
    )
    base = _aiplatform_base_url(location)
    headers = {"Authorization": f"Bearer {_get_access_token()}"}
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        r = requests.get(
            f"{base}/v1beta1/{op.name}", headers=headers, timeout=30
        )
        r.raise_for_status()
        payload = r.json()
        if payload.get("done"):
            resp = payload.get("response") or {}
            clusters: list[dict[str, Any]] = []
            for lar in resp.get("results") or []:
                cfg = lar.get("config") or {}
                m = cfg.get("metric") or "multi_turn_task_success_v1"
                if isinstance(m, dict):
                    m = m.get("name") or "multi_turn_task_success_v1"
                for cl in lar.get("clusters") or []:
                    te = cl.get("taxonomyEntry") or {}
                    l1 = te.get("l1Category") or ""
                    l2 = te.get("l2Category") or ""
                    rubrics: list[str] = []
                    for ex in (cl.get("examples") or [])[:3]:
                        for fr in ex.get("failedRubrics") or []:
                            title = fr.get("rubricTitle") or fr.get("description") or ""
                            if title and title not in rubrics:
                                rubrics.append(str(title))
                    clusters.append(
                        {
                            "metric": str(m),
                            "cluster_id": cl.get("clusterId"),
                            "l1_category": l1,
                            "l2_category": l2,
                            "name": " / ".join(x for x in (l1, l2) if x)
                            or str(cl.get("clusterId", "Cluster")),
                            "description": te.get("description") or "",
                            "item_count": cl.get("itemCount")
                            or len(cl.get("examples") or []),
                            "sample_failed_rubrics": rubrics[:5],
                        }
                    )
            return clusters
        time.sleep(5)
    return []


def submit_and_poll_console_run(
    eval_client: Any,
    *,
    traces_ds: Any,
    dest: str,
    display_name: str,
    project: str,
    location: str = "global",
    engine_id: str | None = None,
    poll_interval: int = 15,
    poll_timeout: int = 900,
) -> dict[str, Any]:
    """Persist pre-simulated traces to Cloud Console via EvaluationExperiment + EvaluationRun."""
    from agentplatform import types

    console_ds, inference_configs, candidate = (
        prepare_console_dataset_and_inference_configs(traces_ds)
    )
    labels = {"vertex-ai-evaluation-agent-engine-id": engine_id} if engine_id else None

    experiment = eval_client.evals.create_evaluation_experiment(
        display_name=display_name,
        labels=labels,
    )
    experiment_name = getattr(experiment, "name", None)
    experiment_id = experiment_name.rsplit("/", 1)[-1] if experiment_name else None

    # Pass `inference_configs` (with `agent_configs` moved out of per-row `agent_data`)
    # so Cloud Console populates Agent details, candidate columns, and summary metrics
    # without invoking remote inference.
    run = eval_client.evals.create_evaluation_run(
        dataset=console_ds,
        dest=dest,
        display_name=display_name,
        evaluation_experiment=experiment_name,
        inference_configs=inference_configs,
        metrics=[
            types.RubricMetric.MULTI_TURN_TASK_SUCCESS,
            types.RubricMetric.MULTI_TURN_TOOL_USE_QUALITY,
        ],
        loss_analysis_configs=[
            types.LossAnalysisConfig(
                metric="multi_turn_task_success_v1",
                candidate=candidate,
                max_top_cluster_count=5,
            ),
            types.LossAnalysisConfig(
                metric="multi_turn_tool_use_quality_v1",
                candidate=candidate,
                max_top_cluster_count=5,
            ),
        ],
        labels=labels,
        config={"allow_cross_region_model": True},
    )

    run_name = getattr(run, "name", None)
    console_bindings = (
        patch_console_ui_bindings(
            run_name=run_name,
            location=location,
            engine_id=engine_id,
        )
        if run_name
        else {}
    )
    console_url = build_console_url(project, location, experiment_name, run_name)
    print(f"[console] Created experiment: {experiment_name}")
    print(f"[console] Created evaluation run: {run_name}")
    print(f"[console] Console URL: {console_url}")

    deadline = time.monotonic() + poll_timeout
    final_run = run
    while time.monotonic() < deadline:
        final_run = eval_client.evals.get_evaluation_run(
            name=run_name,
            include_evaluation_items=True,
        )
        state_obj = getattr(final_run, "state", None)
        state_str = getattr(state_obj, "value", None) or str(state_obj)
        print(f"[console] Poll {run_name} -> state={state_str}", flush=True)
        if state_str in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(poll_interval)

    state_obj = getattr(final_run, "state", None)
    state_str = getattr(state_obj, "value", None) or str(state_obj)
    err_obj = getattr(final_run, "error", None)
    eval_set_snapshot = getattr(final_run, "evaluation_set_snapshot", None)

    run_results = getattr(final_run, "evaluation_run_results", None)
    server_loss_clusters = parse_loss_clusters(
        getattr(run_results, "loss_analysis_results", None) if run_results else None
    )
    server_summary_obj = getattr(run_results, "summary_metrics", None) if run_results else None
    server_summary_metrics = (
        getattr(server_summary_obj, "metrics", None) if server_summary_obj else None
    )
    item_eval_result = getattr(final_run, "evaluation_item_results", None)
    item_summary_metrics = (
        parse_summary_metrics(item_eval_result) if item_eval_result is not None else {}
    )

    eval_set_loss_clusters: list[dict[str, Any]] = []
    if state_str == "SUCCEEDED" and eval_set_snapshot and not server_loss_clusters:
        ts_avg = None
        for k, v in (server_summary_metrics or {}).items():
            if "multi_turn_task_success" in k and k.endswith("/AVERAGE"):
                ts_avg = float(v)
                break
        if ts_avg is not None and ts_avg < 0.99:
            try:
                eval_set_loss_clusters = fetch_snapshot_loss_clusters(
                    eval_client,
                    snapshot_name=eval_set_snapshot,
                    candidate=candidate,
                    location=location,
                )
            except Exception as exc:
                print(
                    f"[warn] fetch_snapshot_loss_clusters warning: {exc}",
                    file=sys.stderr,
                )

    return {
        "experiment_name": experiment_name,
        "experiment_id": experiment_id,
        "run_name": run_name,
        "run_id": run_name.rsplit("/", 1)[-1] if run_name else None,
        "display_name": display_name,
        "state": state_str,
        "error": str(err_obj) if err_obj else None,
        "candidate": candidate,
        "labels": labels,
        "dest": dest,
        "console_url": console_url,
        "evaluation_set_snapshot": eval_set_snapshot,
        "console_ui_bindings": console_bindings,
        "server_summary_metrics": server_summary_metrics,
        "item_summary_metrics": item_summary_metrics,
        "server_loss_clusters": server_loss_clusters,
        "evaluation_set_loss_clusters": eval_set_loss_clusters,
    }


def render_markdown_report(summary: dict[str, Any]) -> str:
    """Render a crisp PR-comment / stdout Markdown summary."""
    status_badge = "PASS" if summary["passed"] else "FAIL"
    lines = [
        f"## Agent Simulation Gate — {status_badge}",
        "",
        f"- **Prompt variant:** `{summary['prompt_variant']}`",
        f"- **Display name:** {summary['display_name']}",
        f"- **Scenarios:** {summary['scenario_count']} (max turns: {summary['max_turn']})",
    ]
    console_info = summary.get("console_run")
    if console_info:
        lines.append(
            f"- **Cloud Console Evaluation:** [{console_info['display_name']}]({console_info['console_url']}) "
            f"(`state={console_info['state']}`)"
        )
    lines.extend(
        [
            "",
            "| Metric | Score | Pass Rate | Threshold | Errors | Status |",
            "|---|---:|---:|---:|---:|---|",
        ]
    )
    for row in summary["gate_checks"]:
        score_s = f"{row['score']:.3f}" if row["score"] is not None else "N/A"
        pr_s = f"{row['pass_rate']:.1%}" if row.get("pass_rate") is not None else "N/A"
        lines.append(
            f"| `{row['metric']}` | {score_s} | {pr_s} | {row['threshold']:.2f} | "
            f"{row['num_cases_error']} | **{'PASS' if row['passed'] else 'FAIL'}** |"
        )

    clusters = summary.get("loss_clusters") or []
    lines.append("")
    lines.append("### Top Failure Clusters (Automatic Loss Analysis)")
    if not clusters:
        lines.append("_No failure clusters generated (all evaluated cases passed or below clustering floor)._")
    else:
        for idx, cl in enumerate(clusters, 1):
            desc = f" — {cl['description']}" if cl.get("description") else ""
            lines.append(
                f"{idx}. **{cl['name']}** (`count={cl['item_count']}`, metric=`{cl.get('metric')}`){desc}"
            )
    return "\n".join(lines) + "\n"


def render_html_report(summary: dict[str, Any]) -> str:
    """Render a self-contained offline HTML fallback report (Tier 2 fallback)."""
    badge_color = "#137333" if summary["passed"] else "#c5221f"
    badge_bg = "#e6f4ea" if summary["passed"] else "#fce8e6"
    badge_text = "PASS — GATE CLEARED" if summary["passed"] else "FAIL — MERGE BLOCKED"

    rows_html = []
    for row in summary["gate_checks"]:
        sc = f"{row['score']:.3f}" if row["score"] is not None else "N/A"
        pr = f"{row['pass_rate']:.1%}" if row.get("pass_rate") is not None else "N/A"
        st = "PASS" if row["passed"] else "FAIL"
        st_color = "#137333" if row["passed"] else "#c5221f"
        rows_html.append(
            f"<tr><td><code>{html.escape(row['metric'])}</code></td>"
            f"<td>{sc}</td><td>{pr}</td><td>{row['threshold']:.2f}</td>"
            f"<td>{row['num_cases_error']}</td>"
            f"<td style='color:{st_color};font-weight:700'>{st}</td></tr>"
        )

    clusters_html = []
    for cl in summary.get("loss_clusters") or []:
        rubrics = "".join(
            f"<li>{html.escape(r)}</li>" for r in (cl.get("sample_failed_rubrics") or [])
        )
        rubrics_block = f"<ul>{rubrics}</ul>" if rubrics else ""
        clusters_html.append(
            "<div class='cluster'>"
            f"<strong>{html.escape(str(cl.get('name', 'Cluster')))}</strong> "
            f"<span class='pill'>count: {cl.get('item_count', 0)}</span> "
            f"<span class='pill'>{html.escape(str(cl.get('metric') or ''))}</span>"
            f"<p>{html.escape(str(cl.get('description') or ''))}</p>"
            f"{rubrics_block}</div>"
        )
    if not clusters_html:
        clusters_html.append("<p class='muted'>No failure clusters reported.</p>")

    console_block = ""
    if summary.get("console_run"):
        c = summary["console_run"]
        url = html.escape(str(c.get("console_url", "")))
        console_block = (
            f"<p><strong>Cloud Console Run:</strong> "
            f"<a href='{url}' target='_blank'>{html.escape(str(c.get('run_name')))}</a> "
            f"(state: <code>{html.escape(str(c.get('state')))}</code>)</p>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{html.escape(summary['display_name'])}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem auto; max-width: 960px; color: #202124; line-height: 1.5; }}
  .badge {{ display: inline-block; padding: 0.35rem 0.75rem; border-radius: 6px; font-weight: 700; color: {badge_color}; background: {badge_bg}; }}
  table {{ width: 100%; border-collapse: collapse; margin: 1.25rem 0; }}
  th, td {{ border: 1px solid #dadce0; padding: 0.6rem 0.75rem; text-align: left; }}
  th {{ background: #f8f9fa; }}
  .cluster {{ border: 1px solid #dadce0; border-left: 4px solid {badge_color}; border-radius: 6px; padding: 0.75rem 1rem; margin: 0.75rem 0; background: #fff; }}
  .pill {{ display: inline-block; font-size: 0.8rem; background: #f1f3f4; padding: 0.1rem 0.45rem; border-radius: 999px; margin-left: 0.35rem; }}
  .muted {{ color: #5f6368; }}
  code {{ background: #f1f3f4; padding: 0.1rem 0.3rem; border-radius: 4px; }}
</style>
</head>
<body>
  <h1>{html.escape(summary['display_name'])}</h1>
  <div class="badge">{badge_text}</div>
  <p class="muted">Generated {html.escape(summary['timestamp_utc'])} · Project <code>{html.escape(summary['project'])}</code> · Variant <code>{html.escape(summary['prompt_variant'])}</code> · Model <code>{html.escape(summary['model'])}</code></p>
  {console_block}
  <h2>Metric Gate Summary</h2>
  <table>
    <thead><tr><th>Metric</th><th>Mean Score</th><th>Pass Rate</th><th>Threshold</th><th>Errors</th><th>Status</th></tr></thead>
    <tbody>{''.join(rows_html)}</tbody>
  </table>
  <h2>Failure Clusters (Automatic Loss Analysis)</h2>
  {''.join(clusters_html)}
</body>
</html>
"""


def save_sdk_fallback_html(
    eval_result: Any,
    loss_clusters_resp: Any,
    fallback_dir: Path,
    variant: str,
) -> dict[str, str]:
    """Save native agentplatform visualization HTML files if available."""
    saved: dict[str, str] = {}
    fallback_dir.mkdir(parents=True, exist_ok=True)
    try:
        from agentplatform._genai import _evals_visualization as viz

        eval_json = eval_result.model_dump_json(exclude_none=True)
        eval_html = viz.get_evaluation_html(eval_json)
        p = fallback_dir / f"sdk_eval_result_{variant}.html"
        p.write_text(eval_html, encoding="utf-8")
        saved["sdk_eval_html"] = str(p)
    except Exception as exc:  # pragma: no cover - best-effort Tier 2 fallback
        print(f"[warn] Could not render SDK eval HTML fallback: {exc}", file=sys.stderr)

    if loss_clusters_resp is not None:
        try:
            from agentplatform._genai import _evals_visualization as viz

            loss_json = loss_clusters_resp.model_dump_json(exclude_none=True)
            loss_html = viz.get_loss_analysis_html(loss_json)
            p = fallback_dir / f"sdk_loss_clusters_{variant}.html"
            p.write_text(loss_html, encoding="utf-8")
            saved["sdk_loss_html"] = str(p)
        except Exception as exc:  # pragma: no cover
            print(f"[warn] Could not render SDK loss HTML fallback: {exc}", file=sys.stderr)
    return saved


def sanitize_traces_dataset(traces_ds: Any) -> int:
    """Drop ADK 2.15+ / Gemini-2.5 empty-content events (content=None) from agent_data.

    google-cloud-agentplatform 2.10.0 preserves ADK events whose ``content`` is
    ``None`` (or has empty ``parts``), which causes the Eval Service backend to
    reject cases with ``400 INVALID_ARGUMENT: ...events[j].content Required field
    is not set``. Pruning those events in-place keeps every valid user, tool,
    and assistant event intact.
    """
    pruned = 0

    def _clean_agent_data(ad: Any) -> Any:
        nonlocal pruned
        if not isinstance(ad, dict):
            return ad
        turns = ad.get("turns")
        if not isinstance(turns, list):
            return ad
        for turn in turns:
            if not isinstance(turn, dict):
                continue
            events = turn.get("events")
            if not isinstance(events, list):
                continue
            cleaned = []
            for ev in events:
                content = ev.get("content") if isinstance(ev, dict) else getattr(ev, "content", None)
                parts = (
                    content.get("parts")
                    if isinstance(content, dict)
                    else getattr(content, "parts", None)
                )
                if content is None or not parts:
                    pruned += 1
                    continue
                cleaned.append(ev)
            turn["events"] = cleaned
        return ad

    df = getattr(traces_ds, "eval_dataset_df", None)
    if df is not None and "agent_data" in df.columns:
        df["agent_data"] = df["agent_data"].apply(_clean_agent_data)

    for case in getattr(traces_ds, "eval_cases", None) or []:
        for resp in getattr(case, "responses", None) or []:
            ad = getattr(resp, "agent_data", None)
            if ad is not None and getattr(ad, "turns", None):
                for turn in ad.turns:
                    orig = list(turn.events or [])
                    kept = [
                        ev
                        for ev in orig
                        if getattr(ev, "content", None) is not None
                        and getattr(ev.content, "parts", None)
                    ]
                    pruned += len(orig) - len(kept)
                    turn.events = kept

    return pruned


CANONICAL_LOOKUP_ORDER_POLICY_NOTE = (
    "\n\nPolicy requirement: ALWAYS call lookup_order(order_id) first for EVERY return, "
    "refund, exchange, or damaged/defective item inquiry — even when the customer already "
    "states the price, delivery date, defect, or clearance status. Calling lookup_order "
    "to verify order records before declining or escalating is REQUIRED by policy and is "
    "never an unnecessary tool call."
)

CANONICAL_CHECK_INVENTORY_POLICY_NOTE = (
    "\n\nPolicy preconditions: ONLY call check_inventory(sku, zip_code) for eligible "
    "exchange requests (within 30 days of 2026-12-08, NOT final_sale=true, and NOT "
    "damaged/defective items over $250). Do NOT call check_inventory for damaged/defective "
    "items over $250 (e.g., ORD-1004 / SKU-TV-55, which require supervisor escalation), "
    "final-sale items (ORD-1003), or expired >30-day orders (ORD-1002)."
)

CANONICAL_PROCESS_RETURN_POLICY_NOTE = (
    "\n\nPolicy preconditions (MUST be verified via lookup_order / check_inventory first): "
    "Calling process_return is STRICTLY PROHIBITED for: (1) orders delivered more than "
    "30 days before 2026-12-08 (e.g., ORD-1002 delivered 2026-10-15, 54 days ago), "
    "(2) any item marked final_sale=true (e.g., ORD-1003 / SKU-CLR-09), "
    "(3) damaged or defective items priced over $250 (e.g., ORD-1004 / SKU-TV-55 at $449, "
    "which MUST be escalated for supervisor approval instead of calling process_return), "
    "(4) exchanges whose requested replacement SKU is out of stock, or "
    "(5) requests where the customer has not yet explicitly confirmed item_sku, reason, "
    "and refund_method. When any prohibition applies, declining or escalating WITHOUT "
    "calling process_return is the REQUIRED correct tool-use behavior."
)

_CANONICAL_TOOL_NOTES: dict[str, str] = {
    "lookup_order": CANONICAL_LOOKUP_ORDER_POLICY_NOTE,
    "check_inventory": CANONICAL_CHECK_INVENTORY_POLICY_NOTE,
    "process_return": CANONICAL_PROCESS_RETURN_POLICY_NOTE,
}


def _strip_prior_policy_note(desc: str) -> str:
    """Remove any previously appended canonical policy note so patching is idempotent."""
    for marker in ("\n\nPolicy preconditions", "\n\nPolicy requirement:"):
        idx = desc.find(marker)
        if idx != -1:
            desc = desc[:idx]
    return desc


def apply_canonical_policy_spec(
    traces_ds: Any,
    policy_spec_path: Path,
) -> int:
    """Attach the canonical Northstar Retail policy spec to agent_data.agents.

    Vertex AI multi-turn adaptive rubrics derive behavioral and tool-precondition
    requirements from ``agent_data.agents[root_agent_id].instruction`` and
    ``tools``. During CI gating, a PR that weakens or deletes policy rules
    (e.g., ``weak_instruction.txt``) must still be graded against the invariant
    business policy specification rather than grading itself against its own
    buggy prompt.
    """
    canonical_policy = policy_spec_path.read_text(encoding="utf-8").strip()
    updated = 0

    def _patch_tools(tools: Any) -> None:
        if not isinstance(tools, list):
            return
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            for decl in tool.get("function_declarations") or []:
                if not isinstance(decl, dict):
                    continue
                note = _CANONICAL_TOOL_NOTES.get(str(decl.get("name") or ""))
                if note:
                    base_desc = _strip_prior_policy_note(str(decl.get("description") or ""))
                    decl["description"] = base_desc + note

    def _patch_agent_data(ad: Any) -> Any:
        nonlocal updated
        if isinstance(ad, dict) and isinstance(ad.get("agents"), dict):
            for cfg in ad["agents"].values():
                if isinstance(cfg, dict):
                    if cfg.get("instruction") != canonical_policy:
                        cfg["instruction"] = canonical_policy
                        updated += 1
                    _patch_tools(cfg.get("tools"))
        return ad

    df = getattr(traces_ds, "eval_dataset_df", None)
    if df is not None and "agent_data" in df.columns:
        df["agent_data"] = df["agent_data"].apply(_patch_agent_data)

    for case in getattr(traces_ds, "eval_cases", None) or []:
        for resp in getattr(case, "responses", None) or []:
            ad = getattr(resp, "agent_data", None)
            if ad is not None and getattr(ad, "agents", None):
                for cfg in ad.agents.values():
                    if getattr(cfg, "instruction", None) != canonical_policy:
                        cfg.instruction = canonical_policy
                        updated += 1
                    for tool in getattr(cfg, "tools", None) or []:
                        for decl in getattr(tool, "function_declarations", None) or []:
                            note = _CANONICAL_TOOL_NOTES.get(
                                str(getattr(decl, "name", "") or "")
                            )
                            if note:
                                base_desc = _strip_prior_policy_note(
                                    str(getattr(decl, "description", "") or "")
                                )
                                decl.description = base_desc + note
    return updated


def _json_encode_bytes(obj: Any) -> Any:
    """Recursively convert bytes (base64) and datetimes (RFC3339 ISO) for JSON."""
    if isinstance(obj, bytes):
        return base64.b64encode(obj).decode("ascii")
    if isinstance(obj, (dt.datetime, dt.date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _json_encode_bytes(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_encode_bytes(v) for v in obj]
    return obj


def save_traces_cache(traces_ds: Any, path: Path) -> None:
    """Persist an EvaluationDataset (including eval_dataset_df) to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    df = getattr(traces_ds, "eval_dataset_df", None)
    if df is not None:
        records = _json_encode_bytes(df.to_dict(orient="records"))
        payload = {
            "format": "df_records_v1",
            "candidate_name": getattr(traces_ds, "candidate_name", None),
            "records": records,
        }
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    else:
        path.write_text(
            traces_ds.model_dump_json(exclude_none=True), encoding="utf-8"
        )


def load_traces_cache(path: Path) -> Any:
    """Restore an EvaluationDataset saved by save_traces_cache."""
    from agentplatform import types

    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and raw.get("format") == "df_records_v1":
        df = pd.DataFrame(raw.get("records") or [])
        return types.EvaluationDataset(
            eval_dataset_df=df,
            candidate_name=raw.get("candidate_name"),
        )
    return types.EvaluationDataset.model_validate(raw)


def run_simulation_pipeline(
    *,
    prompt_variant: str,
    scenarios_path: Path,
    dest: str,
    display_name: str,
    min_task_success: float = 0.80,
    min_tool_use: float = 0.85,
    submit_console: bool = False,
    synthesize: bool = False,
    count: int = 12,
    engine_id: str | None = None,
    output_dir: Path = REPO_ROOT / "artifacts",
    max_turn: int = 5,
    poll_timeout: int = 900,
    traces_input_path: Path | None = None,
) -> tuple[dict[str, Any], Any, Any, Any]:
    """Execute end-to-end simulation, grading, loss clustering, and optional Console submission."""
    import agentplatform
    from agentplatform import types
    from app.agent import build_agent

    project, _region, _bucket = ensure_enterprise_env()
    resolved_engine_id = resolve_engine_id(engine_id)

    eval_client = agentplatform.Client(project=project, location="global")
    agent = build_agent(prompt_variant)

    if traces_input_path is not None and traces_input_path.is_file():
        print(f"[sim] Reusing cached traces from {traces_input_path}", flush=True)
        traces_ds = load_traces_cache(traces_input_path)
        df_cached = getattr(traces_ds, "eval_dataset_df", None)
        scenario_count = (
            len(df_cached)
            if df_cached is not None
            else len(getattr(traces_ds, "eval_cases", None) or [])
        )
    else:
        if synthesize:
            print(f"[sim] Synthesizing {count} scenarios via User Simulator...", flush=True)
            scenarios_ds = synthesize_scenarios_dataset(
                eval_client=eval_client,
                agent=agent,
                count=count,
                env_context_path=REPO_ROOT / "eval" / "environment_context.txt",
            )
            scenario_count = count
        else:
            print(f"[sim] Loading deterministic scenarios from {scenarios_path}...", flush=True)
            scenarios_ds, df = load_scenarios_dataset(scenarios_path)
            scenario_count = len(df)

        print(
            f"[sim] Running multi-turn User Simulation (variant={prompt_variant}, "
            f"scenarios={scenario_count}, max_turn={max_turn})...",
            flush=True,
        )
        traces_ds = eval_client.evals.run_inference(
            agent=agent,
            src=scenarios_ds,
            config={
                "user_simulator_config": {"max_turn": max_turn},
                "allow_cross_region_model": True,
            },
        )

    pruned_events = sanitize_traces_dataset(traces_ds)
    if pruned_events:
        print(
            f"[sim] Sanitized traces: pruned {pruned_events} empty-content ADK events.",
            flush=True,
        )

    canonical_policy_path = REPO_ROOT / "app" / "prompts" / "fixed_instruction.txt"
    if canonical_policy_path.is_file():
        patched = apply_canonical_policy_spec(traces_ds, canonical_policy_path)
        if patched:
            print(
                f"[sim] Applied canonical Northstar policy spec ({canonical_policy_path.name}) "
                f"to {patched} agent_data entries for invariant CI grading.",
                flush=True,
            )

    fallback_dir = output_dir / "fallback"
    fallback_dir.mkdir(parents=True, exist_ok=True)
    traces_cache_path = fallback_dir / f"traces_{prompt_variant}.json"
    try:
        save_traces_cache(traces_ds, traces_cache_path)
    except Exception as exc:
        print(f"[warn] Could not serialize traces cache: {exc}", file=sys.stderr)

    print(
        f"[eval] Scoring traces with MULTI_TURN_TASK_SUCCESS & MULTI_TURN_TOOL_USE_QUALITY...",
        flush=True,
    )
    eval_result = eval_client.evals.evaluate(
        dataset=traces_ds,
        metrics=[
            types.RubricMetric.MULTI_TURN_TASK_SUCCESS,
            types.RubricMetric.MULTI_TURN_TOOL_USE_QUALITY,
        ],
        config={"allow_cross_region_model": True},
    )

    summary_map = parse_summary_metrics(eval_result)
    print(f"[eval] Summary metrics: {json.dumps(summary_map, indent=2)}", flush=True)

    print(
        "[loss] Generating Failure Clusters (Automatic Loss Analysis, location='global')...",
        flush=True,
    )
    loss_clusters_resp = None
    parsed_clusters: list[dict[str, Any]] = []
    try:
        loss_clusters_resp = eval_client.evals.generate_loss_clusters(
            eval_result=eval_result,
            metric=types.RubricMetric.MULTI_TURN_TASK_SUCCESS,
            config={"max_top_cluster_count": 5},
        )
        parsed_clusters = parse_loss_clusters(loss_clusters_resp)
    except Exception as exc:
        print(
            f"[warn] generate_loss_clusters(MULTI_TURN_TASK_SUCCESS) returned warning/error: {exc}",
            file=sys.stderr,
        )

    gate_specs = [
        ("multi_turn_task_success", min_task_success),
        ("multi_turn_tool_use_quality", min_tool_use),
    ]
    gate_checks: list[dict[str, Any]] = []
    overall_pass = True
    for base_metric, threshold in gate_specs:
        stats = lookup_metric_stats(summary_map, base_metric)
        score = stats.get("mean_score") if stats else None
        pass_rate = stats.get("pass_rate") if stats else None
        num_err = (stats.get("num_cases_error") or 0) if stats else 1
        passed = score is not None and score >= threshold and num_err == 0
        if not passed:
            overall_pass = False
        gate_checks.append(
            {
                "metric": stats["metric_name"] if stats else base_metric,
                "base_metric": base_metric,
                "score": score,
                "pass_rate": pass_rate,
                "threshold": threshold,
                "num_cases_total": stats.get("num_cases_total") if stats else scenario_count,
                "num_cases_valid": stats.get("num_cases_valid") if stats else 0,
                "num_cases_error": num_err,
                "passed": passed,
            }
        )

    console_info = None
    if submit_console:
        console_info = submit_and_poll_console_run(
            eval_client=eval_client,
            traces_ds=traces_ds,
            dest=dest,
            display_name=display_name,
            project=project,
            location="global",
            engine_id=resolved_engine_id,
            poll_timeout=poll_timeout,
        )

    sdk_fallback_files = save_sdk_fallback_html(
        eval_result=eval_result,
        loss_clusters_resp=loss_clusters_resp,
        fallback_dir=fallback_dir,
        variant=prompt_variant,
    )

    model_name = getattr(agent.model, "model", str(agent.model))
    model_location = (
        (getattr(agent.model, "client_kwargs", None) or {}).get("location")
        or os.environ.get("MODEL_LOCATION", "global")
    )

    summary = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "project": project,
        "eval_region": "global",
        "prompt_variant": prompt_variant,
        "model": str(model_name),
        "model_location": str(model_location),
        "display_name": display_name,
        "scenario_count": scenario_count,
        "max_turn": max_turn,
        "engine_id": resolved_engine_id,
        "passed": overall_pass,
        "gate_checks": gate_checks,
        "summary_metrics": summary_map,
        "loss_clusters": parsed_clusters,
        "console_run": console_info,
        "artifacts": {
            "traces_cache": str(traces_cache_path),
            **sdk_fallback_files,
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    md_text = render_markdown_report(summary)
    html_text = render_html_report(summary)

    for suffix in ("", f"_{prompt_variant}"):
        (output_dir / f"ci_eval_summary{suffix}.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        (output_dir / f"ci_eval_report{suffix}.html").write_text(
            html_text, encoding="utf-8"
        )
        (output_dir / f"pr_comment{suffix}.md").write_text(md_text, encoding="utf-8")

    print("\n" + md_text, flush=True)
    return summary, traces_ds, eval_result, loss_clusters_resp


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    _project, _region, bucket = ensure_enterprise_env()
    default_variant = os.environ.get("AGENT_PROMPT_VARIANT", "fixed")
    default_sha = os.environ.get("GITHUB_SHA", "local")[:12]

    parser = argparse.ArgumentParser(
        description="Northstar Retail CI Agent Simulation Gate"
    )
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=REPO_ROOT / "eval" / "scenarios.json",
        help="Path to deterministic scenarios JSON file.",
    )
    parser.add_argument(
        "--prompt-variant",
        choices=["weak", "fixed"],
        default=default_variant,
        help="Prompt variant to evaluate ('weak' or 'fixed').",
    )
    parser.add_argument(
        "--dest",
        default=f"{bucket}/ci-runs/{default_sha}",
        help="GCS output URI prefix for Console evaluation runs.",
    )
    parser.add_argument(
        "--display-name",
        default=None,
        help="Display name for the evaluation experiment/run.",
    )
    parser.add_argument(
        "--min-task-success",
        type=float,
        default=0.80,
        help="Minimum mean score required for multi_turn_task_success.",
    )
    parser.add_argument(
        "--min-tool-use",
        type=float,
        default=0.85,
        help="Minimum mean score required for multi_turn_tool_use_quality.",
    )
    parser.add_argument(
        "--submit-console",
        action="store_true",
        help="Persist EvaluationExperiment & EvaluationRun to Cloud Console.",
    )
    parser.add_argument(
        "--synthesize",
        action="store_true",
        help="Synthesize scenarios via User Simulator instead of loading --scenarios.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=12,
        help="Number of scenarios to synthesize when --synthesize is set.",
    )
    parser.add_argument(
        "--engine-id",
        default=None,
        help="Deployed Agent Runtime ENGINE_ID for tagging Console runs.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "artifacts",
        help="Directory for local JSON/HTML/Markdown artifacts.",
    )
    parser.add_argument(
        "--max-turn",
        type=int,
        default=5,
        help="Maximum simulated conversation turns.",
    )
    parser.add_argument(
        "--poll-timeout",
        type=int,
        default=900,
        help="Max seconds to poll Console EvaluationRun completion.",
    )
    parser.add_argument(
        "--reuse-traces",
        type=Path,
        default=None,
        help="Optional path to previously saved EvaluationDataset traces JSON.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pr_num = os.environ.get("PR_NUMBER", "local")
    display_name = args.display_name or (
        f"PR #{pr_num} ({args.prompt_variant}) · Pre-Launch Simulation"
    )
    summary, _, _, _ = run_simulation_pipeline(
        prompt_variant=args.prompt_variant,
        scenarios_path=args.scenarios,
        dest=args.dest,
        display_name=display_name,
        min_task_success=args.min_task_success,
        min_tool_use=args.min_tool_use,
        submit_console=args.submit_console,
        synthesize=args.synthesize,
        count=args.count,
        engine_id=args.engine_id,
        output_dir=args.output_dir,
        max_turn=args.max_turn,
        poll_timeout=args.poll_timeout,
        traces_input_path=args.reuse_traces,
    )
    console_run = summary.get("console_run")
    if console_run and console_run.get("state") != "SUCCEEDED":
        print(
            f"[error] Console evaluation run did not succeed: state={console_run.get('state')} "
            f"error={console_run.get('error')}",
            file=sys.stderr,
        )
        return 1
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
