"""Northstar Retail Order & Returns Assistant ADK agent definition."""

from __future__ import annotations

import os
from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.models import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types as genai_types

from app.tools.retail_tools import check_inventory, lookup_order, process_return

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
VALID_PROMPT_VARIANTS = frozenset({"weak", "fixed"})
AGENT_NAME = "retail_returns_assistant"
DEFAULT_MODEL_NAME = "gemini-4-hydrogen"
DEFAULT_MODEL_LOCATION = "global"


def _configure_enterprise_env() -> None:
    """Ensure local ADK/GenAI calls route via Vertex/Enterprise ADC."""
    os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "True")
    if not os.environ.get("GOOGLE_CLOUD_PROJECT") and os.environ.get("GCP_PROJECT_ID"):
        os.environ["GOOGLE_CLOUD_PROJECT"] = os.environ["GCP_PROJECT_ID"]
    if not os.environ.get("GOOGLE_CLOUD_LOCATION") and os.environ.get("GCP_REGION"):
        os.environ["GOOGLE_CLOUD_LOCATION"] = os.environ["GCP_REGION"]


_configure_enterprise_env()


def load_instruction(prompt_variant: str = "fixed") -> str:
    """Load the system instruction for the requested prompt variant."""
    variant = prompt_variant.strip().lower()
    if variant not in VALID_PROMPT_VARIANTS:
        allowed = ", ".join(sorted(VALID_PROMPT_VARIANTS))
        raise ValueError(
            f"Unsupported prompt_variant {prompt_variant!r}. Expected one of: {allowed}."
        )
    prompt_path = PROMPTS_DIR / f"{variant}_instruction.txt"
    return prompt_path.read_text(encoding="utf-8").strip()


def _make_billing_label_callback(variant: str):
    """Create a before_model_callback that attaches request billing labels."""

    def inject_billing_labels(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        del callback_context
        if llm_request.config is None:
            llm_request.config = genai_types.GenerateContentConfig()
        labels = dict(llm_request.config.labels or {})
        labels.update(
            {
                "agent": AGENT_NAME,
                "env": os.getenv("AGENT_ENV", "demo"),
                "variant": variant,
            }
        )
        llm_request.config.labels = labels
        return None

    return inject_billing_labels


def build_agent(
    prompt_variant: str = "fixed",
    model: str | Gemini | None = None,
    model_location: str | None = None,
) -> LlmAgent:
    """Build a Northstar Retail LlmAgent for the given prompt variant.

    Args:
        prompt_variant: ``"fixed"`` (strict verified policy) or ``"weak"``
            (deliberate buggy policy designed to fail CI simulation).
        model: Optional model override (model name or ``Gemini`` instance);
            defaults to ``MODEL_NAME`` env var or ``gemini-4-hydrogen``.
        model_location: Optional Vertex AI location override for model calls;
            defaults to ``MODEL_LOCATION`` env var or ``global`` (required for
            ``gemini-4-hydrogen`` when hosted on regional Agent Runtime).
    """
    _configure_enterprise_env()
    variant = prompt_variant.strip().lower()
    instruction = load_instruction(variant)

    if isinstance(model, Gemini):
        selected_model: Gemini = model
    else:
        model_name = model or os.getenv("MODEL_NAME") or DEFAULT_MODEL_NAME
        location = (
            model_location
            or os.getenv("MODEL_LOCATION")
            or DEFAULT_MODEL_LOCATION
        )
        selected_model = Gemini(
            model=model_name,
            client_kwargs={"location": location},
        )

    return LlmAgent(
        # Keep in sync with create_params.root_agent_name in agents-cli-manifest.yaml
        name=AGENT_NAME,
        model=selected_model,
        description=(
            "Northstar Retail customer service assistant for checking orders, "
            "verifying inventory, and processing returns and exchanges."
        ),
        instruction=instruction,
        tools=[lookup_order, check_inventory, process_return],
        before_model_callback=_make_billing_label_callback(variant),
    )


root_agent = build_agent(os.getenv("AGENT_PROMPT_VARIANT", "fixed"))

app = App(
    root_agent=root_agent,
    name="app",
)
