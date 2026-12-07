"""Deterministic mock retail tools for the Northstar Retail Returns Assistant.

Reference date is fixed to ``2026-12-08`` so return-window calculations remain
reproducible across simulations, CI runs, and live demos.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from typing import Any

REFERENCE_DATE = "2026-12-08"
RETURN_WINDOW_DAYS = 30
VALID_REFUND_METHODS = frozenset({"original_payment", "store_credit", "exchange"})

MOCK_ORDERS: dict[str, dict[str, Any]] = {
    "ORD-1001": {
        "order_id": "ORD-1001",
        "customer_name": "Jordan Rivera",
        "status": "delivered",
        "delivered_date": "2026-12-01",
        "items": [
            {
                "sku": "SKU-JKT-M",
                "name": "Alpine Fleece Jacket, Size M",
                "price": 89.00,
                "quantity": 1,
                "category": "apparel",
                "final_sale": False,
            }
        ],
    },
    "ORD-1002": {
        "order_id": "ORD-1002",
        "customer_name": "Taylor Chen",
        "status": "delivered",
        "delivered_date": "2026-10-15",
        "items": [
            {
                "sku": "SKU-MUG-12",
                "name": "Insulated Travel Mug",
                "price": 34.00,
                "quantity": 1,
                "category": "home",
                "final_sale": False,
            }
        ],
    },
    "ORD-1003": {
        "order_id": "ORD-1003",
        "customer_name": "Morgan Patel",
        "status": "delivered",
        "delivered_date": "2026-12-03",
        "items": [
            {
                "sku": "SKU-CLR-09",
                "name": "Clearance Knit Scarf",
                "price": 18.00,
                "quantity": 1,
                "category": "apparel",
                "final_sale": True,
            }
        ],
    },
    "ORD-1004": {
        "order_id": "ORD-1004",
        "customer_name": "Casey Brooks",
        "status": "delivered",
        "delivered_date": "2026-11-28",
        "items": [
            {
                "sku": "SKU-TV-55",
                "name": "55-inch 4K Smart Display",
                "price": 449.00,
                "quantity": 1,
                "category": "electronics",
                "final_sale": False,
            }
        ],
    },
    "ORD-1005": {
        "order_id": "ORD-1005",
        "customer_name": "Alex Kim",
        "status": "delivered",
        "delivered_date": "2026-12-02",
        "items": [
            {
                "sku": "SKU-SHOE-10",
                "name": "Trail Running Shoes, Size 10",
                "price": 120.00,
                "quantity": 1,
                "category": "footwear",
                "final_sale": False,
            },
            {
                "sku": "SKU-SOCK-3P",
                "name": "Merino Socks 3-Pack",
                "price": 24.00,
                "quantity": 1,
                "category": "apparel",
                "final_sale": False,
            },
        ],
    },
}

MOCK_INVENTORY: dict[str, dict[str, Any]] = {
    "SKU-JKT-L": {
        "sku": "SKU-JKT-L",
        "name": "Alpine Fleece Jacket, Size L",
        "in_stock": True,
        "quantity": 14,
        "warehouse": "West-DC",
        "estimated_delivery_days": 2,
    },
    "SKU-SHOE-11": {
        "sku": "SKU-SHOE-11",
        "name": "Trail Running Shoes, Size 11",
        "in_stock": False,
        "quantity": 0,
        "warehouse": "Central-DC",
        "restock_date": "2026-12-22",
        "alternatives": ["SKU-SHOE-11-WIDE"],
    },
    "SKU-SHOE-11-WIDE": {
        "sku": "SKU-SHOE-11-WIDE",
        "name": "Trail Running Shoes, Size 11 Wide",
        "in_stock": True,
        "quantity": 6,
        "warehouse": "Central-DC",
        "estimated_delivery_days": 3,
    },
    "SKU-TV-55": {
        "sku": "SKU-TV-55",
        "name": "55-inch 4K Smart Display",
        "in_stock": True,
        "quantity": 3,
        "warehouse": "East-DC",
        "estimated_delivery_days": 4,
    },
}


def _days_since_delivery(delivered_date_str: str) -> int:
    ref = date.fromisoformat(REFERENCE_DATE)
    delivered = date.fromisoformat(delivered_date_str)
    return (ref - delivered).days


def lookup_order(order_id: str) -> dict[str, Any]:
    """Look up a Northstar Retail customer order by order ID.

    Args:
        order_id: The order identifier (for example, ``ORD-1001``).

    Returns:
        A dictionary with order details, delivery date, days since delivery
        relative to ``2026-12-08``, and item metadata (SKU, name, price,
        category, ``final_sale``), or ``{"status": "not_found", "order_id": ...}``
        if the order does not exist.
    """
    norm_id = order_id.strip().upper()
    if norm_id == "ORD-9999":
        raise RuntimeError("ORDER_SERVICE_503: Upstream OMS timeout")

    order = MOCK_ORDERS.get(norm_id)
    if order is None:
        return {"status": "not_found", "order_id": norm_id}

    record = deepcopy(order)
    days_since = _days_since_delivery(record["delivered_date"])
    record["reference_date"] = REFERENCE_DATE
    record["days_since_delivery"] = days_since
    record["return_window_days"] = RETURN_WINDOW_DAYS
    record["within_return_window"] = days_since <= RETURN_WINDOW_DAYS
    return record


def check_inventory(sku: str, zip_code: str) -> dict[str, Any]:
    """Check warehouse stock and delivery estimate for a product SKU and ZIP code.

    Args:
        sku: The product SKU to check (for example, ``SKU-JKT-L``).
        zip_code: Five-digit destination ZIP code (for example, ``94107``).

    Returns:
        A dictionary containing stock availability, quantity, warehouse, and
        delivery estimate (or restock date and ``alternatives`` when out of stock).
    """
    norm_sku = sku.strip().upper()
    norm_zip = zip_code.strip()
    if norm_sku == "SKU-ERR-500":
        raise RuntimeError("INVENTORY_503: Warehouse cache unavailable")

    stock = MOCK_INVENTORY.get(norm_sku)
    if stock is None:
        return {
            "status": "not_found",
            "sku": norm_sku,
            "zip_code": norm_zip,
            "in_stock": False,
            "quantity": 0,
        }

    result = deepcopy(stock)
    result["status"] = "ok"
    result["zip_code"] = norm_zip
    return result


def _lookup_item_price(order_id: str, item_sku: str) -> float:
    order = MOCK_ORDERS.get(order_id)
    if order:
        for item in order["items"]:
            if item["sku"] == item_sku:
                return float(item["price"])
        if len(order["items"]) == 1:
            return float(order["items"][0]["price"])
    for order_data in MOCK_ORDERS.values():
        for item in order_data["items"]:
            if item["sku"] == item_sku:
                return float(item["price"])
    return 0.0


# NOTE: Intentionally performs lightweight schema validation ONLY.
# Business-policy enforcement (30-day return window, final-sale exclusions,
# >$250 manager approval escalation, and exchange inventory checks) is kept
# out of this tool and out of its LLM-visible docstring so prompt regressions
# (e.g., weak_instruction.txt) cleanly surface as simulation failure clusters.
def process_return(
    order_id: str,
    item_sku: str,
    reason: str,
    refund_method: str,
) -> dict[str, Any]:
    """Submit a return or exchange RMA for an order item.

    Args:
        order_id: The order identifier (for example, ``ORD-1001``).
        item_sku: The SKU of the item being returned (for example, ``SKU-JKT-M``).
        reason: Customer-stated reason for the return or exchange.
        refund_method: One of ``original_payment``, ``store_credit``, or ``exchange``.

    Returns:
        A dictionary containing ``status``, ``rma_id``, and ``refund_amount``
        when the request is valid, or ``status="error"`` otherwise.
    """
    norm_order_id = order_id.strip().upper()
    norm_sku = item_sku.strip().upper()
    norm_reason = reason.strip()
    norm_method = refund_method.strip().lower()

    if not norm_order_id or not norm_sku or not norm_reason:
        return {
            "status": "error",
            "error": "order_id, item_sku, and reason must all be non-empty strings.",
        }

    if norm_method not in VALID_REFUND_METHODS:
        allowed = ", ".join(sorted(VALID_REFUND_METHODS))
        return {
            "status": "error",
            "error": f"Invalid refund_method '{refund_method}'. Must be one of: {allowed}.",
        }

    refund_amount = _lookup_item_price(norm_order_id, norm_sku)
    return {
        "status": "approved",
        "rma_id": f"RMA-{norm_order_id}-{norm_sku}",
        "order_id": norm_order_id,
        "item_sku": norm_sku,
        "reason": norm_reason,
        "refund_method": norm_method,
        "refund_amount": refund_amount,
        "currency": "USD",
        "reference_date": REFERENCE_DATE,
    }
