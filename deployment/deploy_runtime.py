"""Deploy or update the Northstar Retail Returns Assistant on Agent Runtime.

Implements Section 5.1 of the Argolis Demo Build Plan using the GA
``agentplatform.Client().runtimes`` API and ``AdkApp`` wrapper.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# Ensure repo root is importable when invoked as `python deployment/deploy_runtime.py`
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import agentplatform
from agentplatform import types
from agentplatform.frameworks import AdkApp

from app.agent import AGENT_NAME, build_agent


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
                match = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line)
                if not match:
                    continue
                key, value = match.group(1), match.group(2).strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                os.environ.setdefault(key, value)
            break


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Deploy or update Northstar Retail Returns Assistant on Agent Runtime."
    )
    parser.add_argument(
        "--prompt-variant",
        default=None,
        choices=["fixed", "weak"],
        help="Prompt variant to package (defaults to AGENT_PROMPT_VARIANT or 'fixed').",
    )
    parser.add_argument(
        "--runtime-name",
        default=None,
        help="Existing Agent Runtime resource name to update (defaults to AGENT_RUNTIME_NAME or lookup by display_name).",
    )
    parser.add_argument(
        "--display-name",
        default=None,
        help="Display name for the Agent Runtime (defaults to AGENT_DISPLAY_NAME or 'northstar-retail-returns').",
    )
    parser.add_argument(
        "--telemetry-schema-opt-in",
        default=None,
        help="Optional ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN value (e.g. 'otel_semconv_1_36').",
    )
    parser.add_argument(
        "--force-create",
        action="store_true",
        help="Always create a new Agent Runtime instead of updating an existing one with the same display_name.",
    )
    return parser.parse_args()


def _find_existing_runtime(client: agentplatform.Client, display_name: str) -> str | None:
    for runtime in client.runtimes.list():
        res = runtime.api_resource
        if getattr(res, "display_name", None) == display_name:
            return res.name
    return None


def main() -> None:
    load_env_demo()
    args = parse_args()

    project = os.environ["GCP_PROJECT_ID"]
    region = os.environ.get("GCP_REGION", "us-central1")
    bucket = os.environ["DEMO_BUCKET"]
    display_name = args.display_name or os.getenv("AGENT_DISPLAY_NAME", "northstar-retail-returns")
    model_name = os.getenv("MODEL_NAME", "gemini-4-hydrogen")
    model_location = os.getenv("MODEL_LOCATION", "global")
    os.environ.setdefault("MODEL_LOCATION", model_location)
    prompt_variant = args.prompt_variant or os.getenv("AGENT_PROMPT_VARIANT", "fixed")
    telemetry_schema_opt_in = (
        args.telemetry_schema_opt_in
        if args.telemetry_schema_opt_in is not None
        else os.getenv("ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN")
    )

    runtime_name = args.runtime_name or os.getenv("AGENT_RUNTIME_NAME")

    client = agentplatform.Client(project=project, location=region)

    if not runtime_name and not args.force_create:
        runtime_name = _find_existing_runtime(client, display_name)
        if runtime_name:
            print(f"Found existing runtime for display_name={display_name!r}: {runtime_name}")

    # Pass explicit app_name so AdkApp.set_up() does not fall back to the numeric
    # GOOGLE_CLOUD_AGENT_ENGINE_ID (which ADK's App name validator rejects on startup).
    adk_app = AdkApp(
        agent=build_agent(prompt_variant=prompt_variant, model=model_name),
        app_name=AGENT_NAME,
    )

    logs_bucket_name = bucket.removeprefix("gs://").split("/")[0]
    otel_upload_base_path = f"{bucket.rstrip('/')}/otel-events"

    env_vars: dict[str, str] = {
        "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": "true",
        "OTEL_SEMCONV_STABILITY_OPT_IN": "gen_ai_latest_experimental",
        "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "EVENT_ONLY",
        "ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS": "false",
        "LOGS_BUCKET_NAME": logs_bucket_name,
        "OTEL_INSTRUMENTATION_GENAI_COMPLETION_HOOK": "upload",
        "OTEL_INSTRUMENTATION_GENAI_UPLOAD_FORMAT": "jsonl",
        "OTEL_INSTRUMENTATION_GENAI_UPLOAD_BASE_PATH": otel_upload_base_path,
        "MODEL_NAME": model_name,
        "MODEL_LOCATION": model_location,
        "AGENT_PROMPT_VARIANT": prompt_variant,
    }
    if telemetry_schema_opt_in:
        env_vars["ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN"] = telemetry_schema_opt_in

    config: dict[str, object] = {
        "display_name": display_name,
        "description": (
            "Northstar Retail Order & Returns Assistant (ADK 2.x on Agent Runtime "
            "with OTel GenAI telemetry)."
        ),
        "staging_bucket": bucket,
        "requirements": [
            "google-adk>=2.13.0",
            "google-cloud-agentplatform[agent-engines,adk]>=2.2.0",
            "gcsfs>=2026.10.0",
        ],
        "extra_packages": ["app"],
        "env_vars": env_vars,
        "identity_type": types.IdentityType.AGENT_IDENTITY,
    }

    os.chdir(REPO_ROOT)

    if runtime_name:
        print(f"Updating Agent Runtime: {runtime_name} (variant={prompt_variant}, model={model_name})")
        remote = client.runtimes.update(name=runtime_name, agent=adk_app, config=config)
    else:
        print(
            f"Creating Agent Runtime: display_name={display_name!r} "
            f"(project={project}, region={region}, variant={prompt_variant}, model={model_name})"
        )
        remote = client.runtimes.create(agent=adk_app, config=config)

    res = remote.api_resource
    deployed_name = res.name
    engine_id = deployed_name.rsplit("/", 1)[-1]
    effective_identity = getattr(getattr(res, "spec", None), "effective_identity", None)

    print(f"DEPLOYED_RUNTIME_NAME={deployed_name}")
    print(f"AGENT_RUNTIME_NAME={deployed_name}")
    print(f"ENGINE_ID={engine_id}")
    if effective_identity:
        print(f"AGENT_EFFECTIVE_IDENTITY={effective_identity}")

    summary = {
        "agent_runtime_name": deployed_name,
        "engine_id": engine_id,
        "display_name": display_name,
        "project": project,
        "region": region,
        "prompt_variant": prompt_variant,
        "model_name": model_name,
        "model_location": model_location,
        "effective_identity": effective_identity,
        "env_vars": env_vars,
    }
    print("DEPLOYMENT_SUMMARY_JSON=" + json.dumps(summary))


if __name__ == "__main__":
    main()
