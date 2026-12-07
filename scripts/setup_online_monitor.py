"""Create and reconcile the v1beta1 Online Monitor and Cloud Monitoring Quality Alert.

Implements Sections 5.2 and 5.3 of the Argolis Demo Build Plan:
  - Idempotent v1beta1 REST creation of ``onlineEvaluators`` with LRO polling.
  - Idempotent Cloud Monitoring alert policy creation/reconciliation via
    ``gcloud monitoring policies``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import google.auth
from google.auth.transport.requests import Request
import requests
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_env_demo() -> None:
    """Populate unset environment variables from ../.env.demo if present."""
    candidates = [
        Path(os.environ["ENV_DEMO_PATH"]) if os.environ.get("ENV_DEMO_PATH") else None,
        REPO_ROOT.parent / ".env.demo",
        REPO_ROOT / ".env.demo",
    ]
    for path in candidates:
        if path and path.is_file():
            for raw_line in path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[len("export ") :].strip()
                match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
                if not match:
                    continue
                key, value = match.group(1), match.group(2).strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                os.environ.setdefault(key, value)
            break


def get_access_token() -> str:
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if not creds.valid:
        creds.refresh(Request())
    if not creds.token:
        raise RuntimeError("Failed to obtain Google Cloud access token from ADC.")
    return creds.token


def render_placeholders(text: str, mapping: dict[str, str]) -> str:
    result = text
    for key, val in mapping.items():
        result = result.replace(f"${{{key}}}", val)
    return result


def resolve_project_number(project_id: str) -> str:
    if os.environ.get("GCP_PROJECT_NUMBER"):
        return os.environ["GCP_PROJECT_NUMBER"]
    runtime_name = os.environ.get("AGENT_RUNTIME_NAME", "")
    match = re.match(r"^projects/(\d+)/locations/", runtime_name)
    if match:
        return match.group(1)
    proc = subprocess.run(
        [
            "gcloud",
            "projects",
            "describe",
            project_id,
            "--format=value(projectNumber)",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def list_online_evaluators(
    project: str,
    region: str,
    token: str,
) -> list[dict[str, Any]]:
    url = (
        f"https://{region}-aiplatform.googleapis.com/v1beta1/"
        f"projects/{project}/locations/{region}/onlineEvaluators"
    )
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    if not resp.ok:
        raise RuntimeError(
            f"GET {url} failed ({resp.status_code}): {resp.text}"
        )
    data = resp.json()
    return data.get("onlineEvaluators", [])


def poll_lro(
    region: str,
    lro_name: str,
    timeout_s: int = 300,
) -> dict[str, Any]:
    url = f"https://{region}-aiplatform.googleapis.com/v1beta1/{lro_name}"
    deadline = time.monotonic() + timeout_s
    while True:
        token = get_access_token()
        resp = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        if not resp.ok:
            raise RuntimeError(f"GET LRO {url} failed ({resp.status_code}): {resp.text}")
        op = resp.json()
        if op.get("done"):
            if "error" in op:
                raise RuntimeError(f"OnlineEvaluator LRO failed: {json.dumps(op['error'])}")
            return op
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out waiting for LRO {lro_name} after {timeout_s}s")
        time.sleep(5)


def get_online_evaluator(region: str, name: str, token: str) -> dict[str, Any]:
    url = f"https://{region}-aiplatform.googleapis.com/v1beta1/{name}"
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    if not resp.ok:
        raise RuntimeError(f"GET {url} failed ({resp.status_code}): {resp.text}")
    return resp.json()


def ensure_online_monitor(
    project: str,
    region: str,
    template_path: Path,
    placeholders: dict[str, str],
    status_only: bool = False,
    wait_timeout: int = 300,
) -> dict[str, Any] | None:
    rendered = render_placeholders(template_path.read_text(encoding="utf-8"), placeholders)
    payload = json.loads(rendered)
    display_name = payload["displayName"]

    token = get_access_token()
    existing = list_online_evaluators(project, region, token)
    for item in existing:
        if item.get("displayName") == display_name:
            print(f"Found existing Online Monitor: {item.get('name')} (state={item.get('state')})")
            return item

    if status_only:
        print(f"Online Monitor {display_name!r} not found.")
        return None

    url = (
        f"https://{region}-aiplatform.googleapis.com/v1beta1/"
        f"projects/{project}/locations/{region}/onlineEvaluators"
    )
    print(f"Creating Online Monitor {display_name!r} via {url}...")
    resp = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=60,
    )
    if not resp.ok:
        raise RuntimeError(f"POST {url} failed ({resp.status_code}): {resp.text}")

    op = resp.json()
    if "done" in op or "/operations/" in op.get("name", ""):
        lro_name = op["name"]
        print(f"Polling LRO: {lro_name}")
        finished = poll_lro(region, lro_name, timeout_s=wait_timeout)
        monitor = finished.get("response") or {}
        if monitor.get("name"):
            # Fetch fresh state
            monitor = get_online_evaluator(region, monitor["name"], get_access_token())
        else:
            # Fallback: look up by displayName
            for item in list_online_evaluators(project, region, get_access_token()):
                if item.get("displayName") == display_name:
                    monitor = item
                    break
        return monitor
    return op


def list_alert_policies(project: str) -> list[dict[str, Any]]:
    proc = subprocess.run(
        [
            "gcloud",
            "monitoring",
            "policies",
            "list",
            f"--project={project}",
            "--format=json",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout or "[]")


def ensure_alert_policy(
    project: str,
    template_path: Path,
    placeholders: dict[str, str],
    status_only: bool = False,
    update_existing: bool = False,
) -> dict[str, Any] | None:
    rendered = render_placeholders(template_path.read_text(encoding="utf-8"), placeholders)
    policy_doc = yaml.safe_load(rendered)
    display_name = policy_doc["displayName"]

    existing_policies = list_alert_policies(project)
    matched = next(
        (p for p in existing_policies if p.get("displayName") == display_name),
        None,
    )

    if matched and not update_existing:
        print(
            f"Found existing Alert Policy: {matched.get('name')} "
            f"(enabled={matched.get('enabled')})"
        )
        return matched

    if status_only:
        print(f"Alert Policy {display_name!r} not found.")
        return None

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".yaml",
        prefix="quality_alert_",
        delete=False,
        encoding="utf-8",
    ) as tmp:
        tmp.write(rendered)
        tmp_path = tmp.name

    try:
        if matched and update_existing:
            policy_name = matched["name"]
            print(f"Updating Alert Policy {policy_name} from {template_path}...")
            proc = subprocess.run(
                [
                    "gcloud",
                    "monitoring",
                    "policies",
                    "update",
                    policy_name,
                    f"--project={project}",
                    f"--policy-from-file={tmp_path}",
                    "--format=json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        else:
            print(f"Creating Alert Policy {display_name!r} from {template_path}...")
            proc = subprocess.run(
                [
                    "gcloud",
                    "monitoring",
                    "policies",
                    "create",
                    f"--project={project}",
                    f"--policy-from-file={tmp_path}",
                    "--format=json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
    finally:
        Path(tmp_path).unlink(missing_ok=True)

    return json.loads(proc.stdout)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create or reconcile Northstar Retail Online Monitor & Quality Drift Alert."
    )
    parser.add_argument(
        "--engine-id",
        default=None,
        help="Deployed Reasoning Engine / Agent Runtime ID (defaults to ENGINE_ID or AGENT_RUNTIME_NAME).",
    )
    parser.add_argument(
        "--monitor-template",
        default=str(REPO_ROOT / "observability" / "online_monitor.json"),
        help="Path to v1beta1 onlineEvaluators JSON template.",
    )
    parser.add_argument(
        "--alert-template",
        default=str(REPO_ROOT / "observability" / "quality_alert.yaml"),
        help="Path to Cloud Monitoring alert YAML template.",
    )
    parser.add_argument(
        "--reconcile",
        action="store_true",
        help="Idempotently ensure both Online Monitor and Quality Alert policy exist.",
    )
    parser.add_argument(
        "--skip-alert",
        action="store_true",
        help="Only create/verify the Online Monitor; skip Cloud Monitoring alert creation.",
    )
    parser.add_argument(
        "--alert-only",
        action="store_true",
        help="Only create/verify the Cloud Monitoring alert policy.",
    )
    parser.add_argument(
        "--update-alert",
        action="store_true",
        help="Update the existing Cloud Monitoring alert policy in place if it already exists.",
    )
    parser.add_argument(
        "--status-only",
        action="store_true",
        help="Read-only check of existing Online Monitor and Alert Policy.",
    )
    parser.add_argument(
        "--wait-timeout",
        type=int,
        default=300,
        help="LRO poll timeout in seconds (default: 300).",
    )
    return parser.parse_args()


def main() -> None:
    load_env_demo()
    args = parse_args()

    project = os.environ["GCP_PROJECT_ID"]
    region = os.environ.get("GCP_REGION", "us-central1")
    engine_id = args.engine_id or os.environ.get("ENGINE_ID")
    if not engine_id:
        runtime_name = os.environ.get("AGENT_RUNTIME_NAME", "")
        if runtime_name:
            engine_id = runtime_name.rsplit("/", 1)[-1]
    if not engine_id:
        raise SystemExit(
            "ENGINE_ID is required (pass --engine-id or set ENGINE_ID / AGENT_RUNTIME_NAME)."
        )

    project_number = resolve_project_number(project)
    runtime_name = (
        os.environ.get("AGENT_RUNTIME_NAME")
        or f"projects/{project_number}/locations/{region}/reasoningEngines/{engine_id}"
    )

    placeholders = {
        "GCP_PROJECT_ID": project,
        "GCP_PROJECT_NUMBER": project_number,
        "GCP_REGION": region,
        "ENGINE_ID": engine_id,
        "AGENT_RUNTIME_NAME": runtime_name,
    }

    monitor: dict[str, Any] | None = None
    alert: dict[str, Any] | None = None

    if not args.alert_only:
        monitor = ensure_online_monitor(
            project=project,
            region=region,
            template_path=Path(args.monitor_template),
            placeholders=placeholders,
            status_only=args.status_only,
            wait_timeout=args.wait_timeout,
        )
        if monitor:
            mon_name = monitor.get("name", "")
            mon_id = mon_name.rsplit("/", 1)[-1] if mon_name else ""
            print(f"ONLINE_MONITOR_NAME={mon_name}")
            print(f"ONLINE_MONITOR_ID={mon_id}")
            print(f"ONLINE_MONITOR_STATE={monitor.get('state')}")
            print("ONLINE_MONITOR_JSON=" + json.dumps(monitor))

    if not args.skip_alert:
        alert = ensure_alert_policy(
            project=project,
            template_path=Path(args.alert_template),
            placeholders=placeholders,
            status_only=args.status_only,
            update_existing=args.update_alert,
        )
        if alert:
            alert_name = alert.get("name", "")
            alert_id = alert_name.rsplit("/", 1)[-1] if alert_name else ""
            print(f"ALERT_POLICY_NAME={alert_name}")
            print(f"ALERT_POLICY_ID={alert_id}")
            print(f"ALERT_POLICY_ENABLED={alert.get('enabled')}")
            print("ALERT_POLICY_JSON=" + json.dumps(alert))


if __name__ == "__main__":
    main()
