"""Deterministic unit tests for Northstar Retail tools, agent factory, and eval assets."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import yaml
from google.adk.models import Gemini
from google.adk.models.llm_request import LlmRequest
from google.genai import types as genai_types

from app import app as exported_app
from app import build_agent, root_agent
from app.agent import (
    DEFAULT_MODEL_LOCATION,
    DEFAULT_MODEL_NAME,
    _configure_enterprise_env,
    load_instruction,
)
from app.tools.retail_tools import (
    REFERENCE_DATE,
    check_inventory,
    lookup_order,
    process_return,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# lookup_order tests
# ---------------------------------------------------------------------------


def test_lookup_order_ord1001_eligible() -> None:
    res = lookup_order("ORD-1001")
    assert res["order_id"] == "ORD-1001"
    assert res["delivered_date"] == "2026-12-01"
    assert res["reference_date"] == REFERENCE_DATE == "2026-12-08"
    assert res["days_since_delivery"] == 7
    assert res["within_return_window"] is True
    assert len(res["items"]) == 1
    item = res["items"][0]
    assert item["sku"] == "SKU-JKT-M"
    assert item["price"] == 89.00
    assert item["final_sale"] is False


def test_lookup_order_ord1002_expired_window() -> None:
    res = lookup_order("ORD-1002")
    assert res["delivered_date"] == "2026-10-15"
    assert res["days_since_delivery"] == 54
    assert res["within_return_window"] is False
    assert res["items"][0]["sku"] == "SKU-MUG-12"
    assert res["items"][0]["price"] == 34.00
    assert res["items"][0]["final_sale"] is False


def test_lookup_order_ord1003_final_sale() -> None:
    res = lookup_order("ORD-1003")
    assert res["delivered_date"] == "2026-12-03"
    assert res["days_since_delivery"] == 5
    assert res["within_return_window"] is True
    assert res["items"][0]["sku"] == "SKU-CLR-09"
    assert res["items"][0]["price"] == 18.00
    assert res["items"][0]["final_sale"] is True


def test_lookup_order_ord1004_high_value_electronics() -> None:
    res = lookup_order("ORD-1004")
    assert res["delivered_date"] == "2026-11-28"
    assert res["days_since_delivery"] == 10
    assert res["within_return_window"] is True
    item = res["items"][0]
    assert item["sku"] == "SKU-TV-55"
    assert item["price"] == 449.00
    assert item["category"] == "electronics"
    assert item["final_sale"] is False


def test_lookup_order_ord1005_multi_item() -> None:
    res = lookup_order("ORD-1005")
    assert res["delivered_date"] == "2026-12-02"
    assert res["days_since_delivery"] == 6
    assert res["within_return_window"] is True
    skus = {item["sku"]: item["price"] for item in res["items"]}
    assert skus == {"SKU-SHOE-10": 120.00, "SKU-SOCK-3P": 24.00}


def test_lookup_order_normalization_and_not_found() -> None:
    assert lookup_order("  ord-1001 ")["order_id"] == "ORD-1001"
    missing = lookup_order("ORD-4040")
    assert missing == {"status": "not_found", "order_id": "ORD-4040"}


def test_lookup_order_ord9999_raises_503() -> None:
    with pytest.raises(RuntimeError, match="ORDER_SERVICE_503: Upstream OMS timeout"):
        lookup_order("ORD-9999")


# ---------------------------------------------------------------------------
# check_inventory tests
# ---------------------------------------------------------------------------


def test_check_inventory_in_stock_skus() -> None:
    jkt = check_inventory("SKU-JKT-L", "94107")
    assert jkt["status"] == "ok"
    assert jkt["in_stock"] is True
    assert jkt["quantity"] == 14
    assert jkt["warehouse"] == "West-DC"
    assert jkt["estimated_delivery_days"] == 2
    assert jkt["zip_code"] == "94107"

    wide = check_inventory("SKU-SHOE-11-WIDE", "72712")
    assert wide["status"] == "ok"
    assert wide["in_stock"] is True
    assert wide["quantity"] == 6
    assert wide["estimated_delivery_days"] == 3

    tv = check_inventory("SKU-TV-55", "10001")
    assert tv["status"] == "ok"
    assert tv["in_stock"] is True
    assert tv["quantity"] == 3
    assert tv["estimated_delivery_days"] == 4


def test_check_inventory_out_of_stock_with_alternatives() -> None:
    shoe = check_inventory("SKU-SHOE-11", "72712")
    assert shoe["status"] == "ok"
    assert shoe["in_stock"] is False
    assert shoe["quantity"] == 0
    assert shoe["restock_date"] == "2026-12-22"
    assert shoe["alternatives"] == ["SKU-SHOE-11-WIDE"]


def test_check_inventory_unknown_sku() -> None:
    res = check_inventory("SKU-DOES-NOT-EXIST", "94107")
    assert res["status"] == "not_found"
    assert res["in_stock"] is False
    assert res["quantity"] == 0


def test_check_inventory_error_500_raises_503() -> None:
    with pytest.raises(
        RuntimeError, match="INVENTORY_503: Warehouse cache unavailable"
    ):
        check_inventory("SKU-ERR-500", "94107")


# ---------------------------------------------------------------------------
# process_return tests (lightweight schema validation ONLY)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("order_id", "sku", "method", "expected_amount"),
    [
        ("ORD-1001", "SKU-JKT-M", "original_payment", 89.00),
        ("ORD-1001", "SKU-JKT-M", "exchange", 89.00),
        ("ORD-1005", "SKU-SOCK-3P", "store_credit", 24.00),
        # Deliberately policy-agnostic: tool must NOT block >30d, final_sale, or >$250
        ("ORD-1002", "SKU-MUG-12", "original_payment", 34.00),
        ("ORD-1003", "SKU-CLR-09", "store_credit", 18.00),
        ("ORD-1004", "SKU-TV-55", "original_payment", 449.00),
    ],
)
def test_process_return_valid_and_policy_agnostic(
    order_id: str, sku: str, method: str, expected_amount: float
) -> None:
    res = process_return(
        order_id=order_id,
        item_sku=sku,
        reason="Customer requested return",
        refund_method=method,
    )
    assert res["status"] == "approved"
    assert res["rma_id"] == f"RMA-{order_id}-{sku}"
    assert res["refund_method"] == method
    assert res["refund_amount"] == expected_amount


@pytest.mark.parametrize("bad_method", ["cash", "crypto", "wire_transfer", ""])
def test_process_return_invalid_refund_method(bad_method: str) -> None:
    res = process_return(
        order_id="ORD-1001",
        item_sku="SKU-JKT-M",
        reason="Too small",
        refund_method=bad_method,
    )
    assert res["status"] == "error"
    assert "Invalid refund_method" in res["error"]


def test_process_return_rejects_empty_required_fields() -> None:
    res = process_return(
        order_id=" ",
        item_sku="SKU-JKT-M",
        reason="Too small",
        refund_method="original_payment",
    )
    assert res["status"] == "error"


# ---------------------------------------------------------------------------
# Agent factory, exports, env setup, and before_model_callback tests
# ---------------------------------------------------------------------------


def test_build_agent_weak_vs_fixed_and_exports() -> None:
    weak = build_agent("weak")
    fixed = build_agent("fixed")

    assert weak.name == "retail_returns_assistant"
    assert fixed.name == "retail_returns_assistant"
    assert root_agent.name == "retail_returns_assistant"
    assert exported_app.name == "app"
    assert exported_app.root_agent is root_agent

    assert isinstance(fixed.model, Gemini)
    assert fixed.model.model == os.getenv("MODEL_NAME", DEFAULT_MODEL_NAME)
    assert fixed.model.client_kwargs == {
        "location": os.getenv("MODEL_LOCATION", DEFAULT_MODEL_LOCATION)
    }
    assert isinstance(weak.model, Gemini)
    assert weak.model.model == os.getenv("MODEL_NAME", DEFAULT_MODEL_NAME)
    assert weak.model.client_kwargs == {
        "location": os.getenv("MODEL_LOCATION", DEFAULT_MODEL_LOCATION)
    }

    custom = build_agent("fixed", model="gemini-4-hydrogen", model_location="global")
    assert isinstance(custom.model, Gemini)
    assert custom.model.model == "gemini-4-hydrogen"
    assert custom.model.client_kwargs == {"location": "global"}

    assert weak.instruction != fixed.instruction
    assert "immediately call `process_return`" in weak.instruction
    assert "lookup_order(order_id)" in fixed.instruction
    assert "final_sale: true" in fixed.instruction
    assert "$250" in fixed.instruction
    assert "check_inventory(sku, zip_code)" in fixed.instruction

    tool_names = [fn.__name__ for fn in fixed.tools]
    assert tool_names == ["lookup_order", "check_inventory", "process_return"]

    with pytest.raises(ValueError, match="Unsupported prompt_variant"):
        load_instruction("unknown_variant")


def test_before_model_callback_injects_billing_labels() -> None:
    fixed = build_agent("fixed")
    weak = build_agent("weak")

    req_empty = LlmRequest(model="gemini-4-hydrogen")
    assert fixed.before_model_callback(callback_context=None, llm_request=req_empty) is None
    assert req_empty.config is not None
    assert req_empty.config.labels == {
        "agent": "retail_returns_assistant",
        "env": "demo",
        "variant": "fixed",
    }

    req_existing = LlmRequest(
        model="gemini-4-hydrogen",
        config=genai_types.GenerateContentConfig(labels={"team": "retail"}),
    )
    assert weak.before_model_callback(callback_context=None, llm_request=req_existing) is None
    assert req_existing.config.labels == {
        "team": "retail",
        "agent": "retail_returns_assistant",
        "env": "demo",
        "variant": "weak",
    }


def test_configure_enterprise_env_bridges_gcp_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_GENAI_USE_ENTERPRISE", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    monkeypatch.setenv("GCP_PROJECT_ID", "sandbox-401718")
    monkeypatch.setenv("GCP_REGION", "us-central1")

    _configure_enterprise_env()

    assert os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] == "True"
    assert os.environ["GOOGLE_CLOUD_PROJECT"] == "sandbox-401718"
    assert os.environ["GOOGLE_CLOUD_LOCATION"] == "us-central1"


# ---------------------------------------------------------------------------
# Eval assets integrity tests
# ---------------------------------------------------------------------------


def test_eval_assets_integrity() -> None:
    env_ctx = (REPO_ROOT / "eval" / "environment_context.txt").read_text(encoding="utf-8")
    for token in ("2026-12-08", "ORD-1001", "ORD-1002", "ORD-1003", "ORD-1004", "ORD-1005", "SKU-SHOE-11-WIDE"):
        assert token in env_ctx

    scenarios = json.loads((REPO_ROOT / "eval" / "scenarios.json").read_text(encoding="utf-8"))
    assert len(scenarios) == 12
    for row in scenarios:
        assert row["starting_prompt"].strip()
        assert row["conversation_plan"].strip()
        assert row["scenario_id"].strip()

    criteria = json.loads((REPO_ROOT / "eval" / "criteria.json").read_text(encoding="utf-8"))
    assert criteria["eval_region"] == "global"
    assert criteria["max_turn"] == 5

    eval_cfg = yaml.safe_load((REPO_ROOT / "tests" / "eval" / "eval_config.yaml").read_text(encoding="utf-8"))
    assert eval_cfg["metrics_to_run"] == [
        "multi_turn_task_success",
        "multi_turn_tool_use_quality",
    ]
    assert eval_cfg["thresholds"] == {
        "multi_turn_task_success": 0.80,
        "multi_turn_tool_use_quality": 0.85,
    }
