#!/usr/bin/env python3
"""Automated pre-flight verification gate for the Northstar Retail AgentOps demo.

Independently asserts Section 6.3 acceptance checks (#1-#10, plus optional #11
for GitHub PRs) from ``05 — Argolis Demo Build Plan (plan.md)``.

Usage:
    uv run python scripts/verify_demo_ready.py
    uv run python scripts/verify_demo_ready.py --only 1,5,6
    uv run python scripts/verify_demo_ready.py --run-fresh-sim
    uv run python scripts/verify_demo_ready.py --json-out /tmp/verify_report.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import google.auth
import requests
from google.auth.transport.requests import Request as GoogleAuthRequest

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = REPO_ROOT.parent / ".env.demo"

MANDATORY_TELEMETRY_ENV = {
    "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": "true",
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "EVENT_ONLY",
    "ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS": "false",
}

ONLINE_SCORE_METRIC_TYPE = "aiplatform.googleapis.com/online_evaluator/scores"


@dataclass
class CheckResult:
    """Outcome of a single Section 6.3 acceptance assertion."""

    number: int
    name: str
    status: str  # "PASS", "FAIL", "SKIP"
    summary: str
    details: dict[str, Any] = field(default_factory=dict)
    duration_sec: float = 0.0


# ---------------------------------------------------------------------------
# Environment & Auth helpers
# ---------------------------------------------------------------------------


def load_env_file(env_path: Path) -> dict[str, str]:
    """Parse ``export KEY="VALUE"`` or ``KEY=VALUE`` entries from a dotenv file."""
    loaded: dict[str, str] = {}
    if not env_path.is_file():
        return loaded

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        # Strip inline comments if value is unquoted
        if val and val[0] not in ("'", '"') and " #" in val:
            val = val.split(" #", 1)[0].strip()
        try:
            parts = shlex.split(val)
            parsed_val = parts[0] if len(parts) == 1 else val.strip("\"'")
        except ValueError:
            parsed_val = val.strip("\"'")
        loaded[key] = parsed_val
        os.environ.setdefault(key, parsed_val)
    return loaded


def get_access_token() -> str:
    """Acquire an ADC OAuth2 bearer token for GCP REST API calls."""
    creds, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    creds.refresh(GoogleAuthRequest())
    if not creds.token:
        raise RuntimeError("Failed to refresh ADC access token.")
    return str(creds.token)


def extract_engine_id(runtime_name: str | None, fallback: str | None = None) -> str:
    """Extract numeric reasoningEngine ID from full resource name."""
    if runtime_name:
        match = re.search(r"reasoningEngines/([^/\s]+)", runtime_name)
        if match:
            return match.group(1)
    return (fallback or "").strip()


def run_subprocess(
    cmd: list[str],
    cwd: Path = REPO_ROOT,
    timeout: int = 900,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess capturing stdout and stderr."""
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


# ---------------------------------------------------------------------------
# Artifact & Metric Parsing helpers
# ---------------------------------------------------------------------------


def _normalize_metric_score(data: dict[str, Any], candidates: tuple[str, ...]) -> float | None:
    """Search nested dicts for a numeric metric score matching candidate keys."""
    if not isinstance(data, dict):
        return None

    # Direct match at current level
    for key, val in data.items():
        lk = str(key).lower()
        for cand in candidates:
            if lk == cand or cand in lk:
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    return float(val)
                if isinstance(val, dict):
                    for subkey in ("mean_score", "mean", "score", "value", "average"):
                        subval = val.get(subkey)
                        if isinstance(subval, (int, float)) and not isinstance(subval, bool):
                            return float(subval)

    # Check common containers
    for container_key in (
        "metrics",
        "scores",
        "summary_metrics",
        "metric_scores",
        "summary",
        "results",
    ):
        sub = data.get(container_key)
        if isinstance(sub, dict):
            found = _normalize_metric_score(sub, candidates)
            if found is not None:
                return found
    return None


def _extract_clusters(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract failure/loss clusters from a simulation JSON payload."""
    if not isinstance(data, dict):
        return []

    raw_clusters: list[Any] = []
    for key in (
        "failure_clusters",
        "loss_clusters",
        "clusters",
        "top_clusters",
    ):
        val = data.get(key)
        if isinstance(val, list) and val:
            raw_clusters.extend(val)
        elif isinstance(val, dict):
            # e.g., {"multi_turn_task_success_v1": [...]}
            for subval in val.values():
                if isinstance(subval, list):
                    raw_clusters.extend(subval)
                elif isinstance(subval, dict) and isinstance(subval.get("clusters"), list):
                    raw_clusters.extend(subval["clusters"])

    # Also inspect loss_analysis_results list if present
    lar = data.get("loss_analysis_results")
    if isinstance(lar, list):
        for entry in lar:
            if isinstance(entry, dict) and isinstance(entry.get("clusters"), list):
                raw_clusters.extend(entry["clusters"])

    normalized: list[dict[str, Any]] = []
    for item in raw_clusters:
        if isinstance(item, str) and item.strip():
            normalized.append({"title": item.strip()})
        elif isinstance(item, dict):
            title = (
                item.get("title")
                or item.get("name")
                or item.get("cluster_name")
                or item.get("taxonomy_name")
                or item.get("label")
                or (
                    item.get("taxonomy_entry", {}).get("name")
                    if isinstance(item.get("taxonomy_entry"), dict)
                    else None
                )
                or (
                    item.get("taxonomy_entry", {}).get("title")
                    if isinstance(item.get("taxonomy_entry"), dict)
                    else None
                )
                or item.get("cluster_id")
                or json.dumps(item)[:120]
            )
            normalized.append(
                {
                    "title": str(title),
                    "item_count": item.get("item_count") or item.get("count"),
                }
            )
    return normalized


def _load_json_if_exists(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _find_variant_artifact(variant: str, prepop_path: Path) -> tuple[str | None, dict[str, Any] | None]:
    """Locate a local simulation summary JSON for ``weak`` or ``fixed``."""
    artifacts_dir = REPO_ROOT / "artifacts"
    alias = "fail" if variant == "weak" else "pass"

    candidate_paths = [
        artifacts_dir / f"ci_eval_summary_{variant}.json",
        artifacts_dir / f"ci_eval_{variant}_summary.json",
        artifacts_dir / f"{variant}_summary.json",
        artifacts_dir / f"simulation_{variant}.json",
        artifacts_dir / "ci_eval_summary.json",
    ]
    for path in candidate_paths:
        data = _load_json_if_exists(path)
        if not isinstance(data, dict):
            continue
        file_variant = str(data.get("prompt_variant") or data.get("variant") or "").lower()
        if path.name == "ci_eval_summary.json" and file_variant and file_variant != variant:
            continue
        if file_variant == variant or variant in path.name:
            return str(path), data

    # Fallback: check prepop_simulation_results.json
    prepop = _load_json_if_exists(prepop_path)
    if isinstance(prepop, dict):
        # Shape A: {"weak": {...}, "fixed": {...}} or {"fail": {...}, "pass": {...}}
        for k in (variant, alias):
            if isinstance(prepop.get(k), dict):
                return f"{prepop_path}#{k}", prepop[k]
        # Shape B: {"runs": {"weak": {...}, ...}} or {"runs": [{...}, ...]}
        runs = prepop.get("runs")
        if isinstance(runs, dict):
            for k in (variant, alias):
                if isinstance(runs.get(k), dict):
                    return f"{prepop_path}#runs.{k}", runs[k]
        elif isinstance(runs, list):
            for idx, entry in enumerate(runs):
                if not isinstance(entry, dict):
                    continue
                ev = str(entry.get("prompt_variant") or entry.get("variant") or "").lower()
                dn = str(entry.get("display_name") or "").lower()
                if ev == variant or (variant == "weak" and "fail" in dn) or (variant == "fixed" and "pass" in dn):
                    return f"{prepop_path}#runs[{idx}]", entry

    return None, None


# ---------------------------------------------------------------------------
# Individual Assertions (#1 - #11)
# ---------------------------------------------------------------------------


def check_1_unit_tests() -> CheckResult:
    """#1: uv run pytest tests/test_tools.py passes."""
    t0 = time.monotonic()
    cmd = ["uv", "run", "pytest", "tests/test_tools.py", "-v"]
    proc = run_subprocess(cmd, timeout=180)
    elapsed = round(time.monotonic() - t0, 2)

    combined = (proc.stdout + "\n" + proc.stderr).strip()
    summary_line = ""
    for line in reversed(combined.splitlines()):
        if "passed" in line or "failed" in line or "error" in line:
            summary_line = line.strip()
            break

    passed = proc.returncode == 0
    return CheckResult(
        number=1,
        name="Unit tests pass (tests/test_tools.py)",
        status="PASS" if passed else "FAIL",
        summary=summary_line or f"pytest exited {proc.returncode}",
        details={
            "command": " ".join(cmd),
            "exit_code": proc.returncode,
            "tail": combined.splitlines()[-10:],
        },
        duration_sec=elapsed,
    )


def _check_ci_simulation(
    number: int,
    variant: str,
    expect_pass: bool,
    run_fresh: bool,
    prepop_path: Path,
    expected_model: str | None = None,
) -> CheckResult:
    """#2 (weak FAIL) and #3 (fixed PASS) CI Simulation Gate checks."""
    t0 = time.monotonic()
    name = (
        "CI gate PASSES on fixed prompt"
        if expect_pass
        else "CI gate FAILS on weak prompt"
    )
    script_path = REPO_ROOT / "scripts" / "run_ci_simulation.py"

    source = ""
    exit_code: int | None = None
    data: dict[str, Any] | None = None
    stdout_tail: list[str] = []

    if run_fresh:
        if not script_path.is_file():
            return CheckResult(
                number=number,
                name=name,
                status="FAIL",
                summary=f"Missing {script_path}",
                duration_sec=round(time.monotonic() - t0, 2),
            )
        cmd = [
            "uv",
            "run",
            "python",
            "scripts/run_ci_simulation.py",
            "--prompt-variant",
            variant,
            "--min-task-success",
            "0.80",
            "--min-tool-use",
            "0.85",
        ]
        proc = run_subprocess(cmd, timeout=900)
        exit_code = proc.returncode
        source = f"fresh run: {' '.join(cmd)}"
        stdout_tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-15:]
        _, data = _find_variant_artifact(variant, prepop_path)
    else:
        found_source, data = _find_variant_artifact(variant, prepop_path)
        source = found_source or "no artifact found"
        if isinstance(data, dict):
            if "exit_code" in data and data["exit_code"] is not None:
                exit_code = int(data["exit_code"])
            elif "gate_exit_code" in data and data["gate_exit_code"] is not None:
                exit_code = int(data["gate_exit_code"])
            elif "gate_passed" in data:
                exit_code = 0 if data["gate_passed"] else 1
            elif "passed" in data:
                exit_code = 0 if data["passed"] else 1

    if data is None:
        return CheckResult(
            number=number,
            name=name,
            status="FAIL",
            summary=f"No simulation summary artifact found for variant={variant!r} (pass --run-fresh-sim to execute)",
            details={"source": source, "stdout_tail": stdout_tail},
            duration_sec=round(time.monotonic() - t0, 2),
        )

    task_success = _normalize_metric_score(
        data,
        ("multi_turn_task_success_v1", "multi_turn_task_success", "task_success"),
    )
    tool_use = _normalize_metric_score(
        data,
        ("multi_turn_tool_use_quality_v1", "multi_turn_tool_use_quality", "tool_use_quality", "tool_use"),
    )
    clusters = _extract_clusters(data)
    cluster_titles = [c["title"] for c in clusters if c.get("title")]

    # Infer effective gate decision if exit_code wasn't explicitly stored in artifact
    if exit_code is None and task_success is not None and tool_use is not None:
        exit_code = 0 if (task_success >= 0.80 and tool_use >= 0.85) else 1

    failures: list[str] = []
    if not expect_pass:
        # Assertion #2: weak FAIL
        if exit_code != 1:
            failures.append(f"expected exit_code=1, got {exit_code}")
        if task_success is None:
            failures.append("missing multi_turn_task_success score")
        elif task_success >= 0.65:
            failures.append(f"task_success={task_success:.3f} not < 0.65")
        if len(cluster_titles) < 2:
            failures.append(f"expected >=2 non-empty Failure Clusters, got {len(cluster_titles)}")
    else:
        # Assertion #3: fixed PASS
        if exit_code != 0:
            failures.append(f"expected exit_code=0, got {exit_code}")
        if task_success is None:
            failures.append("missing multi_turn_task_success score")
        elif task_success < 0.80:
            failures.append(f"task_success={task_success:.3f} < 0.80")
        if tool_use is None:
            failures.append("missing multi_turn_tool_use_quality score")
        elif tool_use < 0.85:
            failures.append(f"tool_use={tool_use:.3f} < 0.85")

    if expected_model:
        art_model = str(data.get("model") or "")
        if art_model and expected_model not in art_model:
            failures.append(f"artifact model={art_model!r} does not match expected {expected_model!r}")

    ok = not failures
    ts_str = f"{task_success:.3f}" if task_success is not None else "N/A"
    tu_str = f"{tool_use:.3f}" if tool_use is not None else "N/A"
    summary = (
        f"exit={exit_code}, model={data.get('model') or 'N/A'}, task_success={ts_str}, tool_use={tu_str}, "
        f"clusters={len(cluster_titles)}"
    )
    if failures:
        summary += " | " + "; ".join(failures)

    return CheckResult(
        number=number,
        name=name,
        status="PASS" if ok else "FAIL",
        summary=summary,
        details={
            "source": source,
            "exit_code": exit_code,
            "multi_turn_task_success": task_success,
            "multi_turn_tool_use_quality": tool_use,
            "cluster_count": len(cluster_titles),
            "clusters": cluster_titles[:10],
            "failures": failures,
            "stdout_tail": stdout_tail,
        },
        duration_sec=round(time.monotonic() - t0, 2),
    )


def _discover_console_run_names(
    eval_client: Any,
    prepop_path: Path,
    fail_override: str | None,
    pass_override: str | None,
) -> tuple[str | None, str | None, dict[str, Any]]:
    """Resolve Console EvaluationRun resource names for FAIL and PASS runs."""
    fail_name = fail_override or os.environ.get("PREPOP_FAIL_RUN_NAME")
    pass_name = pass_override or os.environ.get("PREPOP_PASS_RUN_NAME")
    meta: dict[str, Any] = {}

    prepop = _load_json_if_exists(prepop_path)
    if isinstance(prepop, dict):
        meta["prepop_file"] = str(prepop_path)

        def _extract_run_name(entry: Any) -> str | None:
            if isinstance(entry, str) and "evaluationRuns/" in entry:
                return entry
            if isinstance(entry, dict):
                for k in ("evaluation_run_name", "run_name", "name", "resource_name"):
                    v = entry.get(k)
                    if isinstance(v, str) and "evaluationRuns/" in v:
                        return v
            return None

        if not fail_name:
            fail_name = (
                _extract_run_name(prepop.get("fail"))
                or _extract_run_name(prepop.get("weak"))
                or _extract_run_name(prepop.get("fail_run_name"))
                or _extract_run_name(prepop.get("weak_run_name"))
            )
        if not pass_name:
            pass_name = (
                _extract_run_name(prepop.get("pass"))
                or _extract_run_name(prepop.get("fixed"))
                or _extract_run_name(prepop.get("pass_run_name"))
                or _extract_run_name(prepop.get("fixed_run_name"))
            )

        runs = prepop.get("runs")
        if isinstance(runs, dict):
            fail_name = fail_name or _extract_run_name(runs.get("weak")) or _extract_run_name(runs.get("fail"))
            pass_name = pass_name or _extract_run_name(runs.get("fixed")) or _extract_run_name(runs.get("pass"))
        elif isinstance(runs, list):
            for entry in runs:
                if not isinstance(entry, dict):
                    continue
                v = str(entry.get("prompt_variant") or entry.get("variant") or "").lower()
                dn = str(entry.get("display_name") or "").lower()
                rn = _extract_run_name(entry)
                if not rn:
                    continue
                if not fail_name and (v == "weak" or "fail" in dn or "pr #1" in dn):
                    fail_name = rn
                if not pass_name and (v == "fixed" or "pass" in dn or "pr #2" in dn):
                    pass_name = rn

    # Fallback: query list_evaluation_experiments if either is still missing
    if not fail_name or not pass_name:
        try:
            exps_resp = eval_client.evals.list_evaluation_experiments()
            exps = list(getattr(exps_resp, "evaluation_experiments", None) or [])
            meta["discovered_experiments_count"] = len(exps)
            for exp in exps:
                dn = str(getattr(exp, "display_name", "") or "").lower()
                exp_runs = getattr(exp, "evaluation_runs", None) or []
                if not exp_runs:
                    continue
                first_run = exp_runs[0]
                rn = first_run if isinstance(first_run, str) else getattr(first_run, "name", None)
                if not rn:
                    continue
                if not fail_name and ("pr #1" in dn or ("fail" in dn and "weak" in dn)):
                    fail_name = rn
                if not pass_name and ("pr #2" in dn or ("pass" in dn and "fixed" in dn)):
                    pass_name = rn
        except Exception as exc:
            meta["experiment_discovery_error"] = str(exc)

    return fail_name, pass_name, meta


def _parse_sdk_loss_results(loss_results: Any) -> list[dict[str, Any]]:
    """Extract normalized clusters from SDK LossAnalysisResult list or response."""
    if loss_results is None:
        return []
    entries = (
        loss_results
        if isinstance(loss_results, list)
        else (getattr(loss_results, "results", None) or [])
    )
    clusters_found: list[dict[str, Any]] = []
    for lar in entries:
        cfg = getattr(lar, "config", None)
        metric_name = getattr(cfg, "metric", None) if cfg else None
        for cl in getattr(lar, "clusters", None) or []:
            tax = getattr(cl, "taxonomy_entry", None)
            l1 = getattr(tax, "l1_category", None) if tax else None
            l2 = getattr(tax, "l2_category", None) if tax else None
            title = (
                " / ".join(p for p in (l1, l2) if p)
                or getattr(tax, "name", None)
                or getattr(tax, "title", None)
                or getattr(tax, "display_name", None)
                or getattr(cl, "cluster_id", None)
                or str(tax or cl)
            )
            clusters_found.append(
                {
                    "metric": str(metric_name or ""),
                    "cluster_id": getattr(cl, "cluster_id", None),
                    "title": str(title),
                    "item_count": getattr(cl, "item_count", None),
                }
            )
    return clusters_found


def _extract_server_avg(metrics_dict: dict[str, Any], metric_substr: str) -> float | None:
    for k, v in metrics_dict.items():
        if metric_substr in k and k.endswith("/AVERAGE") and isinstance(v, (int, float)):
            return float(v)
    return None


def _poll_aiplatform_lro(op_name: str, timeout_s: int = 480) -> dict[str, Any]:
    """Poll a Vertex AI v1beta1 long-running operation until done."""
    url = f"https://aiplatform.googleapis.com/v1beta1/{op_name}"
    deadline = time.monotonic() + timeout_s
    token = get_access_token()
    last_refresh = time.monotonic()
    while time.monotonic() < deadline:
        if time.monotonic() - last_refresh > 240:
            token = get_access_token()
            last_refresh = time.monotonic()
        resp = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("done"):
            if payload.get("error"):
                raise RuntimeError(f"LRO {op_name} failed: {payload['error']}")
            return payload.get("response") or {}
        time.sleep(5)
    raise TimeoutError(f"Timed out polling LRO {op_name} after {timeout_s}s")


def _aiplatform_v1beta1_base(location: str) -> str:
    return (
        "https://aiplatform.googleapis.com/v1beta1"
        if location == "global"
        else f"https://{location}-aiplatform.googleapis.com/v1beta1"
    )


def _fetch_console_ui_bindings(run_name: str, eval_region: str) -> dict[str, Any]:
    """Verify the 3 v1beta1 REST bindings required for Cloud Console Experiment UI rendering.

    1. EvaluationRun.inferenceConfigs non-empty
    2. EvaluationExperiment.labels["vertex-ai-evaluation-set-name"] present
    3. EvaluationSet.agentConfigs non-empty
    """
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}"}
    base = _aiplatform_v1beta1_base(eval_region)

    run_json = requests.get(f"{base}/{run_name}", headers=headers, timeout=30)
    run_json.raise_for_status()
    run_doc = run_json.json()

    inference_configs = run_doc.get("inferenceConfigs") or {}
    exp_name = run_doc.get("evaluationExperiment")
    data_source_eval_set = (run_doc.get("dataSource") or {}).get("evaluationSet")

    exp_labels: dict[str, Any] = {}
    if exp_name:
        exp_resp = requests.get(f"{base}/{exp_name}", headers=headers, timeout=30)
        exp_resp.raise_for_status()
        exp_labels = exp_resp.json().get("labels") or {}

    eval_set_label = exp_labels.get("vertex-ai-evaluation-set-name")
    target_eval_set = eval_set_label or data_source_eval_set
    agent_configs: dict[str, Any] = {}
    if target_eval_set:
        eset_resp = requests.get(f"{base}/{target_eval_set}", headers=headers, timeout=30)
        eset_resp.raise_for_status()
        agent_configs = eset_resp.json().get("agentConfigs") or {}

    return {
        "evaluation_experiment": exp_name,
        "data_source_evaluation_set": data_source_eval_set,
        "inference_configs_keys": sorted(inference_configs.keys()) if isinstance(inference_configs, dict) else [],
        "has_inference_configs": bool(inference_configs),
        "experiment_eval_set_label": eval_set_label,
        "has_experiment_eval_set_label": bool(eval_set_label),
        "eval_set_agent_configs_keys": sorted(agent_configs.keys()) if isinstance(agent_configs, dict) else [],
        "has_eval_set_agent_configs": bool(agent_configs),
    }


def _inspect_evaluation_run(
    eval_client: Any,
    run_name: str,
    *,
    eval_region: str = "global",
    verify_loss_clusters: bool = False,
) -> dict[str, Any]:
    """Fetch EvaluationRun with items and extract state, metrics, and clusters."""
    from agentplatform import types

    run = eval_client.evals.get_evaluation_run(
        name=run_name,
        include_evaluation_items=True,
    )
    state_raw = getattr(run, "state", None)
    state = state_raw.value if hasattr(state_raw, "value") else str(state_raw or "")
    state_norm = state.split(".")[-1].upper()

    results = getattr(run, "evaluation_run_results", None)
    summary_metrics_obj = getattr(results, "summary_metrics", None) if results else None
    raw_metrics = getattr(summary_metrics_obj, "metrics", None) if summary_metrics_obj else None

    parsed_metrics: dict[str, Any] = {}
    if isinstance(raw_metrics, dict):
        for k, v in raw_metrics.items():
            if hasattr(v, "model_dump"):
                parsed_metrics[k] = v.model_dump(exclude_none=True)
            else:
                parsed_metrics[k] = v

    eval_cfg = getattr(run, "evaluation_config", None)
    loss_cfg_list = getattr(eval_cfg, "loss_analysis_config", None) or []
    loss_cfg_summary = [
        {
            "metric": getattr(lc, "metric", None),
            "candidate": getattr(lc, "candidate", None),
        }
        for lc in loss_cfg_list
    ]

    # v1beta1 GET evaluationRuns/{id} currently omits evaluationResults.lossAnalysisResults
    # even when evaluationConfig.lossAnalysisConfig is configured and GENERATING_LOSS_CLUSTERS runs.
    # If absent on a run where clusters are expected, independently verify via server-side
    # :generateLossClusters on the persisted evaluation_set_snapshot.
    clusters_source = "evaluation_run_results"
    clusters_found = _parse_sdk_loss_results(
        getattr(results, "loss_analysis_results", None) if results else None
    )
    eval_set_snapshot = getattr(run, "evaluation_set_snapshot", None)
    if not clusters_found and verify_loss_clusters and eval_set_snapshot:
        candidate = (
            loss_cfg_summary[0]["candidate"]
            if loss_cfg_summary and loss_cfg_summary[0].get("candidate")
            else "retail_returns_assistant"
        )
        op = eval_client.evals._generate_loss_clusters(
            evaluation_set=eval_set_snapshot,
            configs=[
                types.LossAnalysisConfig(
                    metric="multi_turn_task_success_v1",
                    candidate=candidate,
                    max_top_cluster_count=5,
                )
            ],
        )
        lro_resp = _poll_aiplatform_lro(op.name, timeout_s=480)
        for lar in lro_resp.get("results") or []:
            cfg = lar.get("config") or {}
            m_name = str(cfg.get("metric") or "")
            for cl in lar.get("clusters") or []:
                te = cl.get("taxonomyEntry") or {}
                l1 = te.get("l1Category")
                l2 = te.get("l2Category")
                title = (
                    " / ".join(p for p in (l1, l2) if p)
                    or cl.get("clusterId")
                    or "Unnamed Cluster"
                )
                clusters_found.append(
                    {
                        "metric": m_name,
                        "cluster_id": cl.get("clusterId"),
                        "title": str(title),
                        "item_count": cl.get("itemCount"),
                    }
                )
        clusters_source = "evaluation_set_snapshot:generateLossClusters"

    item_results_obj = getattr(run, "evaluation_item_results", None)
    if isinstance(item_results_obj, list):
        item_results_count = len(item_results_obj)
    elif item_results_obj is not None:
        item_results_count = len(getattr(item_results_obj, "eval_case_results", None) or [])
    else:
        item_results_count = 0

    labels = dict(getattr(run, "labels", None) or {})
    metadata = getattr(run, "metadata", None)
    if hasattr(metadata, "model_dump"):
        metadata = metadata.model_dump(exclude_none=True)

    console_bindings = _fetch_console_ui_bindings(run_name, eval_region=eval_region)

    return {
        "name": getattr(run, "name", run_name),
        "display_name": getattr(run, "display_name", None),
        "state": state_norm,
        "labels": labels,
        "evaluation_set_snapshot": eval_set_snapshot,
        "console_ui_bindings": console_bindings,
        "loss_analysis_config": loss_cfg_summary,
        "item_results_count": item_results_count,
        "total_items": getattr(summary_metrics_obj, "total_items", None),
        "failed_items": getattr(summary_metrics_obj, "failed_items", None),
        "task_success_avg": _extract_server_avg(parsed_metrics, "multi_turn_task_success"),
        "tool_use_avg": _extract_server_avg(parsed_metrics, "multi_turn_tool_use_quality"),
        "summary_metrics": parsed_metrics,
        "clusters_source": clusters_source,
        "cluster_count": len(clusters_found),
        "clusters": clusters_found,
        "error": str(getattr(run, "error", None)) if getattr(run, "error", None) else None,
        "metadata": metadata,
    }


def _validate_console_bindings(label: str, info: dict[str, Any], failures: list[str]) -> None:
    bindings = info.get("console_ui_bindings") or {}
    if not bindings.get("has_inference_configs"):
        failures.append(f"{label} run missing EvaluationRun.inferenceConfigs")
    if not bindings.get("has_experiment_eval_set_label"):
        failures.append(f"{label} experiment missing labels['vertex-ai-evaluation-set-name']")
    if not bindings.get("has_eval_set_agent_configs"):
        failures.append(f"{label} evaluationSet missing agentConfigs")


def check_4_console_simulation_runs(
    project: str,
    eval_region: str,
    prepop_path: Path,
    fail_run_override: str | None,
    pass_run_override: str | None,
) -> CheckResult:
    """#4: Both Console Simulation runs (FAIL & PASS) persisted and SUCCEEDED."""
    t0 = time.monotonic()
    name = "Persisted Console Simulation runs (FAIL & PASS)"
    try:
        import agentplatform

        eval_client = agentplatform.Client(project=project, location=eval_region)
        fail_name, pass_name, meta = _discover_console_run_names(
            eval_client, prepop_path, fail_run_override, pass_run_override
        )
        failures: list[str] = []
        details: dict[str, Any] = {"discovery": meta}

        if not fail_name:
            failures.append("FAIL EvaluationRun resource name not found")
        if not pass_name:
            failures.append("PASS EvaluationRun resource name not found")

        if fail_name:
            fail_info = _inspect_evaluation_run(
                eval_client, fail_name, eval_region=eval_region, verify_loss_clusters=True
            )
            details["fail_run"] = fail_info
            if fail_info["state"] != "SUCCEEDED":
                failures.append(f"FAIL run state={fail_info['state']} != SUCCEEDED")
            if fail_info["item_results_count"] < 1:
                failures.append("FAIL run has 0 evaluation item results")
            if not fail_info["loss_analysis_config"]:
                failures.append("FAIL run missing evaluationConfig.lossAnalysisConfig")
            if fail_info["cluster_count"] < 1:
                failures.append("FAIL run has 0 Failure Clusters on persisted EvaluationSet")
            _validate_console_bindings("FAIL", fail_info, failures)

        if pass_name:
            pass_info = _inspect_evaluation_run(
                eval_client, pass_name, eval_region=eval_region, verify_loss_clusters=False
            )
            details["pass_run"] = pass_info
            if pass_info["state"] != "SUCCEEDED":
                failures.append(f"PASS run state={pass_info['state']} != SUCCEEDED")
            if pass_info["item_results_count"] < 1:
                failures.append("PASS run has 0 evaluation item results")
            _validate_console_bindings("PASS", pass_info, failures)

        ok = not failures
        if ok:
            fi = details["fail_run"]
            pi = details["pass_run"]
            f_ts = f"{fi['task_success_avg']:.3f}" if fi["task_success_avg"] is not None else "N/A"
            f_tu = f"{fi['tool_use_avg']:.3f}" if fi["tool_use_avg"] is not None else "N/A"
            p_ts = f"{pi['task_success_avg']:.3f}" if pi["task_success_avg"] is not None else "N/A"
            p_tu = f"{pi['tool_use_avg']:.3f}" if pi["tool_use_avg"] is not None else "N/A"
            summary = (
                f"FAIL={fi['state']} (items={fi['item_results_count']}, ts={f_ts}, tu={f_tu}, "
                f"clusters={fi['cluster_count']} via {fi['clusters_source']}, console_bindings=3/3); "
                f"PASS={pi['state']} (items={pi['item_results_count']}, ts={p_ts}, tu={p_tu}, console_bindings=3/3)"
            )
        else:
            summary = "; ".join(failures)
        return CheckResult(
            number=4,
            name=name,
            status="PASS" if ok else "FAIL",
            summary=summary,
            details=details,
            duration_sec=round(time.monotonic() - t0, 2),
        )
    except Exception as exc:
        return CheckResult(
            number=4,
            name=name,
            status="FAIL",
            summary=f"Exception querying EvaluationRuns: {exc}",
            duration_sec=round(time.monotonic() - t0, 2),
        )


def check_5_agent_runtime(
    project: str,
    region: str,
    runtime_name: str,
    expected_model: str | None = None,
) -> CheckResult:
    """#5: Agent Runtime deployed, active, and mandatory telemetry env vars verified."""
    t0 = time.monotonic()
    name = "Agent Runtime active & telemetry env vars valid"
    if not runtime_name:
        return CheckResult(
            number=5,
            name=name,
            status="FAIL",
            summary="AGENT_RUNTIME_NAME not configured (missing in env/.env.demo)",
            duration_sec=round(time.monotonic() - t0, 2),
        )
    try:
        import agentplatform

        client = agentplatform.Client(project=project, location=region)
        remote = client.runtimes.get(name=runtime_name)
        res = getattr(remote, "api_resource", None)
        if res is None:
            return CheckResult(
                number=5,
                name=name,
                status="FAIL",
                summary=f"client.runtimes.get({runtime_name}) returned no api_resource",
                duration_sec=round(time.monotonic() - t0, 2),
            )

        spec = getattr(res, "spec", None)
        dep_spec = getattr(spec, "deployment_spec", None) if spec else None
        env_list = getattr(dep_spec, "env", None) or []
        env_map: dict[str, str] = {}
        for item in env_list:
            k = getattr(item, "name", None)
            v = getattr(item, "value", None)
            if k is not None:
                env_map[str(k)] = "" if v is None else str(v)

        failures: list[str] = []
        for req_k, req_v in MANDATORY_TELEMETRY_ENV.items():
            actual = env_map.get(req_k)
            if actual != req_v:
                failures.append(f"{req_k}={actual!r} (expected {req_v!r})")
        if expected_model and env_map.get("MODEL_NAME") != expected_model:
            failures.append(
                f"MODEL_NAME={env_map.get('MODEL_NAME')!r} (expected {expected_model!r})"
            )

        if not getattr(res, "name", None):
            failures.append("missing ReasoningEngine resource name")

        identity_type = getattr(spec, "identity_type", None) if spec else None
        effective_identity = getattr(spec, "effective_identity", None) if spec else None
        service_account = getattr(spec, "service_account", None) if spec else None

        details = {
            "name": getattr(res, "name", None),
            "display_name": getattr(res, "display_name", None),
            "create_time": str(getattr(res, "create_time", None)),
            "update_time": str(getattr(res, "update_time", None)),
            "identity_type": str(identity_type),
            "effective_identity": effective_identity,
            "service_account": service_account,
            "model_name": env_map.get("MODEL_NAME"),
            "model_location": env_map.get("MODEL_LOCATION"),
            "env_vars": env_map,
            "telemetry_checks": {
                k: {"expected": v, "actual": env_map.get(k), "ok": env_map.get(k) == v}
                for k, v in MANDATORY_TELEMETRY_ENV.items()
            },
            "semconv_opt_out": env_map.get("ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN"),
        }

        ok = not failures
        summary = (
            f"active ({details['display_name']}), model={details['model_name']}@{details['model_location'] or region}, "
            f"identity={details['identity_type']}, telemetry env vars verified (3/3)"
            if ok
            else "; ".join(failures)
        )
        return CheckResult(
            number=5,
            name=name,
            status="PASS" if ok else "FAIL",
            summary=summary,
            details=details,
            duration_sec=round(time.monotonic() - t0, 2),
        )
    except Exception as exc:
        return CheckResult(
            number=5,
            name=name,
            status="FAIL",
            summary=f"Exception inspecting Runtime: {exc}",
            duration_sec=round(time.monotonic() - t0, 2),
        )


def check_6_agent_registry(
    project: str,
    region: str,
    display_name: str,
    engine_id: str,
) -> CheckResult:
    """#6: Auto-registered in Agent Registry with URN."""
    t0 = time.monotonic()
    name = "Auto-registered in Agent Registry with URN"
    cmd = [
        "gcloud",
        "alpha",
        "agent-registry",
        "agents",
        "list",
        f"--location={region}",
        f"--project={project}",
        "--format=json",
    ]
    proc = run_subprocess(cmd, timeout=60)
    elapsed = round(time.monotonic() - t0, 2)

    if proc.returncode != 0:
        return CheckResult(
            number=6,
            name=name,
            status="FAIL",
            summary=f"gcloud alpha agent-registry failed (exit {proc.returncode}): {proc.stderr.strip()[:200]}",
            details={"command": " ".join(cmd), "stderr": proc.stderr.strip()},
            duration_sec=elapsed,
        )

    try:
        agents = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as exc:
        return CheckResult(
            number=6,
            name=name,
            status="FAIL",
            summary=f"Invalid JSON from agent-registry list: {exc}",
            duration_sec=elapsed,
        )

    matched: list[dict[str, Any]] = []
    for agent in agents:
        dn = str(agent.get("displayName") or "")
        aid = str(agent.get("agentId") or "")
        attrs = agent.get("attributes") or {}
        rt_ref = (
            attrs.get("agentregistry.googleapis.com/system/RuntimeReference", {}).get("uri", "")
            if isinstance(attrs, dict)
            else ""
        )
        if (
            dn == display_name
            or (engine_id and (engine_id in aid or engine_id in str(rt_ref)))
        ):
            matched.append(agent)

    if not matched:
        return CheckResult(
            number=6,
            name=name,
            status="FAIL",
            summary=f"Agent {display_name!r} (engine_id={engine_id!r}) not found in {len(agents)} registered agents",
            details={"total_registered": len(agents)},
            duration_sec=elapsed,
        )

    # Prefer exact engine_id match if multiple exist
    primary = matched[0]
    if engine_id:
        for m in matched:
            if engine_id in json.dumps(m):
                primary = m
                break

    urn = str(primary.get("agentId") or "")
    has_urn = urn.startswith("urn:")
    attrs = primary.get("attributes") or {}
    details = {
        "registry_name": primary.get("name"),
        "display_name": primary.get("displayName"),
        "urn": urn,
        "runtime_reference": attrs.get("agentregistry.googleapis.com/system/RuntimeReference"),
        "runtime_identity": attrs.get("agentregistry.googleapis.com/system/RuntimeIdentity"),
        "framework": attrs.get("agentregistry.googleapis.com/system/Framework"),
        "matched_count": len(matched),
    }

    return CheckResult(
        number=6,
        name=name,
        status="PASS" if has_urn else "FAIL",
        summary=(
            f"found {details['display_name']} | URN={urn}"
            if has_urn
            else f"found {details['display_name']} but missing valid URN (agentId={urn!r})"
        ),
        details=details,
        duration_sec=elapsed,
    )


def _fetch_recent_traces(
    project: str,
    window_minutes: int,
    max_traces: int = 200,
) -> list[dict[str, Any]]:
    """Fetch complete Cloud Trace v1 traces from the last ``window_minutes``."""
    token = get_access_token()
    now = datetime.now(timezone.utc)
    start = now - timedelta(minutes=window_minutes)
    url = f"https://cloudtrace.googleapis.com/v1/projects/{project}/traces"
    headers = {"Authorization": f"Bearer {token}"}

    traces: list[dict[str, Any]] = []
    page_token: str | None = None
    while len(traces) < max_traces:
        params: dict[str, Any] = {
            "view": "COMPLETE",
            "startTime": start.isoformat().replace("+00:00", "Z"),
            "endTime": now.isoformat().replace("+00:00", "Z"),
            "pageSize": min(100, max_traces - len(traces)),
        }
        if page_token:
            params["pageToken"] = page_token
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
        batch = payload.get("traces") or []
        traces.extend(batch)
        page_token = payload.get("nextPageToken")
        if not page_token or not batch:
            break
    return traces


def _analyze_agent_traces(
    traces: list[dict[str, Any]],
    engine_id: str,
    agent_name: str = "retail_returns_assistant",
    display_name: str = "northstar-retail-returns",
) -> dict[str, Any]:
    """Filter traces for our agent and summarize spans, attributes, and edges."""
    matched_traces: list[dict[str, Any]] = []
    root_span_names: set[str] = set()
    agent_names_seen: set[str] = set()
    conversation_ids: set[str] = set()
    model_edges: set[str] = set()
    tool_edges: set[str] = set()
    error_spans: list[dict[str, Any]] = []
    prompt_in_span_attrs: set[str] = set()
    newest_span_time: str | None = None

    known_tools = {"lookup_order", "check_inventory", "process_return"}

    for trace in traces:
        spans = trace.get("spans") or []
        if not spans:
            continue

        # Determine if this trace belongs to our agent
        trace_belongs = False
        for sp in spans:
            labels = sp.get("labels") or {}
            sp_name = str(sp.get("name") or "")
            if labels.get("gen_ai.agent.name") == agent_name:
                trace_belongs = True
                break
            if engine_id and any(engine_id in str(v) for v in labels.values()):
                trace_belongs = True
                break
            if display_name and any(display_name in str(v) for v in labels.values()):
                trace_belongs = True
                break
            if any(t in sp_name for t in known_tools) or labels.get("gen_ai.tool.name") in known_tools:
                trace_belongs = True
                break

        if not trace_belongs:
            continue

        matched_traces.append(trace)
        span_ids = {sp.get("spanId") for sp in spans}
        for sp in spans:
            sp_name = str(sp.get("name") or "")
            labels = sp.get("labels") or {}
            parent_id = sp.get("parentSpanId")
            end_time = sp.get("endTime") or sp.get("startTime")
            if end_time and (newest_span_time is None or str(end_time) > newest_span_time):
                newest_span_time = str(end_time)

            # Root span detection (no parent or parent not in trace)
            if not parent_id or parent_id == "0" or parent_id not in span_ids:
                root_span_names.add(sp_name)

            if labels.get("gen_ai.agent.name"):
                agent_names_seen.add(str(labels["gen_ai.agent.name"]))
            if labels.get("gen_ai.conversation.id"):
                conversation_ids.add(str(labels["gen_ai.conversation.id"]))

            # Model edges
            model_val = (
                labels.get("gen_ai.request.model")
                or labels.get("gen_ai.response.model")
                or labels.get("llm.model_name")
            )
            if model_val:
                model_edges.add(f"{agent_name} -> model:{model_val}")
            elif "generate_content" in sp_name or "call_llm" in sp_name:
                model_edges.add(f"{agent_name} -> {sp_name}")

            # Tool edges
            tool_val = labels.get("gen_ai.tool.name")
            if tool_val:
                tool_edges.add(f"{agent_name} -> tool:{tool_val}")
            elif sp_name.startswith("execute_tool"):
                tool_edges.add(f"{agent_name} -> {sp_name}")

            # Error spans (strict error attributes or deliberate mock 503 messages)
            status_code = labels.get("/http/status_code") or labels.get("otel.status_code") or labels.get("error.type")
            labels_str = json.dumps(labels)
            has_err = (
                str(labels.get("otel.status_code", "")).upper() == "ERROR"
                or bool(labels.get("error.type"))
                or bool(labels.get("exception.type"))
                or bool(labels.get("exception.message"))
                or "ORDER_SERVICE_503" in labels_str
                or "INVENTORY_503" in labels_str
            )
            if has_err:
                error_spans.append(
                    {
                        "trace_id": trace.get("traceId"),
                        "span_name": sp_name,
                        "status": status_code,
                        "error_type": labels.get("error.type") or labels.get("exception.type"),
                    }
                )

            # Span payload hygiene check (ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false)
            for attr_key in (
                "gcp.vertex.agent.llm_request",
                "gcp.vertex.agent.llm_response",
                "gen_ai.input.messages",
                "gen_ai.output.messages",
                "gen_ai.prompt",
                "gen_ai.completion",
            ):
                if attr_key in labels and str(labels[attr_key]).strip():
                    prompt_in_span_attrs.add(attr_key)

    return {
        "total_project_traces_scanned": len(traces),
        "matched_trace_count": len(matched_traces),
        "root_span_names": sorted(root_span_names),
        "gen_ai_agent_names": sorted(agent_names_seen),
        "conversation_id_count": len(conversation_ids),
        "sample_conversation_ids": sorted(conversation_ids)[:5],
        "model_edges": sorted(model_edges),
        "tool_edges": sorted(tool_edges),
        "error_span_count": len(error_spans),
        "sample_error_spans": error_spans[:5],
        "prompt_payload_span_attrs_detected": sorted(prompt_in_span_attrs),
        "newest_span_time": newest_span_time,
    }


def check_7_cloud_traces(
    project: str,
    engine_id: str,
    display_name: str,
    window_minutes: int,
    trace_cache: dict[str, Any],
    expected_model: str | None = None,
) -> CheckResult:
    """#7: Cloud Trace spans present with gen_ai.agent.name & gen_ai.conversation.id."""
    t0 = time.monotonic()
    name = "Cloud Trace spans & GenAI attributes valid"
    try:
        traces = _fetch_recent_traces(project, window_minutes=window_minutes)
        analysis = _analyze_agent_traces(traces, engine_id=engine_id, display_name=display_name)
        trace_cache["analysis"] = analysis

        failures: list[str] = []
        if analysis["matched_trace_count"] < 1:
            failures.append(f"0 matching agent traces in last {window_minutes} min")
        if not analysis["gen_ai_agent_names"]:
            failures.append("gen_ai.agent.name attribute not observed on any matching span")
        if analysis["conversation_id_count"] < 1:
            failures.append("gen_ai.conversation.id attribute not observed on any matching span")
        if expected_model and not any(expected_model in e for e in analysis.get("model_edges") or []):
            failures.append(
                f"expected model {expected_model!r} not observed in recent trace model_edges={analysis.get('model_edges')}"
            )

        ok = not failures
        summary = (
            f"traces={analysis['matched_trace_count']}, "
            f"conversations={analysis['conversation_id_count']}, "
            f"agent_names={analysis['gen_ai_agent_names']}, "
            f"models={analysis['model_edges']}, "
            f"root_spans={analysis['root_span_names'][:3]}, "
            f"error_spans={analysis['error_span_count']}"
        )
        if failures:
            summary += " | " + "; ".join(failures)

        return CheckResult(
            number=7,
            name=name,
            status="PASS" if ok else "FAIL",
            summary=summary,
            details=analysis,
            duration_sec=round(time.monotonic() - t0, 2),
        )
    except Exception as exc:
        return CheckResult(
            number=7,
            name=name,
            status="FAIL",
            summary=f"Exception querying Cloud Trace: {exc}",
            duration_sec=round(time.monotonic() - t0, 2),
        )


def check_8_online_monitor(
    project: str,
    region: str,
    engine_id: str,
    monitor_name: str | None,
    monitor_display_name: str,
    monitoring_window_minutes: int,
    observed_metrics_out: set[str],
) -> CheckResult:
    """#8: Online Monitor ACTIVE (v1beta1 REST) & >=1 datapoint on online_evaluator/scores."""
    t0 = time.monotonic()
    name = "Online Monitor ACTIVE & scoring datapoints written"
    try:
        token = get_access_token()
        url = (
            f"https://{region}-aiplatform.googleapis.com/v1beta1/"
            f"projects/{project}/locations/{region}/onlineEvaluators"
        )
        resp = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        resp.raise_for_status()
        evaluators = resp.json().get("onlineEvaluators") or []

        matched_mon: dict[str, Any] | None = None
        for ev in evaluators:
            if monitor_name and ev.get("name") == monitor_name:
                matched_mon = ev
                break
            if ev.get("displayName") == monitor_display_name:
                matched_mon = ev
                break
            if engine_id and engine_id in str(ev.get("agentResource") or ""):
                matched_mon = ev

        failures: list[str] = []
        details: dict[str, Any] = {
            "total_monitors_in_region": len(evaluators),
            "monitor": None,
            "monitoring_scores": {},
        }

        if not matched_mon:
            failures.append(
                f"Online Monitor {monitor_display_name!r} (engine_id={engine_id!r}) not found"
            )
        else:
            mon_state = str(matched_mon.get("state") or "")
            details["monitor"] = {
                "name": matched_mon.get("name"),
                "displayName": matched_mon.get("displayName"),
                "state": mon_state,
                "agentResource": matched_mon.get("agentResource"),
                "semconvVersion": (
                    (matched_mon.get("cloudObservability") or {})
                    .get("openTelemetry", {})
                    .get("semconvVersion")
                ),
                "config": matched_mon.get("config"),
                "metricSources": [
                    (m.get("metric") or {}).get("predefinedMetricSpec", {}).get("metricSpecName")
                    for m in (matched_mon.get("metricSources") or [])
                ],
            }
            if mon_state != "ACTIVE":
                failures.append(f"Online Monitor state={mon_state!r} != 'ACTIVE'")

        # Query Cloud Monitoring for aiplatform.googleapis.com/online_evaluator/scores
        from google.api import metric_pb2
        from google.cloud import monitoring_v3
        from google.protobuf.timestamp_pb2 import Timestamp

        mon_client = monitoring_v3.MetricServiceClient()
        project_path = f"projects/{project}"

        # Inspect metric descriptor metadata
        descriptor_info: dict[str, Any] = {}
        try:
            desc = mon_client.get_metric_descriptor(
                name=f"{project_path}/metricDescriptors/{ONLINE_SCORE_METRIC_TYPE}"
            )
            descriptor_info = {
                "metric_kind": metric_pb2.MetricDescriptor.MetricKind.Name(desc.metric_kind),
                "value_type": metric_pb2.MetricDescriptor.ValueType.Name(desc.value_type),
                "labels": [lbl.key for lbl in desc.labels],
            }
        except Exception as exc:
            descriptor_info = {"lookup_note": str(exc)}

        now = datetime.now(timezone.utc)
        start = now - timedelta(minutes=monitoring_window_minutes)
        start_ts = Timestamp()
        start_ts.FromDatetime(start)
        end_ts = Timestamp()
        end_ts.FromDatetime(now)

        interval = monitoring_v3.TimeInterval(start_time=start_ts, end_time=end_ts)
        ts_iter = mon_client.list_time_series(
            request={
                "name": project_path,
                "filter": f'metric.type="{ONLINE_SCORE_METRIC_TYPE}"',
                "interval": interval,
                "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
            }
        )

        total_points_all = 0
        matched_points = 0
        series_summaries: list[dict[str, Any]] = []
        observed_metric_names: set[str] = set()
        observed_agent_resources: set[str] = set()
        observed_resource_types: set[str] = set()
        bucket_scale_max: float | None = None
        latest_point_time: str | None = None

        for ts in ts_iter:
            m_labels = dict(ts.metric.labels)
            r_labels = dict(ts.resource.labels)
            pts = list(ts.points)
            total_points_all += len(pts)

            agent_res_label = m_labels.get("agent_resource_name", "")
            eval_metric_label = m_labels.get("evaluation_metric_name", "")
            matches_agent = (
                not engine_id
                or engine_id in agent_res_label
                or engine_id in json.dumps(r_labels)
            )
            if matches_agent:
                matched_points += len(pts)
                if ts.resource.type:
                    observed_resource_types.add(ts.resource.type)
                if eval_metric_label:
                    observed_metric_names.add(eval_metric_label)
                    observed_metrics_out.add(eval_metric_label)
                if agent_res_label:
                    observed_agent_resources.add(agent_res_label)

            # Summarize latest datapoint value (supports DISTRIBUTION or DOUBLE)
            latest_val: Any = None
            latest_ts: str | None = None
            if pts:
                pt = pts[0]  # Cloud Monitoring returns newest first
                latest_ts = pt.interval.end_time.isoformat() if pt.interval.end_time else None
                if matches_agent and latest_ts and (latest_point_time is None or latest_ts > latest_point_time):
                    latest_point_time = latest_ts
                vtype = ts.value_type
                if vtype == metric_pb2.MetricDescriptor.ValueType.DISTRIBUTION:
                    dist = pt.value.distribution_value
                    lb = getattr(dist.bucket_options, "linear_buckets", None)
                    if lb and lb.num_finite_buckets > 0:
                        scale_hi = lb.offset + lb.width * (lb.num_finite_buckets - 1)
                        if bucket_scale_max is None or scale_hi > bucket_scale_max:
                            bucket_scale_max = float(scale_hi)
                    latest_val = {
                        "count": dist.count,
                        "mean": round(dist.mean, 4),
                    }
                elif vtype == metric_pb2.MetricDescriptor.ValueType.DOUBLE:
                    latest_val = round(pt.value.double_value, 4)
                elif vtype == metric_pb2.MetricDescriptor.ValueType.INT64:
                    latest_val = pt.value.int64_value

            series_summaries.append(
                {
                    "matches_agent": matches_agent,
                    "metric_labels": m_labels,
                    "resource_type": ts.resource.type,
                    "resource_labels": r_labels,
                    "point_count": len(pts),
                    "latest_timestamp": latest_ts,
                    "latest_value": latest_val,
                }
            )

        details["monitoring_scores"] = {
            "metric_type": ONLINE_SCORE_METRIC_TYPE,
            "descriptor": descriptor_info,
            "window_minutes": monitoring_window_minutes,
            "matched_datapoint_count": matched_points,
            "total_project_datapoint_count": total_points_all,
            "observed_resource_types": sorted(observed_resource_types),
            "observed_evaluation_metric_names": sorted(observed_metric_names),
            "observed_agent_resource_names": sorted(observed_agent_resources),
            "distribution_scale_max": bucket_scale_max,
            "latest_datapoint_time": latest_point_time,
            "series": series_summaries[:15],
        }

        if matched_points < 1:
            failures.append(
                f"0 datapoints on {ONLINE_SCORE_METRIC_TYPE} for engine_id={engine_id!r} "
                f"in last {monitoring_window_minutes}m (project total={total_points_all})"
            )

        ok = not failures
        mon_state_str = (details["monitor"] or {}).get("state", "MISSING")
        summary = (
            f"monitor={mon_state_str}, datapoints={matched_points}, "
            f"metrics={sorted(observed_metric_names)}, latest={latest_point_time}"
        )
        if failures:
            summary += " | " + "; ".join(failures)

        return CheckResult(
            number=8,
            name=name,
            status="PASS" if ok else "FAIL",
            summary=summary,
            details=details,
            duration_sec=round(time.monotonic() - t0, 2),
        )
    except Exception as exc:
        return CheckResult(
            number=8,
            name=name,
            status="FAIL",
            summary=f"Exception checking Online Monitor / Monitoring scores: {exc}",
            duration_sec=round(time.monotonic() - t0, 2),
        )


def check_9_quality_alert(
    project: str,
    engine_id: str,
    alert_display_name: str,
    alert_policy_name: str | None,
    observed_metric_names: set[str],
) -> CheckResult:
    """#9: Cloud Monitoring Quality Alert policy enabled & referencing verified evaluation_metric_name."""
    t0 = time.monotonic()
    name = "Quality Alert policy enabled & metric label verified"
    cmd = [
        "gcloud",
        "monitoring",
        "policies",
        "list",
        f"--project={project}",
        "--format=json",
    ]
    proc = run_subprocess(cmd, timeout=60)
    elapsed = round(time.monotonic() - t0, 2)

    if proc.returncode != 0:
        return CheckResult(
            number=9,
            name=name,
            status="FAIL",
            summary=f"gcloud monitoring policies list failed: {proc.stderr.strip()[:200]}",
            duration_sec=elapsed,
        )

    try:
        policies = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as exc:
        return CheckResult(
            number=9,
            name=name,
            status="FAIL",
            summary=f"Invalid JSON from monitoring policies list: {exc}",
            duration_sec=elapsed,
        )

    matched: dict[str, Any] | None = None
    for pol in policies:
        if alert_policy_name and pol.get("name") == alert_policy_name:
            matched = pol
            break
        if alert_display_name.lower() in str(pol.get("displayName") or "").lower():
            matched = pol
            break

    if not matched:
        return CheckResult(
            number=9,
            name=name,
            status="FAIL",
            summary=f"No alert policy matching {alert_display_name!r} found among {len(policies)} policies",
            details={"total_policies": len(policies)},
            duration_sec=elapsed,
        )

    failures: list[str] = []
    enabled = bool(matched.get("enabled", False))
    if not enabled:
        failures.append("alert policy is disabled (enabled=false)")

    conditions = matched.get("conditions") or []
    found_score_filter = False
    referenced_metric_names: list[str] = []
    aligners: list[str] = []
    thresholds: list[Any] = []
    filters: list[str] = []

    for cond in conditions:
        ct = cond.get("conditionThreshold") or {}
        flt = str(ct.get("filter") or "")
        if flt:
            filters.append(flt)
        if ONLINE_SCORE_METRIC_TYPE in flt:
            found_score_filter = True
        m = re.search(r'evaluation_metric_name\s*=\s*"([^"]+)"', flt)
        if m:
            referenced_metric_names.append(m.group(1))
        if engine_id and engine_id not in flt:
            failures.append(f"alert filter does not reference engine_id={engine_id}")
        if "thresholdValue" in ct:
            thresholds.append(ct["thresholdValue"])
        for agg in ct.get("aggregations") or []:
            if agg.get("perSeriesAligner"):
                aligners.append(str(agg["perSeriesAligner"]))

    if not found_score_filter:
        failures.append(f"condition filter does not reference {ONLINE_SCORE_METRIC_TYPE}")
    if not referenced_metric_names:
        failures.append("condition filter does not specify evaluation_metric_name")
    elif observed_metric_names:
        unmatched = [m for m in referenced_metric_names if m not in observed_metric_names]
        if unmatched:
            failures.append(
                f"alert evaluation_metric_name={unmatched} not in observed scores {sorted(observed_metric_names)}"
            )

    ok = not failures
    details = {
        "name": matched.get("name"),
        "displayName": matched.get("displayName"),
        "enabled": enabled,
        "referenced_evaluation_metric_names": referenced_metric_names,
        "observed_evaluation_metric_names": sorted(observed_metric_names),
        "aligners": aligners,
        "thresholds": thresholds,
        "filters": filters,
    }
    summary = (
        f"enabled={enabled}, metrics={referenced_metric_names}, aligners={aligners}, thresholds={thresholds}"
        if ok
        else "; ".join(failures)
    )
    return CheckResult(
        number=9,
        name=name,
        status="PASS" if ok else "FAIL",
        summary=summary,
        details=details,
        duration_sec=elapsed,
    )


def check_10_topology_edges(
    project: str,
    region: str,
    engine_id: str,
    display_name: str,
    trace_cache: dict[str, Any],
    expected_model: str | None = None,
) -> CheckResult:
    """#10: Topology edges populated within last-1-hour window."""
    t0 = time.monotonic()
    name = "Topology edges populated (last-1-hour window)"
    try:
        token = get_access_token()
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Verify Agent Registry node + RuntimeReference
        reg_url = (
            f"https://agentregistry.googleapis.com/v1alpha/"
            f"projects/{project}/locations/{region}/agents"
        )
        reg_resp = requests.get(reg_url, headers=headers, timeout=30)
        reg_resp.raise_for_status()
        reg_agents = reg_resp.json().get("agents") or []
        reg_node = None
        for ag in reg_agents:
            if ag.get("displayName") == display_name or (engine_id and engine_id in json.dumps(ag)):
                reg_node = ag
                break

        # 2. Verify Cloud Asset Inventory indexes the ReasoningEngine + AppTopology API domains
        asset_found = False
        try:
            asset_url = (
                f"https://cloudasset.googleapis.com/v1/projects/{project}:searchAllResources"
                f"?assetTypes=aiplatform.googleapis.com/ReasoningEngine&pageSize=50"
            )
            asset_resp = requests.get(asset_url, headers=headers, timeout=30)
            if asset_resp.status_code == 200:
                for res in asset_resp.json().get("results") or []:
                    if engine_id and engine_id in str(res.get("name") or ""):
                        asset_found = True
                        break
        except Exception:
            pass

        apptopology_domains: list[str] = []
        try:
            dom_url = f"https://apptopology.googleapis.com/v1/projects/{project}/locations/global/domains"
            dom_resp = requests.get(dom_url, headers=headers, timeout=15)
            if dom_resp.status_code == 200:
                apptopology_domains = [
                    str(d.get("name", "")).rsplit("/", 1)[-1]
                    for d in (dom_resp.json().get("domains") or [])
                ]
        except Exception:
            pass

        # 3. Verify live directed edges in strict last-60-minute Cloud Trace window
        #    (Agent Topology renders edges from the last 1 hour of OTel traces.)
        if "analysis" in trace_cache and trace_cache.get("window_minutes") == 60:
            analysis = trace_cache["analysis"]
        else:
            traces_60m = _fetch_recent_traces(project, window_minutes=60)
            analysis = _analyze_agent_traces(
                traces_60m, engine_id=engine_id, display_name=display_name
            )

        model_edges = analysis.get("model_edges") or []
        tool_edges = analysis.get("tool_edges") or []
        all_edges = model_edges + tool_edges

        failures: list[str] = []
        if reg_node is None:
            failures.append(f"Agent node {display_name!r} not found in Agent Registry REST API")
        if analysis.get("matched_trace_count", 0) < 1:
            failures.append("0 agent traces in strict last-60-minute Topology window")
        if not model_edges:
            failures.append("0 agent->model edges found in last-60-minute traces")
        elif expected_model and not any(expected_model in e for e in model_edges):
            failures.append(f"expected model edge containing {expected_model!r} not in {model_edges}")
        if not tool_edges:
            failures.append("0 agent->tool edges found in last-60-minute traces")

        ok = not failures
        details = {
            "registry_node_urn": (reg_node or {}).get("agentId"),
            "cloud_asset_indexed": asset_found,
            "apptopology_domains": apptopology_domains,
            "traces_last_60m": analysis.get("matched_trace_count", 0),
            "newest_span_time": analysis.get("newest_span_time"),
            "model_edges": model_edges,
            "tool_edges": tool_edges,
            "total_edge_types": len(all_edges),
            "console_topology_url": (
                f"https://console.cloud.google.com/agent-platform/topology?project={project}"
            ),
        }
        summary = (
            f"node registered, {len(model_edges)} model edge(s) + {len(tool_edges)} tool edge(s) "
            f"across {details['traces_last_60m']} traces in last 60m"
            if ok
            else "; ".join(failures)
        )
        return CheckResult(
            number=10,
            name=name,
            status="PASS" if ok else "FAIL",
            summary=summary,
            details=details,
            duration_sec=round(time.monotonic() - t0, 2),
        )
    except Exception as exc:
        return CheckResult(
            number=10,
            name=name,
            status="FAIL",
            summary=f"Exception checking Topology backing data: {exc}",
            duration_sec=round(time.monotonic() - t0, 2),
        )


def check_11_github_prs(skip_github: bool) -> CheckResult:
    """#11: Pre-staged GitHub PRs ready (optional; skipped by default in Argolis-only pass)."""
    t0 = time.monotonic()
    name = "Pre-staged GitHub PRs ready (PR #1 red, PR #2 green)"
    if skip_github:
        return CheckResult(
            number=11,
            name=name,
            status="SKIP",
            summary="Skipped (--skip-github=True; Sections 4.2 & 5.4 deferred)",
            duration_sec=0.0,
        )

    cmd = ["gh", "pr", "list", "--json", "number,title,state,headRefName,statusCheckRollup"]
    proc = run_subprocess(cmd, timeout=30)
    elapsed = round(time.monotonic() - t0, 2)
    if proc.returncode != 0:
        return CheckResult(
            number=11,
            name=name,
            status="FAIL",
            summary=f"gh pr list failed: {proc.stderr.strip()[:200]}",
            duration_sec=elapsed,
        )

    try:
        prs = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as exc:
        return CheckResult(
            number=11,
            name=name,
            status="FAIL",
            summary=f"Invalid JSON from gh pr list: {exc}",
            duration_sec=elapsed,
        )

    weak_pr = next((p for p in prs if "weak" in str(p.get("headRefName", "")).lower() or "pr #1" in str(p.get("title", "")).lower()), None)
    fixed_pr = next((p for p in prs if "fixed" in str(p.get("headRefName", "")).lower() or "pr #2" in str(p.get("title", "")).lower()), None)
    ok = bool(weak_pr and fixed_pr)
    return CheckResult(
        number=11,
        name=name,
        status="PASS" if ok else "FAIL",
        summary=f"open PRs={len(prs)}, weak_pr={bool(weak_pr)}, fixed_pr={bool(fixed_pr)}",
        details={"prs": prs},
        duration_sec=elapsed,
    )


# ---------------------------------------------------------------------------
# CLI & Runner
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify Section 6.3 acceptance assertions for Northstar Retail AgentOps demo."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help=f"Path to .env.demo file (default: {DEFAULT_ENV_FILE})",
    )
    parser.add_argument("--project", default=None, help="GCP project ID override")
    parser.add_argument("--region", default=None, help="GCP Runtime/Monitoring region override")
    parser.add_argument("--eval-region", default=None, help="Evaluation region override (default: global)")
    parser.add_argument("--runtime-name", default=None, help="Full Agent Runtime resource name")
    parser.add_argument("--engine-id", default=None, help="Numeric ReasoningEngine ID")
    parser.add_argument("--display-name", default=None, help="Agent display name (default: northstar-retail-returns)")
    parser.add_argument("--expected-model", default=None, help="Expected model name (defaults to MODEL_NAME from .env.demo)")
    parser.add_argument("--monitor-name", default=None, help="Full Online Monitor resource name")
    parser.add_argument(
        "--monitor-display-name",
        default="northstar-returns-live-monitor",
        help="Online Monitor displayName",
    )
    parser.add_argument(
        "--alert-display-name",
        default="Northstar Returns",
        help="Substring to match Cloud Monitoring alert policy displayName",
    )
    parser.add_argument(
        "--prepop-results",
        type=Path,
        default=REPO_ROOT / "artifacts" / "prepop_simulation_results.json",
        help="Path to prepop_simulation_results.json",
    )
    parser.add_argument("--fail-run-name", default=None, help="Explicit FAIL EvaluationRun resource name")
    parser.add_argument("--pass-run-name", default=None, help="Explicit PASS EvaluationRun resource name")
    parser.add_argument(
        "--run-fresh-sim",
        action="store_true",
        help="Re-run scripts/run_ci_simulation.py live for Assertions #2 and #3 instead of reading saved artifacts",
    )
    parser.add_argument(
        "--trace-window-minutes",
        type=int,
        default=60,
        help="Lookback window in minutes for Cloud Trace check #7 (default: 60)",
    )
    parser.add_argument(
        "--monitoring-window-minutes",
        type=int,
        default=180,
        help="Lookback window in minutes for online_evaluator/scores check #8 (default: 180)",
    )
    parser.add_argument(
        "--skip-github",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Skip Assertion #11 (GitHub PRs). Defaults to True; pass --no-skip-github to check.",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="Comma-separated list of assertion numbers to run (e.g. '1,5,6')",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write full JSON verification report",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    # Load .env.demo (both parent workspace and repo-local if present)
    load_env_file(args.env_file)
    load_env_file(REPO_ROOT / ".env.demo")

    project = args.project or os.environ.get("GCP_PROJECT_ID") or os.environ.get("GOOGLE_CLOUD_PROJECT") or "sandbox-401718"
    region = args.region or os.environ.get("GCP_REGION") or "us-central1"
    eval_region = args.eval_region or os.environ.get("EVAL_REGION") or "global"
    runtime_name = args.runtime_name or os.environ.get("AGENT_RUNTIME_NAME") or ""
    engine_id = extract_engine_id(runtime_name, args.engine_id or os.environ.get("ENGINE_ID"))
    display_name = args.display_name or os.environ.get("AGENT_DISPLAY_NAME") or "northstar-retail-returns"
    expected_model = args.expected_model or os.environ.get("MODEL_NAME") or None
    monitor_name = args.monitor_name or os.environ.get("ONLINE_MONITOR_NAME")
    alert_policy_name = os.environ.get("ALERT_POLICY_NAME")

    selected: set[int] | None = None
    if args.only:
        selected = {int(tok.strip()) for tok in args.only.split(",") if tok.strip()}

    def _should_run(num: int) -> bool:
        return selected is None or num in selected

    print("=" * 78)
    print("Northstar Retail AgentOps — Pre-Flight Verification Gate (Section 6.3)")
    print("=" * 78)
    print(f"Project      : {project} (region={region}, eval_region={eval_region})")
    print(f"Runtime      : {runtime_name or '<unset>'} (engine_id={engine_id or '<unset>'})")
    print(f"Display Name : {display_name} | Expected Model: {expected_model or '<any>'}")
    print(f"Skip GitHub  : {args.skip_github} | Fresh Sim: {args.run_fresh_sim}")
    print("-" * 78)

    results: list[CheckResult] = []
    trace_cache: dict[str, Any] = {"window_minutes": args.trace_window_minutes}
    observed_score_metrics: set[str] = set()

    if _should_run(1):
        results.append(check_1_unit_tests())
    if _should_run(2):
        results.append(
            _check_ci_simulation(
                number=2,
                variant="weak",
                expect_pass=False,
                run_fresh=args.run_fresh_sim,
                prepop_path=args.prepop_results,
                expected_model=expected_model,
            )
        )
    if _should_run(3):
        results.append(
            _check_ci_simulation(
                number=3,
                variant="fixed",
                expect_pass=True,
                run_fresh=args.run_fresh_sim,
                prepop_path=args.prepop_results,
                expected_model=expected_model,
            )
        )
    if _should_run(4):
        results.append(
            check_4_console_simulation_runs(
                project=project,
                eval_region=eval_region,
                prepop_path=args.prepop_results,
                fail_run_override=args.fail_run_name,
                pass_run_override=args.pass_run_name,
            )
        )
    if _should_run(5):
        results.append(
            check_5_agent_runtime(
                project=project,
                region=region,
                runtime_name=runtime_name,
                expected_model=expected_model,
            )
        )
    if _should_run(6):
        results.append(
            check_6_agent_registry(
                project=project,
                region=region,
                display_name=display_name,
                engine_id=engine_id,
            )
        )
    if _should_run(7):
        results.append(
            check_7_cloud_traces(
                project=project,
                engine_id=engine_id,
                display_name=display_name,
                window_minutes=args.trace_window_minutes,
                trace_cache=trace_cache,
                expected_model=expected_model,
            )
        )
    if _should_run(8):
        results.append(
            check_8_online_monitor(
                project=project,
                region=region,
                engine_id=engine_id,
                monitor_name=monitor_name,
                monitor_display_name=args.monitor_display_name,
                monitoring_window_minutes=args.monitoring_window_minutes,
                observed_metrics_out=observed_score_metrics,
            )
        )
    if _should_run(9):
        results.append(
            check_9_quality_alert(
                project=project,
                engine_id=engine_id,
                alert_display_name=args.alert_display_name,
                alert_policy_name=alert_policy_name,
                observed_metric_names=observed_score_metrics,
            )
        )
    if _should_run(10):
        results.append(
            check_10_topology_edges(
                project=project,
                region=region,
                engine_id=engine_id,
                display_name=display_name,
                trace_cache=trace_cache,
                expected_model=expected_model,
            )
        )
    if _should_run(11):
        results.append(check_11_github_prs(skip_github=args.skip_github))

    for res in results:
        tag = f"[{res.status:4s}]"
        print(f"{tag} #{res.number:02d} {res.name} ({res.duration_sec:.1f}s)")
        print(f"       {res.summary}")

    passed = sum(1 for r in results if r.status == "PASS")
    failed = sum(1 for r in results if r.status == "FAIL")
    skipped = sum(1 for r in results if r.status == "SKIP")

    print("-" * 78)
    print(f"SUMMARY: {passed} PASS, {failed} FAIL, {skipped} SKIP (total {len(results)})")
    print("=" * 78)

    if args.json_out:
        report = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "project": project,
            "region": region,
            "eval_region": eval_region,
            "runtime_name": runtime_name,
            "engine_id": engine_id,
            "display_name": display_name,
            "counts": {"pass": passed, "fail": failed, "skip": skipped},
            "results": [asdict(r) for r in results],
        }
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"JSON report written to: {args.json_out}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
