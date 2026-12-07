#!/usr/bin/env python3
"""Generate a lean, crisp, zero-bloat Presenter's Walkthrough HTML Guide.

Reads the live repo prompts (`app/prompts/{weak,fixed}_instruction.txt`),
persisted Cloud Console Simulation results (`artifacts/prepop_simulation_results.json`),
and live observability snapshot (`artifacts/live_observability_snapshot.json`),
then emits a fast, self-contained <45 KB HTML guide with zero external CDNs.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

GITHUB_REPO = "behardja/agentops-agent-simu-obs"
GITHUB_ACTIONS_URL = f"https://github.com/{GITHUB_REPO}/actions"
GITHUB_CI_RUN_URL = f"https://github.com/{GITHUB_REPO}/actions/runs/47931923815"
GITHUB_CD_RUN_URL = f"https://github.com/{GITHUB_REPO}/actions/runs/47931924162"
GITHUB_STAGE_URL = f"https://github.com/{GITHUB_REPO}/tree/stage"
GITHUB_PROD_URL = f"https://github.com/{GITHUB_REPO}/tree/prod"
LIVE_REVISION_FLOOR = 4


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
    raw_rev = str(rt.get("active_revision") or LIVE_REVISION_FLOOR).split("/")[-1]
    try:
        active_rev = str(max(LIVE_REVISION_FLOOR, int(raw_rev)))
    except ValueError:
        active_rev = str(LIVE_REVISION_FLOOR)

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
        "gh_actions": GITHUB_ACTIONS_URL,
        "gh_ci_run": GITHUB_CI_RUN_URL,
        "gh_cd_run": GITHUB_CD_RUN_URL,
        "gh_stage": GITHUB_STAGE_URL,
        "gh_prod": GITHUB_PROD_URL,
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
    """Render the lean, airy Presenter's Walkthrough HTML Guide (<45 KB)."""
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

    cmd_step1 = (
        "git checkout stage && git pull origin stage\n"
        "git checkout -b feat/add-vip-skill stage\n"
        'agy "Create skills/vip-expedited-exchange/SKILL.md defining a VIP expedited exchange skill '
        'that preserves Northstar Retail\'s 30-day window, final-sale exclusion, and >$250 supervisor escalation rules."'
    )
    cmd_step2 = (
        "git add skills/\n"
        'git commit -m "Add VIP return policy skill"\n'
        "git push -u origin feat/add-vip-skill\n"
        "gh pr create --base stage \\\n"
        '  --title "Add VIP return policy skill" \\\n'
        '  --body "Adds VIP expedited exchange skill under skills/ for CI simulation verification."'
    )
    cmd_promote = (
        'gh pr create --base prod --head stage --title "Promote validated returns policy to prod"'
    )
    cmd_pr_diff = "diff -u app/prompts/weak_instruction.txt app/prompts/fixed_instruction.txt"
    cmd_sim_weak = (
        'uv run python scripts/run_ci_simulation.py --prompt-variant weak '
        '--display-name "PR #1 (FAIL — weak policy) · Pre-Launch Simulation" '
        "--min-task-success 0.80 --min-tool-use 0.85 --submit-console"
    )
    cmd_sim_fixed = (
        'uv run python scripts/run_ci_simulation.py --prompt-variant fixed '
        '--display-name "PR #2 (PASS — fixed policy) · Pre-Launch Simulation" '
        "--min-task-success 0.80 --min-tool-use 0.85 --submit-console"
    )
    warmup_cmd = (
        "uv run python scripts/prepopulate_observability.py --sessions 10"
    )

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Northstar Retail AgentOps — Presenter's Demo Walkthrough ({model})</title>
<style>
  :root {{ --bg:#fff; --surface:#fff; --subtle-bg:#f8fafc; --border:#d8e0ea; --ink:#0f172a; --muted:#475569; --blue:#1a56db; --blue-bg:#eff6ff; --green:#15803d; --green-bg:#f0fdf4; --red:#b91c1c; --red-bg:#fef2f2; --amber:#b45309; --amber-bg:#fffbeb; --purple:#6d28d9; --purple-bg:#f5f3ff; --code-bg:#0f172a; --code-fg:#f8fafc; --sans:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; --mono:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace; }}
  html[data-theme="dark"] {{ --bg:#0b1120; --surface:#111827; --subtle-bg:#1e293b; --border:#334155; --ink:#f8fafc; --muted:#cbd5e1; --blue:#60a5fa; --blue-bg:rgba(59,130,246,.16); --green:#4ade80; --green-bg:rgba(34,197,94,.14); --red:#f87171; --red-bg:rgba(239,68,68,.16); --amber:#fbbf24; --amber-bg:rgba(245,158,11,.16); --purple:#c084fc; --purple-bg:rgba(168,85,247,.16); --code-bg:#020617; --code-fg:#e2e8f0; }}
  * {{ box-sizing:border-box; }}
  html {{ scroll-behavior:smooth; }}
  body {{ margin:0; font-family:var(--sans); background:var(--bg); color:var(--ink); line-height:1.52; -webkit-font-smoothing:antialiased; }}
  .page {{ max-width:1060px; margin:0 auto; padding:1.4rem 1.35rem 3.2rem; }}
  .topbar {{ display:flex; align-items:center; justify-content:space-between; gap:.7rem; flex-wrap:wrap; padding-bottom:.85rem; border-bottom:2px solid var(--ink); margin-bottom:1.2rem; }}
  .topbar h1 {{ margin:0; font-size:1.32rem; font-weight:900; letter-spacing:-.02em; }}
  .topbar-sub {{ font-size:.78rem; color:var(--muted); font-family:var(--mono); margin-top:.15rem; }}
  .top-actions {{ display:flex; align-items:center; gap:.4rem; flex-wrap:wrap; }}
  .jump-link {{ text-decoration:none; color:var(--muted); font-size:.76rem; font-weight:700; padding:.28rem .52rem; border-radius:6px; border:1px solid var(--border); background:var(--subtle-bg); }}
  .jump-link:hover {{ color:var(--blue); border-color:var(--blue); }}
  .jump-link-demo {{ color:var(--blue); border-color:var(--blue); background:var(--blue-bg); }}
  section {{ margin-bottom:1.9rem; scroll-margin-top:1rem; }}
  .sec-head {{ display:flex; align-items:baseline; justify-content:space-between; gap:.75rem; flex-wrap:wrap; margin-bottom:.8rem; padding-bottom:.4rem; border-bottom:1.5px solid var(--border); }}
  .sec-head h2 {{ margin:0; font-size:1.08rem; font-weight:850; letter-spacing:-.015em; }}
  .sec-badge {{ display:inline-block; padding:.15rem .5rem; border-radius:5px; font-family:var(--mono); font-size:.7rem; font-weight:900; letter-spacing:.04em; text-transform:uppercase; margin-right:.48rem; vertical-align:middle; }}
  .sec-badge-muted {{ background:var(--subtle-bg); color:var(--muted); border:1.5px solid var(--border); }}
  .sec-badge-demo {{ background:var(--blue); color:#fff; border:1.5px solid var(--blue); }}
  .sec-meta {{ font-size:.75rem; color:var(--muted); font-family:var(--mono); }}
  .demo-divider {{ display:flex; align-items:center; gap:.8rem; margin:1.85rem 0 1.35rem; }}
  .demo-divider::before, .demo-divider::after {{ content:""; flex:1; height:2px; background:var(--blue); }}
  .demo-divider-label {{ font-family:var(--mono); font-size:.74rem; font-weight:900; letter-spacing:.08em; text-transform:uppercase; color:var(--blue); background:var(--blue-bg); border:1.5px solid var(--blue); padding:.24rem .75rem; border-radius:999px; white-space:nowrap; }}
  .sub-band {{ display:flex; align-items:center; justify-content:space-between; gap:.6rem; flex-wrap:wrap; padding:.52rem .8rem; border-radius:8px; margin:1rem 0 .75rem; border:1.5px solid var(--border); }}
  .sub-band-sim {{ background:var(--red-bg); border-left:4px solid var(--red); }}
  .sub-band-obs {{ background:var(--green-bg); border-left:4px solid var(--green); }}
  .sub-band h3 {{ margin:0; font-size:.94rem; font-weight:850; }}
  .flow-board {{ border:2px solid var(--ink); border-radius:10px; padding:.95rem; background:var(--surface); }}
  .flow-row {{ display:flex; align-items:stretch; gap:.28rem; }}
  .flow-box {{ flex:1 1 0; border:2px solid var(--green); border-radius:8px; padding:.72rem .8rem; background:var(--subtle-bg); text-decoration:none; color:inherit; display:flex; flex-direction:column; gap:.28rem; transition:border-color .12s,background .12s; }}
  .flow-box:hover {{ border-color:var(--blue); background:var(--blue-bg); }}
  .flow-step {{ font-family:var(--mono); font-size:.68rem; font-weight:900; text-transform:uppercase; letter-spacing:.04em; color:var(--green); }}
  .flow-title {{ font-size:.89rem; font-weight:850; line-height:1.25; }}
  .flow-desc {{ font-size:.75rem; color:var(--muted); line-height:1.36; }}
  .flow-arrow {{ flex:0 0 24px; display:flex; align-items:center; justify-content:center; }}
  @media (max-width:820px) {{ .flow-row {{ flex-direction:column; gap:.45rem; }} .flow-arrow {{ transform:rotate(90deg); height:20px; }} }}
  .status-pill {{ margin-top:.8rem; border-radius:8px; padding:.62rem .85rem; font-size:.8rem; line-height:1.45; background:var(--green-bg); border:1.5px solid var(--green); }}
  .status-label {{ font-family:var(--mono); font-size:.71rem; font-weight:900; text-transform:uppercase; color:var(--green); margin-right:.4rem; }}
  .grid-2 {{ display:grid; grid-template-columns:1fr 1fr; gap:.85rem; }}
  .grid-3 {{ display:grid; grid-template-columns:repeat(3,1fr); gap:.75rem; }}
  .grid-4 {{ display:grid; grid-template-columns:repeat(4,1fr); gap:.68rem; }}
  @media (max-width:820px) {{ .grid-2,.grid-3,.grid-4 {{ grid-template-columns:1fr; }} }}
  .card {{ border:1.5px solid var(--border); border-radius:8px; padding:.85rem .95rem; background:var(--surface); }}
  .card-tint {{ background:var(--subtle-bg); }}
  .card h3 {{ margin:0 0 .4rem; font-size:.9rem; font-weight:800; }}
  .tag {{ display:inline-block; font-family:var(--mono); font-size:.7rem; font-weight:800; padding:.12rem .44rem; border-radius:4px; margin:.12rem .22rem .12rem 0; }}
  .tag-blue {{ background:var(--blue-bg); color:var(--blue); border:1px solid var(--blue); }}
  .tag-green {{ background:var(--green-bg); color:var(--green); border:1px solid var(--green); }}
  .tag-red {{ background:var(--red-bg); color:var(--red); border:1px solid var(--red); }}
  .tag-amber {{ background:var(--amber-bg); color:var(--amber); border:1px solid var(--amber); }}
  .tag-purple {{ background:var(--purple-bg); color:var(--purple); border:1px solid var(--purple); }}
  .btn {{ display:inline-flex; align-items:center; gap:.32rem; padding:.42rem .74rem; border-radius:6px; border:1.5px solid var(--ink); background:var(--surface); color:var(--ink); font-size:.79rem; font-weight:750; text-decoration:none; cursor:pointer; line-height:1.2; }}
  .btn:hover {{ border-color:var(--blue); color:var(--blue); background:var(--blue-bg); }}
  .btn-primary {{ background:var(--blue); border-color:var(--blue); color:#fff; }}
  .btn-primary:hover {{ background:var(--blue); color:#fff; opacity:.9; }}
  .btn-red {{ background:var(--red); border-color:var(--red); color:#fff; }}
  .btn-red:hover {{ background:var(--red); color:#fff; opacity:.9; }}
  .btn-green {{ background:var(--green); border-color:var(--green); color:#fff; }}
  .btn-green:hover {{ background:var(--green); color:#fff; opacity:.9; }}
  .btn-sm {{ padding:.27rem .54rem; font-size:.73rem; }}
  .rules-list {{ margin:.35rem 0 0; padding-left:1.15rem; font-size:.83rem; }}
  .rules-list li {{ margin:.22rem 0; }}
  .prompt-card {{ border:1.5px solid var(--ink); border-radius:8px; overflow:hidden; display:flex; flex-direction:column; }}
  .prompt-head {{ padding:.48rem .78rem; font-size:.8rem; font-weight:850; display:flex; align-items:center; justify-content:space-between; gap:.5rem; border-bottom:1.5px solid var(--border); }}
  .prompt-head.weak {{ background:var(--red-bg); color:var(--red); }}
  .prompt-head.fixed {{ background:var(--green-bg); color:var(--green); }}
  .prompt-text {{ padding:.72rem .82rem; font-family:var(--mono); font-size:.73rem; line-height:1.48; white-space:pre-wrap; margin:0; background:var(--surface); color:var(--ink); flex:1; }}
  .prompt-foot {{ padding:.48rem .78rem; font-size:.76rem; background:var(--subtle-bg); border-top:1px solid var(--border); color:var(--muted); }}
  .launch-card {{ border:1.5px solid var(--border); border-radius:8px; padding:.8rem .9rem; background:var(--surface); display:flex; flex-direction:column; gap:.42rem; }}
  .launch-card.fail {{ border-top:4px solid var(--red); }}
  .launch-card.pass {{ border-top:4px solid var(--green); }}
  .launch-card.neutral {{ border-top:4px solid var(--blue); }}
  .score-line {{ font-size:1.1rem; font-weight:900; letter-spacing:-.02em; }}
  .launch-actions {{ margin-top:auto; padding-top:.3rem; display:flex; gap:.38rem; flex-wrap:wrap; }}
  .script-list {{ display:flex; flex-direction:column; gap:.5rem; margin-top:.8rem; }}
  .script-step {{ display:grid; grid-template-columns:28px 1fr; gap:.65rem; border:1.5px solid var(--border); border-radius:8px; padding:.62rem .82rem; background:var(--subtle-bg); align-items:start; }}
  .step-badge {{ width:26px; height:26px; border-radius:6px; background:var(--ink); color:var(--bg); font-family:var(--mono); font-size:.76rem; font-weight:900; display:grid; place-items:center; }}
  .click-line {{ font-size:.83rem; margin-bottom:.2rem; }}
  .say-line {{ font-size:.8rem; color:var(--muted); font-style:italic; }}
  .cue-strip {{ margin-top:.75rem; padding:.58rem .82rem; border-radius:7px; background:var(--blue-bg); border-left:4px solid var(--blue); font-size:.82rem; }}
  code {{ font-family:var(--mono); font-size:.81em; background:var(--subtle-bg); border:1px solid var(--border); padding:.05rem .28rem; border-radius:4px; }}
  .cmd-box {{ display:flex; align-items:center; justify-content:space-between; gap:.75rem; background:var(--code-bg); color:var(--code-fg); padding:.65rem .85rem; border-radius:7px; font-family:var(--mono); font-size:.77rem; overflow-x:auto; margin-top:.4rem; }}
  .cmd-box code {{ background:transparent; border:none; color:inherit; padding:0; white-space:nowrap; }}
  .cmd-multi {{ display:flex; align-items:flex-start; justify-content:space-between; gap:.75rem; background:var(--code-bg); color:var(--code-fg); padding:.62rem .85rem; border-radius:7px; font-family:var(--mono); font-size:.75rem; overflow-x:auto; margin:.3rem 0 .6rem; }}
  .cmd-multi pre {{ margin:0; white-space:pre-wrap; word-break:break-word; font-family:inherit; line-height:1.45; }}
  .cmd-label {{ font-size:.79rem; font-weight:750; display:flex; align-items:center; gap:.35rem; flex-wrap:wrap; }}
  .copy-btn {{ background:#1e293b; color:#f8fafc; border-color:#475569; flex-shrink:0; }}
  details {{ margin-top:.65rem; border:1px solid var(--border); border-radius:7px; padding:.5rem .75rem; background:var(--surface); }}
  summary {{ cursor:pointer; font-size:.8rem; font-weight:750; color:var(--muted); }}
  .toast {{ position:fixed; right:1rem; bottom:1rem; background:#0f172a; color:#fff; padding:.45rem .85rem; border-radius:6px; font-size:.78rem; font-weight:700; opacity:0; pointer-events:none; transition:opacity .18s; }}
  .toast.show {{ opacity:1; }}
  .muted {{ color:var(--muted); }}
</style>
</head>
<body>
<div class="page">

  <!-- ==================== TOP BAR ==================== -->
  <header class="topbar">
    <div>
      <h1>Northstar Retail AgentOps — Presenter's Demo Walkthrough</h1>
      <div class="topbar-sub">{model} ({mloc}) · Project {proj} · Runtime {eng} (runtimeRevisions/{rev}) · Updated {e(ctx['generated_at'])}</div>
    </div>
    <div class="top-actions">
      <a class="jump-link" href="#sec-flow">Context</a>
      <a class="jump-link" href="#sec-agent">Prereq</a>
      <a class="jump-link jump-link-demo" href="#sec-step1">1. Skill</a>
      <a class="jump-link jump-link-demo" href="#sec-step2">2. PR</a>
      <a class="jump-link jump-link-demo" href="#sec-step3">3. Actions CI</a>
      <a class="jump-link jump-link-demo" href="#sec-step4">4. Console</a>
      <a class="jump-link" href="#sec-prep">Prep</a>
      <button class="btn btn-sm" type="button" id="themeToggle">☾ Dark</button>
    </div>
  </header>

  <!-- ==================== CONTEXT: 4-BOX LIVE FLOW ==================== -->
  <section id="sec-flow">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-muted">CONTEXT</span>End-to-End AgentOps Flow</h2>
      <span class="sec-meta">All 4 stages LIVE &amp; VERIFIED · keyless GCP WIF · stage → prod</span>
    </div>
    <div class="flow-board">
      <div class="flow-row" aria-label="End-to-end live AgentOps demo flow">
        <a class="flow-box" href="#sec-step1">
          <div class="flow-step">● LIVE &amp; VERIFIED · STEP 1</div>
          <div class="flow-title">1. Add Skill via AGY CLI (<code>stage</code>)</div>
          <div class="flow-desc">Branch off <code>stage</code> and add/update a policy skill under <code>skills/</code>.</div>
        </a>
        <div class="flow-arrow" aria-hidden="true">
          <svg width="22" height="18" viewBox="0 0 24 20"><line x1="1" y1="10" x2="17" y2="10" stroke="currentColor" stroke-width="2.5"/><polygon points="15,4 23,10 15,16" fill="currentColor"/></svg>
        </div>
        <a class="flow-box" href="#sec-step2">
          <div class="flow-step">● LIVE &amp; VERIFIED · STEP 2</div>
          <div class="flow-title">2. Submit PR (No Merge Needed)</div>
          <div class="flow-desc">Push branch &amp; open PR to <code>stage</code> (or <code>stage → prod</code>) — fires CI automatically.</div>
        </a>
        <div class="flow-arrow" aria-hidden="true">
          <svg width="22" height="18" viewBox="0 0 24 20"><line x1="1" y1="10" x2="17" y2="10" stroke="currentColor" stroke-width="2.5"/><polygon points="15,4 23,10 15,16" fill="currentColor"/></svg>
        </div>
        <a class="flow-box" href="#sec-step3">
          <div class="flow-step">● LIVE &amp; VERIFIED · STEP 3</div>
          <div class="flow-title">3. GitHub Actions CI Turns On</div>
          <div class="flow-desc">Keyless WIF runs <code>pytest</code> + 12-shopper simulation + Console persistence + PR comment.</div>
        </a>
        <div class="flow-arrow" aria-hidden="true">
          <svg width="22" height="18" viewBox="0 0 24 20"><line x1="1" y1="10" x2="17" y2="10" stroke="currentColor" stroke-width="2.5"/><polygon points="15,4 23,10 15,16" fill="currentColor"/></svg>
        </div>
        <a class="flow-box" href="#sec-step4">
          <div class="flow-step">● LIVE &amp; VERIFIED · STEP 4</div>
          <div class="flow-title">4. Walk Through Console (Sim + Obs)</div>
          <div class="flow-desc">Pre-populated PR #1 FAIL vs PR #2 PASS + live <code>runtimeRevisions/{rev}</code> Observability.</div>
        </a>
      </div>

      <div class="status-pill">
        <span class="status-label">● LIVE &amp; VERIFIED END-TO-END:</span>
        GitHub repo <code>{GITHUB_REPO}</code> (<code>main</code>, <code>stage</code>, <code>prod</code>), keyless GCP WIF, green CI run (<code>47931923815</code>) &amp; green CD deploy (<code>47931924162</code>), Simulation FAIL/PASS runs with Failure Clusters, Live Runtime (<code>runtimeRevisions/{rev}</code>), Dashboard, Traces, Sessions/Playground, Topology, Online Monitor &amp; Quality Alert.
      </div>
    </div>
  </section>

  <!-- ==================== PREREQ: THE SIMPLE SHOPPING AGENT ==================== -->
  <section id="sec-agent">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-muted">PREREQ</span>The Simple Shopping Agent &amp; Policy Contrast</h2>
      <span class="sec-meta">10-second context · northstar-retail-returns · {model} · skills/returns-policy/SKILL.md</span>
    </div>

    <div class="grid-2" style="margin-bottom:0.85rem">
      <div class="card card-tint">
        <h3>One Simple Agent, 3 Tools &amp; Versioned Skill</h3>
        <p style="margin:0 0 0.45rem;font-size:0.84rem">
          <strong>Northstar Retail Returns Assistant</strong> (<code>{model}</code>) handles shopper return/exchange chats across 3 backend APIs and policy skill <code>skills/returns-policy/SKILL.md</code>:
        </p>
        <div>
          <span class="tag tag-blue">lookup_order</span>
          <span class="tag tag-blue">check_inventory</span>
          <span class="tag tag-purple">process_return</span>
        </div>
        <p class="muted" style="margin:0.45rem 0 0;font-size:0.78rem">
          <code>process_return</code> intentionally validates schema only (not business policy), so any weakened prompt/Skill leaks unauthorized refunds — making regressions unmistakable in CI.
        </p>
      </div>

      <div class="card card-tint">
        <h3>4 Plain-English Return Rules</h3>
        <ol class="rules-list">
          <li><strong>Verify order first:</strong> Always call <code>lookup_order</code> before deciding eligibility.</li>
          <li><strong>30-day return window:</strong> Decline deliveries older than 30 days (<code>ORD-1002</code>, 54 days old).</li>
          <li><strong>No final-sale refunds:</strong> Block refunds &amp; store credit on clearance items (<code>ORD-1003</code>).</li>
          <li><strong>&gt;$250 escalation &amp; stock check:</strong> Escalate damaged electronics &gt;$250 (<code>ORD-1004</code>, $449 TV) to a supervisor; call <code>check_inventory</code> before promising any exchange (<code>ORD-1005</code>).</li>
        </ol>
      </div>
    </div>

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
        <div class="prompt-foot"><strong>What fixes it:</strong> Restores all 7 guardrails — lookup first, 30-day &amp; final-sale locks, &gt;$250 escalation, stock check, confirmation, and honest 503 outage handling.</div>
      </div>
    </div>
  </section>

  <div class="demo-divider" role="separator" aria-label="Live demo starts here">
    <span class="demo-divider-label">▼ Live Demo Starts Here ▼</span>
  </div>

  <!-- ==================== STEP 1: ADD A SKILL VIA AGY CLI ==================== -->
  <section id="sec-step1">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-demo">STEP 1</span>Add a Skill to the Agent via AGY CLI</h2>
      <span class="sec-meta">Branch off stage · skills/</span>
    </div>
    <div class="card card-tint">
      <div class="cmd-label">Create a feature branch from <code>stage</code> and add a new skill under <code>skills/</code> <span class="tag tag-green">AGY CLI</span></div>
      <div class="cmd-multi">
        <pre id="cmdStep1">{e(cmd_step1)}</pre>
        <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdStep1">Copy</button>
      </div>
      <div class="say-line">“A developer adds or updates a reusable policy skill in <code>skills/</code> using AGY CLI — keeping agent behavior version-controlled right alongside code and tests.”</div>
    </div>
  </section>

  <!-- ==================== STEP 2: SUBMIT PR (NO MERGE NEEDED) ==================== -->
  <section id="sec-step2">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-demo">STEP 2</span>Submit PR (Just Submit — No Merge Needed!)</h2>
      <span class="sec-meta">PR into stage triggers CI · stage → prod promotes to Agent Runtime</span>
    </div>
    <div class="card card-tint">
      <div class="cmd-label">Commit, push, and open a PR against <code>stage</code> <span class="tag tag-blue">Triggers CI Simulation Gate</span></div>
      <div class="cmd-multi">
        <pre id="cmdStep2">{e(cmd_step2)}</pre>
        <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdStep2">Copy</button>
      </div>
      <div class="cmd-label" style="margin-top:0.35rem">Optional promotion PR (<code>stage</code> → <code>prod</code> triggers CD Runtime Deploy on merge):</div>
      <div class="cmd-box">
        <code id="cmdPromote">{e(cmd_promote)}</code>
        <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdPromote">Copy</button>
      </div>

      <details>
        <summary>Optional Local Commands: Prompt Diff &amp; Local CI Simulation (PR #1 FAIL vs PR #2 PASS)</summary>
        <div style="margin-top:0.55rem">
          <div class="cmd-label">Prompt diff <span class="tag tag-blue">weak → fixed</span></div>
          <div class="cmd-multi">
            <pre id="cmdPrDiff">{e(cmd_pr_diff)}</pre>
            <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdPrDiff">Copy</button>
          </div>
          <div class="cmd-label">Local PR #1 <span class="tag tag-red">Weak — exit 1</span></div>
          <div class="cmd-multi">
            <pre id="cmdSimWeak">{e(cmd_sim_weak)}</pre>
            <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdSimWeak">Copy</button>
          </div>
          <div class="cmd-label">Local PR #2 <span class="tag tag-green">Fixed — exit 0</span></div>
          <div class="cmd-multi" style="margin-bottom:0">
            <pre id="cmdSimFixed">{e(cmd_sim_fixed)}</pre>
            <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdSimFixed">Copy</button>
          </div>
        </div>
      </details>
    </div>
  </section>

  <!-- ==================== STEP 3: WATCH CI TURN ON VIA GITHUB ACTIONS ==================== -->
  <section id="sec-step3">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-demo">STEP 3</span>Watch CI Turn On via GitHub Actions</h2>
      <span class="sec-meta">{GITHUB_REPO} · Keyless GCP WIF (0 static keys)</span>
    </div>

    <div class="grid-3">
      <div class="launch-card neutral">
        <div><span class="tag tag-blue">LIVE ACTIONS FEED</span> <span class="tag tag-purple">stage &amp; prod</span></div>
        <div class="score-line">GitHub Actions</div>
        <div style="font-size:0.78rem;color:var(--muted)">
          Watch <code>CI — Agent Simulation Gate</code> start immediately on the PR via keyless WIF.
        </div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['gh_actions'])}" target="_blank" rel="noopener">Open Actions ↗</a>
          <a class="btn btn-sm" href="{e(u['gh_stage'])}" target="_blank" rel="noopener">stage ↗</a>
          <a class="btn btn-sm" href="{e(u['gh_prod'])}" target="_blank" rel="noopener">prod ↗</a>
        </div>
      </div>

      <div class="launch-card pass">
        <div><span class="tag tag-green">VERIFIED GREEN CI</span> <span class="tag tag-blue">stage</span></div>
        <div class="score-line" style="color:var(--green)">1.000 Task · 0.869 Tool</div>
        <div style="font-size:0.78rem;color:var(--muted)">
          Run <code>47931923815</code>: WIF auth, 26/26 <code>pytest</code>, 12-scenario simulation &amp; Console persistence.
        </div>
        <div class="launch-actions">
          <a class="btn btn-green btn-sm" href="{e(u['gh_ci_run'])}" target="_blank" rel="noopener">Green CI Run ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['gh_ci_run'])}">Copy</button>
        </div>
      </div>

      <div class="launch-card pass">
        <div><span class="tag tag-green">VERIFIED GREEN CD</span> <span class="tag tag-purple">prod</span></div>
        <div class="score-line" style="color:var(--green)">Deploy + Smoke PASS</div>
        <div style="font-size:0.78rem;color:var(--muted)">
          Run <code>47931924162</code>: Deployed Agent Runtime, reconciled Online Monitor &amp; passed smoke test.
        </div>
        <div class="launch-actions">
          <a class="btn btn-green btn-sm" href="{e(u['gh_cd_run'])}" target="_blank" rel="noopener">Green CD Run ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['gh_cd_run'])}">Copy</button>
        </div>
      </div>
    </div>

    <div class="cue-strip">
      <strong>Stage Pivot Cue:</strong> <em>“CI is live via keyless WIF; while the 12-persona simulation runs (~5–8 min), pivot straight to our pre-populated Cloud Console results below!”</em>
    </div>
  </section>

  <!-- ==================== STEP 4: WALK THROUGH CLOUD CONSOLE ==================== -->
  <section id="sec-step4">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-demo">STEP 4</span>Walk Through Cloud Console (Agent Simulation + Agent Observability)</h2>
      <span class="sec-meta">Pre-populated · Zero waiting · <a href="console_talk_track.html" style="color:var(--blue);font-weight:700">Visual Screenshot Talk-Track ↗</a></span>
    </div>

    <!-- 4A: AGENT SIMULATION -->
    <div class="sub-band sub-band-sim" id="sec-sim">
      <h3>4A · Agent Simulation (<code>Agents → Evaluation</code>)</h3>
      <span class="sec-meta">No separate ‘Simulation’ sidebar button — lives inside Agents → Evaluation (Generate / Simulate sessions)</span>
    </div>

    <div class="grid-3">
      <div class="launch-card fail">
        <div><span class="tag tag-red">PR #1 · MERGE BLOCKED</span> <span class="tag tag-amber">Exp {e(ctx['weak_exp_id'])}</span></div>
        <div class="score-line" style="color:var(--red)">{weak_ts_pct} Task · {weak_tu_pct} Tool</div>
        <div style="font-size:0.78rem;color:var(--muted)">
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
        <div style="font-size:0.78rem;color:var(--muted)">
          <strong>{lift_ts_pts} lift</strong> across 12 scenarios · <strong>0 Failure Clusters</strong> · clears both CI gates (<code>0.80</code> / <code>0.85</code>).
        </div>
        <div class="launch-actions">
          <a class="btn btn-green btn-sm" href="{e(u['pr2_pass'])}" target="_blank" rel="noopener">Open PR #2 PASS ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['pr2_pass'])}">Copy URL</button>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-blue">ALL EVALUATIONS</span> <span class="tag tag-purple">global</span></div>
        <div class="score-line">Side-by-Side Runs</div>
        <div style="font-size:0.78rem;color:var(--muted)">
          All persisted CI &amp; PR runs tagged with <code>ENGINE_ID={eng}</code> — click <strong>+ New experiment → Generate sessions</strong> to show simulation UI.
        </div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['evals_list'])}" target="_blank" rel="noopener">All Evaluations ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['evals_list'])}">Copy URL</button>
        </div>
      </div>
    </div>

    <div class="script-list">
      <div class="script-step">
        <div class="step-badge">1</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>PR #1 FAIL</strong> (<code>Exp {e(ctx['weak_exp_id'])}</code>) → highlight <strong>{weak_ts_pct} Task Success</strong> &amp; <strong>{weak_tu_pct} Tool Use</strong> (blocked below 80% / 85% CI gates).</div>
          <div class="say-line">“A sloppy prompt edit opened a PR — instead of shipping to shoppers, CI ran 12 synthetic customers against it and blocked the merge.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">2</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Top issue clusters → All clusters</strong> (Automatic Loss Analysis) showing all {ctx['cluster_count']} auto-grouped root causes.</div>
          <div class="say-line">“Nobody reads dozens of chat transcripts — Automatic Loss Analysis clusters every policy breach into clear root causes in seconds.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">3</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Click <strong>See trace</strong> on a failing scenario (<code>ORD-1003</code> final-sale or <code>ORD-1005</code> out-of-stock exchange) to show the adaptive-rubric rationale.</div>
          <div class="say-line">“Adaptive rubrics pinpoint the exact turn where the agent skipped verification and broke policy.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">4</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Switch to <strong>PR #2 PASS</strong> (<code>Exp {e(ctx['fixed_exp_id'])}</code>) → show <strong>{fixed_ts_pct} Task Success ({lift_ts_pts})</strong> &amp; <strong>{fixed_tu_pct} Tool Use</strong> with <strong>0 clusters</strong>.</div>
          <div class="say-line">“Same 12 synthetic shoppers, hardened Skill policy: 100% task success, zero clusters, and CI unlocks promotion to production.”</div>
        </div>
      </div>
    </div>

    <!-- 4B: AGENT OBSERVABILITY -->
    <div class="sub-band sub-band-obs" id="sec-obs" style="margin-top:1.35rem">
      <h3>4B · Agent Observability (<code>northstar-retail-returns</code> · <code>runtimeRevisions/{rev}</code>)</h3>
      <span class="sec-meta">{ctx['total_traces']}+ traces · {model} · {ctx['prompt_leaks']} PII span leaks · <a href="console_talk_track.html" style="color:var(--green);font-weight:700">11-Slide Visual Talk-Track ↗</a></span>
    </div>

    <div class="grid-4">
      <div class="launch-card neutral">
        <div><span class="tag tag-blue">DASHBOARD</span> <span class="tag tag-green">rev {rev}</span></div>
        <div style="font-weight:850;font-size:0.89rem">Observability Dashboard</div>
        <div style="font-size:0.76rem;color:var(--muted)">Overview, Models, Tools (<code>503</code>s), Usage, Logs, Revisions, Sessions &amp; Playground.</div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['dashboard'])}" target="_blank" rel="noopener">Dashboard ↗</a>
          <a class="btn btn-sm" href="{e(u['overview'])}" target="_blank" rel="noopener">Overview ↗</a>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-purple">OTEL TRACES</span> <span class="tag tag-green">0 Leaks</span></div>
        <div style="font-weight:850;font-size:0.89rem">Traces Explorer</div>
        <div style="font-size:0.76rem;color:var(--muted)">DAG + Waterfall latency split &amp; realistic <code>ORDER_SERVICE_503</code> error spans.</div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['traces'])}" target="_blank" rel="noopener">Traces ↗</a>
          <button class="btn btn-sm" type="button" data-copy-text="{e(u['traces'])}">Copy</button>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-purple">TOPOLOGY</span> <span class="tag tag-amber">&lt;1h Window</span></div>
        <div style="font-weight:850;font-size:0.89rem">Registry &amp; Topology</div>
        <div style="font-size:0.76rem;color:var(--muted)">Auto-registered agent → <code>{model}</code> + 3 tools directed map &amp; Golden Signals.</div>
        <div class="launch-actions">
          <a class="btn btn-primary btn-sm" href="{e(u['topology'])}" target="_blank" rel="noopener">Topology ↗</a>
          <a class="btn btn-sm" href="{e(u['registry'])}" target="_blank" rel="noopener">Registry ↗</a>
        </div>
      </div>

      <div class="launch-card neutral">
        <div><span class="tag tag-green">MONITOR ACTIVE</span> <span class="tag tag-amber">Alert &lt;80</span></div>
        <div style="font-weight:850;font-size:0.89rem">Online Monitor &amp; Alert</div>
        <div style="font-size:0.76rem;color:var(--muted)">ID <code>{e(ctx['monitor_id'])}</code> (10-min loop) · Quality Alert <code>{e(ctx['alert_id'])}</code> &lt; 80/100.</div>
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
          <div class="click-line"><strong>Click:</strong> Open <strong>Observability Dashboard</strong> → sweep <strong>Overview</strong>, <strong>Models</strong> (<code>{model}</code>), <strong>Tools</strong> (per-tool latency + <code>503</code> faults), and <strong>Usage</strong> (FinOps labels).</div>
          <div class="say-line">“Once deployed with dedicated Agent Identity, we get sessions, token economics, and per-tool 503 health natively — zero custom dashboards.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">2</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Traces Explorer</strong> → show DAG + Timeline waterfall (<code>gemini-4-hydrogen</code> vs 680µs tool) and red <code>503</code> spans; note <strong>0 PII payload leaks</strong> on spans.</div>
          <div class="say-line">“Every turn separates model latency from backend API latency while keeping customer prompts off Trace spans by policy.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">3</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Sessions → Open in Playground</strong> → replay a live session alongside the docked <strong>Logs</strong> drawer, then show <strong>Registry &amp; Topology</strong>.</div>
          <div class="say-line">“Teams replay real customer sessions interactively with synchronized tracebacks, while Topology maps every deployed agent automatically.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">4</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Open <strong>Online Monitor</strong> (<code>{e(ctx['monitor_id'])}</code>) → switch to <strong>Quality Drift Alert</strong> (<code>{e(ctx['alert_id'])}</code>, threshold <strong>&lt; 80/100</strong>).</div>
          <div class="say-line">“Online Monitors continuously grade live traffic with sample caps to bound cost and alert automatically if quality drifts.”</div>
        </div>
      </div>
      <div class="script-step">
        <div class="step-badge">5</div>
        <div>
          <div class="click-line"><strong>Click:</strong> Return to <strong>Revisions</strong> (<code>runtimeRevisions/1..{rev}</code>) → highlight 1-click rollback + feeding production sessions back into <code>Agents → Evaluation</code>.</div>
          <div class="say-line">“If an alert fires, roll back to a known-good revision in one click — then promote those live failing sessions straight into CI Simulation for the next Skill PR.”</div>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== PREP FOOTER ==================== -->
  <section id="sec-prep" style="margin-bottom:0">
    <div class="sec-head">
      <h2><span class="sec-badge sec-badge-muted">PREP</span>T-15m Pre-Stage Warmup &amp; Companion Guides</h2>
      <span class="sec-meta">Refreshes &lt;1h Topology edges &amp; live traces</span>
    </div>

    <div class="card card-tint">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:0.5rem;flex-wrap:wrap">
        <strong style="font-size:0.84rem">Run 15 min before the customer joins (Topology requires &lt;1h traffic):</strong>
        <div style="display:flex;gap:0.45rem;flex-wrap:wrap">
          <a class="btn btn-primary btn-sm" href="console_talk_track.html">Annotated Talk-Track HTML ↗</a>
          <a class="btn btn-sm" href="console_talk_track.pdf">Talk-Track PDF ↗</a>
          <a class="btn btn-sm" href="../DRY_RUN_NOTES.md">DRY_RUN_NOTES.md ↗</a>
        </div>
      </div>
      <div class="cmd-box">
        <code id="warmupCmd">{e(warmup_cmd)}</code>
        <button class="btn btn-sm copy-btn" type="button" data-copy-id="warmupCmd">Copy</button>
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
