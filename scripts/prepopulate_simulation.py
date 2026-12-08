#!/usr/bin/env python3
"""Pre-Populate Agent Simulation Runs in Cloud Console (Section 6.1).

Default (Path A — Pre-Simulated Local Traces):
  Simulates BOTH ``weak`` (PR #1 FAIL) and ``fixed`` (PR #2 PASS) prompt
  variants locally against the 12 deterministic scenarios in
  ``eval/scenarios.json``, generates local fallback HTML reports, persists both
  as Cloud Console EvaluationExperiments + EvaluationRuns with Failure Clusters
  (``loss_analysis_configs`` for both multi-turn metrics) tagged with the
  deployed ``ENGINE_ID``, polls until ``SUCCEEDED``, and writes
  ``artifacts/prepop_simulation_results.json``.

Optional (Path B — ``--server-side``):
  Submits a backend User Simulation run directly against the deployed Agent
  Runtime ``projects/{PROJECT}/locations/{REGION}/reasoningEngines/{ENGINE_ID}``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_ci_simulation import (  # noqa: E402
    apply_canonical_policy_spec,
    build_console_url,
    ensure_enterprise_env,
    fetch_snapshot_loss_clusters,
    load_scenarios_dataset,
    load_traces_cache,
    parse_loss_clusters,
    parse_summary_metrics,
    patch_console_ui_bindings,
    prepare_console_dataset_and_inference_configs,
    render_html_report,
    render_markdown_report,
    resolve_engine_id,
    run_simulation_pipeline,
    sanitize_traces_dataset,
)

PREPOP_VARIANTS: list[tuple[str, str]] = [
    ("weak", "PR #1 (FAIL — weak policy) · Pre-Launch Simulation"),
    ("fixed", "PR #2 (PASS — fixed policy) · Pre-Launch Simulation"),
]


def run_path_a(
    *,
    scenarios_path: Path,
    bucket: str,
    engine_id: str | None,
    output_dir: Path,
    max_turn: int,
    poll_timeout: int,
    reuse_traces: bool,
) -> dict[str, Any]:
    """Path A: simulate weak + fixed locally and persist both to Cloud Console."""
    results: dict[str, Any] = {
        "mode": "path_a_pre_simulated",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "engine_id": engine_id,
        "runs": {},
    }

    for variant, label in PREPOP_VARIANTS:
        cached = (
            output_dir / "fallback" / f"traces_{variant}.json"
            if reuse_traces
            else None
        )
        print(f"\n{'=' * 72}\n[prepop] Starting {label} (variant={variant})\n{'=' * 72}", flush=True)
        summary, _, _, _ = run_simulation_pipeline(
            prompt_variant=variant,
            scenarios_path=scenarios_path,
            dest=f"{bucket}/prepop-sim/{variant}",
            display_name=label,
            min_task_success=0.80,
            min_tool_use=0.85,
            submit_console=True,
            synthesize=False,
            engine_id=engine_id,
            output_dir=output_dir,
            max_turn=max_turn,
            poll_timeout=poll_timeout,
            traces_input_path=cached,
        )
        console_run = summary.get("console_run") or {}
        results["runs"][variant] = {
            "variant": variant,
            "model": summary.get("model"),
            "model_location": summary.get("model_location"),
            "display_name": label,
            "gate_passed": summary["passed"],
            "gate_checks": summary["gate_checks"],
            "local_summary_metrics": summary["summary_metrics"],
            "local_loss_clusters": summary["loss_clusters"],
            "experiment_name": console_run.get("experiment_name"),
            "experiment_id": console_run.get("experiment_id"),
            "run_name": console_run.get("run_name"),
            "run_id": console_run.get("run_id"),
            "state": console_run.get("state"),
            "error": console_run.get("error"),
            "labels": console_run.get("labels"),
            "dest": console_run.get("dest"),
            "console_url": console_run.get("console_url"),
            "evaluation_set_snapshot": console_run.get("evaluation_set_snapshot"),
            "console_ui_bindings": console_run.get("console_ui_bindings"),
            "server_summary_metrics": console_run.get("server_summary_metrics"),
            "item_summary_metrics": console_run.get("item_summary_metrics"),
            "server_loss_clusters": console_run.get("server_loss_clusters"),
            "evaluation_set_loss_clusters": console_run.get("evaluation_set_loss_clusters"),
            "report_html": str(output_dir / f"ci_eval_report_{variant}.html"),
            "artifacts": summary.get("artifacts"),
        }

    return results


def run_path_b_server_side(
    *,
    scenarios_path: Path,
    project: str,
    region: str,
    bucket: str,
    engine_id: str,
    eval_location: str,
    max_turn: int,
    poll_interval: int = 15,
    poll_timeout: int = 900,
) -> dict[str, Any]:
    """Path B (--server-side): backend User Simulation against deployed Agent Runtime."""
    import agentplatform
    from agentplatform import types
    from app.agent import build_agent

    eval_client = agentplatform.Client(project=project, location=eval_location)
    scenarios_ds, _ = load_scenarios_dataset(scenarios_path)
    display_name = "Staging Runtime (PASS) · Server-Side Simulation"
    agent_resource = (
        f"projects/{project}/locations/{region}/reasoningEngines/{engine_id}"
    )

    experiment = eval_client.evals.create_evaluation_experiment(
        display_name=display_name,
        labels={"vertex-ai-evaluation-agent-engine-id": engine_id},
    )
    experiment_name = getattr(experiment, "name", None)

    run = eval_client.evals.create_evaluation_run(
        dataset=scenarios_ds,
        dest=f"{bucket}/prepop-sim/server-side",
        display_name=display_name,
        evaluation_experiment=experiment_name,
        agent=agent_resource,
        agent_info=types.evals.AgentInfo.load_from_agent(agent=build_agent("fixed")),
        user_simulator_config={"max_turn": max_turn},
        metrics=[
            types.RubricMetric.MULTI_TURN_TASK_SUCCESS,
            types.RubricMetric.MULTI_TURN_TOOL_USE_QUALITY,
        ],
        loss_analysis_metrics=[
            types.RubricMetric.MULTI_TURN_TASK_SUCCESS,
            types.RubricMetric.MULTI_TURN_TOOL_USE_QUALITY,
        ],
        config={"allow_cross_region_model": True},
    )

    run_name = getattr(run, "name", None)
    console_url = build_console_url(project, eval_location, experiment_name, run_name)
    print(f"[server-side] Experiment: {experiment_name}")
    print(f"[server-side] Run: {run_name}")
    print(f"[server-side] Console URL: {console_url}", flush=True)

    deadline = time.monotonic() + poll_timeout
    final_run = run
    while time.monotonic() < deadline:
        final_run = eval_client.evals.get_evaluation_run(
            name=run_name,
            include_evaluation_items=True,
        )
        state_obj = getattr(final_run, "state", None)
        state_str = getattr(state_obj, "value", None) or str(state_obj)
        print(f"[server-side] Poll {run_name} -> state={state_str}", flush=True)
        if state_str in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(poll_interval)

    state_obj = getattr(final_run, "state", None)
    state_str = getattr(state_obj, "value", None) or str(state_obj)
    run_results = getattr(final_run, "evaluation_run_results", None)
    item_eval_result = getattr(final_run, "evaluation_item_results", None)

    return {
        "mode": "path_b_server_side",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "eval_location": eval_location,
        "agent_resource": agent_resource,
        "engine_id": engine_id,
        "experiment_name": experiment_name,
        "experiment_id": experiment_name.rsplit("/", 1)[-1] if experiment_name else None,
        "run_name": run_name,
        "run_id": run_name.rsplit("/", 1)[-1] if run_name else None,
        "display_name": display_name,
        "state": state_str,
        "error": str(getattr(final_run, "error", None) or ""),
        "console_url": console_url,
        "item_summary_metrics": (
            parse_summary_metrics(item_eval_result) if item_eval_result is not None else {}
        ),
        "server_loss_clusters": parse_loss_clusters(
            getattr(run_results, "loss_analysis_results", None) if run_results else None
        ),
    }


def run_path_a_fast_submit(
    *,
    project: str,
    bucket: str,
    engine_id: str | None,
    output_dir: Path,
    eval_location: str = "us-central1",
    poll_interval: int = 15,
    poll_timeout: int = 900,
) -> dict[str, Any]:
    """Submit BOTH pre-simulated weak & fixed traces concurrently and poll both to completion."""
    import agentplatform
    from agentplatform import types

    eval_client = agentplatform.Client(project=project, location=eval_location)
    labels = {"vertex-ai-evaluation-agent-engine-id": engine_id} if engine_id else None
    canonical_policy_path = REPO_ROOT / "app" / "prompts" / "fixed_instruction.txt"

    pending: dict[str, dict[str, Any]] = {}
    for variant, label in PREPOP_VARIANTS:
        trace_path = output_dir / "fallback" / f"traces_{variant}.json"
        if not trace_path.is_file():
            raise FileNotFoundError(
                f"Cached traces not found at {trace_path}. Run without --skip-local-eval first."
            )
        traces_ds = load_traces_cache(trace_path)
        sanitize_traces_dataset(traces_ds)
        if canonical_policy_path.is_file():
            apply_canonical_policy_spec(traces_ds, canonical_policy_path)

        console_ds, inference_configs, candidate = (
            prepare_console_dataset_and_inference_configs(traces_ds)
        )
        dest = f"{bucket}/prepop-sim/{eval_location}/{variant}"

        experiment = eval_client.evals.create_evaluation_experiment(
            display_name=label,
            labels=labels,
        )
        experiment_name = getattr(experiment, "name", None)
        experiment_id = experiment_name.rsplit("/", 1)[-1] if experiment_name else None

        run = eval_client.evals.create_evaluation_run(
            dataset=console_ds,
            dest=dest,
            display_name=label,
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
                location=eval_location,
                engine_id=engine_id,
            )
            if run_name
            else {}
        )
        console_url = build_console_url(project, eval_location, experiment_name, run_name)
        print(f"[console:{variant}] Location:   {eval_location}")
        print(f"[console:{variant}] Experiment: {experiment_name}")
        print(f"[console:{variant}] Run:        {run_name}")
        print(f"[console:{variant}] URL:        {console_url}", flush=True)

        pending[variant] = {
            "variant": variant,
            "display_name": label,
            "eval_location": eval_location,
            "experiment_name": experiment_name,
            "experiment_id": experiment_id,
            "run_name": run_name,
            "run_id": run_name.rsplit("/", 1)[-1] if run_name else None,
            "candidate": candidate,
            "labels": labels,
            "dest": dest,
            "console_url": console_url,
            "console_ui_bindings": console_bindings,
            "final_run": run,
            "state": "PENDING",
            "states_seen": ["PENDING"],
        }

    deadline = time.monotonic() + poll_timeout
    terminal = {"SUCCEEDED", "FAILED", "CANCELLED"}
    while time.monotonic() < deadline:
        all_done = True
        for variant, info in pending.items():
            if info["state"] in terminal:
                continue
            final_run = eval_client.evals.get_evaluation_run(
                name=info["run_name"],
                include_evaluation_items=True,
            )
            state_obj = getattr(final_run, "state", None)
            state_str = getattr(state_obj, "value", None) or str(state_obj)
            info["final_run"] = final_run
            info["state"] = state_str
            if not info["states_seen"] or info["states_seen"][-1] != state_str:
                info["states_seen"].append(state_str)
            print(f"[console:{variant}] Poll {info['run_name']} -> state={state_str}", flush=True)
            if state_str not in terminal:
                all_done = False
        if all_done:
            break
        time.sleep(poll_interval)

    results: dict[str, Any] = {
        "mode": "path_a_pre_simulated",
        "eval_location": eval_location,
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "engine_id": engine_id,
        "runs": {},
    }

    for variant, info in pending.items():
        final_run = info["final_run"]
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
        if info["state"] == "SUCCEEDED" and eval_set_snapshot and variant == "weak":
            try:
                eval_set_loss_clusters = fetch_snapshot_loss_clusters(
                    eval_client,
                    snapshot_name=eval_set_snapshot,
                    candidate=info["candidate"],
                    location=eval_location,
                )
                print(
                    f"[console:{variant}] Verified {len(eval_set_loss_clusters)} server-side Failure Clusters on snapshot {eval_set_snapshot}",
                    flush=True,
                )
            except Exception as exc:
                print(
                    f"[warn] Could not fetch snapshot loss clusters for {variant}: {exc}",
                    file=sys.stderr,
                )

        # Merge Console metadata into existing local summary & regenerate HTML/MD report
        local_summary_path = output_dir / f"ci_eval_summary_{variant}.json"
        local_summary: dict[str, Any] = {}
        if local_summary_path.is_file():
            local_summary = json.loads(local_summary_path.read_text(encoding="utf-8"))
            console_block = {
                "eval_location": eval_location,
                "experiment_name": info["experiment_name"],
                "experiment_id": info["experiment_id"],
                "run_name": info["run_name"],
                "run_id": info["run_id"],
                "display_name": info["display_name"],
                "state": info["state"],
                "states_seen": info["states_seen"],
                "error": str(err_obj) if err_obj else None,
                "candidate": info["candidate"],
                "labels": info["labels"],
                "dest": info["dest"],
                "console_url": info["console_url"],
                "evaluation_set_snapshot": eval_set_snapshot,
                "console_ui_bindings": info.get("console_ui_bindings"),
                "server_summary_metrics": server_summary_metrics,
                "item_summary_metrics": item_summary_metrics,
                "server_loss_clusters": server_loss_clusters,
                "evaluation_set_loss_clusters": eval_set_loss_clusters,
            }
            local_summary["display_name"] = info["display_name"]
            local_summary["engine_id"] = engine_id
            local_summary["console_run"] = console_block
            local_summary_path.write_text(
                json.dumps(local_summary, indent=2), encoding="utf-8"
            )
            (output_dir / f"ci_eval_report_{variant}.html").write_text(
                render_html_report(local_summary), encoding="utf-8"
            )
            (output_dir / f"pr_comment_{variant}.md").write_text(
                render_markdown_report(local_summary), encoding="utf-8"
            )

        results["runs"][variant] = {
            "variant": variant,
            "eval_location": eval_location,
            "model": local_summary.get("model"),
            "model_location": local_summary.get("model_location"),
            "display_name": info["display_name"],
            "gate_passed": local_summary.get("passed"),
            "gate_checks": local_summary.get("gate_checks"),
            "local_summary_metrics": local_summary.get("summary_metrics"),
            "local_loss_clusters": local_summary.get("loss_clusters"),
            "experiment_name": info["experiment_name"],
            "experiment_id": info["experiment_id"],
            "run_name": info["run_name"],
            "run_id": info["run_id"],
            "state": info["state"],
            "states_seen": info["states_seen"],
            "error": str(err_obj) if err_obj else None,
            "labels": info["labels"],
            "dest": info["dest"],
            "console_url": info["console_url"],
            "evaluation_set_snapshot": eval_set_snapshot,
            "console_ui_bindings": info.get("console_ui_bindings"),
            "server_summary_metrics": server_summary_metrics,
            "item_summary_metrics": item_summary_metrics,
            "server_loss_clusters": server_loss_clusters,
            "evaluation_set_loss_clusters": eval_set_loss_clusters,
            "report_html": str(output_dir / f"ci_eval_report_{variant}.html"),
            "artifacts": local_summary.get("artifacts"),
        }

    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pre-populate FAIL & PASS Simulation runs in Cloud Console."
    )
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=REPO_ROOT / "eval" / "scenarios.json",
        help="Path to scenarios JSON file.",
    )
    parser.add_argument(
        "--engine-id",
        default=None,
        help="Deployed Agent Runtime ENGINE_ID (falls back to env / .env.demo).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "artifacts",
        help="Directory for reports and prepop_simulation_results.json.",
    )
    parser.add_argument(
        "--max-turn",
        type=int,
        default=5,
        help="Max simulated turns per conversation.",
    )
    parser.add_argument(
        "--poll-timeout",
        type=int,
        default=900,
        help="Max seconds to wait for each Console EvaluationRun.",
    )
    parser.add_argument(
        "--reuse-traces",
        action="store_true",
        help="Reuse cached traces_<variant>.json under artifacts/fallback/ if present.",
    )
    parser.add_argument(
        "--skip-local-eval",
        action="store_true",
        help="With --reuse-traces, submit both Console runs concurrently without re-running local evaluate().",
    )
    parser.add_argument(
        "--server-side",
        action="store_true",
        help="Run Path B (backend server-side User Simulation against deployed Runtime).",
    )
    parser.add_argument(
        "--location",
        "--eval-location",
        dest="eval_location",
        default="us-central1",
        help="Eval client location for Cloud Console persistence (default: us-central1 so Top issue clusters renders in UI).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project, region, bucket = ensure_enterprise_env()
    engine_id = resolve_engine_id(args.engine_id)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    if args.server_side:
        if not engine_id:
            print(
                "[error] --server-side requires --engine-id or ENGINE_ID/AGENT_RUNTIME_NAME in env/.env.demo.",
                file=sys.stderr,
            )
            return 1
        result = run_path_b_server_side(
            scenarios_path=args.scenarios,
            project=project,
            region=region,
            bucket=bucket,
            engine_id=engine_id,
            eval_location=args.eval_location,
            max_turn=args.max_turn,
            poll_timeout=args.poll_timeout,
        )
        out_path = args.output_dir / "prepop_server_side_result.json"
        out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"[server-side] Wrote {out_path}")
        return 0 if result["state"] == "SUCCEEDED" else 1

    if args.reuse_traces and args.skip_local_eval:
        results = run_path_a_fast_submit(
            project=project,
            bucket=bucket,
            engine_id=engine_id,
            output_dir=args.output_dir,
            eval_location=args.eval_location,
            poll_timeout=args.poll_timeout,
        )
    else:
        results = run_path_a(
            scenarios_path=args.scenarios,
            bucket=bucket,
            engine_id=engine_id,
            output_dir=args.output_dir,
            max_turn=args.max_turn,
            poll_timeout=args.poll_timeout,
            reuse_traces=args.reuse_traces,
        )
    out_path = args.output_dir / "prepop_simulation_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[prepop] Saved combined results to {out_path}")

    all_ok = all(
        run_info.get("state") == "SUCCEEDED"
        for run_info in results["runs"].values()
    )
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
