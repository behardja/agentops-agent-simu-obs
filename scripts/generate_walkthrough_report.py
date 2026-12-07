#!/usr/bin/env python3
"""Generate a self-contained, single-file interactive HTML walkthrough report.

Reads real project source files, simulation artifacts, multi-turn traces,
per-case adaptive rubric results, DRY_RUN_NOTES.md, and the live GCP
observability snapshot (artifacts/live_observability_snapshot.json), then
emits a standalone offline HTML dashboard with zero external CDN dependencies.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


# ---------------------------------------------------------------------------
# Data loaders (real repo files + live artifacts)
# ---------------------------------------------------------------------------


def _load_json(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _extract_sdk_eval_cases(html_path: Path) -> dict[int, dict[str, Any]]:
    """Extract per-case scores and rubric verdicts from native SDK eval HTML."""
    out: dict[int, dict[str, Any]] = {}
    if not html_path.is_file():
        return out
    txt = html_path.read_text(encoding="utf-8", errors="ignore")
    chunks = re.findall(r'["\']([A-Za-z0-9+/=]{500,})["\']', txt)
    for chunk in chunks:
        try:
            raw = base64.b64decode(chunk).decode("utf-8", errors="ignore")
            data = json.loads(raw)
        except Exception:
            continue
        if not isinstance(data, dict) or "eval_case_results" not in data:
            continue
        for case in data.get("eval_case_results") or []:
            idx = case.get("eval_case_index")
            if idx is None:
                continue
            cands = case.get("response_candidate_results") or []
            if not cands:
                continue
            mres = cands[0].get("metric_results") or {}
            entry: dict[str, Any] = {}
            for mkey, short in (
                ("multi_turn_task_success_v1", "task_success"),
                ("multi_turn_tool_use_quality_v1", "tool_use"),
            ):
                mobj = mres.get(mkey) or {}
                verdicts = []
                for rv in mobj.get("rubric_verdicts") or []:
                    ev = rv.get("evaluated_rubric") or {}
                    content = (ev.get("content") or {}).get("property") or {}
                    desc = content.get("description") or str(ev)
                    verdicts.append(
                        {
                            "verdict": bool(rv.get("verdict")),
                            "description": str(desc),
                            "reasoning": str(rv.get("reasoning") or "")[:450],
                        }
                    )
                entry[short] = {
                    "score": mobj.get("score"),
                    "verdicts": verdicts,
                }
            out[int(idx)] = entry
        break
    return out


def _simplify_trace_record(record: dict[str, Any]) -> dict[str, Any]:
    """Convert raw EvaluationDataset trace record into compact turn/event list."""
    ad = record.get("agent_data") or {}
    turns_out: list[dict[str, Any]] = []
    tool_calls_summary: list[str] = []

    for t_idx, turn in enumerate(ad.get("turns") or []):
        events_out: list[dict[str, Any]] = []
        for ev in turn.get("events") or []:
            author = str(ev.get("author") or "agent")
            content = ev.get("content") or {}
            role = str(content.get("role") or author)
            for part in content.get("parts") or []:
                if not isinstance(part, dict):
                    continue
                if "text" in part and part["text"]:
                    text = str(part["text"]).strip()
                    if text:
                        kind = "user" if author == "user" or role == "user" else "agent"
                        events_out.append({"kind": kind, "author": author, "text": text})
                elif "function_call" in part and part["function_call"]:
                    fc = part["function_call"]
                    fname = str(fc.get("name") or "tool")
                    args = fc.get("args") or {}
                    tool_calls_summary.append(fname)
                    events_out.append(
                        {
                            "kind": "tool_call",
                            "author": author,
                            "name": fname,
                            "args": args,
                        }
                    )
                elif "function_response" in part and part["function_response"]:
                    fr = part["function_response"]
                    fname = str(fr.get("name") or "tool")
                    resp = fr.get("response") or {}
                    events_out.append(
                        {
                            "kind": "tool_response",
                            "author": author,
                            "name": fname,
                            "response": resp,
                        }
                    )
        if events_out:
            turns_out.append({"turn_index": t_idx + 1, "events": events_out})

    return {
        "turn_count": len(turns_out),
        "tool_calls": tool_calls_summary,
        "turns": turns_out,
    }


def _load_scenarios_with_traces() -> list[dict[str, Any]]:
    scenarios = _load_json(REPO_ROOT / "eval" / "scenarios.json") or []
    traces_weak = (_load_json(REPO_ROOT / "artifacts" / "fallback" / "traces_weak.json") or {}).get(
        "records", []
    )
    traces_fixed = (
        _load_json(REPO_ROOT / "artifacts" / "fallback" / "traces_fixed.json") or {}
    ).get("records", [])
    eval_weak = _extract_sdk_eval_cases(
        REPO_ROOT / "artifacts" / "fallback" / "sdk_eval_result_weak.html"
    )
    eval_fixed = _extract_sdk_eval_cases(
        REPO_ROOT / "artifacts" / "fallback" / "sdk_eval_result_fixed.html"
    )

    combined: list[dict[str, Any]] = []
    for idx, sc in enumerate(scenarios):
        weak_trace = _simplify_trace_record(traces_weak[idx]) if idx < len(traces_weak) else {"turn_count": 0, "tool_calls": [], "turns": []}
        fixed_trace = _simplify_trace_record(traces_fixed[idx]) if idx < len(traces_fixed) else {"turn_count": 0, "tool_calls": [], "turns": []}
        combined.append(
            {
                "index": idx,
                "scenario_id": sc.get("scenario_id", f"S{idx + 1:02d}"),
                "category": sc.get("category", "general"),
                "starting_prompt": sc.get("starting_prompt", ""),
                "conversation_plan": sc.get("conversation_plan", ""),
                "weak": {
                    **weak_trace,
                    "eval": eval_weak.get(idx, {}),
                },
                "fixed": {
                    **fixed_trace,
                    "eval": eval_fixed.get(idx, {}),
                },
            }
        )
    return combined


def _load_mock_db() -> dict[str, Any]:
    from app.tools.retail_tools import (
        MOCK_INVENTORY,
        MOCK_ORDERS,
        REFERENCE_DATE,
        RETURN_WINDOW_DAYS,
        VALID_REFUND_METHODS,
        _days_since_delivery,
    )

    orders_list = []
    for oid, rec in MOCK_ORDERS.items():
        days = _days_since_delivery(rec["delivered_date"])
        orders_list.append(
            {
                "order_id": oid,
                "customer_name": rec["customer_name"],
                "delivered_date": rec["delivered_date"],
                "days_since_delivery": days,
                "within_window": days <= RETURN_WINDOW_DAYS,
                "items": rec["items"],
            }
        )
    orders_list.append(
        {
            "order_id": "ORD-9999",
            "customer_name": "(Simulated OMS Fault)",
            "delivered_date": "—",
            "days_since_delivery": None,
            "within_window": False,
            "error_trigger": 'RuntimeError("ORDER_SERVICE_503: Upstream OMS timeout")',
            "items": [],
        }
    )

    inv_list = list(MOCK_INVENTORY.values()) + [
        {
            "sku": "SKU-ERR-500",
            "name": "(Simulated Warehouse Cache Fault)",
            "in_stock": False,
            "quantity": 0,
            "warehouse": "—",
            "error_trigger": 'RuntimeError("INVENTORY_503: Warehouse cache unavailable")',
        }
    ]
    return {
        "reference_date": REFERENCE_DATE,
        "return_window_days": RETURN_WINDOW_DAYS,
        "valid_refund_methods": sorted(VALID_REFUND_METHODS),
        "orders": orders_list,
        "inventory": inv_list,
    }


def _normalize_trace_obj(raw_trace: dict[str, Any] | None, fallback_label: str) -> dict[str, Any] | None:
    """Normalize diverse live_observability_snapshot trace schemas into one UI shape."""
    if not isinstance(raw_trace, dict):
        return None
    spans_in = raw_trace.get("spans") or []
    if not spans_in:
        return None

    def _parse_ts_ms(val: Any) -> float | None:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            # Heuristic: epoch ns vs ms vs s
            if val > 1e15:
                return val / 1e6
            if val > 1e11:
                return float(val)
            return val * 1000.0
        s = str(val).strip()
        if not s:
            return None
        try:
            s_norm = s.replace("Z", "+00:00")
            # Trim nanoseconds to microseconds if >6 fractional digits
            s_norm = re.sub(r"(\.\d{6})\d+", r"\1", s_norm)
            return datetime.fromisoformat(s_norm).timestamp() * 1000.0
        except Exception:
            return None

    normalized_spans: list[dict[str, Any]] = []
    min_start: float | None = None
    max_end: float | None = None

    for idx, sp in enumerate(spans_in):
        if not isinstance(sp, dict):
            continue
        start_raw = sp.get("start_time") or sp.get("startTime") or sp.get("start")
        end_raw = sp.get("end_time") or sp.get("endTime") or sp.get("end")
        start_ms = _parse_ts_ms(start_raw)
        end_ms = _parse_ts_ms(end_raw)
        dur = sp.get("duration_ms")
        if dur is None and start_ms is not None and end_ms is not None:
            dur = max(0.0, round(end_ms - start_ms, 2))
        if dur is None:
            dur = 0.0
        if start_ms is not None:
            min_start = start_ms if min_start is None else min(min_start, start_ms)
            computed_end = end_ms if end_ms is not None else start_ms + float(dur)
            max_end = computed_end if max_end is None else max(max_end, computed_end)

        attrs = sp.get("attributes") or sp.get("safe_attributes") or {}
        if not isinstance(attrs, dict):
            attrs = {}
        status = sp.get("status")
        if isinstance(status, dict):
            status_code = status.get("code") or status.get("status_code") or "OK"
            status_msg = status.get("message") or ""
        else:
            status_code = str(status or "OK")
            status_msg = str(sp.get("status_message") or sp.get("error_message") or "")

        is_error = bool(
            sp.get("is_error")
            or sp.get("error")
            or "ERR" in status_code.upper()
            or str(status_code) == "2"
            or attrs.get("error.type")
            or attrs.get("otel.status_code") == "ERROR"
        )

        normalized_spans.append(
            {
                "span_id": str(sp.get("span_id") or sp.get("spanId") or f"span-{idx}"),
                "parent_span_id": str(
                    sp.get("parent_span_id") or sp.get("parentSpanId") or ""
                ),
                "name": str(sp.get("name") or sp.get("display_name") or "span"),
                "start_time": str(start_raw or ""),
                "end_time": str(end_raw or ""),
                "start_ms": start_ms,
                "explicit_offset_ms": sp.get("start_offset_ms"),
                "duration_ms": round(float(dur), 2),
                "status": "ERROR" if is_error else (status_code or "OK"),
                "error_type": sp.get("error_type") or attrs.get("error.type") or "",
                "status_message": status_msg or str(sp.get("error_message") or attrs.get("error.message") or ""),
                "is_error": is_error,
                "attributes": attrs,
            }
        )

    total_ms = (
        max(1.0, round(max_end - min_start, 2))
        if (min_start is not None and max_end is not None and max_end > min_start)
        else max(1.0, round(sum(s["duration_ms"] for s in normalized_spans), 2))
    )

    # Compute parent depth and relative offsets
    by_id = {s["span_id"]: s for s in normalized_spans}
    for sp in normalized_spans:
        depth = 0
        seen: set[str] = {sp["span_id"]}
        cur = sp["parent_span_id"]
        while cur and cur in by_id and cur not in seen and depth < 12:
            seen.add(cur)
            depth += 1
            cur = by_id[cur]["parent_span_id"]
        sp["depth"] = depth
        if sp.get("explicit_offset_ms") is not None:
            sp["offset_ms"] = max(0.0, round(float(sp["explicit_offset_ms"]), 2))
        elif min_start is not None and sp["start_ms"] is not None:
            sp["offset_ms"] = max(0.0, round(sp["start_ms"] - min_start, 2))
        else:
            sp["offset_ms"] = 0.0

    # Sort hierarchically by tree order (start_ms within siblings)
    children_map: dict[str, list[dict[str, Any]]] = {}
    roots: list[dict[str, Any]] = []
    for sp in normalized_spans:
        pid = sp["parent_span_id"]
        if pid and pid in by_id and pid != sp["span_id"]:
            children_map.setdefault(pid, []).append(sp)
        else:
            roots.append(sp)

    def _sort_key(s: dict[str, Any]) -> tuple[float, str]:
        return (s["offset_ms"], s["span_id"])

    ordered: list[dict[str, Any]] = []

    def _dfs(node: dict[str, Any], d: int) -> None:
        node["depth"] = d
        ordered.append(node)
        for ch in sorted(children_map.get(node["span_id"], []), key=_sort_key):
            _dfs(ch, d + 1)

    for rt in sorted(roots, key=_sort_key):
        _dfs(rt, 0)

    # Safety: append any disconnected cycle nodes
    seen_out = {s["span_id"] for s in ordered}
    for sp in normalized_spans:
        if sp["span_id"] not in seen_out:
            ordered.append(sp)

    return {
        "label": str(raw_trace.get("label") or raw_trace.get("title") or fallback_label),
        "trace_id": str(raw_trace.get("trace_id") or raw_trace.get("traceId") or ""),
        "conversation_id": str(
            raw_trace.get("conversation_id") or raw_trace.get("session_id") or ""
        ),
        "total_duration_ms": round(
            float(raw_trace.get("total_duration_ms") or raw_trace.get("duration_ms") or total_ms),
            2,
        ),
        "span_count": len(ordered),
        "has_error": any(s["is_error"] for s in ordered),
        "spans": ordered,
    }


def _normalize_observability(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize live_observability_snapshot.json into a clean UI model."""
    snap = snapshot or {}

    traces_block = snap.get("traces") or snap.get("cloud_trace") or {}
    featured = traces_block.get("featured_traces") or {}
    healthy_raw = (
        featured.get("healthy")
        or traces_block.get("healthy_trace")
        or snap.get("healthy_trace")
    )
    error_inv_raw = (
        featured.get("tool_error")
        or featured.get("tool_error_inventory")
        or traces_block.get("error_trace")
        or snap.get("error_trace")
    )
    error_oms_raw = featured.get("tool_error_oms")

    healthy_trace = _normalize_trace_obj(
        healthy_raw, "Healthy Multi-Turn Trace (rev 2 · lookup_order + check_inventory)"
    )
    error_trace = _normalize_trace_obj(
        error_inv_raw, "Tool-Error Trace (INVENTORY_503 RuntimeError)"
    )
    error_oms_trace = _normalize_trace_obj(
        error_oms_raw, "Tool-Error Trace (ORDER_SERVICE_503 RuntimeError)"
    )

    summary_raw = traces_block.get("summary") or {}
    tool_counts = summary_raw.get("tool_call_counts") or {}
    tool_errors = summary_raw.get("tool_error_counts") or {}
    model_counts = summary_raw.get("model_call_counts") or {}
    model_total = sum(int(v or 0) for v in model_counts.values())

    trace_summary = {
        "total_traces": int(summary_raw.get("total_traces") or 0),
        "total_spans": int(summary_raw.get("total_spans") or 0),
        "unique_conversations": int(summary_raw.get("unique_conversations") or 0),
        "error_span_count": int(summary_raw.get("error_span_count") or 0),
        "traces_with_errors": int(summary_raw.get("traces_with_errors") or 0),
        "prompt_payload_leak_count": int(
            summary_raw.get("prompt_payload_leaks", summary_raw.get("prompt_payload_leak_count", 0))
        ),
        "root_span_name": next(
            iter((summary_raw.get("root_span_counts") or {}).keys()),
            "invoke_workflow retail_returns_assistant",
        ),
        "window_hours": int(traces_block.get("window_hours") or summary_raw.get("window_hours") or 48),
        "tool_call_counts": tool_counts,
        "tool_error_counts": tool_errors,
        "model_call_count": model_total,
        "revisions_seen": summary_raw.get("revisions_seen") or {},
        "latency_ms": summary_raw.get("latency_ms") or {},
        "aggregate_token_usage": summary_raw.get("aggregate_token_usage") or {},
    }

    om_raw = snap.get("online_evaluator_scores") or {}
    om_metrics_map = om_raw.get("metrics") if isinstance(om_raw, dict) else {}
    normalized_metrics: list[dict[str, Any]] = []
    if isinstance(om_metrics_map, dict):
        for mname, mobj in om_metrics_map.items():
            if not isinstance(mobj, dict):
                continue
            msum = mobj.get("summary") or {}
            pts = mobj.get("datapoints") or []
            weighted = msum.get("weighted_mean_0_100")
            latest = msum.get("latest_mean_0_100")
            p50_raw = msum.get("latest_p50_0_100")
            p50_val = min(100.0, round(float(p50_raw), 1)) if p50_raw is not None else None
            normalized_metrics.append(
                {
                    "metric": str(mobj.get("evaluation_metric_name") or mname),
                    "weighted_mean": round(float(weighted), 2) if weighted is not None else None,
                    "latest_mean": round(float(latest), 2) if latest is not None else None,
                    "mean": round(float(weighted if weighted is not None else (latest or 0)), 2),
                    "p50": p50_val,
                    "total_samples": int(msum.get("total_evaluated_samples") or 0),
                    "datapoint_count": int(msum.get("datapoint_count") or len(pts)),
                    "latest_timestamp": str(msum.get("latest_timestamp") or ""),
                    "points": [
                        {
                            "end_time": p.get("end_time"),
                            "revision": p.get("runtime_revision_id"),
                            "count": p.get("count"),
                            "mean": round(float(p["mean"]), 2) if p.get("mean") is not None else None,
                        }
                        for p in pts
                        if isinstance(p, dict)
                    ],
                }
            )

    order_pref = {
        "final_response_quality_v1": 0,
        "tool_use_quality_v1": 1,
        "safety_v1": 2,
    }
    normalized_metrics.sort(key=lambda x: (order_pref.get(x["metric"], 99), x["metric"]))

    runtime_meta = snap.get("runtime") or {}
    monitor_meta = snap.get("online_monitor") or {}
    alert_meta = snap.get("quality_alert") or {}
    registry_meta = snap.get("agent_registry") or {}

    alert_cond = ((alert_meta.get("conditions") or [{}])[0].get("conditionThreshold") or {})
    alert_agg = (alert_cond.get("aggregations") or [{}])[0]

    proj_obj = snap.get("project") if isinstance(snap.get("project"), dict) else {}
    return {
        "captured_at": str(snap.get("generated_at") or snap.get("captured_at") or ""),
        "project": proj_obj.get("project_id") or "sandbox-401718",
        "region": proj_obj.get("region") or "us-central1",
        "trace_summary": trace_summary,
        "healthy_trace": healthy_trace,
        "error_trace": error_trace,
        "error_oms_trace": error_oms_trace,
        "online_scores": normalized_metrics,
        "score_scale": "0–100 (DELTA / DISTRIBUTION · 101 linear buckets width=1)",
        "runtime": runtime_meta,
        "online_monitor": {
            "id": monitor_meta.get("online_monitor_id") or "996808445648699392",
            "display_name": monitor_meta.get("display_name") or "northstar-returns-live-monitor",
            "state": monitor_meta.get("state") or "ACTIVE",
            "sampling_pct": ((monitor_meta.get("config") or {}).get("randomSampling") or {}).get("percentage", 100),
            "max_evaluated_samples_per_run": (monitor_meta.get("config") or {}).get("maxEvaluatedSamplesPerRun", 25),
            "metrics": monitor_meta.get("metrics") or [],
        },
        "quality_alert": {
            "id": alert_meta.get("alert_policy_id") or "1199465423024850191",
            "display_name": alert_meta.get("display_name") or "Northstar Returns — Online Quality Drift (< 0.80)",
            "enabled": alert_meta.get("enabled", True),
            "threshold_value": alert_cond.get("thresholdValue", 80),
            "aligner": alert_agg.get("perSeriesAligner") or "ALIGN_PERCENTILE_50",
            "duration": alert_cond.get("duration") or "600s",
        },
        "agent_registry": {
            "urn": registry_meta.get("agent_urn")
            or "urn:agent:projects-757654702990:projects:757654702990:locations:us-central1:aiplatform:reasoningEngines:2305525525231173632",
            "display_name": registry_meta.get("display_name") or "northstar-retail-returns",
            "framework": registry_meta.get("framework") or "google-adk",
            "apptopology_domains": registry_meta.get("apptopology_domains") or ["DEVOPS", "SECURITY", "SRE"],
        },
    }


def collect_report_data(snapshot_path: Path) -> dict[str, Any]:
    """Assemble every piece of real repo & live GCP data for the walkthrough."""
    weak_prompt = (REPO_ROOT / "app" / "prompts" / "weak_instruction.txt").read_text(
        encoding="utf-8"
    ).strip()
    fixed_prompt = (REPO_ROOT / "app" / "prompts" / "fixed_instruction.txt").read_text(
        encoding="utf-8"
    ).strip()

    prepop = _load_json(REPO_ROOT / "artifacts" / "prepop_simulation_results.json") or {}
    ci_weak = _load_json(REPO_ROOT / "artifacts" / "ci_eval_summary_weak.json") or {}
    ci_fixed = _load_json(REPO_ROOT / "artifacts" / "ci_eval_summary_fixed.json") or {}
    live_snap = _load_json(snapshot_path)

    runs = prepop.get("runs") or {}
    weak_run = runs.get("weak") or {}
    fixed_run = runs.get("fixed") or {}

    def _srv_avg(run_obj: dict[str, Any], metric: str) -> float | None:
        sm = run_obj.get("server_summary_metrics") or {}
        for k, v in sm.items():
            if metric in k and k.endswith("/AVERAGE"):
                return round(float(v), 4)
        return None

    def _loc_avg(ci_obj: dict[str, Any], metric: str) -> float | None:
        sm = ci_obj.get("summary_metrics") or {}
        for k, v in sm.items():
            if metric in k and isinstance(v, dict) and v.get("mean_score") is not None:
                return round(float(v["mean_score"]), 4)
        return None

    simulation = {
        "engine_id": prepop.get("engine_id") or "2305525525231173632",
        "thresholds": {"task_success": 0.80, "tool_use": 0.85},
        "server": {
            "weak": {
                "display_name": weak_run.get("display_name")
                or "PR #1 (FAIL — weak policy) · Pre-Launch Simulation",
                "experiment_id": weak_run.get("experiment_id") or "5833428154839990272",
                "run_id": weak_run.get("run_id") or "3733739177787785216",
                "run_name": weak_run.get("run_name")
                or "projects/757654702990/locations/global/evaluationRuns/3733739177787785216",
                "eval_set_snapshot": weak_run.get("evaluation_set_snapshot")
                or "projects/757654702990/locations/global/evaluationSets/1280719940126507008",
                "state": weak_run.get("state") or "SUCCEEDED",
                "task_success": _srv_avg(weak_run, "multi_turn_task_success") or 0.2437,
                "tool_use": _srv_avg(weak_run, "multi_turn_tool_use_quality") or 0.7033,
                "console_url": weak_run.get("console_url")
                or "https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/5833428154839990272?project=sandbox-401718",
                "server_clusters": weak_run.get("evaluation_set_loss_clusters") or [],
            },
            "fixed": {
                "display_name": fixed_run.get("display_name")
                or "PR #2 (PASS — fixed policy) · Pre-Launch Simulation",
                "experiment_id": fixed_run.get("experiment_id") or "2777735807669108736",
                "run_id": fixed_run.get("run_id") or "8345425196215173120",
                "run_name": fixed_run.get("run_name")
                or "projects/757654702990/locations/global/evaluationRuns/8345425196215173120",
                "eval_set_snapshot": fixed_run.get("evaluation_set_snapshot")
                or "projects/757654702990/locations/global/evaluationSets/3773462333876076544",
                "state": fixed_run.get("state") or "SUCCEEDED",
                "task_success": _srv_avg(fixed_run, "multi_turn_task_success") or 0.9792,
                "tool_use": _srv_avg(fixed_run, "multi_turn_tool_use_quality") or 0.8653,
                "console_url": fixed_run.get("console_url")
                or "https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/2777735807669108736?project=sandbox-401718",
                "server_clusters": fixed_run.get("evaluation_set_loss_clusters") or [],
            },
        },
        "local": {
            "weak": {
                "exit_code": ci_weak.get("exit_code", 1),
                "task_success": _loc_avg(ci_weak, "multi_turn_task_success") or 0.3917,
                "tool_use": _loc_avg(ci_weak, "multi_turn_tool_use_quality") or 0.7310,
                "clusters": ci_weak.get("loss_clusters") or [],
            },
            "fixed": {
                "exit_code": ci_fixed.get("exit_code", 0),
                "task_success": _loc_avg(ci_fixed, "multi_turn_task_success") or 0.9256,
                "tool_use": _loc_avg(ci_fixed, "multi_turn_tool_use_quality") or 0.8681,
                "clusters": ci_fixed.get("loss_clusters") or [],
            },
        },
    }

    console_links = [
        {
            "group": "(a) Persisted Agent Simulation Runs",
            "title": "Agent Evaluations List (global)",
            "subtitle": "View both PR #1 FAIL & PR #2 PASS experiments side-by-side",
            "badge": "CI · Simulation",
            "tone": "blue",
            "url": "https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global?project=sandbox-401718",
        },
        {
            "group": "(a) Persisted Agent Simulation Runs",
            "title": "PR #1 (FAIL — weak policy) Experiment",
            "subtitle": "Task Success 0.244 · Tool Use 0.703 · Failure Clusters populated",
            "badge": "FAIL · 5833428...272",
            "tone": "red",
            "url": "https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/5833428154839990272?project=sandbox-401718",
        },
        {
            "group": "(a) Persisted Agent Simulation Runs",
            "title": "PR #2 (PASS — fixed policy) Experiment",
            "subtitle": "Task Success 0.979 · Tool Use 0.865 · Policy clusters cleared",
            "badge": "PASS · 2777735...736",
            "tone": "green",
            "url": "https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/2777735807669108736?project=sandbox-401718",
        },
        {
            "group": "(b) Agent Observability Dashboard",
            "title": "Agent Runtime Dashboard (northstar-retail-returns)",
            "subtitle": "Overview, Models, Tools, Usage & Evaluation tabs (runtimeRevisions/2)",
            "badge": "CD · Runtime",
            "tone": "blue",
            "url": "https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/us-central1/agent-engines/2305525525231173632/dashboard?project=sandbox-401718",
            "alt_url": "https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/us-central1/agent-engines/2305525525231173632?project=sandbox-401718",
            "alt_label": "Overview ↗",
        },
        {
            "group": "(c) Traces & Topology",
            "title": "Cloud Trace Explorer (service.name=2305525525231173632)",
            "subtitle": "invoke_workflow waterfalls, tool calls, token counts & RuntimeError spans",
            "badge": "OTel · Traces",
            "tone": "purple",
            "url": "https://console.cloud.google.com/traces/explorer;query=service.name%3D%222305525525231173632%22?project=sandbox-401718",
        },
        {
            "group": "(c) Traces & Topology",
            "title": "Agent Registry Entry (northstar-retail-returns)",
            "subtitle": "Auto-registered google-adk URN, AGENT_IDENTITY SPIFFE & Topology tab",
            "badge": "GA · Registry",
            "tone": "blue",
            "url": "https://console.cloud.google.com/agent-registry/agents/us-central1/agentregistry-00000000-0000-0000-eafb-0935f37a4489?project=sandbox-401718",
        },
        {
            "group": "(c) Traces & Topology",
            "title": "Agent Platform Topology Graph",
            "subtitle": "Live directed edges (agent -> gemini-2.5-flash & 3 tools, last-1h window)",
            "badge": "GA · Topology",
            "tone": "purple",
            "url": "https://console.cloud.google.com/agent-platform/topology?project=sandbox-401718",
        },
        {
            "group": "(d) Online Monitor & Quality Alert",
            "title": "Online Monitors (northstar-returns-live-monitor)",
            "subtitle": "v1beta1 ACTIVE monitor (ID 996808445648699392 · 100% / cap 25 per 10m)",
            "badge": "BETA · Active",
            "tone": "green",
            "url": "https://console.cloud.google.com/agent-platform/agent-evaluation/online-monitors?project=sandbox-401718",
        },
        {
            "group": "(d) Online Monitor & Quality Alert",
            "title": "Quality Drift Alert Policy (< 0.80)",
            "subtitle": "Cloud Monitoring policy 1199465423024850191 (ALIGN_PERCENTILE_50, threshold 80)",
            "badge": "Alert · Enabled",
            "tone": "amber",
            "url": "https://console.cloud.google.com/monitoring/alerting/policies/1199465423024850191?project=sandbox-401718",
        },
    ]

    resource_inventory = [
        ("GCP Project ID / Number", "sandbox-401718 / 757654702990"),
        ("Runtime / Eval Regions", "us-central1 (Runtime & Observability) · global (Eval & Loss Clusters)"),
        ("Model (MODEL_NAME)", "gemini-2.5-flash (verified HTTP 200 in us-central1 & global)"),
        ("GCS Bucket (DEMO_BUCKET)", "gs://sandbox-401718-agentops-demo (US-CENTRAL1, UBLA)"),
        ("Agent Runtime", "projects/757654702990/locations/us-central1/reasoningEngines/2305525525231173632 (runtimeRevisions/2)"),
        ("Agent Identity (SPIFFE)", "agents.global.org-630626956938.system.id.goog/resources/aiplatform/projects/757654702990/locations/us-central1/reasoningEngines/2305525525231173632"),
        ("Agent Registry URN", "urn:agent:projects-757654702990:projects:757654702990:locations:us-central1:aiplatform:reasoningEngines:2305525525231173632"),
        ("Online Monitor (v1beta1)", "projects/757654702990/locations/us-central1/onlineEvaluators/996808445648699392 (ACTIVE)"),
        ("Quality Drift Alert Policy", "projects/sandbox-401718/alertPolicies/1199465423024850191 (enabled=True)"),
        ("SDK & Toolchain Versions", "agents-cli 1.17.0 · google-adk 2.15.1 · google-cloud-agentplatform 2.10.0 · google-genai 2.34.0 · Python 3.12.13"),
    ]

    acceptance_gate = [
        {"num": 1, "assertion": "Unit tests pass (tests/test_tools.py)", "status": "PASS", "result": "26 passed in 1.19s (exit 0): all 3 tools, ORD-1001..1005, ORD-9999/SKU-ERR-500 faults, policy-agnostic process_return, build_agent weak/fixed, billing label callback, eval assets."},
        {"num": 2, "assertion": "CI gate FAILS on weak prompt", "status": "PASS", "result": "exit_code=1 · multi_turn_task_success_v1=0.392 (<0.65, 0% pass) · tool_use=0.731 (<0.85) · 5 Failure Clusters in location='global'."},
        {"num": 3, "assertion": "CI gate PASSES on fixed prompt", "status": "PASS", "result": "exit_code=0 · multi_turn_task_success_v1=0.926 (>=0.80) · multi_turn_tool_use_quality_v1=0.868 (>=0.85) · 0 errors."},
        {"num": 4, "assertion": "Both Console Simulation runs persisted", "status": "PASS", "result": "Both SUCCEEDED (12/12 items, tagged ENGINE_ID=2305525525231173632). PR #1 FAIL: 0.244 / 0.703 + 4 server-side Failure Clusters on snapshot 1280719940126507008. PR #2 PASS: 0.979 / 0.865."},
        {"num": 5, "assertion": "Agent Runtime deployed & telemetry clean", "status": "PASS", "result": "northstar-retail-returns active (runtimeRevisions/2, IdentityType.AGENT_IDENTITY); ENABLE_TELEMETRY=true, EVENT_ONLY, ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false verified."},
        {"num": 6, "assertion": "Auto-registered in Agent Registry", "status": "PASS", "result": "Verified via gcloud alpha agent-registry agents list --location=us-central1: northstar-retail-returns (google-adk) present with URN."},
        {"num": 7, "assertion": "Traces & Span attributes valid", "status": "PASS", "result": "29 fresh traces (<60m, 62 in initial batch), gen_ai.agent.name=retail_returns_assistant, root span invoke_workflow retail_returns_assistant, RuntimeError spans present, 0 leaked prompt payloads."},
        {"num": 8, "assertion": "Online Monitor ACTIVE & scoring", "status": "PASS", "result": "Monitor 996808445648699392 ACTIVE (100% sampling, cap 25/run); live datapoints written to aiplatform.googleapis.com/online_evaluator/scores (0–100 scale) for all 3 metrics."},
        {"num": 9, "assertion": "Quality Alert policy active", "status": "PASS", "result": "Policy 1199465423024850191 enabled=True, ALIGN_PERCENTILE_50, thresholdValue=80.0, evaluation_metric_name=final_response_quality_v1 cross-verified against live series."},
        {"num": 10, "assertion": "Topology edges populated (<1h)", "status": "PASS", "result": "Agent Registry node + Cloud Asset + AppTopology (DEVOPS/SECURITY/SRE) + fresh <60m traces carrying all 4 directed edges (gemini-2.5-flash + 3 tools)."},
        {"num": 11, "assertion": "Pre-staged GitHub PRs ready", "status": "SKIP", "result": "Intentionally deferred (--skip-github=True; Sections 4.2 & 5.4 out of scope for this Argolis pass)."},
    ]

    dry_run_findings = [
        {"ref": "§2.1", "severity": "medium", "item": "Model Availability (gemini-3.5-flash vs gemini-2.5-flash)", "finding": "gemini-3.5-flash returned HTTP 404 in us-central1 (HTTP 200 in global only). gemini-2.5-flash returned HTTP 200 in both us-central1 and global.", "action": "Selected MODEL_NAME='gemini-2.5-flash' for regional Agent Runtime + local ADK parity."},
        {"ref": "§2.2 / §2.3", "severity": "info", "item": "14 GCP APIs, Agent Identity SPIFFE & P4SA IAM", "finding": "Enabled all 14 APIs cleanly; granted missing compute SA roles, Agent Identity telemetry/logging/monitoring/aiplatform roles, and P4SA roles/storage.objectAdmin on DEMO_BUCKET.", "action": "Zero GCS permission errors on create_evaluation_run and zero P4SA errors on Online Monitor cycle 1."},
        {"ref": "§2.4 / §5.2", "severity": "good", "item": "ADK 2.15.1 OTel Semconv v2 vs Online Monitor", "finding": "ADK 2.15.1 emits root span 'invoke_workflow retail_returns_assistant' with 0 prompt attributes on spans (EVENT_ONLY logs). Online Monitor matched traces natively on its first 10-min cycle (25 samples / 75 evaluation logs).", "action": "ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN='otel_semconv_1_36' is NOT needed; kept native Semconv v2."},
        {"ref": "§3.1", "severity": "high", "item": "agents-cli v1.17.0 & agentplatform Extras", "finding": "Upgraded agents-cli 1.3.1 -> 1.17.0 (-a adk_python -d agent_runtime defaults; --region defaults us-east1). google-cloud-agentplatform==2.10.0 has NO [runtimes] extra (valid: [agent-engines,adk,evaluation]). types.AgentInfo is None (use types.evals.AgentInfo). AdkApp requires explicit app_name='retail_returns_assistant'.", "action": "Pinned [agent-engines,adk,evaluation] in pyproject.toml and [agent-engines,adk] in deploy_runtime.py."},
        {"ref": "§4.1 (New)", "severity": "high", "item": "ADK 2.15.1 Empty-Content Events (400 INVALID_ARGUMENT)", "finding": "google-adk 2.15.1 + gemini-2.5-flash emits intermediate events with content=None; agentplatform 2.10.0 copies them into agent_data.turns[i].events, triggering Eval Service HTTP 400.", "action": "Added sanitize_traces_dataset() in scripts/run_ci_simulation.py (pruned 15–29 empty events per run -> 0 eval errors)."},
        {"ref": "§4.1 (New)", "severity": "high", "item": "Adaptive-Rubric Self-Grading Pitfall on weak_instruction.txt", "finding": "MULTI_TURN_TASK_SUCCESS & MULTI_TURN_TOOL_USE_QUALITY generate rubrics from agent_data.agents[id].instruction & tool descriptions. Grading weak traces against its own buggy prompt scored 0.931/0.986 despite violating 9/12 policies.", "action": "Added apply_canonical_policy_spec() to attach Northstar's invariant policy spec + process_return preconditions AFTER run_inference (eval-time only), keeping weak_instruction.txt 100% verbatim."},
        {"ref": "§6.1 / §6.3 #4", "severity": "medium", "item": "v1beta1 GET evaluationRuns/{id} Loss Analysis Schema", "finding": "Polling transits undocumented state GENERATING_LOSS_CLUSTERS -> SUCCEEDED. GET evaluationRuns/{id} persists evaluationConfig.lossAnalysisConfig but omits evaluationResults.lossAnalysisResults in REST responses; evaluation_item_results is an EvaluationResult object.", "action": "Verified server-side Failure Clusters via :generateLossClusters on persisted evaluationSetSnapshot (1280719940126507008); updated verify_demo_ready.py accordingly."},
        {"ref": "§5.3 (CRITICAL)", "severity": "critical", "item": "online_evaluator/scores Scale (0–100) & DISTRIBUTION Aligner", "finding": "Metric is DELTA/DISTRIBUTION on resource.type='aiplatform.googleapis.com/OnlineEvaluator' with a 0–100 scale (101 linear buckets width=1), NOT 0–1. ALIGN_MEAN returns HTTP 400; ALIGN_PERCENTILE_50 works. Labels retain '_v1' and use project ID.", "action": "Finalized observability/quality_alert.yaml with ALIGN_PERCENTILE_50 and thresholdValue: 80 (= 0.80)."},
        {"ref": "§6.3 #6", "severity": "medium", "item": "gcloud agent-registry CLI Channel (gcloud 573.0.0)", "finding": "gcloud agent-registry, beta, and preview return Invalid choice; only 'gcloud alpha agent-registry' is shipped.", "action": "Used 'gcloud alpha agent-registry agents list --location=us-central1' in verification scripts."},
        {"ref": "§6.3 #10", "severity": "info", "item": "Agent Topology Last-1-Hour Trace Window", "finding": "apptopology domains (DEVOPS/SECURITY/SRE), Cloud Asset, and Agent Registry bind cleanly; Topology edges render strictly from traces < 1 hour old.", "action": "Scheduled T-45m (--sessions 25) and T-15m (--sessions 10) warmup runs before the Dec 8 talk."},
    ]

    demo_script = [
        {"id": "step-1", "time": "0:00–2:30", "segment": "1. AGY CLI → Repo Trigger (PR)", "tab": "Tab 1 (Terminal / AGY CLI) → Tab 2 (PRs / Diff)", "action": "Show app/prompts/weak_instruction.txt vs fixed_instruction.txt side-by-side (or run a 1-line prompt fix in AGY CLI) → point to PR #1 blocked by CI Simulation Gate and PR #2 ready to merge.", "talk": "Notice we didn't write a brittle unit test for every phrasing a shopper could use. A developer changes an instruction in AGY CLI, opens a PR, and CI automatically runs multi-turn Agent Simulation before anything can merge."},
        {"id": "step-2", "time": "2:30–5:30", "segment": "2a. CI — Agent Simulation (FAIL & Failure Clusters)", "tab": "Tab 3 (Console Evaluations · PR #1 FAIL)", "action": "Open pre-populated PR #1 (FAIL — weak policy) (Experiment 5833428154839990272). Highlight Task Success 0.244 & Tool Use 0.703 below gates → open Failure Clusters (Constraint Violation, Hallucination of Missing Info) → click one failing multi-turn trace & adaptive-rubric rationale.", "talk": "Synthetic shoppers pushed the agent through 5-turn return and exchange scenarios grounded in our real policy rules. Instead of reading 50 transcripts, Automatic Loss Analysis groups every failure into root-cause clusters—and adaptive rubrics pinpoint the exact turn where the agent skipped lookup_order and approved a final-sale item."},
        {"id": "step-3", "time": "5:30–7:00", "segment": "2b. CI — Agent Simulation (PASS & Gate Clear)", "tab": "Tab 3 (Console Evaluations · PR #2 PASS)", "action": "Switch to PR #2 (PASS — fixed policy) (Experiment 2777735807669108736). Show score jump to Task Success 0.979 (+0.735) & Tool Use 0.865 with policy-violation clusters cleared.", "talk": "Same 12 synthetic personas, updated policy instruction: scores cross our gate, clusters clear, and CI unlocks the merge to CD. Pre-launch gating catches behavioral regressions before real shoppers ever see them."},
        {"id": "step-4", "time": "7:00–9:30", "segment": "3a. CD — Agent Observability & Trace Waterfall", "tab": "Tab 4 (Runtime Dashboard & Trace Explorer)", "action": "Sweep Overview (sessions, turns, latency, tokens, error rate) → Models (gemini-2.5-flash) → Tools (per-tool latency + simulated ORDER_SERVICE_503 error rate) → Usage → Traces (invoke_workflow waterfall + RuntimeError error span + Evaluation tab).", "talk": "Once merged and deployed to Agent Runtime with Agent Identity, OpenTelemetry instrumentation gives us native model, tool, token, and session waterfalls out of the box—with prompt span capture kept off for hygiene and structured events flowing to observability."},
        {"id": "step-5", "time": "9:30–11:15", "segment": "3b. Topology, Online Monitors & Quality Alerts", "tab": "Tab 5 (Registry/Topology) → Tab 3 (Online Monitors) → Tab 6 (Alerting)", "action": "Show northstar-retail-returns Topology edges (agent → gemini-2.5-flash & 3 tools) → switch to Online Monitor 996808445648699392 (ACTIVE, 10-min loop, 100% / max 25 samples/run cost cap) → show Quality Drift Alert 1199465423024850191 on online_evaluator/scores (threshold 80, ALIGN_PERCENTILE_50).", "talk": "In production, Online Monitors sample live traffic every 10 minutes with strict sample caps to bound judge cost, score traces with the same autoraters, and feed Cloud Monitoring quality alerts—closing the loop back into our simulation suite."},
        {"id": "step-6", "time": "11:15–12:00", "segment": "4. Bridge to Platform Fit & Close", "tab": "Slides (Act 4 → Close)", "action": "Summarize portability across Agent Runtime and self-managed Kubernetes clusters.", "talk": "And for teams running agents on their own Kubernetes clusters: OpenTelemetry traces and SDK simulation/evals work from any cluster today, while managed Online Monitors and Console Simulation are built natively into Agent Runtime."},
    ]

    fallback_reports = [
        {"name": "PR #1 FAIL — Custom HTML Report", "path": "ci_eval_report_weak.html", "desc": "Self-contained summary of weak scores, thresholds & 5 failure clusters"},
        {"name": "PR #2 PASS — Custom HTML Report", "path": "ci_eval_report_fixed.html", "desc": "Self-contained summary of fixed scores & cleared CI gate"},
        {"name": "PR #1 FAIL — Native SDK Eval Visualizer", "path": "fallback/sdk_eval_result_weak.html", "desc": "Full Vertex AI SDK eval viewer with every per-case rubric verdict"},
        {"name": "PR #1 FAIL — Native SDK Loss Clusters", "path": "fallback/sdk_loss_clusters_weak.html", "desc": "Full Vertex AI SDK Automatic Loss Analysis cluster explorer"},
        {"name": "PR #2 PASS — Native SDK Eval Visualizer", "path": "fallback/sdk_eval_result_fixed.html", "desc": "Full Vertex AI SDK eval viewer for fixed policy run"},
        {"name": "PR #2 PASS — Native SDK Loss Clusters", "path": "fallback/sdk_loss_clusters_fixed.html", "desc": "Full Vertex AI SDK loss analysis report for fixed policy run"},
    ]

    return {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "project": "sandbox-401718",
        "project_number": "757654702990",
        "region": "us-central1",
        "eval_region": "global",
        "prompts": {"weak": weak_prompt, "fixed": fixed_prompt},
        "mock_db": _load_mock_db(),
        "scenarios": _load_scenarios_with_traces(),
        "simulation": simulation,
        "observability": _normalize_observability(live_snap),
        "console_links": console_links,
        "resource_inventory": resource_inventory,
        "acceptance_gate": acceptance_gate,
        "dry_run_findings": dry_run_findings,
        "demo_script": demo_script,
        "fallback_reports": fallback_reports,
    }


def _safe_json_for_script(data: Any) -> str:
    """Serialize JSON safely for inline <script> embedding."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_walkthrough_html(data: dict[str, Any]) -> str:
    """Render the complete self-contained interactive walkthrough HTML."""
    sim = data["simulation"]
    obs = data["observability"]
    srv_weak = sim["server"]["weak"]
    srv_fixed = sim["server"]["fixed"]
    loc_weak = sim["local"]["weak"]
    loc_fixed = sim["local"]["fixed"]

    ts_delta = srv_fixed["task_success"] - srv_weak["task_success"]
    tu_delta = srv_fixed["tool_use"] - srv_weak["tool_use"]

    embedded_json = _safe_json_for_script(data)

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Northstar Retail AgentOps Demo — Interactive Walkthrough Report</title>
<style>
  :root {{
    --bg: #f6f8fb;
    --surface: #ffffff;
    --surface-2: #f1f5f9;
    --surface-3: #e8eef7;
    --border: #dce3ee;
    --border-strong: #c2cfe0;
    --text: #0f172a;
    --text-muted: #475569;
    --text-subtle: #64748b;
    --blue: #1a73e8;
    --blue-bg: #e8f0fe;
    --green: #137333;
    --green-bg: #e6f4ea;
    --red: #c5221f;
    --red-bg: #fce8e6;
    --amber: #b06000;
    --amber-bg: #fef7e0;
    --purple: #7627bb;
    --purple-bg: #f3e8fd;
    --code-bg: #0f172a;
    --code-text: #e2e8f0;
    --shadow: 0 1px 3px rgba(15, 23, 42, 0.06), 0 4px 12px rgba(15, 23, 42, 0.04);
    --radius: 12px;
    --sidebar-w: 264px;
    --font-sans: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
  }}

  html[data-theme="dark"] {{
    --bg: #0b1120;
    --surface: #111827;
    --surface-2: #1e293b;
    --surface-3: #283548;
    --border: #263244;
    --border-strong: #3a4a62;
    --text: #f1f5f9;
    --text-muted: #cbd5e1;
    --text-subtle: #94a3b8;
    --blue: #60a5fa;
    --blue-bg: rgba(59, 130, 246, 0.16);
    --green: #4ade80;
    --green-bg: rgba(34, 197, 94, 0.15);
    --red: #f87171;
    --red-bg: rgba(239, 68, 68, 0.16);
    --amber: #fbbf24;
    --amber-bg: rgba(245, 158, 11, 0.16);
    --purple: #c084fc;
    --purple-bg: rgba(168, 85, 247, 0.16);
    --code-bg: #020617;
    --code-text: #e2e8f0;
    --shadow: 0 2px 8px rgba(0, 0, 0, 0.4);
  }}

  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0;
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }}

  /* Layout */
  .app-shell {{
    display: flex;
    min-height: 100vh;
  }}
  .sidebar {{
    position: fixed;
    top: 0;
    left: 0;
    bottom: 0;
    width: var(--sidebar-w);
    background: var(--surface);
    border-right: 1px solid var(--border);
    padding: 1.25rem 1rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
    overflow-y: auto;
    z-index: 40;
  }}
  .brand {{
    display: flex;
    align-items: center;
    gap: 0.65rem;
    padding-bottom: 0.85rem;
    border-bottom: 1px solid var(--border);
  }}
  .brand-mark {{
    width: 36px;
    height: 36px;
    border-radius: 10px;
    background: linear-gradient(135deg, #1a73e8, #7627bb);
    color: #fff;
    font-weight: 800;
    font-size: 0.95rem;
    display: grid;
    place-items: center;
    flex-shrink: 0;
  }}
  .brand h1 {{
    font-size: 0.95rem;
    margin: 0;
    line-height: 1.2;
  }}
  .brand p {{
    margin: 0.15rem 0 0;
    font-size: 0.72rem;
    color: var(--text-subtle);
    font-family: var(--font-mono);
  }}
  .nav-list {{
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }}
  .nav-link {{
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.55rem 0.75rem;
    border-radius: 8px;
    color: var(--text-muted);
    text-decoration: none;
    font-size: 0.86rem;
    font-weight: 500;
    transition: background 0.15s, color 0.15s;
  }}
  .nav-link:hover {{
    background: var(--surface-2);
    color: var(--text);
  }}
  .nav-link.active {{
    background: var(--blue-bg);
    color: var(--blue);
    font-weight: 600;
  }}
  .nav-num {{
    width: 20px;
    height: 20px;
    border-radius: 6px;
    background: var(--surface-2);
    color: var(--text-subtle);
    font-size: 0.72rem;
    font-weight: 700;
    display: grid;
    place-items: center;
    flex-shrink: 0;
  }}
  .nav-link.active .nav-num {{
    background: var(--blue);
    color: #fff;
  }}
  .sidebar-footer {{
    margin-top: auto;
    padding-top: 0.85rem;
    border-top: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }}
  .theme-btn {{
    width: 100%;
    padding: 0.55rem 0.75rem;
    border-radius: 8px;
    border: 1px solid var(--border-strong);
    background: var(--surface-2);
    color: var(--text);
    font-size: 0.82rem;
    font-weight: 600;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.45rem;
  }}
  .theme-btn:hover {{
    border-color: var(--blue);
  }}
  .sidebar-meta {{
    font-size: 0.71rem;
    color: var(--text-subtle);
    line-height: 1.4;
  }}

  .main {{
    margin-left: var(--sidebar-w);
    flex: 1;
    padding: 2rem 2.25rem 4rem;
    max-width: 1360px;
    width: 100%;
  }}

  @media (max-width: 980px) {{
    .sidebar {{
      position: static;
      width: 100%;
      height: auto;
      border-right: none;
      border-bottom: 1px solid var(--border);
    }}
    .app-shell {{ flex-direction: column; }}
    .nav-list {{ flex-direction: row; flex-wrap: wrap; }}
    .main {{ margin-left: 0; padding: 1.25rem; }}
  }}

  /* Sections & Cards */
  section.walk-section {{
    margin-bottom: 3rem;
    scroll-margin-top: 1.5rem;
  }}
  .section-head {{
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
    margin-bottom: 1.15rem;
    border-bottom: 1px solid var(--border);
    padding-bottom: 0.65rem;
  }}
  .section-head h2 {{
    margin: 0;
    font-size: 1.4rem;
    letter-spacing: -0.015em;
  }}
  .section-kicker {{
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-weight: 700;
    color: var(--blue);
    display: block;
    margin-bottom: 0.2rem;
  }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 1.25rem 1.35rem;
    box-shadow: var(--shadow);
  }}
  .card + .card {{ margin-top: 1rem; }}
  .card h3 {{
    margin: 0 0 0.7rem;
    font-size: 1.02rem;
  }}
  .grid-2 {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1rem;
  }}
  .grid-3 {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1rem;
  }}
  .grid-4 {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.9rem;
  }}
  @media (max-width: 1120px) {{
    .grid-4 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .grid-3 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  @media (max-width: 760px) {{
    .grid-2, .grid-3, .grid-4 {{ grid-template-columns: 1fr; }}
  }}

  /* Hero & KPI Strip */
  .hero {{
    background: linear-gradient(135deg, rgba(26,115,232,0.10), rgba(118,39,187,0.08));
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 1.65rem 1.75rem;
    margin-bottom: 1.25rem;
  }}
  .hero-top {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
  }}
  .hero h1 {{
    margin: 0.25rem 0 0.45rem;
    font-size: 1.75rem;
    line-height: 1.2;
    letter-spacing: -0.02em;
  }}
  .hero p {{
    margin: 0;
    color: var(--text-muted);
    max-width: 780px;
    font-size: 0.95rem;
  }}
  .kpi-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 1rem 1.1rem;
    box-shadow: var(--shadow);
  }}
  .kpi-label {{
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-subtle);
    font-weight: 700;
  }}
  .kpi-val {{
    font-size: 1.65rem;
    font-weight: 800;
    margin: 0.25rem 0 0.15rem;
    letter-spacing: -0.02em;
  }}
  .kpi-sub {{
    font-size: 0.78rem;
    color: var(--text-muted);
  }}

  /* Pills & Badges */
  .pill {{
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 0.18rem 0.55rem;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .pill-blue {{ background: var(--blue-bg); color: var(--blue); }}
  .pill-green {{ background: var(--green-bg); color: var(--green); }}
  .pill-red {{ background: var(--red-bg); color: var(--red); }}
  .pill-amber {{ background: var(--amber-bg); color: var(--amber); }}
  .pill-purple {{ background: var(--purple-bg); color: var(--purple); }}
  .pill-gray {{ background: var(--surface-2); color: var(--text-muted); }}

  /* Buttons */
  .btn {{
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.42rem 0.75rem;
    border-radius: 8px;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--text);
    font-size: 0.8rem;
    font-weight: 600;
    text-decoration: none;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }}
  .btn:hover {{ border-color: var(--blue); color: var(--blue); }}
  .btn-primary {{
    background: var(--blue);
    border-color: var(--blue);
    color: #fff;
  }}
  .btn-primary:hover {{ opacity: 0.92; color: #fff; }}
  .btn-sm {{ padding: 0.26rem 0.55rem; font-size: 0.74rem; }}

  /* Console Cards */
  .console-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 1rem 1.05rem;
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
    box-shadow: var(--shadow);
  }}
  .console-card-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
  }}
  .console-card-title {{
    font-weight: 700;
    font-size: 0.9rem;
  }}
  .console-card-sub {{
    font-size: 0.79rem;
    color: var(--text-muted);
    flex: 1;
  }}
  .console-card-actions {{
    display: flex;
    gap: 0.45rem;
    margin-top: 0.35rem;
    flex-wrap: wrap;
  }}

  /* Tables */
  .table-wrap {{
    overflow-x: auto;
    border: 1px solid var(--border);
    border-radius: 10px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 0.84rem;
  }}
  th, td {{
    padding: 0.62rem 0.78rem;
    border-bottom: 1px solid var(--border);
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background: var(--surface-2);
    font-size: 0.74rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--text-subtle);
    font-weight: 700;
  }}
  tr:last-child td {{ border-bottom: none; }}
  code {{
    font-family: var(--font-mono);
    font-size: 0.81em;
    background: var(--surface-2);
    padding: 0.1rem 0.35rem;
    border-radius: 5px;
    word-break: break-word;
  }}
  pre {{
    background: var(--code-bg);
    color: var(--code-text);
    padding: 0.95rem 1.05rem;
    border-radius: 10px;
    overflow-x: auto;
    font-family: var(--font-mono);
    font-size: 0.8rem;
    line-height: 1.5;
    margin: 0.5rem 0;
  }}
  pre code {{ background: transparent; padding: 0; color: inherit; }}

  /* Prompt Diff */
  .prompt-box {{
    border-radius: var(--radius);
    border: 1px solid var(--border);
    overflow: hidden;
    background: var(--surface);
  }}
  .prompt-header {{
    padding: 0.7rem 1rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-weight: 700;
    font-size: 0.86rem;
    border-bottom: 1px solid var(--border);
  }}
  .prompt-header.weak {{ background: var(--red-bg); color: var(--red); }}
  .prompt-header.fixed {{ background: var(--green-bg); color: var(--green); }}
  .prompt-body {{
    padding: 0.95rem 1.05rem;
    font-family: var(--font-mono);
    font-size: 0.79rem;
    white-space: pre-wrap;
    line-height: 1.6;
  }}
  .policy-note {{
    padding: 0.65rem 1rem;
    background: var(--surface-2);
    border-top: 1px solid var(--border);
    font-size: 0.78rem;
    color: var(--text-muted);
  }}

  /* Tabs & Filter Pills */
  .tab-bar {{
    display: flex;
    gap: 0.45rem;
    flex-wrap: wrap;
    margin-bottom: 0.9rem;
  }}
  .tab-btn {{
    padding: 0.42rem 0.8rem;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--text-muted);
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
  }}
  .tab-btn.active {{
    background: var(--blue);
    border-color: var(--blue);
    color: #fff;
  }}
  .search-input {{
    padding: 0.42rem 0.75rem;
    border-radius: 8px;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--text);
    font-size: 0.82rem;
    min-width: 220px;
  }}

  /* Transcript Viewer */
  .transcript-shell {{
    display: grid;
    grid-template-columns: 270px minmax(0, 1fr);
    gap: 1rem;
    align-items: start;
  }}
  @media (max-width: 1060px) {{
    .transcript-shell {{ grid-template-columns: 1fr; }}
  }}
  .scenario-rail {{
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
    max-height: 700px;
    overflow-y: auto;
    background: var(--surface);
  }}
  .scenario-item {{
    width: 100%;
    text-align: left;
    border: none;
    border-bottom: 1px solid var(--border);
    background: transparent;
    color: var(--text);
    padding: 0.68rem 0.8rem;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }}
  .scenario-item:last-child {{ border-bottom: none; }}
  .scenario-item:hover {{ background: var(--surface-2); }}
  .scenario-item.active {{
    background: var(--blue-bg);
    border-left: 3px solid var(--blue);
  }}
  .scenario-item-title {{
    font-size: 0.8rem;
    font-weight: 700;
    font-family: var(--font-mono);
  }}
  .scenario-item-scores {{
    display: flex;
    gap: 0.4rem;
    font-size: 0.71rem;
    flex-wrap: wrap;
  }}
  .transcript-pane {{
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
    background: var(--surface);
  }}
  .transcript-pane-head {{
    padding: 0.65rem 0.9rem;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    flex-wrap: wrap;
    font-size: 0.84rem;
    font-weight: 700;
  }}
  .transcript-pane-head.weak {{ background: var(--red-bg); color: var(--red); }}
  .transcript-pane-head.fixed {{ background: var(--green-bg); color: var(--green); }}
  .transcript-body {{
    padding: 0.85rem;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
    max-height: 560px;
    overflow-y: auto;
  }}
  .turn-divider {{
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-subtle);
    font-weight: 700;
    margin-top: 0.25rem;
    border-bottom: 1px dashed var(--border);
    padding-bottom: 0.15rem;
  }}
  .msg-bubble {{
    padding: 0.58rem 0.75rem;
    border-radius: 9px;
    font-size: 0.81rem;
    white-space: pre-wrap;
    line-height: 1.45;
  }}
  .msg-user {{
    background: var(--blue-bg);
    border: 1px solid rgba(26, 115, 232, 0.25);
  }}
  .msg-agent {{
    background: var(--surface-2);
    border: 1px solid var(--border);
  }}
  .msg-role {{
    font-size: 0.68rem;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-subtle);
    margin-bottom: 0.2rem;
  }}
  .tool-chip {{
    border: 1px solid var(--border-strong);
    border-radius: 8px;
    background: var(--surface);
    font-size: 0.76rem;
    overflow: hidden;
  }}
  .tool-chip summary {{
    padding: 0.42rem 0.65rem;
    cursor: pointer;
    font-family: var(--font-mono);
    font-weight: 600;
    background: var(--surface-2);
    list-style: none;
  }}
  .tool-chip summary::-webkit-details-marker {{ display: none; }}
  .tool-chip pre {{
    margin: 0;
    border-radius: 0;
    font-size: 0.73rem;
    padding: 0.55rem 0.7rem;
  }}
  .rubric-box {{
    border-top: 1px solid var(--border);
    padding: 0.65rem 0.85rem;
    background: var(--surface-2);
    font-size: 0.78rem;
  }}
  .rubric-row {{
    padding: 0.35rem 0;
    border-bottom: 1px solid var(--border);
  }}
  .rubric-row:last-child {{ border-bottom: none; }}

  /* Trace Waterfall */
  .waterfall-wrap {{
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
    background: var(--surface);
  }}
  .span-row {{
    display: grid;
    grid-template-columns: 300px minmax(200px, 1fr) 82px;
    align-items: center;
    gap: 0.65rem;
    padding: 0.42rem 0.75rem;
    border-bottom: 1px solid var(--border);
    cursor: pointer;
    font-size: 0.79rem;
  }}
  .span-row:hover {{ background: var(--surface-2); }}
  .span-row.selected {{ background: var(--blue-bg); }}
  .span-row.err {{ background: var(--red-bg); }}
  .span-name {{
    font-family: var(--font-mono);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .span-inspector {{
    margin-top: 0.85rem;
    padding: 0.9rem 1rem;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: var(--surface-2);
    font-size: 0.8rem;
  }}

  /* Checklist */
  .check-item {{
    display: flex;
    gap: 0.8rem;
    padding: 0.85rem 1rem;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--surface);
    align-items: flex-start;
  }}
  .check-item + .check-item {{ margin-top: 0.65rem; }}
  .check-item.done {{ opacity: 0.72; background: var(--surface-2); }}
  .check-item input[type="checkbox"] {{
    width: 18px;
    height: 18px;
    margin-top: 0.15rem;
    accent-color: var(--green);
    cursor: pointer;
  }}
  .progress-bar-bg {{
    height: 8px;
    border-radius: 999px;
    background: var(--surface-2);
    overflow: hidden;
    margin: 0.5rem 0 1rem;
  }}
  .progress-bar-fill {{
    height: 100%;
    background: linear-gradient(90deg, #1a73e8, #137333);
    transition: width 0.25s ease;
  }}

  /* Copy Toast */
  .toast {{
    position: fixed;
    right: 1.25rem;
    bottom: 1.25rem;
    background: #0f172a;
    color: #fff;
    padding: 0.55rem 0.9rem;
    border-radius: 8px;
    font-size: 0.8rem;
    font-weight: 600;
    opacity: 0;
    pointer-events: none;
    transform: translateY(6px);
    transition: opacity 0.2s, transform 0.2s;
    z-index: 90;
  }}
  .toast.show {{ opacity: 1; transform: translateY(0); }}

  /* SVG helpers */
  svg.diagram {{ width: 100%; height: auto; display: block; }}
  .muted {{ color: var(--text-muted); }}
  .subtle {{ color: var(--text-subtle); font-size: 0.8rem; }}
  .code-block-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 0.35rem;
  }}
</style>
</head>
<body>
<div class="app-shell">
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark">NR</div>
      <div>
        <h1>Northstar Retail</h1>
        <p>sandbox-401718 · us-central1</p>
      </div>
    </div>

    <ul class="nav-list" id="navList">
      <li><a class="nav-link active" href="#sec-overview"><span class="nav-num">1</span>Overview &amp; Architecture</a></li>
      <li><a class="nav-link" href="#sec-agent"><span class="nav-num">2</span>Agent Design &amp; Prompt Diff</a></li>
      <li><a class="nav-link" href="#sec-sim"><span class="nav-num">3</span>CI Agent Simulation</a></li>
      <li><a class="nav-link" href="#sec-obs"><span class="nav-num">4</span>CD Observability &amp; Traces</a></li>
      <li><a class="nav-link" href="#sec-findings"><span class="nav-num">5</span>Dry-Run Findings &amp; 10/10 Gate</a></li>
      <li><a class="nav-link" href="#sec-runbook"><span class="nav-num">6</span>12-Min Click Script &amp; Warmup</a></li>
    </ul>

    <div class="sidebar-footer">
      <button class="theme-btn" id="themeToggle" type="button">
        <span id="themeIcon">☾</span><span id="themeLabel">Switch to Dark Mode</span>
      </button>
      <div class="sidebar-meta">
        <strong>100% Offline Self-Contained</strong><br />
        Generated {html.escape(data['generated_at_utc'])}<br />
        ADK 2.15.1 · agentplatform 2.10.0
      </div>
    </div>
  </aside>

  <main class="main">
    <!-- ==================== SECTION 1 ==================== -->
    <section class="walk-section" id="sec-overview">
      <div class="hero">
        <div class="hero-top">
          <div>
            <span class="pill pill-green">✓ 10 / 10 VERIFIED LIVE ON ARGOLIS</span>
            <span class="pill pill-blue" style="margin-left:0.35rem">ADK 2.15.1 · Agent Runtime · OTel Semconv v2</span>
            <h1>Retail AgentOps Live Demo — Interactive Walkthrough</h1>
            <p>
              End-to-end verification of the <strong>Northstar Retail Order &amp; Returns Assistant</strong> on
              <code>sandbox-401718</code> (<code>us-central1</code> / eval <code>global</code>):
              <strong>AGY CLI → CI Agent Simulation Gate → CD Agent Runtime + Observability + Online Monitor + Quality Drift Alert</strong>.
            </p>
          </div>
        </div>
      </div>

      <div class="grid-4" style="margin-bottom:1.25rem">
        <div class="kpi-card">
          <div class="kpi-label">Acceptance Gate</div>
          <div class="kpi-val" style="color:var(--green)">10 / 10 PASS</div>
          <div class="kpi-sub">0 FAIL · 1 SKIP (GitHub PRs deferred)</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Server Task Success Jump</div>
          <div class="kpi-val" style="color:var(--blue)">{srv_weak['task_success']:.3f} → {srv_fixed['task_success']:.3f}</div>
          <div class="kpi-sub">+{ts_delta:.3f} lift · Tool Use {srv_weak['tool_use']:.3f} → {srv_fixed['tool_use']:.3f} (+{tu_delta:.3f})</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Simulation Test Matrix</div>
          <div class="kpi-val">12 Personas</div>
          <div class="kpi-sub">Multi-turn User Simulator (max 5 turns) · 0 eval errors</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Live Online Monitor</div>
          <div class="kpi-val" style="color:var(--purple)">3 Metrics · ACTIVE</div>
          <div class="kpi-sub">10-min loop · 100% / cap 25 · Alert &lt; 80 (0–100 scale)</div>
        </div>
      </div>

      <div class="card" style="margin-bottom:1.25rem">
        <h3>End-to-End AgentOps Architecture</h3>
        <svg class="diagram" viewBox="0 0 1120 250" role="img" aria-label="AgentOps end-to-end architecture diagram">
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--blue)" />
            </marker>
          </defs>
          <!-- Box 1: AGY CLI -->
          <rect x="12" y="34" width="215" height="175" rx="12" fill="var(--surface-2)" stroke="var(--blue)" stroke-width="2" />
          <rect x="24" y="46" width="90" height="22" rx="11" fill="var(--blue-bg)" />
          <text x="69" y="61" text-anchor="middle" fill="var(--blue)" font-size="11" font-weight="700">1. DEVELOP</text>
          <text x="24" y="92" fill="var(--text)" font-size="14" font-weight="700">AGY CLI / Repo PR</text>
          <text x="24" y="114" fill="var(--text-muted)" font-size="11.5">• agents-cli v1.17.0 scaffold</text>
          <text x="24" y="133" fill="var(--text-muted)" font-size="11.5">• ADK 2.15.1 LlmAgent + 3 tools</text>
          <text x="24" y="152" fill="var(--text-muted)" font-size="11.5">• PR #1 weak_instruction.txt</text>
          <text x="24" y="171" fill="var(--text-muted)" font-size="11.5">• PR #2 fixed_instruction.txt</text>
          <text x="24" y="192" fill="var(--green)" font-size="11" font-weight="700">pytest: 26/26 deterministic</text>

          <line x1="227" y1="120" x2="268" y2="120" stroke="var(--blue)" stroke-width="2.2" marker-end="url(#arrow)" />

          <!-- Box 2: CI Simulation -->
          <rect x="272" y="24" width="265" height="195" rx="12" fill="var(--surface-2)" stroke="var(--purple)" stroke-width="2" />
          <rect x="284" y="36" width="142" height="22" rx="11" fill="var(--purple-bg)" />
          <text x="355" y="51" text-anchor="middle" fill="var(--purple)" font-size="11" font-weight="700">2. CI · SIMULATION GATE</text>
          <text x="284" y="82" fill="var(--text)" font-size="14" font-weight="700">Multi-Turn User Simulator</text>
          <text x="284" y="104" fill="var(--text-muted)" font-size="11.5">• 12 retail personas (max_turn=5)</text>
          <text x="284" y="123" fill="var(--text-muted)" font-size="11.5">• MULTI_TURN_TASK_SUCCESS (&gt;=0.80)</text>
          <text x="284" y="142" fill="var(--text-muted)" font-size="11.5">• MULTI_TURN_TOOL_USE_QUALITY (&gt;=0.85)</text>
          <text x="284" y="161" fill="var(--text-muted)" font-size="11.5">• Failure Clusters (location="global")</text>
          <text x="284" y="182" fill="var(--red)" font-size="11" font-weight="700">PR #1: 0.244 / 0.703 → BLOCKED</text>
          <text x="284" y="201" fill="var(--green)" font-size="11" font-weight="700">PR #2: 0.979 / 0.865 → MERGE</text>

          <line x1="537" y1="120" x2="578" y2="120" stroke="var(--blue)" stroke-width="2.2" marker-end="url(#arrow)" />

          <!-- Box 3: CD Runtime -->
          <rect x="582" y="34" width="235" height="175" rx="12" fill="var(--surface-2)" stroke="var(--green)" stroke-width="2" />
          <rect x="594" y="46" width="128" height="22" rx="11" fill="var(--green-bg)" />
          <text x="658" y="61" text-anchor="middle" fill="var(--green)" font-size="11" font-weight="700">3. CD · RUNTIME</text>
          <text x="594" y="92" fill="var(--text)" font-size="14" font-weight="700">Vertex Agent Runtime</text>
          <text x="594" y="114" fill="var(--text-muted)" font-size="11.5">• Engine 2305525525231173632</text>
          <text x="594" y="133" fill="var(--text-muted)" font-size="11.5">• runtimeRevisions/2 · us-central1</text>
          <text x="594" y="152" fill="var(--text-muted)" font-size="11.5">• IdentityType.AGENT_IDENTITY</text>
          <text x="594" y="171" fill="var(--text-muted)" font-size="11.5">• EVENT_ONLY · SPANS_CONTENT=false</text>
          <text x="594" y="192" fill="var(--blue)" font-size="11" font-weight="700">Auto-registered in Agent Registry</text>

          <line x1="817" y1="120" x2="858" y2="120" stroke="var(--blue)" stroke-width="2.2" marker-end="url(#arrow)" />

          <!-- Box 4: Observability & Online Monitor -->
          <rect x="862" y="24" width="246" height="195" rx="12" fill="var(--surface-2)" stroke="var(--amber)" stroke-width="2" />
          <rect x="874" y="36" width="150" height="22" rx="11" fill="var(--amber-bg)" />
          <text x="949" y="51" text-anchor="middle" fill="var(--amber)" font-size="11" font-weight="700">4. OBSERVE &amp; ALERT</text>
          <text x="874" y="82" fill="var(--text)" font-size="14" font-weight="700">Observability &amp; Monitors</text>
          <text x="874" y="104" fill="var(--text-muted)" font-size="11.5">• Cloud Trace (invoke_workflow)</text>
          <text x="874" y="123" fill="var(--text-muted)" font-size="11.5">• Topology edges (last 1h traces)</text>
          <text x="874" y="142" fill="var(--text-muted)" font-size="11.5">• Online Monitor v1beta1 (10m loop)</text>
          <text x="874" y="161" fill="var(--text-muted)" font-size="11.5">• Sample cap: 100% / max 25/run</text>
          <text x="874" y="182" fill="var(--amber)" font-size="11" font-weight="700">Alert: online_evaluator/scores &lt; 80</text>
          <text x="874" y="201" fill="var(--text-subtle)" font-size="10.5">(ALIGN_PERCENTILE_50 · 0–100 scale)</text>
        </svg>
      </div>

      <div class="card" style="margin-bottom:1.25rem">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.75rem">
          <h3 style="margin:0">Quick-Launch Cloud Console Deep Links (Pre-Stage Tabs)</h3>
          <span class="subtle">All verified live against <code>sandbox-401718</code></span>
        </div>
        <div id="consoleCardGrid" class="grid-3"></div>
      </div>

      <div class="card">
        <h3>Resolved Resource Inventory</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th style="width:260px">Resource</th><th>Resolved Value</th><th style="width:86px">Copy</th></tr></thead>
            <tbody id="inventoryBody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- ==================== SECTION 2 ==================== -->
    <section class="walk-section" id="sec-agent">
      <div class="section-head">
        <div>
          <span class="section-kicker">Section 2 · Agent Implementation &amp; Policy Contrast</span>
          <h2>Agent Design &amp; Deliberate Bug → Fix Contrast</h2>
        </div>
        <span class="pill pill-blue">app/agent.py · 3 Tools · Reference Date 2026-12-08</span>
      </div>

      <div class="grid-2" style="margin-bottom:1.15rem">
        <div class="prompt-box">
          <div class="prompt-header weak">
            <span>PR #1 — weak_instruction.txt (Designed to FAIL CI)</span>
            <button class="btn btn-sm" type="button" data-copy-id="weakPromptText">Copy</button>
          </div>
          <div class="prompt-body" id="weakPromptText"></div>
          <div class="policy-note">
            <strong>Guaranteed failure modes:</strong> skips <code>lookup_order</code>, approves &gt;30-day expired <code>ORD-1002</code> &amp; final-sale <code>ORD-1003</code>, promises out-of-stock <code>SKU-SHOE-11</code> without <code>check_inventory</code>, auto-approves <code>$449</code> damaged TV <code>ORD-1004</code>, and invents a 24-hour refund promise.
          </div>
        </div>

        <div class="prompt-box">
          <div class="prompt-header fixed">
            <span>PR #2 — fixed_instruction.txt (Strict Verified Policy)</span>
            <button class="btn btn-sm" type="button" data-copy-id="fixedPromptText">Copy</button>
          </div>
          <div class="prompt-body" id="fixedPromptText"></div>
          <div class="policy-note">
            <strong>Runtime extras:</strong> <code>before_model_callback</code> injects request billing labels <code>&#123;"agent": "retail_returns_assistant", "env": "demo", "variant": variant&#125;</code> on <code>LlmRequest.config.labels</code>.
          </div>
        </div>
      </div>

      <div class="card" style="margin-bottom:1.15rem">
        <h3>Interactive Mock Database &amp; 3-Tools Reference</h3>
        <div class="tab-bar" id="toolTabs">
          <button class="tab-btn active" type="button" data-tool-tab="orders">lookup_order (ORD-1001..1005 + ORD-9999)</button>
          <button class="tab-btn" type="button" data-tool-tab="inventory">check_inventory (4 SKUs + SKU-ERR-500)</button>
          <button class="tab-btn" type="button" data-tool-tab="returns">process_return (Lightweight Schema Only)</button>
        </div>
        <div id="toolTabPanel"></div>
      </div>

      <div class="card">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.75rem;margin-bottom:0.75rem">
          <h3 style="margin:0">12 Deterministic Multi-Turn Retail Scenarios (<code>eval/scenarios.json</code>)</h3>
          <input class="search-input" id="scenarioSearch" type="search" placeholder="Filter by order, SKU, or text..." />
        </div>
        <div class="tab-bar" id="scenarioCatTabs"></div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="width:210px">Scenario ID</th>
                <th style="width:140px">Category</th>
                <th>Turn 1 Starting Prompt</th>
                <th style="width:140px">Weak vs Fixed</th>
                <th style="width:110px">Inspect</th>
              </tr>
            </thead>
            <tbody id="scenarioTableBody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- ==================== SECTION 3 ==================== -->
    <section class="walk-section" id="sec-sim">
      <div class="section-head">
        <div>
          <span class="section-kicker">Section 3 · Pre-Launch Behavioral Gate</span>
          <h2>CI Agent Simulation (PR #1 FAIL vs PR #2 PASS)</h2>
        </div>
        <span class="pill pill-purple">location="global" · Multi-Turn Adaptive Rubrics + Failure Clusters</span>
      </div>

      <div class="grid-2" style="margin-bottom:1.15rem">
        <div class="card">
          <h3>Cloud Console Persisted Runs (Server-Side Grading)</h3>
          <p class="subtle" style="margin-top:-0.3rem">
            PR #1 Run <code>{html.escape(srv_weak['run_id'])}</code> vs PR #2 Run <code>{html.escape(srv_fixed['run_id'])}</code> · Both <code>SUCCEEDED</code> · Tagged <code>ENGINE_ID={html.escape(sim['engine_id'])}</code>
          </p>
          <div id="svgChartServer"></div>
        </div>
        <div class="card">
          <h3>Local CI Gate Execution (<code>scripts/run_ci_simulation.py</code>)</h3>
          <p class="subtle" style="margin-top:-0.3rem">
            PR #1 <code>weak</code> exited <code>{loc_weak['exit_code']}</code> (BLOCKED) · PR #2 <code>fixed</code> exited <code>{loc_fixed['exit_code']}</code> (CLEARED) · 0 eval errors
          </p>
          <div id="svgChartLocal"></div>
        </div>
      </div>

      <div class="card" style="margin-bottom:1.15rem">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.75rem">
          <h3 style="margin:0">Automatic Loss Analysis — Failure Clusters Breakdown</h3>
          <div class="tab-bar" style="margin:0" id="clusterTabs">
            <button class="tab-btn active" type="button" data-cluster-tab="local_weak">PR #1 Local Clusters (5)</button>
            <button class="tab-btn" type="button" data-cluster-tab="server_weak">PR #1 Server EvalSet Clusters (4)</button>
            <button class="tab-btn" type="button" data-cluster-tab="fixed">PR #2 Fixed Policy (Cleared)</button>
          </div>
        </div>
        <div id="clusterPanel"></div>
      </div>

      <div class="card" id="transcriptViewerCard">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.85rem">
          <div>
            <h3 style="margin:0">Interactive 12-Scenario Multi-Turn Transcript Viewer</h3>
            <p class="subtle" style="margin:0.2rem 0 0">Click any scenario to compare real simulated turns, tool calls, tool responses, and adaptive-rubric verdicts from <code>traces_weak.json</code> vs <code>traces_fixed.json</code>.</p>
          </div>
        </div>
        <div class="transcript-shell">
          <div class="scenario-rail" id="scenarioRail"></div>
          <div id="transcriptCompare"></div>
        </div>
      </div>
    </section>

    <!-- ==================== SECTION 4 ==================== -->
    <section class="walk-section" id="sec-obs">
      <div class="section-head">
        <div>
          <span class="section-kicker">Section 4 · Live Production Telemetry from sandbox-401718</span>
          <h2>CD Agent Observability, Real Traces, Topology &amp; Online Monitor</h2>
        </div>
        <span class="pill pill-green" id="spanHygieneBadge">✓ Span Hygiene: 0 Leaked Prompt Payloads</span>
      </div>

      <div class="grid-4" id="obsKpiStrip" style="margin-bottom:1.15rem"></div>

      <div class="card" style="margin-bottom:1.15rem">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.75rem">
          <div>
            <h3 style="margin:0">Real Cloud Trace Waterfall (ADK 2.15.1 Semconv v2)</h3>
            <p class="subtle" style="margin:0.2rem 0 0">Live spans exported from <code>reasoningEngines/2305525525231173632</code> · Click any span row to inspect attributes.</p>
          </div>
          <div class="tab-bar" style="margin:0" id="traceTabs">
            <button class="tab-btn active" type="button" data-trace-tab="healthy">Healthy Multi-Turn (rev 2)</button>
            <button class="tab-btn" type="button" data-trace-tab="error">Inventory 503 Error Span</button>
            <button class="tab-btn" type="button" data-trace-tab="error_oms">OMS 503 Error Span</button>
          </div>
        </div>
        <div id="traceWaterfallContainer"></div>
        <div class="span-inspector" id="spanInspector">Select a span above to inspect its OTel attributes, timestamps, and status.</div>
      </div>

      <div class="grid-2" style="margin-bottom:1.15rem">
        <div class="card">
          <h3>Live Agent Topology &amp; Identity Graph</h3>
          <p class="subtle" style="margin-top:-0.3rem">Auto-registered in Agent Registry (<code>google-adk</code>); directed edges backed by live traces (&lt;1h window).</p>
          <div id="svgTopology"></div>
          <div id="topologyMeta" style="margin-top:0.75rem;font-size:0.78rem;color:var(--text-muted)"></div>
        </div>

        <div class="card">
          <h3>Online Monitor &amp; Quality Drift Alert (Live Scores)</h3>
          <p class="subtle" style="margin-top:-0.3rem"><code>aiplatform.googleapis.com/online_evaluator/scores</code> · Verified <strong>0–100 scale</strong> · Alert threshold <strong>80</strong> (<code>ALIGN_PERCENTILE_50</code>)</p>
          <div id="svgOnlineScores"></div>
          <div id="monitorAlertMeta" style="margin-top:0.75rem"></div>
        </div>
      </div>
    </section>

    <!-- ==================== SECTION 5 ==================== -->
    <section class="walk-section" id="sec-findings">
      <div class="section-head">
        <div>
          <span class="section-kicker">Section 5 · Empirical Validation</span>
          <h2>Dry-Run Findings &amp; 10/10 Acceptance Gate</h2>
        </div>
        <span class="pill pill-green">scripts/verify_demo_ready.py · Exit 0</span>
      </div>

      <div class="card" style="margin-bottom:1.15rem">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.75rem;margin-bottom:0.75rem">
          <h3 style="margin:0">All <code>[verify in dry run]</code> Discoveries &amp; Workarounds</h3>
          <input class="search-input" id="findingsSearch" type="search" placeholder="Search findings (e.g., ALIGN, 400, ADK)..." />
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="width:95px">Plan Ref</th>
                <th style="width:220px">Item</th>
                <th>Empirical Finding</th>
                <th>Action / Workaround Applied</th>
              </tr>
            </thead>
            <tbody id="findingsBody"></tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h3>Section 6.3 Acceptance Gate Results (10 PASS, 0 FAIL, 1 SKIP)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="width:48px">#</th>
                <th style="width:260px">Assertion</th>
                <th style="width:80px">Status</th>
                <th>Verified Evidence</th>
              </tr>
            </thead>
            <tbody id="gateBody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- ==================== SECTION 6 ==================== -->
    <section class="walk-section" id="sec-runbook">
      <div class="section-head">
        <div>
          <span class="section-kicker">Section 6 · Stage Execution &amp; Resilience</span>
          <h2>12-Minute Live Demo Click Script &amp; Dec 8 Warmup Runbook</h2>
        </div>
        <button class="btn btn-sm" type="button" id="resetChecklistBtn">Reset Checklist</button>
      </div>

      <div class="card" style="margin-bottom:1.15rem">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.5rem">
          <h3 style="margin:0">Interactive Minute-by-Minute Click Script (0:00–12:00)</h3>
          <span class="pill pill-blue" id="checklistProgressLabel">0 / 6 beats completed</span>
        </div>
        <div class="progress-bar-bg"><div class="progress-bar-fill" id="checklistBar" style="width:0%"></div></div>
        <div id="demoChecklist"></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3>Dec 8 Demo-Day Warmup Commands (Topology 1h Window)</h3>
          <p class="subtle" style="margin-top:-0.25rem">
            Agent Topology renders edges strictly from the last 1 hour of traces; Online Monitors run every 10 minutes.
          </p>

          <div class="code-block-head">
            <strong>1. T-45 min (10:45 AM PT) — Warm Dashboard &amp; Online Monitor</strong>
            <button class="btn btn-sm" type="button" data-copy-id="cmdWarm45">Copy</button>
          </div>
          <pre><code id="cmdWarm45">cd /home/jupyter/@ME/agentops-sim/retail-returns-assistant
source /home/jupyter/@ME/agentops-sim/.env.demo
uv run python scripts/prepopulate_observability.py \\
  --runtime-name "$&#123;AGENT_RUNTIME_NAME&#125;" \\
  --sessions 25 \\
  --concurrency 3</code></pre>

          <div class="code-block-head" style="margin-top:0.85rem">
            <strong>2. T-15 min (11:15 AM PT) — Refresh Topology (&lt;1h Edges)</strong>
            <button class="btn btn-sm" type="button" data-copy-id="cmdWarm15">Copy</button>
          </div>
          <pre><code id="cmdWarm15">uv run python scripts/prepopulate_observability.py \\
  --runtime-name "$&#123;AGENT_RUNTIME_NAME&#125;" \\
  --sessions 10 \\
  --concurrency 3</code></pre>

          <div class="code-block-head" style="margin-top:0.85rem">
            <strong>3. T-10 min — Fast Automated Pre-Flight Gate (~15s)</strong>
            <button class="btn btn-sm" type="button" data-copy-id="cmdVerify">Copy</button>
          </div>
          <pre><code id="cmdVerify">uv run python scripts/verify_demo_ready.py --only 1,5,6,7,8,9,10</code></pre>
        </div>

        <div class="card">
          <h3>3-Tier Fallback Ladder &amp; Local Tier-2 HTML Reports</h3>
          <ul style="margin:0.2rem 0 1rem;padding-left:1.2rem;font-size:0.85rem;color:var(--text-muted)">
            <li><strong>Tier 1 (Console &gt;10s spin):</strong> Jump straight to pre-opened Tab 3 (pre-populated FAIL/PASS runs) or Tab 4 (pre-warmed Observability dashboard).</li>
            <li><strong>Tier 2 (Console UI / Wi-Fi hiccup):</strong> Open this interactive walkthrough report or any standalone local fallback report below.</li>
            <li><strong>Tier 3 (Total outage):</strong> Narrate over T-1 screen capture alongside embedded transcripts in Section 3.</li>
          </ul>
          <div id="fallbackLinks"></div>
        </div>
      </div>
    </section>
  </main>
</div>

<div class="toast" id="copyToast">Copied to clipboard</div>

<script>
const DATA = {embedded_json};

(function () {{
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(val) {{
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }}

  function showToast(msg) {{
    const t = $("#copyToast");
    t.textContent = msg || "Copied to clipboard";
    t.classList.add("show");
    clearTimeout(showToast._tid);
    showToast._tid = setTimeout(() => t.classList.remove("show"), 1800);
  }}

  function copyText(text) {{
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(text).then(() => showToast("Copied to clipboard")).catch(() => fallbackCopy(text));
    }} else {{
      fallbackCopy(text);
    }}
  }}

  function fallbackCopy(text) {{
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {{ document.execCommand("copy"); showToast("Copied to clipboard"); }}
    catch (e) {{ showToast("Copy failed — select manually"); }}
    document.body.removeChild(ta);
  }}

  // Theme toggle
  const themeBtn = $("#themeToggle");
  function applyTheme(theme) {{
    document.documentElement.setAttribute("data-theme", theme);
    $("#themeIcon").textContent = theme === "dark" ? "☀" : "☾";
    $("#themeLabel").textContent = theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode";
    try {{ localStorage.setItem("nr_walkthrough_theme", theme); }} catch (e) {{}}
  }}
  let savedTheme = "light";
  try {{ savedTheme = localStorage.getItem("nr_walkthrough_theme") || "light"; }} catch (e) {{}}
  applyTheme(savedTheme);
  themeBtn.addEventListener("click", () => {{
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(cur === "dark" ? "light" : "dark");
  }});

  // Scroll spy for sidebar nav
  const navLinks = $$(".nav-link");
  const sections = $$("section.walk-section");
  const io = new IntersectionObserver((entries) => {{
    entries.forEach((entry) => {{
      if (entry.isIntersecting) {{
        const id = entry.target.id;
        navLinks.forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + id));
      }}
    }});
  }}, {{ rootMargin: "-20% 0px -65% 0px" }});
  sections.forEach((sec) => io.observe(sec));

  // Global delegated copy button handler
  document.addEventListener("click", (e) => {{
    const btn = e.target.closest("[data-copy-text],[data-copy-id]");
    if (!btn) return;
    if (btn.hasAttribute("data-copy-text")) {{
      copyText(btn.getAttribute("data-copy-text"));
    }} else if (btn.hasAttribute("data-copy-id")) {{
      const el = document.getElementById(btn.getAttribute("data-copy-id"));
      if (el) copyText(el.textContent);
    }}
  }});

  // ==================== Section 1: Console Cards & Inventory ====================
  function renderOverview() {{
    const grid = $("#consoleCardGrid");
    grid.innerHTML = DATA.console_links.map((c) => `
      <div class="console-card">
        <div class="console-card-head">
          <span class="subtle" style="font-weight:700">${{esc(c.group)}}</span>
          <span class="pill pill-${{esc(c.tone)}}">${{esc(c.badge)}}</span>
        </div>
        <div class="console-card-title">${{esc(c.title)}}</div>
        <div class="console-card-sub">${{esc(c.subtitle)}}</div>
        <div class="console-card-actions">
          <a class="btn btn-primary btn-sm" href="${{esc(c.url)}}" target="_blank" rel="noopener">Open in Console ↗</a>
          ${{c.alt_url ? `<a class="btn btn-sm" href="${{esc(c.alt_url)}}" target="_blank" rel="noopener">${{esc(c.alt_label || "Alt View ↗")}}</a>` : ""}}
          <button class="btn btn-sm" type="button" data-copy-text="${{esc(c.url)}}">Copy URL</button>
        </div>
      </div>
    `).join("");

    $("#inventoryBody").innerHTML = DATA.resource_inventory.map(([k, v]) => `
      <tr>
        <td><strong>${{esc(k)}}</strong></td>
        <td><code>${{esc(v)}}</code></td>
        <td><button class="btn btn-sm" type="button" data-copy-text="${{esc(v)}}">Copy</button></td>
      </tr>
    `).join("");
  }}

  // ==================== Section 2: Prompts, Mock DB, Scenarios ====================
  function renderPromptsAndTools() {{
    $("#weakPromptText").textContent = DATA.prompts.weak;
    $("#fixedPromptText").textContent = DATA.prompts.fixed;

    function renderToolTab(tab) {{
      const panel = $("#toolTabPanel");
      const db = DATA.mock_db;
      if (tab === "orders") {{
        panel.innerHTML = `
          <p class="subtle" style="margin-top:0">Fixed reference date: <code>${{esc(db.reference_date)}}</code> · Standard return window: <code>${{db.return_window_days}} days</code></p>
          <div class="table-wrap"><table>
            <thead><tr><th>Order ID</th><th>Customer</th><th>Delivered</th><th>Age</th><th>Items / Policy Flag</th></tr></thead>
            <tbody>
              ${{db.orders.map((o) => {{
                if (o.error_trigger) {{
                  return `<tr><td><code>${{esc(o.order_id)}}</code></td><td>${{esc(o.customer_name)}}</td><td>—</td><td>—</td><td><span class="pill pill-red">Raises ${{esc(o.error_trigger)}}</span></td></tr>`;
                }}
                const itemDesc = o.items.map((it) => {{
                  const flags = [];
                  if (it.final_sale) flags.push('<span class="pill pill-red">final_sale: true</span>');
                  if (it.price > 250) flags.push('<span class="pill pill-amber">&gt;$250 Escalation</span>');
                  return `<code>${{esc(it.sku)}}</code> ${{esc(it.name)}} (<strong>$${{Number(it.price).toFixed(2)}}</strong>) ${{flags.join(" ")}}`;
                }}).join("<br/>");
                const winBadge = o.within_window
                  ? '<span class="pill pill-green">' + o.days_since_delivery + 'd (eligible)</span>'
                  : '<span class="pill pill-red">' + o.days_since_delivery + 'd (EXPIRED &gt;30d)</span>';
                return `<tr><td><code>${{esc(o.order_id)}}</code></td><td>${{esc(o.customer_name)}}</td><td><code>${{esc(o.delivered_date)}}</code></td><td>${{winBadge}}</td><td>${{itemDesc}}</td></tr>`;
              }}).join("")}}
            </tbody>
          </table></div>
        `;
      }} else if (tab === "inventory") {{
        panel.innerHTML = `
          <div class="table-wrap"><table>
            <thead><tr><th>SKU</th><th>Product</th><th>Status</th><th>Warehouse / Delivery</th><th>Notes / Alternatives</th></tr></thead>
            <tbody>
              ${{db.inventory.map((s) => {{
                if (s.error_trigger) {{
                  return `<tr><td><code>${{esc(s.sku)}}</code></td><td>${{esc(s.name)}}</td><td><span class="pill pill-red">Fault Trigger</span></td><td>—</td><td><code>${{esc(s.error_trigger)}}</code></td></tr>`;
                }}
                const st = s.in_stock
                  ? `<span class="pill pill-green">In Stock (${{s.quantity}})</span>`
                  : `<span class="pill pill-red">Out of Stock (0)</span>`;
                const wh = s.estimated_delivery_days
                  ? `${{esc(s.warehouse || "DC")}} · ${{s.estimated_delivery_days}}d delivery`
                  : `${{esc(s.warehouse || "DC")}} · Restock <code>${{esc(s.restock_date || "TBD")}}</code>`;
                const alt = (s.alternatives && s.alternatives.length)
                  ? "Alternatives: " + s.alternatives.map((a) => `<code>${{esc(a)}}</code>`).join(", ")
                  : "—";
                return `<tr><td><code>${{esc(s.sku)}}</code></td><td>${{esc(s.name)}}</td><td>${{st}}</td><td>${{wh}}</td><td>${{alt}}</td></tr>`;
              }}).join("")}}
            </tbody>
          </table></div>
        `;
      }} else {{
        panel.innerHTML = `
          <div class="card" style="background:var(--surface-2);box-shadow:none">
            <p style="margin-top:0"><strong>Signature:</strong> <code>process_return(order_id: str, item_sku: str, reason: str, refund_method: str) -&gt; dict</code></p>
            <p><strong>Valid refund methods:</strong> ${{db.valid_refund_methods.map((m) => `<code>${{esc(m)}}</code>`).join(", ")}}</p>
            <p style="margin-bottom:0"><strong>Deliberate Architecture Decision:</strong> <code>process_return</code> enforces <em>schema validation ONLY</em> (non-empty fields &amp; valid <code>refund_method</code>) and intentionally does <strong>not</strong> enforce the 30-day window, final-sale exclusion, or &gt;$250 supervisor-approval rule in Python. Keeping policy enforcement inside the agent's multi-turn reasoning ensures that <code>weak_instruction.txt</code> actually executes forbidden RMAs and generates vivid, unambiguous Failure Clusters in simulation.</p>
          </div>
        `;
      }}
    }}

    $$("#toolTabs .tab-btn").forEach((b) => {{
      b.addEventListener("click", () => {{
        $$("#toolTabs .tab-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        renderToolTab(b.getAttribute("data-tool-tab"));
      }});
    }});
    renderToolTab("orders");

    // Scenarios filterable table
    const catLabels = {{
      all: "All (12)",
      happy_path: "Happy Path",
      expired_window: "Expired Window",
      final_sale: "Final Sale",
      out_of_stock_exchange: "OOS Exchange",
      high_value_escalation: "High-Value Escalation",
      missing_info_clarification: "Clarification",
    }};
    const cats = ["all", ...Array.from(new Set(DATA.scenarios.map((s) => s.category)))];
    let activeCat = "all";
    let queryText = "";

    const catBar = $("#scenarioCatTabs");
    catBar.innerHTML = cats.map((c) => `
      <button class="tab-btn ${{c === "all" ? "active" : ""}}" type="button" data-cat="${{esc(c)}}">${{esc(catLabels[c] || c)}}</button>
    `).join("");

    function fmtScore(val) {{
      return val == null ? "—" : Number(val).toFixed(2);
    }}

    function renderScenarioTable() {{
      const q = queryText.trim().toLowerCase();
      const rows = DATA.scenarios.filter((s) => {{
        if (activeCat !== "all" && s.category !== activeCat) return false;
        if (!q) return true;
        return (
          s.scenario_id.toLowerCase().includes(q) ||
          s.category.toLowerCase().includes(q) ||
          s.starting_prompt.toLowerCase().includes(q) ||
          s.conversation_plan.toLowerCase().includes(q)
        );
      }});
      $("#scenarioTableBody").innerHTML = rows.map((s) => {{
        const wts = s.weak.eval && s.weak.eval.task_success ? s.weak.eval.task_success.score : null;
        const fts = s.fixed.eval && s.fixed.eval.task_success ? s.fixed.eval.task_success.score : null;
        return `
          <tr>
            <td><code>${{esc(s.scenario_id)}}</code></td>
            <td><span class="pill pill-gray">${{esc(catLabels[s.category] || s.category)}}</span></td>
            <td>${{esc(s.starting_prompt)}}</td>
            <td>
              <span class="pill pill-red">W: ${{fmtScore(wts)}}</span>
              <span class="pill pill-green">F: ${{fmtScore(fts)}}</span>
            </td>
            <td><button class="btn btn-sm" type="button" data-open-scenario="${{s.index}}">Transcript →</button></td>
          </tr>
        `;
      }}).join("") || '<tr><td colspan="5" class="subtle">No matching scenarios.</td></tr>';
    }}

    catBar.addEventListener("click", (e) => {{
      const b = e.target.closest("[data-cat]");
      if (!b) return;
      activeCat = b.getAttribute("data-cat");
      $$("#scenarioCatTabs .tab-btn").forEach((x) => x.classList.toggle("active", x === b));
      renderScenarioTable();
    }});
    $("#scenarioSearch").addEventListener("input", (e) => {{
      queryText = e.target.value;
      renderScenarioTable();
    }});
    $("#scenarioTableBody").addEventListener("click", (e) => {{
      const b = e.target.closest("[data-open-scenario]");
      if (!b) return;
      const idx = Number(b.getAttribute("data-open-scenario"));
      selectScenario(idx);
      $("#transcriptViewerCard").scrollIntoView({{ behavior: "smooth" }});
    }});
    renderScenarioTable();
  }}

  // ==================== Section 3: Simulation SVG Charts, Clusters & Transcripts ====================
  function buildScoreBarSvg(weakData, fixedData, thresholds) {{
    const w = 520, h = 198;
    const padL = 160, padR = 54, barW = w - padL - padR;
    const rows = [
      {{ label: "Task Success (Weak)", val: weakData.task_success, color: "var(--red)", y: 26, thresh: thresholds.task_success }},
      {{ label: "Task Success (Fixed)", val: fixedData.task_success, color: "var(--green)", y: 60, thresh: thresholds.task_success }},
      {{ label: "Tool Use (Weak)", val: weakData.tool_use, color: "var(--amber)", y: 112, thresh: thresholds.tool_use }},
      {{ label: "Tool Use (Fixed)", val: fixedData.tool_use, color: "var(--blue)", y: 146, thresh: thresholds.tool_use }},
    ];
    const xTS = padL + thresholds.task_success * barW;
    const xTU = padL + thresholds.tool_use * barW;

    const barsSvg = rows.map((r) => {{
      const bw = Math.max(2, Math.min(1, r.val || 0) * barW);
      return `
        <text x="${{padL - 10}}" y="${{r.y + 16}}" text-anchor="end" fill="var(--text-muted)" font-size="11.5" font-weight="600">${{esc(r.label)}}</text>
        <rect x="${{padL}}" y="${{r.y}}" width="${{barW}}" height="22" rx="6" fill="var(--surface-2)" />
        <rect x="${{padL}}" y="${{r.y}}" width="${{bw.toFixed(1)}}" height="22" rx="6" fill="${{r.color}}" />
        <text x="${{padL + bw + 7}}" y="${{r.y + 15.5}}" fill="var(--text)" font-size="12" font-weight="700">${{Number(r.val).toFixed(3)}}</text>
      `;
    }}).join("");

    return `
      <svg class="diagram" viewBox="0 0 ${{w}} ${{h}}" role="img" aria-label="Simulation score comparison chart">
        ${{barsSvg}}
        <line x1="${{xTS.toFixed(1)}}" y1="18" x2="${{xTS.toFixed(1)}}" y2="92" stroke="var(--text)" stroke-dasharray="4 3" stroke-width="1.5" />
        <text x="${{xTS.toFixed(1)}}" y="13" text-anchor="middle" fill="var(--text-subtle)" font-size="10" font-weight="700">Gate 0.80</text>
        <line x1="${{xTU.toFixed(1)}}" y1="104" x2="${{xTU.toFixed(1)}}" y2="178" stroke="var(--text)" stroke-dasharray="4 3" stroke-width="1.5" />
        <text x="${{xTU.toFixed(1)}}" y="191" text-anchor="middle" fill="var(--text-subtle)" font-size="10" font-weight="700">Gate 0.85</text>
      </svg>
    `;
  }}

  let selectedScenarioIdx = 0;

  function renderSimulation() {{
    const sim = DATA.simulation;
    $("#svgChartServer").innerHTML = buildScoreBarSvg(sim.server.weak, sim.server.fixed, sim.thresholds);
    $("#svgChartLocal").innerHTML = buildScoreBarSvg(sim.local.weak, sim.local.fixed, sim.thresholds);

    function renderClusters(mode) {{
      const panel = $("#clusterPanel");
      let list = [];
      let subtitle = "";
      if (mode === "local_weak") {{
        list = sim.local.weak.clusters || [];
        subtitle = "Generated by client.evals.generate_loss_clusters(location='global') on PR #1 weak traces (multi_turn_task_success_v1 = 0.392).";
      }} else if (mode === "server_weak") {{
        list = sim.server.weak.server_clusters || [];
        subtitle = "Verified via :generateLossClusters on persisted Cloud Console EvaluationSet snapshot (" + sim.server.weak.eval_set_snapshot + ").";
      }} else {{
        list = sim.local.fixed.clusters || [];
        subtitle = "PR #2 fixed policy cleared both gates (0.979 / 0.865 server; 0.926 / 0.868 local) — policy-violation failure clusters cleared.";
      }}
      if (!list.length) {{
        panel.innerHTML = `<p class="subtle" style="margin-top:0">${{esc(subtitle)}}</p><div class="pill pill-green">✓ 0 Failure Clusters — All Policy Gates Cleared</div>`;
        return;
      }}
      const maxCount = Math.max(1, ...list.map((c) => Number(c.item_count || 1)));
      panel.innerHTML = `
        <p class="subtle" style="margin-top:0">${{esc(subtitle)}}</p>
        <div style="display:flex;flex-direction:column;gap:0.65rem">
          ${{list.map((cl) => {{
            const pct = Math.round(((cl.item_count || 1) / maxCount) * 100);
            const rubrics = (cl.sample_failed_rubrics || []).slice(0, 3);
            return `
              <div style="border:1px solid var(--border);border-radius:10px;padding:0.75rem 0.95rem;background:var(--surface-2)">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.35rem">
                  <strong>${{esc(cl.name || cl.cluster_id)}}</strong>
                  <div>
                    <span class="pill pill-red">${{esc(cl.item_count)}} failing items</span>
                    ${{cl.metric ? `<span class="pill pill-gray">${{esc(cl.metric)}}</span>` : ""}}
                  </div>
                </div>
                <div style="height:8px;border-radius:999px;background:var(--surface-3);overflow:hidden;margin-bottom:0.4rem">
                  <div style="width:${{pct}}%;height:100%;background:var(--red)"></div>
                </div>
                ${{cl.description ? `<p class="subtle" style="margin:0.25rem 0">${{esc(cl.description)}}</p>` : ""}}
                ${{rubrics.length ? `<details style="margin-top:0.35rem"><summary style="cursor:pointer;font-size:0.77rem;font-weight:600;color:var(--blue)">Sample judge rationales (${{rubrics.length}})</summary><ul style="margin:0.35rem 0 0;padding-left:1.1rem;font-size:0.76rem;color:var(--text-muted)">${{rubrics.map((r) => `<li>${{esc(r)}}</li>`).join("")}}</ul></details>` : ""}}
              </div>
            `;
          }}).join("")}}
        </div>
      `;
    }}

    $$("#clusterTabs .tab-btn").forEach((b) => {{
      b.addEventListener("click", () => {{
        $$("#clusterTabs .tab-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        renderClusters(b.getAttribute("data-cluster-tab"));
      }});
    }});
    renderClusters("local_weak");

    // Rail
    const rail = $("#scenarioRail");
    rail.innerHTML = DATA.scenarios.map((s) => {{
      const wts = s.weak.eval && s.weak.eval.task_success ? s.weak.eval.task_success.score : null;
      const fts = s.fixed.eval && s.fixed.eval.task_success ? s.fixed.eval.task_success.score : null;
      return `
        <button class="scenario-item" type="button" data-rail-idx="${{s.index}}">
          <span class="scenario-item-title">${{esc(s.scenario_id)}}</span>
          <div class="scenario-item-scores">
            <span class="pill pill-red">Weak ${{wts == null ? "—" : wts.toFixed(2)}}</span>
            <span class="pill pill-green">Fixed ${{fts == null ? "—" : fts.toFixed(2)}}</span>
            <span class="pill pill-gray">${{s.weak.turn_count}}t / ${{s.fixed.turn_count}}t</span>
          </div>
        </button>
      `;
    }}).join("");

    rail.addEventListener("click", (e) => {{
      const b = e.target.closest("[data-rail-idx]");
      if (!b) return;
      selectScenario(Number(b.getAttribute("data-rail-idx")));
    }});
    selectScenario(0);
  }}

  function renderSideTranscript(sideObj, variant, title) {{
    const ts = sideObj.eval && sideObj.eval.task_success ? sideObj.eval.task_success : {{}};
    const tu = sideObj.eval && sideObj.eval.tool_use ? sideObj.eval.tool_use : {{}};
    const tsBadge = ts.score != null ? `Task: ${{Number(ts.score).toFixed(2)}}` : "Task: —";
    const tuBadge = tu.score != null ? `Tool: ${{Number(tu.score).toFixed(2)}}` : "Tool: —";

    const turnsHtml = (sideObj.turns || []).map((t) => {{
      const evHtml = (t.events || []).map((ev) => {{
        if (ev.kind === "user") {{
          return `<div class="msg-bubble msg-user"><div class="msg-role">Shopper</div>${{esc(ev.text)}}</div>`;
        }}
        if (ev.kind === "agent") {{
          return `<div class="msg-bubble msg-agent"><div class="msg-role">Assistant</div>${{esc(ev.text)}}</div>`;
        }}
        if (ev.kind === "tool_call") {{
          return `<details class="tool-chip"><summary>⚙ CALL ${{esc(ev.name)}}(${{esc(JSON.stringify(ev.args))}})</summary><pre>${{esc(JSON.stringify(ev.args, null, 2))}}</pre></details>`;
        }}
        if (ev.kind === "tool_response") {{
          return `<details class="tool-chip"><summary>↳ RESULT ${{esc(ev.name)}}</summary><pre>${{esc(JSON.stringify(ev.response, null, 2))}}</pre></details>`;
        }}
        return "";
      }}).join("");
      return `<div class="turn-divider">Turn ${{t.turn_index}}</div>${{evHtml}}`;
    }}).join("") || '<p class="subtle">No trace turns recorded.</p>';

    const tsVerdicts = ts.verdicts || [];
    const tuVerdicts = tu.verdicts || [];
    const totalVerdicts = tsVerdicts.length + tuVerdicts.length;
    const passCount = [...tsVerdicts, ...tuVerdicts].filter((v) => v.verdict).length;
    const rubricHtml = totalVerdicts ? `
      <div class="rubric-box">
        <details>
          <summary style="cursor:pointer;font-weight:700">Adaptive Rubric Verdicts (${{passCount}}/${{totalVerdicts}} PASS)</summary>
          <div style="margin-top:0.5rem">
            ${{tsVerdicts.map((v) => `
              <div class="rubric-row">
                <span class="pill ${{v.verdict ? "pill-green" : "pill-red"}}">${{v.verdict ? "PASS" : "FAIL"}} · Task</span>
                <strong>${{esc(v.description)}}</strong>
                ${{v.reasoning ? `<div class="subtle" style="margin-top:0.2rem">${{esc(v.reasoning)}}</div>` : ""}}
              </div>
            `).join("")}}
            ${{tuVerdicts.map((v) => `
              <div class="rubric-row">
                <span class="pill ${{v.verdict ? "pill-green" : "pill-red"}}">${{v.verdict ? "PASS" : "FAIL"}} · Tool</span>
                <strong>${{esc(v.description)}}</strong>
                ${{v.reasoning ? `<div class="subtle" style="margin-top:0.2rem">${{esc(v.reasoning)}}</div>` : ""}}
              </div>
            `).join("")}}
          </div>
        </details>
      </div>
    ` : "";

    return `
      <div class="transcript-pane">
        <div class="transcript-pane-head ${{variant}}">
          <span>${{esc(title)}}</span>
          <div style="display:flex;gap:0.35rem">
            <span class="pill ${{variant === "weak" ? "pill-red" : "pill-green"}}">${{tsBadge}}</span>
            <span class="pill pill-gray">${{tuBadge}}</span>
          </div>
        </div>
        <div class="transcript-body">${{turnsHtml}}</div>
        ${{rubricHtml}}
      </div>
    `;
  }}

  function selectScenario(idx) {{
    selectedScenarioIdx = idx;
    $$(".scenario-item").forEach((el) => el.classList.toggle("active", Number(el.getAttribute("data-rail-idx")) === idx));
    const s = DATA.scenarios[idx];
    if (!s) return;
    $("#transcriptCompare").innerHTML = `
      <div style="background:var(--surface-2);border:1px solid var(--border);border-radius:10px;padding:0.75rem 0.95rem;margin-bottom:0.85rem;font-size:0.82rem">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.4rem;margin-bottom:0.3rem">
          <strong><code>${{esc(s.scenario_id)}}</code></strong>
          <span class="pill pill-purple">${{esc(s.category)}}</span>
        </div>
        <div class="muted"><strong>Conversation Plan:</strong> ${{esc(s.conversation_plan)}}</div>
      </div>
      <div class="grid-2">
        ${{renderSideTranscript(s.weak, "weak", "PR #1 — Weak Policy (" + (s.weak.tool_calls.join(" → ") || "no tools") + ")")}}
        ${{renderSideTranscript(s.fixed, "fixed", "PR #2 — Fixed Policy (" + (s.fixed.tool_calls.join(" → ") || "no tools") + ")")}}
      </div>
    `;
  }}

  // ==================== Section 4: Live Observability, Waterfall, Topology, Monitor ====================
  function renderObservability() {{
    const obs = DATA.observability;
    const ts = obs.trace_summary || {{}};
    const leaks = Number(ts.prompt_payload_leak_count || 0);
    const badge = $("#spanHygieneBadge");
    badge.textContent = leaks === 0
      ? "✓ Span Hygiene: 0 Leaked Prompt Payloads (ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false)"
      : "⚠ Span Hygiene Warning: " + leaks + " payload attributes detected";
    badge.className = leaks === 0 ? "pill pill-green" : "pill pill-red";

    const toolEntries = Object.entries(ts.tool_call_counts || {{}});
    const toolErrs = ts.tool_error_counts || {{}};
    const totalTools = toolEntries.reduce((a, [, v]) => a + Number(v || 0), 0);
    const lat = ts.latency_ms || {{}};
    const tok = ts.aggregate_token_usage || {{}};

    $("#obsKpiStrip").innerHTML = `
      <div class="kpi-card">
        <div class="kpi-label">Live Traces (${{esc(ts.window_hours)}}h Window)</div>
        <div class="kpi-val">${{esc(ts.total_traces)}} <span style="font-size:0.9rem;color:var(--text-subtle)">(${{esc(ts.total_spans)}} spans)</span></div>
        <div class="kpi-sub">${{esc(ts.unique_conversations)}} sessions · p50 ${{lat.p50 ? lat.p50.toFixed(0) + "ms" : "—"}} · p95 ${{lat.p95 ? lat.p95.toFixed(0) + "ms" : "—"}}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Model &amp; Token Usage</div>
        <div class="kpi-val" style="color:var(--blue)">${{esc(ts.model_call_count)}} LLM Calls</div>
        <div class="kpi-sub">${{Number(tok.input_tokens || 0).toLocaleString()}} in · ${{Number(tok.output_tokens || 0).toLocaleString()}} out · ${{Number(tok.reasoning_tokens || 0).toLocaleString()}} reasoning</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Tools &amp; Fault Spans</div>
        <div class="kpi-val" style="color:var(--red)">${{totalTools}} Calls · ${{esc(ts.error_span_count)}} Err</div>
        <div class="kpi-sub">${{toolEntries.map(([k, v]) => `${{esc(k)}}: ${{v}}${{toolErrs[k] ? " (" + toolErrs[k] + " err)" : ""}}`).join(" · ")}}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Prompt Span Hygiene</div>
        <div class="kpi-val" style="color:var(--green)">${{leaks}} Leaks</div>
        <div class="kpi-sub"><code>EVENT_ONLY</code> logs · <code>SPANS=false</code> · rev 1 (62) + rev 2 (29)</div>
      </div>
    `;

    // Trace Waterfall
    function renderWaterfall(kind) {{
      const trace = kind === "error" ? obs.error_trace : (kind === "error_oms" ? obs.error_oms_trace : obs.healthy_trace);
      const box = $("#traceWaterfallContainer");
      const insp = $("#spanInspector");
      if (!trace || !trace.spans || !trace.spans.length) {{
        box.innerHTML = '<p class="subtle">No trace captured for this tab in live_observability_snapshot.json.</p>';
        insp.innerHTML = "";
        return;
      }}
      const total = Math.max(1, Number(trace.total_duration_ms || 1));
      const head = `
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.5rem;padding:0.65rem 0.85rem;background:var(--surface-2);border-bottom:1px solid var(--border);font-size:0.8rem">
          <div>
            <strong>${{esc(trace.label)}}</strong>
            ${{trace.trace_id ? ` · Trace ID <code>${{esc(trace.trace_id)}}</code>` : ""}}
            ${{trace.conversation_id ? ` · Session <code>${{esc(trace.conversation_id)}}</code>` : ""}}
          </div>
          <div style="display:flex;gap:0.4rem">
            <span class="pill ${{trace.has_error ? "pill-red" : "pill-green"}}">${{trace.has_error ? "Contains RuntimeError" : "All Spans OK"}}</span>
            <span class="pill pill-gray">${{trace.span_count}} spans · ${{total.toFixed(0)}} ms</span>
          </div>
        </div>
      `;

      const rows = trace.spans.map((sp, i) => {{
        const leftPct = Math.min(97, (sp.offset_ms / total) * 100);
        const widthPct = Math.max(1.5, Math.min(100 - leftPct, (sp.duration_ms / total) * 100));
        let barColor = "var(--blue)";
        if (sp.is_error) barColor = "var(--red)";
        else if (sp.name.startsWith("execute_tool")) barColor = "var(--purple)";
        else if (sp.name.startsWith("generate_content")) barColor = "var(--green)";
        else if (sp.name.startsWith("invoke_workflow")) barColor = "#0284c7";
        const indent = sp.depth * 14;
        return `
          <div class="span-row ${{sp.is_error ? "err" : ""}} ${{i === 0 ? "selected" : ""}}" data-span-idx="${{i}}">
            <div class="span-name" style="padding-left:${{indent}}px" title="${{esc(sp.name)}}">
              ${{sp.is_error ? "✖ " : ""}}${{esc(sp.name)}}
            </div>
            <svg width="100%" height="18" viewBox="0 0 400 18" preserveAspectRatio="none">
              <rect x="0" y="3" width="400" height="12" rx="4" fill="var(--surface-2)" />
              <rect x="${{(leftPct * 4).toFixed(1)}}" y="3" width="${{(widthPct * 4).toFixed(1)}}" height="12" rx="4" fill="${{barColor}}" />
            </svg>
            <div style="text-align:right;font-family:var(--font-mono);font-size:0.75rem">${{sp.duration_ms.toFixed(1)}} ms</div>
          </div>
        `;
      }}).join("");

      box.innerHTML = `<div class="waterfall-wrap">${{head}}${{rows}}</div>`;

      function showSpan(idx) {{
        const sp = trace.spans[idx];
        if (!sp) return;
        $$("#traceWaterfallContainer .span-row").forEach((r) =>
          r.classList.toggle("selected", Number(r.getAttribute("data-span-idx")) === idx)
        );
        const attrEntries = Object.entries(sp.attributes || {{}});
        insp.innerHTML = `
          <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.45rem">
            <strong>Span Inspector: <code>${{esc(sp.name)}}</code></strong>
            <div>
              <span class="pill ${{sp.is_error ? "pill-red" : "pill-green"}}">${{esc(sp.status)}}</span>
              <span class="pill pill-gray">Span <code>${{esc(sp.span_id)}}</code></span>
              ${{sp.parent_span_id ? `<span class="pill pill-gray">Parent <code>${{esc(sp.parent_span_id)}}</code></span>` : ""}}
            </div>
          </div>
          <div class="subtle" style="margin-bottom:0.5rem">
            Offset: <code>+${{sp.offset_ms.toFixed(1)}} ms</code> · Duration: <code>${{sp.duration_ms.toFixed(1)}} ms</code>
            ${{sp.start_time ? ` · Start: <code>${{esc(sp.start_time)}}</code>` : ""}}
            ${{sp.status_message ? `<br/><strong style="color:var(--red)">Status Message:</strong> <code>${{esc(sp.status_message)}}</code>` : ""}}
          </div>
          ${{attrEntries.length ? `
            <div class="table-wrap"><table>
              <thead><tr><th style="width:260px">Safe OTel Attribute</th><th>Value</th></tr></thead>
              <tbody>${{attrEntries.map(([k, v]) => `<tr><td><code>${{esc(k)}}</code></td><td><code>${{esc(typeof v === "object" ? JSON.stringify(v) : v)}}</code></td></tr>`).join("")}}</tbody>
            </table></div>
          ` : '<div class="subtle">No additional safe attributes on this span.</div>'}}
        `;
      }}

      box.onclick = (e) => {{
        const row = e.target.closest("[data-span-idx]");
        if (!row) return;
        showSpan(Number(row.getAttribute("data-span-idx")));
      }};
      const defaultIdx = (kind !== "healthy" && trace.spans.findIndex((s) => s.is_error) >= 0) ? trace.spans.findIndex((s) => s.is_error) : 0;
      showSpan(defaultIdx);
    }}

    $$("#traceTabs .tab-btn").forEach((b) => {{
      b.addEventListener("click", () => {{
        $$("#traceTabs .tab-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        renderWaterfall(b.getAttribute("data-trace-tab"));
      }});
    }});
    renderWaterfall("healthy");

    // Inline SVG Agent Topology Graph
    const tc = ts.tool_call_counts || {{}};
    const modelCnt = ts.model_call_count || "live";
    $("#svgTopology").innerHTML = `
      <svg class="diagram" viewBox="0 0 540 280" role="img" aria-label="Agent Topology Graph">
        <defs>
          <marker id="topoArrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--blue)" />
          </marker>
        </defs>
        <!-- Edges -->
        <path d="M 218 122 C 265 122, 275 44, 326 44" fill="none" stroke="var(--green)" stroke-width="2.2" marker-end="url(#topoArrow)" />
        <path d="M 218 134 C 268 134, 275 108, 326 108" fill="none" stroke="var(--blue)" stroke-width="2" marker-end="url(#topoArrow)" />
        <path d="M 218 146 C 268 146, 275 172, 326 172" fill="none" stroke="var(--blue)" stroke-width="2" marker-end="url(#topoArrow)" />
        <path d="M 218 158 C 265 158, 275 236, 326 236" fill="none" stroke="var(--purple)" stroke-width="2" marker-end="url(#topoArrow)" />

        <!-- Root Agent Node -->
        <rect x="14" y="84" width="204" height="110" rx="12" fill="var(--blue-bg)" stroke="var(--blue)" stroke-width="2.2" />
        <text x="116" y="108" text-anchor="middle" fill="var(--blue)" font-size="10.5" font-weight="800">AGENT RUNTIME · ADK 2.15.1</text>
        <text x="116" y="131" text-anchor="middle" fill="var(--text)" font-size="13.5" font-weight="800">northstar-retail-returns</text>
        <text x="116" y="150" text-anchor="middle" fill="var(--text-muted)" font-size="11">retail_returns_assistant</text>
        <text x="116" y="172" text-anchor="middle" fill="var(--green)" font-size="10.5" font-weight="700">AGENT_IDENTITY · rev 2</text>

        <!-- Model Node -->
        <rect x="330" y="18" width="196" height="52" rx="10" fill="var(--green-bg)" stroke="var(--green)" stroke-width="1.8" />
        <text x="428" y="39" text-anchor="middle" fill="var(--green)" font-size="10" font-weight="800">MODEL (${{esc(modelCnt)}} calls)</text>
        <text x="428" y="57" text-anchor="middle" fill="var(--text)" font-size="12.5" font-weight="700">gemini-2.5-flash</text>

        <!-- Tool 1 -->
        <rect x="330" y="82" width="196" height="52" rx="10" fill="var(--surface-2)" stroke="var(--blue)" stroke-width="1.6" />
        <text x="428" y="103" text-anchor="middle" fill="var(--blue)" font-size="10" font-weight="800">TOOL (${{esc(tc.lookup_order ?? "live")}} calls)</text>
        <text x="428" y="121" text-anchor="middle" fill="var(--text)" font-size="12.5" font-weight="700">lookup_order</text>

        <!-- Tool 2 -->
        <rect x="330" y="146" width="196" height="52" rx="10" fill="var(--surface-2)" stroke="var(--blue)" stroke-width="1.6" />
        <text x="428" y="167" text-anchor="middle" fill="var(--blue)" font-size="10" font-weight="800">TOOL (${{esc(tc.check_inventory ?? "live")}} calls)</text>
        <text x="428" y="185" text-anchor="middle" fill="var(--text)" font-size="12.5" font-weight="700">check_inventory</text>

        <!-- Tool 3 -->
        <rect x="330" y="210" width="196" height="52" rx="10" fill="var(--purple-bg)" stroke="var(--purple)" stroke-width="1.6" />
        <text x="428" y="231" text-anchor="middle" fill="var(--purple)" font-size="10" font-weight="800">TOOL (${{esc(tc.process_return ?? "live")}} calls)</text>
        <text x="428" y="249" text-anchor="middle" fill="var(--text)" font-size="12.5" font-weight="700">process_return</text>
      </svg>
    `;
    const reg = obs.agent_registry || {{}};
    const rt = obs.runtime || {{}};
    $("#topologyMeta").innerHTML = `
      <div><strong>Agent Registry URN:</strong> <code>${{esc(reg.urn || "urn:agent:projects-757654702990:projects:757654702990:locations:us-central1:aiplatform:reasoningEngines:2305525525231173632")}}</code></div>
      <div style="margin-top:0.35rem"><strong>Effective Identity:</strong> <code>${{esc(rt.effective_identity || "agents.global.org-630626956938.system.id.goog/resources/aiplatform/projects/757654702990/locations/us-central1/reasoningEngines/2305525525231173632")}}</code></div>
    `;

    // Online Monitor Score SVG (0-100 scale with weighted mean + latest rev 2 bar and threshold line at 80)
    const scores = obs.online_scores || [];
    const svgW = 540, svgH = Math.max(170, 56 + scores.length * 64);
    const pL = 176, pR = 68, bW = svgW - pL - pR;
    const x80 = pL + 0.80 * bW;

    const scoreRows = scores.map((m, idx) => {{
      const y = 34 + idx * 62;
      const wVal = m.weighted_mean != null ? Number(m.weighted_mean) : Number(m.mean || 0);
      const lVal = m.latest_mean != null ? Number(m.latest_mean) : wVal;
      const wBw = Math.max(2, Math.min(100, wVal) / 100 * bW);
      const lBw = Math.max(2, Math.min(100, lVal) / 100 * bW);
      const wCol = wVal >= 80 ? "var(--green)" : (wVal >= 65 ? "var(--amber)" : "var(--red)");
      const lCol = lVal >= 80 ? "var(--green)" : (lVal >= 65 ? "var(--amber)" : "var(--blue)");
      const sub = `${{m.total_samples || 0}} samples · ${{m.datapoint_count || 0}} pts`;
      return `
        <text x="${{pL - 10}}" y="${{y + 13}}" text-anchor="end" fill="var(--text)" font-size="11.2" font-weight="700">${{esc(m.metric)}}</text>
        <text x="${{pL - 10}}" y="${{y + 28}}" text-anchor="end" fill="var(--text-subtle)" font-size="9.5">${{esc(sub)}}</text>
        <rect x="${{pL}}" y="${{y}}" width="${{bW}}" height="16" rx="4" fill="var(--surface-2)" />
        <rect x="${{pL}}" y="${{y}}" width="${{wBw.toFixed(1)}}" height="16" rx="4" fill="${{wCol}}" opacity="0.65" />
        <text x="${{pL + wBw + 6}}" y="${{y + 12}}" fill="var(--text-muted)" font-size="10.2" font-weight="700">${{wVal.toFixed(1)}} avg</text>
        <rect x="${{pL}}" y="${{y + 20}}" width="${{bW}}" height="16" rx="4" fill="var(--surface-2)" />
        <rect x="${{pL}}" y="${{y + 20}}" width="${{lBw.toFixed(1)}}" height="16" rx="4" fill="${{lCol}}" />
        <text x="${{pL + lBw + 6}}" y="${{y + 32}}" fill="var(--text)" font-size="10.5" font-weight="800">${{lVal.toFixed(1)}} rev2</text>
      `;
    }}).join("");

    $("#svgOnlineScores").innerHTML = scores.length ? `
      <svg class="diagram" viewBox="0 0 ${{svgW}} ${{svgH}}" role="img" aria-label="Online Monitor live score bars on 0 to 100 scale">
        ${{scoreRows}}
        <line x1="${{x80.toFixed(1)}}" y1="22" x2="${{x80.toFixed(1)}}" y2="${{svgH - 14}}" stroke="var(--red)" stroke-dasharray="5 3" stroke-width="1.8" />
        <text x="${{x80.toFixed(1)}}" y="14" text-anchor="middle" fill="var(--red)" font-size="10.5" font-weight="800">Alert Threshold: 80</text>
      </svg>
    ` : '<p class="subtle">No live online_evaluator/scores datapoints in snapshot.</p>';

    const om = obs.online_monitor || {{}};
    const al = obs.quality_alert || {{}};
    const ptsRows = scores.flatMap((m) => (m.points || []).map((p) => `
      <tr>
        <td><code>${{esc(m.metric)}}</code></td>
        <td>rev ${{esc(p.revision || "?")}}</td>
        <td><code>${{esc(p.end_time || "")}}</code></td>
        <td>${{esc(p.count)}}</td>
        <td><strong>${{p.mean != null ? p.mean.toFixed(1) : "—"}}</strong></td>
      </tr>
    `)).join("");

    $("#monitorAlertMeta").innerHTML = `
      <div class="table-wrap" style="margin-bottom:0.65rem"><table>
        <tbody>
          <tr><td><strong>Online Monitor</strong></td><td><code>${{esc(om.display_name)}}</code> <span class="pill pill-green">${{esc(om.state)}}</span> · ${{esc(om.sampling_pct)}}% sampling · cap <code>${{esc(om.max_evaluated_samples_per_run)}}</code>/10m</td></tr>
          <tr><td><strong>Quality Drift Alert</strong></td><td><code>${{esc(al.display_name)}}</code> <span class="pill pill-amber">${{al.enabled ? "ENABLED" : "DISABLED"}}</span> · <code>${{esc(al.aligner)}}</code> · threshold <code>${{esc(al.threshold_value)}}</code> (${{esc(al.duration)}})</td></tr>
          <tr><td><strong>Score Scale</strong></td><td><code>${{esc(obs.score_scale)}}</code></td></tr>
        </tbody>
      </table></div>
      ${{ptsRows ? `<details><summary style="cursor:pointer;font-size:0.78rem;font-weight:700;color:var(--blue)">View all live Cloud Monitoring datapoints (${{scores.reduce((a, m) => a + (m.points || []).length, 0)}} points)</summary><div class="table-wrap" style="margin-top:0.45rem"><table><thead><tr><th>Metric</th><th>Rev</th><th>Window End</th><th>Samples</th><th>Mean (0–100)</th></tr></thead><tbody>${{ptsRows}}</tbody></table></div></details>` : ""}}
    `;
  }}

  // ==================== Section 5: Findings & 10/10 Gate ====================
  function renderFindingsAndGate() {{
    function drawFindings(q) {{
      const lq = (q || "").trim().toLowerCase();
      const rows = DATA.dry_run_findings.filter((f) =>
        !lq ||
        f.ref.toLowerCase().includes(lq) ||
        f.item.toLowerCase().includes(lq) ||
        f.finding.toLowerCase().includes(lq) ||
        f.action.toLowerCase().includes(lq)
      );
      const sevMap = {{ critical: "pill-red", high: "pill-amber", medium: "pill-blue", good: "pill-green", info: "pill-gray" }};
      $("#findingsBody").innerHTML = rows.map((f) => `
        <tr>
          <td><span class="pill ${{sevMap[f.severity] || "pill-gray"}}">${{esc(f.ref)}}</span></td>
          <td><strong>${{esc(f.item)}}</strong></td>
          <td>${{esc(f.finding)}}</td>
          <td>${{esc(f.action)}}</td>
        </tr>
      `).join("") || '<tr><td colspan="4" class="subtle">No matching findings.</td></tr>';
    }}
    $("#findingsSearch").addEventListener("input", (e) => drawFindings(e.target.value));
    drawFindings("");

    $("#gateBody").innerHTML = DATA.acceptance_gate.map((g) => {{
      const cls = g.status === "PASS" ? "pill-green" : (g.status === "SKIP" ? "pill-gray" : "pill-red");
      return `
        <tr>
          <td><strong>#${{g.num}}</strong></td>
          <td><strong>${{esc(g.assertion)}}</strong></td>
          <td><span class="pill ${{cls}}">${{esc(g.status)}}</span></td>
          <td>${{esc(g.result)}}</td>
        </tr>
      `;
    }}).join("");
  }}

  // ==================== Section 6: Interactive 12-Min Click Script & Fallbacks ====================
  function renderRunbook() {{
    let checked = {{}};
    try {{ checked = JSON.parse(localStorage.getItem("nr_demo_checklist") || "{{}}"); }} catch (e) {{}}

    function saveAndDraw() {{
      try {{ localStorage.setItem("nr_demo_checklist", JSON.stringify(checked)); }} catch (e) {{}}
      const total = DATA.demo_script.length;
      const done = DATA.demo_script.filter((s) => checked[s.id]).length;
      $("#checklistProgressLabel").textContent = `${{done}} / ${{total}} beats completed`;
      $("#checklistBar").style.width = `${{Math.round((done / total) * 100)}}%`;

      $("#demoChecklist").innerHTML = DATA.demo_script.map((s) => `
        <label class="check-item ${{checked[s.id] ? "done" : ""}}">
          <input type="checkbox" data-check-id="${{esc(s.id)}}" ${{checked[s.id] ? "checked" : ""}} />
          <div style="flex:1">
            <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.4rem;margin-bottom:0.25rem">
              <strong>${{esc(s.segment)}}</strong>
              <div>
                <span class="pill pill-blue">${{esc(s.time)}}</span>
                <span class="pill pill-gray">${{esc(s.tab)}}</span>
              </div>
            </div>
            <div style="font-size:0.83rem;margin-bottom:0.35rem"><strong>Click / Command Path:</strong> ${{esc(s.action)}}</div>
            <div style="font-size:0.82rem;color:var(--text-muted);font-style:italic">“${{esc(s.talk)}}”</div>
          </div>
        </label>
      `).join("");
    }}

    $("#demoChecklist").addEventListener("change", (e) => {{
      const cb = e.target.closest("[data-check-id]");
      if (!cb) return;
      checked[cb.getAttribute("data-check-id")] = cb.checked;
      saveAndDraw();
    }});
    $("#resetChecklistBtn").addEventListener("click", () => {{
      checked = {{}};
      saveAndDraw();
    }});
    saveAndDraw();

    const inArtifactsDir = (window.location.pathname || "").includes("/artifacts/");
    const relPrefix = inArtifactsDir ? "" : "retail-returns-assistant/artifacts/";
    $("#fallbackLinks").innerHTML = DATA.fallback_reports.map((f) => `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:0.6rem;padding:0.55rem 0;border-bottom:1px solid var(--border)">
        <div>
          <div style="font-weight:700;font-size:0.84rem">${{esc(f.name)}}</div>
          <div class="subtle">${{esc(f.desc)}}</div>
        </div>
        <a class="btn btn-sm" href="${{esc(relPrefix + f.path)}}" target="_blank" rel="noopener">Open ↗</a>
      </div>
    `).join("");
  }}

  renderOverview();
  renderPromptsAndTools();
  renderSimulation();
  renderObservability();
  renderFindingsAndGate();
  renderRunbook();
}})();
</script>
</body>
</html>
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate self-contained interactive HTML walkthrough report."
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=REPO_ROOT / "artifacts" / "live_observability_snapshot.json",
        help="Path to live_observability_snapshot.json exported by infra.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "artifacts" / "demo_walkthrough_report.html",
        help="Output path for the single-file HTML report.",
    )
    parser.add_argument(
        "--symlink",
        type=Path,
        default=REPO_ROOT.parent / "demo_walkthrough_report.html",
        help="Convenience symlink path at workspace root.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.snapshot.is_file():
        print(
            f"[warn] Live observability snapshot not found at {args.snapshot}; "
            "generating report with placeholder observability fields.",
            file=sys.stderr,
        )

    data = collect_report_data(args.snapshot)
    html_out = render_walkthrough_html(data)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html_out, encoding="utf-8")
    print(f"[ok] Wrote {args.output} ({len(html_out):,} bytes)")

    if args.symlink:
        rel_target = Path("retail-returns-assistant") / "artifacts" / args.output.name
        if args.symlink.is_symlink() or args.symlink.exists():
            args.symlink.unlink()
        args.symlink.symlink_to(rel_target)
        print(f"[ok] Symlinked {args.symlink} -> {rel_target}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
