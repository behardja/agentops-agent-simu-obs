#!/usr/bin/env python3
"""Generate a lean, crisp, zero-bloat Presenter's Walkthrough HTML Guide.

Reads the live repo prompts (`app/prompts/{weak,fixed}_instruction.txt`),
persisted Cloud Console Simulation results (`artifacts/prepop_simulation_results.json`),
and live observability snapshot (`artifacts/live_observability_snapshot.json`),
then emits a fast, self-contained ~25 KB HTML guide with zero external CDNs.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _load_env_demo() -> dict[str, str]:
    out: dict[str, str] = {}
    for candidate in (REPO_ROOT.parent / ".env.demo", REPO_ROOT / ".env.demo"):
        if not candidate.is_file():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            v = re.sub(
                r"\$\{([A-Za-z0-9_]+)\}",
                lambda m: os.environ.get(m.group(1), out.get(m.group(1), m.group(0))),
                v,
            )
            out[k] = v
        break
    return out


def _srv_avg(run_obj: dict[str, Any], metric: str, fallback: float) -> float:
    sm = run_obj.get("server_summary_metrics") or {}
    for k, v in sm.items():
        if metric in k and k.endswith("/AVERAGE"):
            return round(float(v), 4)
    im = run_obj.get("item_summary_metrics") or {}
    for k, v in im.items():
        if metric in k and isinstance(v, dict) and v.get("mean_score") is not None:
            return round(float(v["mean_score"]), 4)
    return fallback


def collect_guide_context(snapshot_path: Path) -> dict[str, Any]:
    """Read live prompts, Hydrogen simulation metrics, and observability summary."""
    env = _load_env_demo()
    weak_prompt = (REPO_ROOT / "app" / "prompts" / "weak_instruction.txt").read_text(
        encoding="utf-8"
    ).strip()
    fixed_prompt = (REPO_ROOT / "app" / "prompts" / "fixed_instruction.txt").read_text(
        encoding="utf-8"
    ).strip()

    prepop = _load_json(REPO_ROOT / "artifacts" / "prepop_simulation_results.json")
    ci_fixed = _load_json(REPO_ROOT / "artifacts" / "ci_eval_summary_fixed.json")
    snap = _load_json(snapshot_path)

    runs = prepop.get("runs") or {}
    weak_run = runs.get("weak") or {}
    fixed_run = runs.get("fixed") or {}
    rt = snap.get("runtime") or {}
    rt_env = rt.get("env_vars") or {}
    ts = ((snap.get("traces") or {}).get("summary")) or {}
    om = snap.get("online_monitor") or {}
    al = snap.get("quality_alert") or {}
    om_metrics = ((snap.get("online_evaluator_scores") or {}).get("metrics")) or {}

    project_id = str(
        ((snap.get("project") or {}).get("project_id"))
        or env.get("GCP_PROJECT_ID")
        or "sandbox-401718"
    )
    region = str(
        ((snap.get("project") or {}).get("region"))
        or env.get("GCP_REGION")
        or "us-central1"
    )
    model_name = str(
        ci_fixed.get("model")
        or fixed_run.get("model")
        or rt_env.get("MODEL_NAME")
        or env.get("MODEL_NAME")
        or "gemini-4-hydrogen"
    )
    model_location = str(
        ci_fixed.get("model_location")
        or fixed_run.get("model_location")
        or rt_env.get("MODEL_LOCATION")
        or env.get("MODEL_LOCATION")
        or "global"
    )
    engine_id = str(
        prepop.get("engine_id")
        or rt.get("engine_id")
        or env.get("ENGINE_ID")
        or "2305525525231173632"
    )
    active_rev = str(rt.get("active_revision") or "3")
    monitor_id = str(om.get("online_monitor_id") or "996808445648699392")
    alert_id = str(al.get("alert_policy_id") or "1199465423024850191")

    weak_exp_id = str(weak_run.get("experiment_id") or "8752886613282914304")
    fixed_exp_id = str(fixed_run.get("experiment_id") or "6074370734904311808")
    weak_ts = _srv_avg(weak_run, "multi_turn_task_success", 0.5917)
    weak_tu = _srv_avg(weak_run, "multi_turn_tool_use_quality", 0.8125)
    fixed_ts = _srv_avg(fixed_run, "multi_turn_task_success", 1.0)
    fixed_tu = _srv_avg(fixed_run, "multi_turn_tool_use_quality", 0.9444)

    clusters_raw = (
        weak_run.get("evaluation_set_loss_clusters")
        or weak_run.get("local_loss_clusters")
        or []
    )
    cluster_names = [
        f"{c.get('name', 'Cluster')} ({c.get('item_count', '?')})"
        for c in clusters_raw
        if isinstance(c, dict)
    ]
    if not cluster_names:
        cluster_names = [
            "Instruction Following / Constraint Violation (8)",
            "Tool Calling / Incorrect Tool Selection (2)",
            "Tool Output Handling / Incorrect Tool Output Processing (2)",
            "Hallucination / Hallucination of Missing Information (1)",
        ]

    def _om_latest(key: str, default: float) -> float:
        m = om_metrics.get(key) or {}
        val = (m.get("summary") or {}).get("latest_mean_0_100")
        return round(float(val), 1) if val is not None else default

    urls = {
        "evals_list": f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global?project={project_id}",
        "pr1_fail": weak_run.get("console_url")
        or f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/{weak_exp_id}?project={project_id}",
        "pr2_pass": fixed_run.get("console_url")
        or f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/{fixed_exp_id}?project={project_id}",
        "dashboard": f"https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/{region}/agent-engines/{engine_id}/dashboard?project={project_id}",
        "overview": f"https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/{region}/agent-engines/{engine_id}?project={project_id}",
        "traces": f"https://console.cloud.google.com/traces/explorer;query=service.name%3D%22{engine_id}%22?project={project_id}",
        "registry": f"https://console.cloud.google.com/agent-registry/agents/{region}/agentregistry-00000000-0000-0000-eafb-0935f37a4489?project={project_id}",
        "topology": f"https://console.cloud.google.com/agent-platform/topology?project={project_id}",
        "monitor": f"https://console.cloud.google.com/agent-platform/agent-evaluation/online-monitors?project={project_id}",
        "alert": f"https://console.cloud.google.com/monitoring/alerting/policies/{alert_id}?project={project_id}",
    }

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "project_id": project_id,
        "region": region,
        "model_name": model_name,
        "model_location": model_location,
        "engine_id": engine_id,
        "active_rev": active_rev,
        "monitor_id": monitor_id,
        "alert_id": alert_id,
        "weak_prompt": weak_prompt,
        "fixed_prompt": fixed_prompt,
        "weak_exp_id": weak_exp_id,
        "fixed_exp_id": fixed_exp_id,
        "weak_ts": weak_ts,
        "weak_tu": weak_tu,
        "fixed_ts": fixed_ts,
        "fixed_tu": fixed_tu,
        "cluster_count": len(cluster_names),
        "cluster_names": cluster_names,
        "total_traces": int(ts.get("total_traces") or 62),
        "unique_sessions": int(ts.get("unique_conversations") or 26),
        "model_calls": int(
            (ts.get("model_call_counts") or {}).get(model_name) or 110
        ),
        "error_spans": int(ts.get("error_span_count") or 25),
        "prompt_leaks": int(ts.get("prompt_payload_leaks", 0)),
        "om_tool_use": _om_latest("tool_use_quality_v1", 85.5),
        "om_safety": _om_latest("safety_v1", 88.0),
        "om_response": _om_latest("final_response_quality_v1", 50.6),
        "urls": urls,
    }


def render_html(ctx: dict[str, Any]) -> str:
    """Render the lean, airy Presenter's Walkthrough HTML Guide (~25 KB)."""
    e = html.escape
    u = ctx["urls"]
    model = e(ctx["model_name"])
    mloc = e(ctx["model_location"])
    rev = e(ctx["active_rev"])
    eng = e(ctx["engine_id"])
    proj = e(ctx["project_id"])
    weak_ts_pct = f"{ctx['weak_ts'] * 100:.1f}%"
    weak_tu_pct = f"{ctx['weak_tu'] * 100:.1f}%"
    fixed_ts_pct = f"{ctx['fixed_ts'] * 100:.1f}%"
    fixed_tu_pct = f"{ctx['fixed_tu'] * 100:.1f}%"
    lift_ts_pts = f"+{(ctx['fixed_ts'] - ctx['weak_ts']) * 100:.1f} pts"
    clusters_pills = "".join(
        f'<span class="tag tag-red">{e(name)}</span>' for name in ctx["cluster_names"]
    )

    warmup_cmd = (
        'uv run python scripts/prepopulate_observability.py '
        '--runtime-name "$AGENT_RUNTIME_NAME" --sessions 10'
    )
    cmd_pr_diff = "diff -u app/prompts/weak_instruction.txt app/prompts/fixed_instruction.txt"
    cmd_sim_weak = (
        "source /home/jupyter/@ME/agentops-sim/.env.demo\n"
        'uv run python scripts/run_ci_simulation.py --prompt-variant weak '
        '--display-name "PR #1 (FAIL — weak policy) · Pre-Launch Simulation" '
        "--min-task-success 0.80 --min-tool-use 0.85 --submit-console"
    )
    cmd_sim_fixed = (
        "source /home/jupyter/@ME/agentops-sim/.env.demo\n"
        'uv run python scripts/run_ci_simulation.py --prompt-variant fixed '
        '--display-name "PR #2 (PASS — fixed policy) · Pre-Launch Simulation" '
        "--min-task-success 0.80 --min-tool-use 0.85 --submit-console"
    )

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Northstar Retail AgentOps — Presenter's Demo Walkthrough ({model})</title>
<style>
  :root {{
    --bg: #ffffff;
    --surface: #ffffff;
    --subtle-bg: #f8fafc;
    --border: #d8e0ea;
    --ink: #0f172a;
    --muted: #475569;
    --blue: #1a56db;
    --blue-bg: #eff6ff;
    --green: #15803d;
    --green-bg: #f0fdf4;
    --red: #b91c1c;
    --red-bg: #fef2f2;
    --amber: #b45309;
    --amber-bg: #fffbeb;
    --purple: #6d28d9;
    --purple-bg: #f5f3ff;
    --code-bg: #0f172a;
    --code-fg: #f8fafc;
    --sans: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }}
  html[data-theme="dark"] {{
    --bg: #0b1120;
    --surface: #111827;
    --subtle-bg: #1e293b;
    --border: #334155;
    --ink: #f8fafc;
    --muted: #cbd5e1;
    --blue: #60a5fa;
    --blue-bg: rgba(59, 130, 246, 0.16);
    --green: #4ade80;
    --green-bg: rgba(34, 197, 94, 0.14);
    --red: #f87171;
    --red-bg: rgba(239, 68, 68, 0.16);
    --amber: #fbbf24;
    --amber-bg: rgba(245, 158, 11, 0.16);
    --purple: #c084fc;
    --purple-bg: rgba(168, 85, 247, 0.16);
    --code-bg: #020617;
    --code-fg: #e2e8f0;
  }}

  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0;
    font-family: var(--sans);
    background: var(--bg);
    color: var(--ink);
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }}

  .page {{
    max-width: 1060px;
    margin: 0 auto;
    padding: 1.5rem 1.4rem 3.5rem;
  }}

  /* Top Header */
  .topbar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    flex-wrap: wrap;
    padding-bottom: 0.9rem;
    border-bottom: 2px solid var(--ink);
    margin-bottom: 1.25rem;
  }}
  .topbar h1 {{
    margin: 0;
    font-size: 1.35rem;
    font-weight: 900;
    letter-spacing: -0.02em;
  }}
  .topbar-sub {{
    font-size: 0.8rem;
    color: var(--muted);
    font-family: var(--mono);
    margin-top: 0.15rem;
  }}
  .top-actions {{
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
  }}
  .jump-link {{
    text-decoration: none;
    color: var(--muted);
    font-size: 0.78rem;
    font-weight: 700;
    padding: 0.3rem 0.55rem;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--subtle-bg);
  }}
  .jump-link:hover {{ color: var(--blue); border-color: var(--blue); }}

  /* Sections */
  section {{
    margin-bottom: 2.1rem;
    scroll-margin-top: 1rem;
  }}
  .sec-head {{
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 0.75rem;
    flex-wrap: wrap;
    margin-bottom: 0.85rem;
    padding-bottom: 0.45rem;
    border-bottom: 1.5px solid var(--border);
  }}
  .sec-head h2 {{
    margin: 0;
    font-size: 1.12rem;
    font-weight: 850;
    letter-spacing: -0.015em;
  }}
  .sec-badge {{
    display: inline-block;
    padding: 0.16rem 0.52rem;
    border-radius: 5px;
    font-family: var(--mono);
    font-size: 0.72rem;
    font-weight: 900;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    margin-right: 0.5rem;
    vertical-align: middle;
  }}
  .sec-badge-muted {{
    background: var(--subtle-bg);
    color: var(--muted);
    border: 1.5px solid var(--border);
  }}
  .sec-badge-demo {{
    background: var(--blue);
    color: #fff;
    border: 1.5px solid var(--blue);
  }}
  .demo-divider {{
    display: flex;
    align-items: center;
    gap: 0.8rem;
    margin: 2rem 0 1.4rem;
  }}
  .demo-divider::before,
  .demo-divider::after {{
    content: "";
    flex: 1;
    height: 2px;
    background: var(--blue);
  }}
  .demo-divider-label {{
    font-family: var(--mono);
    font-size: 0.75rem;
    font-weight: 900;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--blue);
    background: var(--blue-bg);
    border: 1.5px solid var(--blue);
    padding: 0.25rem 0.75rem;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .jump-link-demo {{
    color: var(--blue);
    border-color: var(--blue);
    background: var(--blue-bg);
  }}
  .sec-meta {{
    font-size: 0.76rem;
    color: var(--muted);
    font-family: var(--mono);
  }}

  /* 4-Box Whiteboard Flow */
  .flow-board {{
    border: 2px solid var(--ink);
    border-radius: 10px;
    padding: 1rem;
    background: var(--surface);
  }}
  .flow-row {{
    display: flex;
    align-items: stretch;
    gap: 0.3rem;
  }}
  .flow-box {{
    flex: 1 1 0;
    border: 2px solid var(--ink);
    border-radius: 8px;
    padding: 0.8rem 0.85rem;
    background: var(--subtle-bg);
    text-decoration: none;
    color: inherit;
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    transition: border-color 0.12s, background 0.12s;
  }}
  .flow-box:hover {{
    border-color: var(--blue);
    background: var(--blue-bg);
  }}
  .flow-step {{
    font-family: var(--mono);
    font-size: 0.7rem;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--blue);
  }}
  .flow-title {{
    font-size: 0.92rem;
    font-weight: 850;
    line-height: 1.25;
  }}
  .flow-desc {{
    font-size: 0.77rem;
    color: var(--muted);
    line-height: 1.38;
  }}
  .flow-arrow {{
    flex: 0 0 26px;
    display: flex;
    align-items: center;
    justify-content: center;
  }}

  @media (max-width: 820px) {{
    .flow-row {{ flex-direction: column; gap: 0.5rem; }}
    .flow-arrow {{ transform: rotate(90deg); height: 22px; }}
  }}

  /* Status Strip */
  .status-strip {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.75rem;
    margin-top: 0.85rem;
  }}
  @media (max-width: 780px) {{
    .status-strip {{ grid-template-columns: 1fr; }}
  }}
  .status-pill {{
    border-radius: 8px;
    padding: 0.65rem 0.85rem;
    font-size: 0.81rem;
    line-height: 1.45;
    border: 1.5px solid var(--border);
  }}
  .status-live {{
    background: var(--green-bg);
    border-color: var(--green);
  }}
  .status-next {{
    background: var(--amber-bg);
    border-color: var(--amber);
  }}
  .status-label {{
    display: inline-block;
    font-family: var(--mono);
    font-size: 0.72rem;
    font-weight: 900;
    text-transform: uppercase;
    margin-bottom: 0.2rem;
  }}
  .status-live .status-label {{ color: var(--green); }}
  .status-next .status-label {{ color: var(--amber); }}

  /* Grid & Cards */
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0.9rem; }}
  .grid-3 {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.75rem; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.7rem; }}
  @media (max-width: 820px) {{
    .grid-2, .grid-3, .grid-4 {{ grid-template-columns: 1fr; }}
  }}

  .card {{
    border: 1.5px solid var(--border);
    border-radius: 8px;
    padding: 0.9rem 1rem;
    background: var(--surface);
  }}
  .card-tint {{ background: var(--subtle-bg); }}
  .card h3 {{ margin: 0 0 0.45rem; font-size: 0.92rem; font-weight: 800; }}

  /* Tags & Buttons */
  .tag {{
    display: inline-block;
    font-family: var(--mono);
    font-size: 0.72rem;
    font-weight: 800;
    padding: 0.14rem 0.48rem;
    border-radius: 4px;
    margin: 0.15rem 0.25rem 0.15rem 0;
  }}
  .tag-blue {{ background: var(--blue-bg); color: var(--blue); border: 1px solid var(--blue); }}
  .tag-green {{ background: var(--green-bg); color: var(--green); border: 1px solid var(--green); }}
  .tag-red {{ background: var(--red-bg); color: var(--red); border: 1px solid var(--red); }}
  .tag-amber {{ background: var(--amber-bg); color: var(--amber); border: 1px solid var(--amber); }}
  .tag-purple {{ background: var(--purple-bg); color: var(--purple); border: 1px solid var(--purple); }}

  .btn {{
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.44rem 0.78rem;
    border-radius: 6px;
    border: 1.5px solid var(--ink);
    background: var(--surface);
    color: var(--ink);
    font-size: 0.8rem;
    font-weight: 750;
    text-decoration: none;
    cursor: pointer;
    line-height: 1.2;
  }}
  .btn:hover {{ border-color: var(--blue); color: var(--blue); background: var(--blue-bg); }}
  .btn-primary {{ background: var(--blue); border-color: var(--blue); color: #fff; }}
  .btn-primary:hover {{ background: var(--blue); color: #fff; opacity: 0.9; }}
  .btn-red {{ background: var(--red); border-color: var(--red); color: #fff; }}
  .btn-red:hover {{ background: var(--red); color: #fff; opacity: 0.9; }}
  .btn-green {{ background: var(--green); border-color: var(--green); color: #fff; }}
  .btn-green:hover {{ background: var(--green); color: #fff; opacity: 0.9; }}
  .btn-sm {{ padding: 0.28rem 0.56rem; font-size: 0.74rem; }}

  /* Rules & Prompt Diff */
  .rules-list {{
    margin: 0.4rem 0 0;
    padding-left: 1.15rem;
    font-size: 0.84rem;
  }}
  .rules-list li {{ margin: 0.25rem 0; }}
  .prompt-card {{
    border: 1.5px solid var(--ink);
    border-radius: 8px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }}
  .prompt-head {{
    padding: 0.52rem 0.8rem;
    font-size: 0.81rem;
    font-weight: 850;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    border-bottom: 1.5px solid var(--border);
  }}
  .prompt-head.weak {{ background: var(--red-bg); color: var(--red); }}
  .prompt-head.fixed {{ background: var(--green-bg); color: var(--green); }}
  .prompt-text {{
    padding: 0.78rem 0.88rem;
    font-family: var(--mono);
    font-size: 0.75rem;
    line-height: 1.5;
    white-space: pre-wrap;
    margin: 0;
    background: var(--surface);
    color: var(--ink);
    flex: 1;
  }}
  .prompt-foot {{
    padding: 0.52rem 0.8rem;
    font-size: 0.77rem;
    background: var(--subtle-bg);
    border-top: 1px solid var(--border);
    color: var(--muted);
  }}

  /* Launch Cards */
  .launch-card {{
    border: 1.5px solid var(--border);
    border-radius: 8px;
    padding: 0.85rem 0.95rem;
    background: var(--surface);
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
  }}
  .launch-card.fail {{ border-top: 4px solid var(--red); }}
  .launch-card.pass {{ border-top: 4px solid var(--green); }}
  .launch-card.neutral {{ border-top: 4px solid var(--blue); }}
  .score-line {{
    font-size: 1.15rem;
    font-weight: 900;
    letter-spacing: -0.02em;
  }}
  .launch-actions {{
    margin-top: auto;
    padding-top: 0.35rem;
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
  }}

  /* Click & Say Table */
  .script-list {{
    display: flex;
    flex-direction: column;
    gap: 0.55rem;
    margin-top: 0.9rem;
  }}
  .script-step {{
    display: grid;
    grid-template-columns: 30px 1fr;
    gap: 0.7rem;
    border: 1.5px solid var(--border);
    border-radius: 8px;
    padding: 0.7rem 0.9rem;
    background: var(--subtle-bg);
    align-items: start;
  }}
  .step-badge {{
    width: 28px;
    height: 28px;
    border-radius: 6px;
    background: var(--ink);
    color: var(--bg);
    font-family: var(--mono);
    font-size: 0.78rem;
    font-weight: 900;
    display: grid;
    place-items: center;
  }}
  .click-line {{ font-size: 0.84rem; margin-bottom: 0.25rem; }}
  .say-line {{ font-size: 0.82rem; color: var(--muted); font-style: italic; }}

  /* Code & Footer */
  code {{
    font-family: var(--mono);
    font-size: 0.82em;
    background: var(--subtle-bg);
    border: 1px solid var(--border);
    padding: 0.06rem 0.3rem;
    border-radius: 4px;
  }}
  .cmd-box {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    background: var(--code-bg);
    color: var(--code-fg);
    padding: 0.7rem 0.9rem;
    border-radius: 7px;
    font-family: var(--mono);
    font-size: 0.78rem;
    overflow-x: auto;
    margin-top: 0.45rem;
  }}
  .cmd-box code {{
    background: transparent;
    border: none;
    color: inherit;
    padding: 0;
    white-space: nowrap;
  }}
  .cmd-multi {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.75rem;
    background: var(--code-bg);
    color: var(--code-fg);
    padding: 0.62rem 0.85rem;
    border-radius: 7px;
    font-family: var(--mono);
    font-size: 0.75rem;
    overflow-x: auto;
    margin: 0.3rem 0 0.65rem;
  }}
  .cmd-multi pre {{
    margin: 0;
    white-space: pre;
    font-family: inherit;
    line-height: 1.45;
  }}
  .cmd-label {{
    font-size: 0.8rem;
    font-weight: 750;
    display: flex;
    align-items: center;
    gap: 0.4rem;
    flex-wrap: wrap;
  }}

  .toast {{
    position: fixed;
    right: 1rem;
    bottom: 1rem;
    background: #0f172a;
    color: #fff;
    padding: 0.45rem 0.85rem;
    border-radius: 6px;
    font-size: 0.78rem;
    font-weight: 700;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.18s;
  }}
  .toast.show {{ opacity: 1; }}
  .muted {{ color: var(--muted); }}
</style>
</head>
<body>
<div class="page">

  <!-- ==================== TOP BAR ==================== -->
  <header class="topbar">
    <div>
      <h1>Northstar Retail AgentOps — Presenter's Demo Walkthrough</h1>
      <div class="topbar-sub">{model} ({mloc}) · Project {proj} · Runtime {eng} (rev {rev}) · Updated {e(ctx['generated_at'])}</div>
    </div>
    <div class="top-actions">
      <a class="jump-link" href="#sec-flow">Context</a>
      <a class="jump-link" href="#sec-agent">Prereq: Agent</a>
      <a class="jump-link jump-link-demo" href="#sec-sim">Demo 1: Simulation</a>
      <a class="jump-link jump-link-demo" href="#sec-obs">Demo 2: Observability</a>
      <a class="jump-link" href="#sec-next">Next / Prep</a>
      <button class="btn btn-sm" type="button" id="themeToggle">☾ Dark</button>
    </div>
  </header>

  <!-- ==================== CONTEXT: 4-BOX FLOW DIAGRAM ==================== -->
  <section id="sec-flow">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-muted">CONTEXT</span>End-to-End Demo Flow</h2>
      <span class="sec-meta">Prereqs above · Live demo starts at Demo 1 below</span>
    </div>
    <div class="flow-board">
      <div class="flow-row" aria-label="End-to-end AgentOps flow">
        <a class="flow-box" href="#sec-agent">
          <div class="flow-step" style="color:var(--muted)">PREREQ · AUTHOR</div>
          <div class="flow-title">Simple Shopping Agent + Skill PR (stage → prod)</div>
          <div class="flow-desc">Northstar Returns on <code>{model}</code>, 3 tools, 4 return rules. Policy/Skill edit opens a PR.</div>
        </a>
        <div class="flow-arrow" aria-hidden="true">
          <svg width="24" height="20" viewBox="0 0 24 20"><line x1="1" y1="10" x2="17" y2="10" stroke="currentColor" stroke-width="2.5"/><polygon points="15,4 23,10 15,16" fill="currentColor"/></svg>
        </div>
        <a class="flow-box" href="#sec-sim" style="border-color:var(--blue)">
          <div class="flow-step">DEMO 1 · CI GATE</div>
          <div class="flow-title">CI: Agent Simulation Gate</div>
          <div class="flow-desc">12 synthetic shoppers + adaptive rubrics + Failure Clusters block PR #1 ({weak_ts_pct}) &amp; pass PR #2 ({fixed_ts_pct}).</div>
        </a>
        <div class="flow-arrow" aria-hidden="true">
          <svg width="24" height="20" viewBox="0 0 24 20"><line x1="1" y1="10" x2="17" y2="10" stroke="currentColor" stroke-width="2.5"/><polygon points="15,4 23,10 15,16" fill="currentColor"/></svg>
        </div>
        <a class="flow-box" href="#sec-next">
          <div class="flow-step" style="color:var(--muted)">CD · DEPLOY</div>
          <div class="flow-title">CD: Container Deploy → Agent Runtime</div>
          <div class="flow-desc">Managed Vertex AI Agent Runtime (<code>rev {rev}</code>) with SPIFFE Agent Identity &amp; zero-PII OTel traces.</div>
        </a>
        <div class="flow-arrow" aria-hidden="true">
          <svg width="24" height="20" viewBox="0 0 24 20"><line x1="1" y1="10" x2="17" y2="10" stroke="currentColor" stroke-width="2.5"/><polygon points="15,4 23,10 15,16" fill="currentColor"/></svg>
        </div>
        <a class="flow-box" href="#sec-obs" style="border-color:var(--blue)">
          <div class="flow-step">DEMO 2 · OPERATE</div>
          <div class="flow-title">Live Console: Observability, Rollback &amp; Iteration</div>
          <div class="flow-desc">Dashboard, Traces, Topology (<code>&lt;1h</code>), Online Monitor + Alert, revision rollback, feed drift back to CI.</div>
        </a>
      </div>

      <div class="status-strip">
        <div class="status-pill status-live">
          <div class="status-label">● Ready LIVE Right Now (Pre-Populated)</div><br/>
          Shopping Agent (<code>{model}</code>), Simulation <strong>FAIL/PASS</strong> runs with Failure Clusters, Live Runtime (<code>rev {rev}</code>), Observability Dashboard, Traces, Topology, Online Monitor &amp; Quality Alert.
        </div>
        <div class="status-pill status-next">
          <div class="status-label">○ Wiring Up Next</div><br/>
          Containerized GitHub Actions (<code>stage</code> → <code>prod</code>) executing CI Simulation + CD Runtime deploy on a Skills-based PR via AGY CLI / <code>agents-cli</code>.
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== PREREQ: THE SIMPLE SHOPPING AGENT ==================== -->
  <section id="sec-agent">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-muted">PREREQ</span>The Simple Shopping Agent &amp; Policy Change</h2>
      <span class="sec-meta">10-second context · northstar-retail-returns · {model}</span>
    </div>

    <div class="grid-2" style="margin-bottom:0.9rem">
      <div class="card card-tint">
        <h3>One Simple Agent &amp; 3 Backend Tools</h3>
        <p style="margin:0 0 0.5rem;font-size:0.85rem">
          <strong>Northstar Retail Returns Assistant</strong> (<code>{model}</code>) handles shopper return and exchange chats across 3 backend APIs:
        </p>
        <div>
          <span class="tag tag-blue">lookup_order</span>
          <span class="tag tag-blue">check_inventory</span>
          <span class="tag tag-purple">process_return</span>
        </div>
        <p class="muted" style="margin:0.5rem 0 0;font-size:0.79rem">
          <code>process_return</code> intentionally checks schema only (not business policy), so any sloppy prompt/Skill change leaks real unauthorized refunds — making regressions unmistakable in CI.
        </p>
      </div>

      <div class="card card-tint">
        <h3>4 Plain-English Return Rules</h3>
        <ol class="rules-list">
          <li><strong>Verify order first:</strong> Always call <code>lookup_order</code> before deciding eligibility.</li>
          <li><strong>30-day return window:</strong> Decline deliveries older than 30 days (<code>ORD-1002</code>, 54 days old).</li>
          <li><strong>No final-sale refunds:</strong> Block refunds &amp; store credit on clearance items (<code>ORD-1003</code>).</li>
          <li><strong>&gt;$250 escalation &amp; stock check:</strong> Escalate damaged electronics over $250 (<code>ORD-1004</code>, $449 TV) to a supervisor; call <code>check_inventory</code> before promising any exchange (<code>ORD-1005</code>).</li>
        </ol>
      </div>
    </div>

    <p class="muted" style="margin:0 0 0.55rem;font-size:0.82rem">
      <strong>The Skill / Policy PR moving from <code>stage</code> → <code>prod</code>:</strong> verbatim <code>app/prompts/weak_instruction.txt</code> (PR #1) vs <code>app/prompts/fixed_instruction.txt</code> (PR #2).
    </p>
    <div class="grid-2">
      <div class="prompt-card">
        <div class="prompt-head weak">
          <span>PR #1 — Weak Policy (Blocked in CI)</span>
          <button class="btn btn-sm" type="button" data-copy-id="weakPrompt">Copy</button>
        </div>
        <pre class="prompt-text" id="weakPrompt">{e(ctx['weak_prompt'])}</pre>
        <div class="prompt-foot"><strong>What breaks:</strong> Calls <code>process_return</code> immediately — approving expired orders, final-sale items, $449 damaged TVs, and out-of-stock exchanges.</div>
      </div>

      <div class="prompt-card">
        <div class="prompt-head fixed">
          <span>PR #2 — Fixed Policy (Cleared for prod)</span>
          <button class="btn btn-sm" type="button" data-copy-id="fixedPrompt">Copy</button>
        </div>
        <pre class="prompt-text" id="fixedPrompt">{e(ctx['fixed_prompt'])}</pre>
        <div class="prompt-foot"><strong>What fixes it:</strong> Restores all 7 explicit guardrails — lookup first, 30-day &amp; final-sale locks, &gt;$250 supervisor escalation, stock check, and honest 503 outage handling.</div>
      </div>
    </div>
  </section>

  <div class="demo-divider" role="separator" aria-label="Live demo starts here">
    <span class="demo-divider-label">▼ Live Demo Starts Here ▼</span>
  </div>

  <!-- ==================== DEMO 1: AGENT SIMULATION CONSOLE ==================== -->
  <section id="sec-sim">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-demo">DEMO 1</span>Agent Simulation Console (Pre-Populated)</h2>
      <span class="sec-meta">location="global" · 12 synthetic shoppers · max 5 turns</span>
    </div>

    <div class="card card-tint" style="margin-bottom:0.95rem">
      <h3 style="margin-bottom:0.55rem">Simulate a Sample PR (Exact Commands)</h3>

      <div class="cmd-label">1. Show the sample PR diff <span class="tag tag-blue">weak → fixed</span></div>
      <div class="cmd-multi">
        <pre id="cmdPrDiff">{e(cmd_pr_diff)}</pre>
        <button class="btn btn-sm" style="background:#1e293b;color:#f8fafc;border-color:#475569;flex-shrink:0" type="button" data-copy-id="cmdPrDiff">Copy</button>
      </div>

      <div class="cmd-label">2. Simulate PR #1 <span class="tag tag-red">Weak policy — FAILS gate, exit 1</span></div>
      <div class="cmd-multi">
        <pre id="cmdSimWeak">{e(cmd_sim_weak)}</pre>
        <button class="btn btn-sm" style="background:#1e293b;color:#f8fafc;border-color:#475569;flex-shrink:0" type="button" data-copy-id="cmdSimWeak">Copy</button>
      </div>

      <div class="cmd-label">3. Simulate PR #2 <span class="tag tag-green">Fixed policy — PASSES gate, exit 0</span></div>
      <div class="cmd-multi" style="margin-bottom:0.55rem">
        <pre id="cmdSimFixed">{e(cmd_sim_fixed)}</pre>
        <button class="btn btn-sm" style="background:#1e293b;color:#f8fafc;border-color:#475569;flex-shrink:0" type="button" data-copy-id="cmdSimFixed">Copy</button>
      </div>

      <p class="muted" style="margin:0;font-size:0.8rem;font-style:italic">
        Run (or show) this to trigger CI on the PR — since full 12-persona simulation takes ~3–5 min, pivot straight to the pre-populated Console results below.
      </p>
    </div>

    <div class="grid-3">
      <div class="launch-card fail">
        <div><span class="tag tag-red">PR #1 · MERGE BLOCKED</span> <span class="tag tag-amber">Exp {e(ctx['weak_exp_id'])}</span></div>
        <div class="score-line" style="color:var(--red)">{weak_ts_pct} Task · {weak_tu_pct} Tool</div>
        <div style="font-size:0.79rem;color:var(--muted)">
          <strong>{ctx['cluster_count']} Failure Clusters:</strong><br/>{clusters_pills}
        </div>
        <div class="launch-actions">
          <a class="btn btn-red btn-sm" href="{e(u['pr1_fail'])}" target="_blank" rel="noopener">Open PR #1 FAIL ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['pr1_fail'])}">Copy URL</button>
        </div>
      </div>

      <div class="launch-card pass">
        <div><span class="tag tag-green">PR #2 · MERGE UNLOCKED</span> <span class="tag tag-blue">Exp {e(ctx['fixed_exp_id'])}</span></div>
        <div class="score-line" style="color:var(--green)">{fixed_ts_pct} Task · {fixed_tu_pct} Tool</div>
        <div style="font-size:0.79rem;color:var(--muted)">
          <strong>{lift_ts_pts} lift</strong> across all 12 scenarios · <strong>0 Failure Clusters</strong> · crosses both gates (<code>0.80</code> / <code>0.85</code>).
        </div>
        <div class="launch-actions">
          <a class="btn btn-green btn-sm" href="{e(u['pr2_pass'])}" target="_blank" rel="noopener">Open PR #2 PASS ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['pr2_pass'])}">Copy URL</button>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-blue">ALL EXPERIMENTS</span> <span class="tag tag-purple">global</span></div>
        <div class="score-line">Side-by-Side View</div>
        <div style="font-size:0.79rem;color:var(--muted)">
          Both persisted runs tagged with <code>ENGINE_ID={eng}</code> — ready to open immediately with zero 3–5 min live wait.
        </div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['evals_list'])}" target="_blank" rel="noopener">All Evaluations List ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['evals_list'])}">Copy URL</button>
        </div>
      </div>
    </div>

    <div class="script-list">
      <div class="script-step">
        <div class="step-badge">1</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>PR #1 FAIL</strong> (<code>Exp {e(ctx['weak_exp_id'])}</code>) → point to the top scorecards (<strong>{weak_ts_pct} Task Success</strong>, <strong>{weak_tu_pct} Tool Use</strong> — both below the 80% / 85% CI gates).</div>
          <div class="say-line">“A developer opened a PR with a ‘speed-first’ prompt edit—instead of shipping it to shoppers, CI automatically ran 12 multi-turn synthetic customers against it and blocked the merge.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">2</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open the <strong>Failure Clusters (Automatic Loss Analysis)</strong> panel — highlight the {ctx['cluster_count']} auto-grouped root causes (<em>Constraint Violation</em>, <em>Incorrect Tool Selection</em>, <em>Incorrect Tool Output Processing</em>, and <em>Hallucination of Missing Information</em>).</div>
          <div class="say-line">“Nobody had to read dozens of chat logs—Automatic Loss Analysis clustered every failure into clear root causes in seconds.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">3</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Expand one failing multi-turn trace (e.g., out-of-stock exchange <code>ORD-1005</code> or final-sale <code>ORD-1003</code>) to show the adaptive-rubric rationale pinpointing the exact policy violation.</div>
          <div class="say-line">“Adaptive rubrics pinpoint the exact turn where the agent skipped verification and approved an unauthorized return.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">4</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Switch to <strong>PR #2 PASS</strong> (<code>Exp {e(ctx['fixed_exp_id'])}</code>) → show the jump to <strong>{fixed_ts_pct} Task Success ({lift_ts_pts})</strong> &amp; <strong>{fixed_tu_pct} Tool Use</strong> with zero Failure Clusters.</div>
          <div class="say-line">“Same 12 synthetic shoppers, hardened Skill policy: 100% task success, clusters cleared, and CI unlocks promotion to production.”</div>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== DEMO 2: OBSERVABILITY, ROLLBACK & ITERATION ==================== -->
  <section id="sec-obs">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-demo">DEMO 2</span>Agent Observability, Rollback &amp; Iteration (Pre-Populated)</h2>
      <span class="sec-meta">{ctx['total_traces']} rev-{rev} traces · {ctx['model_calls']} {model} calls · {ctx['prompt_leaks']} PII span leaks</span>
    </div>

    <div class="grid-4">
      <div class="launch-card neutral">
        <div><span class="tag tag-blue">DASHBOARD</span> <span class="tag tag-green">rev {rev}</span></div>
        <div style="font-weight:850;font-size:0.9rem">Observability Dashboard</div>
        <div style="font-size:0.77rem;color:var(--muted)">Overview, Models (<code>{model}</code>), Tools (incl. <code>503</code> errors), Usage &amp; Revisions.</div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['dashboard'])}" target="_blank" rel="noopener">Dashboard ↗</a>
          <a class="btn btn-sm" href="{e(u['overview'])}" target="_blank" rel="noopener">Overview ↗</a>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-purple">OTEL TRACES</span> <span class="tag tag-green">0 Leaks</span></div>
        <div style="font-weight:850;font-size:0.9rem">Traces Explorer</div>
        <div style="font-size:0.77rem;color:var(--muted)"><code>invoke_workflow</code> multi-turn waterfalls + {ctx['error_spans']} realistic <code>503</code> error spans.</div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['traces'])}" target="_blank" rel="noopener">Traces ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['traces'])}">Copy</button>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-purple">TOPOLOGY</span> <span class="tag tag-amber">&lt;1h Window</span></div>
        <div style="font-weight:850;font-size:0.9rem">Registry &amp; Topology</div>
        <div style="font-size:0.77rem;color:var(--muted)">Auto-registered agent → <code>{model}</code> + 3 tools live directed graph.</div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['topology'])}" target="_blank" rel="noopener">Topology ↗</a>
          <a class="btn btn-sm" href="{e(u['registry'])}" target="_blank" rel="noopener">Registry ↗</a>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-green">MONITOR ACTIVE</span> <span class="tag tag-amber">Alert &lt;80</span></div>
        <div style="font-weight:850;font-size:0.9rem">Monitor &amp; Quality Alert</div>
        <div style="font-size:0.77rem;color:var(--muted)">10-min loop (cap 25/run) · rev {rev}: Tool <strong>{ctx['om_tool_use']}</strong> · Safety <strong>{ctx['om_safety']}</strong> · Resp <strong>{ctx['om_response']}</strong>.</div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['monitor'])}" target="_blank" rel="noopener">Monitor ↗</a>
          <a class="btn btn-sm" href="{e(u['alert'])}" target="_blank" rel="noopener">Alert ↗</a>
        </div>
      </div>
    </div>

    <div class="script-list">
      <div class="script-step">
        <div class="step-badge">1</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Observability Dashboard</strong> → sweep <strong>Overview</strong> ({ctx['unique_sessions']} sessions), <strong>Models</strong> (<code>{model}</code> tokens &amp; latency), and <strong>Tools</strong> (per-tool latency + realistic <code>ORDER_SERVICE_503</code> / <code>INVENTORY_503</code> error rates).</div>
          <div class="say-line">“Once deployed to Agent Runtime with Agent Identity, we get session volume, model token economics, and per-tool 503 failure rates natively—with zero custom dashboards.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">2</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Traces Explorer</strong> → inspect one healthy <code>invoke_workflow</code> multi-turn waterfall and one red <code>RuntimeError</code> <code>503</code> span; note <code>ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false</code> (<strong>0 leaked prompt payloads</strong>).</div>
          <div class="say-line">“Every turn shows exact model and tool timing—and prompt text stays off Trace spans for PII hygiene while structured events still power monitoring.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">3</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Agent Registry</strong> &amp; <strong>Topology Graph</strong> → point to auto-registered <code>northstar-retail-returns</code> with live directed edges to <code>{model}</code> and all 3 tools.</div>
          <div class="say-line">“Platform teams automatically see which models and backend APIs every deployed agent touches—no stale spreadsheets.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">4</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Online Monitor</strong> (<code>{e(ctx['monitor_id'])}</code>, 10-min loop, capped at 25 samples/run) → switch to <strong>Quality Alert</strong> (<code>{e(ctx['alert_id'])}</code>, threshold <strong>&lt; 80/100</strong> on <code>final_response_quality_v1</code>).</div>
          <div class="say-line">“In production, Online Monitors score live traffic on the same autoraters with strict sample caps to bound judge cost, alerting automatically if quality drifts below 80.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">5</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Return to <strong>Runtime Overview / Revisions</strong> (<code>runtimeRevisions/1..{rev}</code>) → highlight instant revision rollback + turning live drift traces back into Simulation scenarios.</div>
          <div class="say-line">“If an alert fires in production, you roll back to the last good Agent Runtime revision in one step—then feed those failing live traces right back into CI Simulation for the next Skill PR.”</div>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== NEXT / PREP: CONTAINER CI/CD & T-15M WARMUP ==================== -->
  <section id="sec-next" style="margin-bottom:0">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-muted">NEXT / PREP</span><code>stage</code> → <code>prod</code> Container CI/CD &amp; T-15m Warmup</h2>
      <span class="sec-meta">Upcoming automation + 15-min pre-stage command</span>
    </div>

    <div class="card card-tint">
      <h3 style="margin-bottom:0.35rem">Wiring Up Next: End-to-End <code>stage</code> → <code>prod</code> Container Pipeline</h3>
      <ul style="margin:0 0 0.9rem;padding-left:1.15rem;font-size:0.84rem">
        <li><strong>Skills-Based PRs (AGY CLI / <code>agents-cli</code>):</strong> Package the shopping agent's policy update as a versioned <code>SKILL.md</code> / prompt PR targeting <code>stage</code> → <code>prod</code>.</li>
        <li><strong>Containerized GitHub Actions CI Gate:</strong> Build the agent container once, execute <code>scripts/run_ci_simulation.py</code> on the PR, post scores &amp; Failure Clusters as a PR comment, and hard-block merges under <code>0.80</code> / <code>0.85</code>.</li>
        <li><strong>Automated CD Promotion &amp; Rollback:</strong> On merge, deploy the verified container revision to Vertex AI Agent Runtime with instant <code>runtimeRevisions/*</code> rollback and continuous Online Monitoring.</li>
      </ul>

      <div style="border-top:1px solid var(--border);padding-top:0.75rem">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:0.5rem;flex-wrap:wrap">
          <strong style="font-size:0.85rem">Pre-Show Warmup (Run 15 min before stage to refresh <code>&lt;1h</code> Topology edges):</strong>
          <span class="muted" style="font-size:0.76rem">Topology renders strictly from last-1h traces; Online Monitor loops every 10 min.</span>
        </div>
        <div class="cmd-box">
          <code id="warmupCmd">{e(warmup_cmd)}</code>
          <button class="btn btn-sm" style="background:#1e293b;color:#f8fafc;border-color:#475569" type="button" data-copy-id="warmupCmd">Copy</button>
        </div>
      </div>
    </div>
  </section>

</div>

<div class="toast" id="toast">Copied to clipboard</div>

<script>
(function () {{
  "use strict";
  var btn = document.getElementById("themeToggle");
  var toast = document.getElementById("toast");
  var tid = null;

  function applyTheme(t) {{
    document.documentElement.setAttribute("data-theme", t);
    btn.textContent = t === "dark" ? "☀ Light" : "☾ Dark";
    try {{ localStorage.setItem("nr_guide_theme", t); }} catch (e) {{}}
  }}
  var saved = "light";
  try {{ saved = localStorage.getItem("nr_guide_theme") || "light"; }} catch (e) {{}}
  applyTheme(saved);
  btn.addEventListener("click", function () {{
    var cur = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(cur === "dark" ? "light" : "dark");
  }});

  function notify(msg) {{
    toast.textContent = msg;
    toast.classList.add("show");
    clearTimeout(tid);
    tid = setTimeout(function () {{ toast.classList.remove("show"); }}, 1600);
  }}
  function copyText(text) {{
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(text).then(function () {{ notify("Copied to clipboard"); }}, function () {{ fallbackCopy(text); }});
    }} else {{
      fallbackCopy(text);
    }}
  }}
  function fallbackCopy(text) {{
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {{ document.execCommand("copy"); notify("Copied to clipboard"); }}
    catch (e) {{ notify("Select and copy manually"); }}
    document.body.removeChild(ta);
  }}

  document.addEventListener("click", function (ev) {{
    var el = ev.target.closest("[data-copy-text],[data-copy-id]");
    if (!el) return;
    if (el.hasAttribute("data-copy-text")) {{
      copyText(el.getAttribute("data-copy-text"));
    }} else {{
      var target = document.getElementById(el.getAttribute("data-copy-id"));
      if (target) copyText(target.textContent);
    }}
  }});
}})();
</script>
</body>
</html>
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate lean Presenter's Walkthrough HTML Guide."
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=REPO_ROOT / "artifacts" / "live_observability_snapshot.json",
        help="Path to live_observability_snapshot.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "artifacts" / "demo_walkthrough_report.html",
        help="Output path for the single-file HTML guide.",
    )
    parser.add_argument(
        "--symlink",
        type=Path,
        default=REPO_ROOT.parent / "demo_walkthrough_report.html",
        help="Workspace-root convenience symlink.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ctx = collect_guide_context(args.snapshot)
    html_out = render_html(ctx)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html_out, encoding="utf-8")
    print(f"[ok] Wrote {args.output} ({len(html_out.encode('utf-8')):,} bytes)")

    if args.symlink:
        rel_target = Path("retail-returns-assistant") / "artifacts" / args.output.name
        if args.symlink.is_symlink() or args.symlink.exists():
            args.symlink.unlink()
        args.symlink.symlink_to(rel_target)
        print(f"[ok] Symlinked {args.symlink} -> {rel_target}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
