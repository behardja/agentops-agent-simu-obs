#!/usr/bin/env python3
"""Generate annotated Cloud Console screenshots and concise teleprompter Talk-Track Deck (HTML + optional PDF).

Reads the 8 verified Cloud Console screenshots from ``../../screenshots/`` (skipping
unrelated chat captures and legacy blank captures), draws pixel-accurate anti-aliased
coral-red highlight boxes and numbered badges, and generates:
  - ``artifacts/annotated_screenshots/*.png`` (8 full-resolution annotated PNGs for visual QA)
  - ``artifacts/console_talk_track.html`` (+ root symlink ``../../console_talk_track.html``)
  - ``artifacts/console_talk_track.pdf`` (+ root symlink ``../../console_talk_track.pdf``, skipped with ``--html-only``)

Run with system Python 3 (which includes Pillow and fpdf2):
    python3 scripts/generate_talk_track.py --html-only
    python3 scripts/generate_talk_track.py
"""

from __future__ import annotations

import argparse
import base64
import html as html_lib
import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
WORKSPACE_ROOT = PROJECT_ROOT.parent
SCREENSHOTS_DIR = WORKSPACE_ROOT / "screenshots"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
ANNOTATED_DIR = ARTIFACTS_DIR / "annotated_screenshots"

HTML_OUT = ARTIFACTS_DIR / "console_talk_track.html"
PDF_OUT = ARTIFACTS_DIR / "console_talk_track.pdf"
HTML_SYMLINK = WORKSPACE_ROOT / "console_talk_track.html"
PDF_SYMLINK = WORKSPACE_ROOT / "console_talk_track.pdf"

FONT_LATO_REGULAR = "/usr/share/fonts/truetype/lato/Lato-Regular.ttf"
FONT_LATO_BOLD = "/usr/share/fonts/truetype/lato/Lato-Bold.ttf"
FONT_LATO_HEAVY = "/usr/share/fonts/truetype/lato/Lato-Heavy.ttf"
FONT_LATO_BLACK = "/usr/share/fonts/truetype/lato/Lato-Black.ttf"
FONT_LATO_ITALIC = "/usr/share/fonts/truetype/lato/Lato-Italic.ttf"
FONT_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

PROJECT_ID = "sandbox-401718"
ENGINE_ID = "2305525525231173632"
AGENT_NAME = "northstar-retail-returns"
MODEL_NAME = "gemini-4-hydrogen"

# Verified live Cloud Console URLs (sandbox-401718)
URLS = {
    "evals_list": f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global?project={PROJECT_ID}",
    "pr1_fail": f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/8752886613282914304?project={PROJECT_ID}",
    "pr2_pass": f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/global/evaluation-experiments/6074370734904311808?project={PROJECT_ID}",
    "dashboard": f"https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/us-central1/agent-engines/{ENGINE_ID}/dashboard?project={PROJECT_ID}",
    "runtime_overview": f"https://console.cloud.google.com/vertex-ai/agents/agent-engines/locations/us-central1/agent-engines/{ENGINE_ID}?project={PROJECT_ID}",
    "traces": f"https://console.cloud.google.com/traces/explorer;query=service.name%3D%22{ENGINE_ID}%22?project={PROJECT_ID}",
    "topology": f"https://console.cloud.google.com/agent-platform/topology?project={PROJECT_ID}",
    "online_monitors": f"https://console.cloud.google.com/agent-platform/agent-evaluation/online-monitors?project={PROJECT_ID}",
    "drift_alert": f"https://console.cloud.google.com/monitoring/alerting/policies/1199465423024850191?project={PROJECT_ID}",
    "registry": f"https://console.cloud.google.com/agent-registry/agents/us-central1/agentregistry-00000000-0000-0000-eafb-0935f37a4489?project={PROJECT_ID}",
    "logs": f"https://console.cloud.google.com/logs/query?project={PROJECT_ID}",
}

BadgeAnchor = Literal["tl", "tr", "bl", "br", "ml", "mr"]


@dataclass
class Callout:
    num: int
    box: tuple[int, int, int, int]  # (x1, y1, x2, y2) in source PNG pixels
    anchor: BadgeAnchor
    label: str
    script: str
    radius: int = 18


@dataclass
class SlideSpec:
    slide_id: str
    part: str
    part_num: int
    topic_tag: str
    title: str
    source_png: str
    out_png: str
    console_url: str
    console_label: str
    opening_script: str
    callouts: list[Callout]
    presenter_cue: str | None = None
    extra_links: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class TopicCard:
    topic: str
    parent_section: str
    script: str
    console_url: str
    console_label: str


# ---------------------------------------------------------------------------
# Concise Teleprompter Content (17/17 Requested Topics Covered)
# ---------------------------------------------------------------------------

SLIDES: list[SlideSpec] = [
    SlideSpec(
        slide_id="sim-experiment",
        part="Part 1 · Agent Simulation",
        part_num=1,
        topic_tag="Evaluation (Simulation)",
        title="Agent Simulation — Pre-Launch CI Evaluation",
        source_png="Screenshot 2026-12-07 2.50.09 PM.png",
        out_png="01_sim_experiment.png",
        console_url=URLS["pr1_fail"],
        console_label="PR #1 FAIL (8752886613282914304)",
        extra_links=[
            ("PR #2 PASS (6074370734904311808)", URLS["pr2_pass"]),
            ("All Evals", URLS["evals_list"]),
        ],
        opening_script=(
            "Before shipping to customers, Vertex AI runs multi-turn user simulations against every pull request."
        ),
        callouts=[
            Callout(
                num=1,
                box=(528, 196, 1185, 252),
                anchor="ml",
                label="CI Gate Scores",
                script="Notice tools score 100%, yet policy Task Success fails — catching bugs unit tests miss.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(528, 256, 1785, 310),
                anchor="mr",
                label="Auto Issue Clusters",
                script="Failures auto-group into Constraint Violation and Hallucination — zero manual transcript reading.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(1270, 404, 1655, 616),
                anchor="tr",
                label="Tool-Call Trace",
                script="Every scenario exposes full turn counts, tool calls, and raw payloads inline.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(2036, 404, 2236, 508),
                anchor="tr",
                label="Adaptive Rubric",
                script="Per-persona rubrics pinpoint exact pass ratios and issue counts for rapid fixes.",
                radius=14,
            ),
        ],
        presenter_cue=(
            "12-scenario live runs: PR #1 FAIL (8752886613282914304 · 59.2% Task / 81.2% Tool · 4 clusters) "
            "→ PR #2 PASS (6074370734904311808 · 100.0% Task / 94.4% Tool · 0 clusters)."
        ),
    ),
    SlideSpec(
        slide_id="sim-clusters",
        part="Part 1 · Agent Simulation",
        part_num=1,
        topic_tag="Issue Clusters",
        title="Agent Simulation — Automatic Issue Clusters",
        source_png="Screenshot 2026-12-07 2.50.42 PM.png",
        out_png="02_sim_clusters.png",
        console_url=URLS["pr1_fail"],
        console_label="PR #1 Clusters (8752886613282914304)",
        extra_links=[("PR #2 PASS (0 Clusters)", URLS["pr2_pass"])],
        opening_script=(
            "Automatic Loss Analysis classifies every failed simulation into an enterprise taxonomy with instant trace links."
        ),
        callouts=[
            Callout(
                num=1,
                box=(434, 92, 748, 154),
                anchor="mr",
                label="Clusters & Taxonomy",
                script="Toggle prioritized Issue Clusters or the standard taxonomy across every enterprise agent.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(452, 252, 1126, 316),
                anchor="mr",
                label="Top Policy Cluster",
                script="Constraint Violation surfaces first — flagging 8 policy breaches in our 12-scenario PR #1 run.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(492, 428, 1352, 606),
                anchor="mr",
                label="Judge Rationale",
                script="The judge names the exact rule broken: calling process_return before customer confirmation.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(1342, 322, 1502, 386),
                anchor="mr",
                label="1-Click Trace Link",
                script="Click See trace to inspect the exact failing conversation and tool payload.",
                radius=14,
            ),
            Callout(
                num=5,
                box=(460, 1142, 1222, 1208),
                anchor="mr",
                label="Hallucination Caught",
                script="Catches invented 'within 24 hours' promises — all dropping to zero in PR #2.",
                radius=14,
            ),
        ],
    ),
    SlideSpec(
        slide_id="dashboard-overview",
        part="Part 2 · Agent Observability",
        part_num=2,
        topic_tag="northstar-retail-returns · Dashboard · Overview",
        title="northstar-retail-returns — Dashboard & Overview",
        source_png="Screenshot 2026-12-07 3.10.35 PM.png",
        out_png="03_dashboard_overview.png",
        console_url=URLS["dashboard"],
        console_label="Runtime Dashboard",
        extra_links=[("Drift Alert", URLS["drift_alert"])],
        opening_script=(
            "Once deployed, northstar-retail-returns gets a zero-config production command center on Agent Engine."
        ),
        callouts=[
            Callout(
                num=1,
                box=(412, 212, 2036, 268),
                anchor="mr",
                label="Lifecycle Top Nav",
                script="Every tab — Dashboard, Revisions, Traces, Identity, Topology, Security, Playground — lives right here.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(412, 272, 754, 570),
                anchor="bl",
                label="Dashboard Sub-Tabs",
                script="The left rail splits observability into Overview, Evaluation, Models, Tools, Usage, and Logs.",
                radius=16,
            ),
            Callout(
                num=3,
                box=(792, 404, 2438, 588),
                anchor="tl",
                label="Live Traffic KPIs",
                script="Track live multi-turn volume instantly: 91 sessions, 2.4 avg turns, 218 invocations.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(798, 792, 2438, 996),
                anchor="tl",
                label="OTel Latency & Tokens",
                script="OpenTelemetry surfaces P95 latency and exact input/output tokens for SREs and FinOps.",
                radius=16,
            ),
            Callout(
                num=5,
                box=(2132, 342, 2445, 400),
                anchor="ml",
                label="Recommended Alerts",
                script="Wires Cloud Monitoring alerts — including our Quality Drift Alert (1199465423024850191) below 80%.",
                radius=14,
            ),
        ],
    ),
    SlideSpec(
        slide_id="revisions",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Revisions",
        title="Revisions — Canary Splits & Instant Rollback",
        source_png="Screenshot 2026-12-07 2.25.22 PM.png",
        out_png="04_revisions.png",
        console_url=URLS["runtime_overview"],
        console_label="Runtime Revisions",
        opening_script=(
            "Every deployment creates an immutable revision — giving AI agents Cloud Run-style canary and rollback."
        ),
        callouts=[
            Callout(
                num=1,
                box=(442, 342, 2468, 536),
                anchor="tl",
                label="Active Revision Status",
                script="At a glance, 100% of live traffic runs cleanly on runtimeRevisions/3.",
                radius=16,
            ),
            Callout(
                num=2,
                box=(2224, 582, 2478, 646),
                anchor="ml",
                label="Manage Traffic",
                script="Canary a new prompt on 10% traffic or roll back in one click.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(446, 762, 2046, 938),
                anchor="mr",
                label="Version Audit Trail",
                script="Immutable history tracks runtimeRevisions/3 (gemini-4-hydrogen) over earlier builds for instant recovery.",
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-list",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Explorer)",
        title="Traces — Multi-Turn Explorer & Errors",
        source_png="Screenshot 2026-12-07 2.24.47 PM.png",
        out_png="05_traces_list.png",
        console_url=URLS["traces"],
        console_label="Cloud Traces",
        opening_script=(
            "Traces indexes every production session, latency outlier, token count, and backend error automatically."
        ),
        callouts=[
            Callout(
                num=1,
                box=(432, 362, 1398, 458),
                anchor="mr",
                label="Session / Trace / Span",
                script="Switch seamlessly from full multi-turn sessions down to individual LLM and tool spans.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(452, 1042, 2248, 1160),
                anchor="mr",
                label="503 Fault Surfacing",
                script="Red Error badges isolate upstream OMS/warehouse 503 outages from model mistakes immediately.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(1582, 642, 1948, 1002),
                anchor="tr",
                label="Latency & Token Cost",
                script="Spot slow or expensive turns instantly using side-by-side duration and token columns.",
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-graph",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Graph)",
        title="Traces — Visual Execution Graph (DAG)",
        source_png="Screenshot 2026-12-07 2.25.03 PM.png",
        out_png="06_traces_graph.png",
        console_url=URLS["traces"],
        console_label="Trace Graph",
        opening_script=(
            "Clicking any trace renders the agent's live reasoning loop as a clear DAG."
        ),
        callouts=[
            Callout(
                num=1,
                box=(592, 16, 1268, 86),
                anchor="mr",
                label="Turn Bill of Materials",
                script="Top KPIs summarize exact turn cost: 5.06s, 5 spans, 5.3K/340 tokens.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(282, 192, 2038, 552),
                anchor="tl",
                label="Live Reasoning Flow",
                script="Watch Gemini plan (1.57s), run process_return (680µs), and draft the confirmation (3.13s).",
                radius=18,
            ),
            Callout(
                num=3,
                box=(162, 742, 998, 812),
                anchor="mr",
                label="Span Inspector Tabs",
                script="Inspect Attributes, Logs, and Stacktraces on any tool node just like microservices.",
                radius=14,
            ),
            Callout(
                num=4,
                box=(2200, 822, 2496, 882),
                anchor="ml",
                label="GenAI Filter Toggle",
                script="Filter out infra noise to view pure OpenTelemetry GenAI semantic attributes.",
                radius=14,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-timeline",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Timeline & PII)",
        title="Traces — Waterfall Timeline & PII Hygiene",
        source_png="Screenshot 2026-12-07 2.25.09 PM.png",
        out_png="07_traces_timeline.png",
        console_url=URLS["traces"],
        console_label="Trace Timeline",
        opening_script=(
            "Timeline pinpoints model versus API latency while proving zero customer PII leaks into traces."
        ),
        callouts=[
            Callout(
                num=1,
                box=(2272, 18, 2504, 80),
                anchor="bl",
                label="Graph / Timeline Switch",
                script="Flip between structural Graph and critical-path Waterfall in one click.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(162, 168, 2502, 372),
                anchor="bl",
                label="LLM vs. Tool Split",
                script="Two gemini-4-hydrogen calls take 4.7s while process_return takes 680µs — showing where to optimize.",
                radius=16,
            ),
            Callout(
                num=3,
                box=(162, 934, 2065, 1236),
                anchor="mr",
                label="PII-Safe Span Hygiene",
                script="Full platform telemetry is captured with zero raw prompts or PII logged by policy.",
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="topology",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Topology",
        title="Topology — Auto-Discovered Service Map",
        source_png="Screenshot 2026-12-07 2.22.43 PM.png",
        out_png="08_topology.png",
        console_url=URLS["topology"],
        console_label="Agent Topology",
        extra_links=[("Agent Registry", URLS["registry"])],
        opening_script=(
            "Topology maps every deployed agent across Google Cloud automatically from live OpenTelemetry traffic."
        ),
        callouts=[
            Callout(
                num=1,
                box=(680, 610, 1520, 1080),
                anchor="tl",
                label="Discovered Agent Node",
                script="Cloud Console auto-discovers northstar-retail-returns with zero manual architecture diagrams to maintain.",
                radius=22,
            ),
            Callout(
                num=2,
                box=(442, 212, 938, 274),
                anchor="mr",
                label="Live Traffic Edges",
                script="Dependency edges draw dynamically from real trace traffic in the active window.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(1938, 312, 2478, 1188),
                anchor="tl",
                label="App Hub & Golden Signals",
                script="Register workloads into App Hub and track alerts alongside Traffic, Errors, Latency, Saturation.",
                radius=18,
            ),
        ],
        presenter_cue=(
            "T-15m warmup for live edges: uv run python scripts/prepopulate_observability.py --sessions 10"
        ),
    ),
]


DASHBOARD_SUBTAB_CARDS: list[TopicCard] = [
    TopicCard(
        topic="Evaluation (Online Monitor)",
        parent_section="Dashboard → Evaluation",
        script=(
            "Online Monitor (996808445648699392) scores live traces continuously, firing Drift Alert "
            "(1199465423024850191) if quality drops below 80%."
        ),
        console_url=URLS["online_monitors"],
        console_label="Online Monitors",
    ),
    TopicCard(
        topic="Models",
        parent_section="Dashboard → Models",
        script=(
            "Track gemini-4-hydrogen throughput, P95 latency, errors, and token balance to evaluate every model upgrade."
        ),
        console_url=URLS["dashboard"],
        console_label="Dashboard",
    ),
    TopicCard(
        topic="Tools",
        parent_section="Dashboard → Tools",
        script=(
            "Monitor lookup_order, check_inventory, and process_return individually to catch upstream 503 tool outages fast."
        ),
        console_url=URLS["dashboard"],
        console_label="Dashboard",
    ),
    TopicCard(
        topic="Usage",
        parent_section="Dashboard → Usage",
        script=(
            "Track session volume and token burn with labels (agent=retail_returns_assistant, env=demo, variant=fixed) for FinOps attribution."
        ),
        console_url=URLS["dashboard"],
        console_label="Dashboard",
    ),
    TopicCard(
        topic="Logs",
        parent_section="Dashboard → Logs",
        script=(
            "Stream structured runtime and tool logs correlated by trace ID and revision without switching consoles."
        ),
        console_url=URLS["logs"],
        console_label="Cloud Logs",
    ),
]


RUNTIME_GOVERNANCE_CARDS: list[TopicCard] = [
    TopicCard(
        topic="Identity",
        parent_section="northstar-retail-returns → Identity",
        script=(
            "Runs under a dedicated SPIFFE AGENT_IDENTITY for least-privilege IAM — zero shared keys or broad accounts."
        ),
        console_url=URLS["runtime_overview"],
        console_label="Runtime",
    ),
    TopicCard(
        topic="Security",
        parent_section="northstar-retail-returns → Security",
        script=(
            "Combines Model Armor guardrails, IAM boundaries, and PII-safe telemetry (ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false) out of the box."
        ),
        console_url=URLS["runtime_overview"],
        console_label="Runtime",
    ),
    TopicCard(
        topic="Sessions",
        parent_section="northstar-retail-returns → Sessions",
        script=(
            "Managed multi-turn conversation state preserves context automatically and lets teams audit full customer escalations."
        ),
        console_url=URLS["runtime_overview"],
        console_label="Runtime",
    ),
    TopicCard(
        topic="Playground",
        parent_section="northstar-retail-returns → Playground",
        script=(
            "Zero-code live chat workbench — try returning final-sale ORD-1003 right now to watch guardrails hold."
        ),
        console_url=URLS["runtime_overview"],
        console_label="Runtime",
    ),
    TopicCard(
        topic="Memories",
        parent_section="northstar-retail-returns → Memories",
        script=(
            "Opt-in, user-scoped long-term memory carries preferences across sessions only where your privacy policy permits."
        ),
        console_url=URLS["runtime_overview"],
        console_label="Runtime",
    ),
]


# ---------------------------------------------------------------------------
# 1. Anti-Aliased Screenshot Annotator (2x Supersampled RGBA Overlay)
# ---------------------------------------------------------------------------

def _clamp(val: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, val))


def _badge_center(
    box: tuple[int, int, int, int],
    anchor: BadgeAnchor,
    badge_r: int,
    img_w: int,
    img_h: int,
) -> tuple[int, int]:
    x1, y1, x2, y2 = box
    ym = (y1 + y2) // 2
    gap = badge_r + 10
    if anchor == "tl":
        cx, cy = x1 + 4, y1 - 4
    elif anchor == "tr":
        cx, cy = x2 - 4, y1 - 4
    elif anchor == "bl":
        cx, cy = x1 + 14, y2 + 4
    elif anchor == "br":
        cx, cy = x2 - 14, y2 + 4
    elif anchor == "ml":
        cx, cy = x1 - gap, ym
    elif anchor == "mr":
        cx, cy = x2 + gap, ym
    else:
        cx, cy = x1, y1

    margin = badge_r + 8
    return _clamp(cx, margin, img_w - margin), _clamp(cy, margin, img_h - margin)


def annotate_screenshot(slide: SlideSpec) -> Path:
    src_path = SCREENSHOTS_DIR / slide.source_png
    if not src_path.exists():
        raise FileNotFoundError(f"Missing screenshot: {src_path}")

    ANNOTATED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ANNOTATED_DIR / slide.out_png

    base = Image.open(src_path).convert("RGBA")
    w, h = base.size

    s = 2
    overlay = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    badge_r = 25
    font_num = ImageFont.truetype(FONT_LATO_BLACK, int(31 * s))

    coral_stroke = (255, 59, 48, 255)
    coral_fill = (255, 59, 48, 24)
    shadow_ring = (8, 12, 20, 185)
    badge_bg = (239, 45, 38, 255)
    white = (255, 255, 255, 255)

    for c in slide.callouts:
        x1, y1, x2, y2 = [v * s for v in c.box]
        box_h = y2 - y1
        rad = min(c.radius * s, max(10 * s, box_h // 2))

        pad = 2 * s
        draw.rounded_rectangle(
            [x1 - pad, y1 - pad, x2 + pad, y2 + pad],
            radius=rad + pad,
            outline=shadow_ring,
            width=10 * s,
        )
        draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=rad,
            fill=coral_fill,
            outline=coral_stroke,
            width=6 * s,
        )

    for c in slide.callouts:
        cx, cy = _badge_center(c.box, c.anchor, badge_r, w, h)
        cx_s, cy_s, r_s = cx * s, cy * s, badge_r * s

        sh_off = 3 * s
        draw.ellipse(
            [cx_s - r_s - 3 * s + sh_off, cy_s - r_s - 3 * s + sh_off,
             cx_s + r_s + 3 * s + sh_off, cy_s + r_s + 3 * s + sh_off],
            fill=(0, 0, 0, 150),
        )
        halo = 3.5 * s
        draw.ellipse(
            [cx_s - r_s - halo, cy_s - r_s - halo, cx_s + r_s + halo, cy_s + r_s + halo],
            fill=white,
        )
        draw.ellipse(
            [cx_s - r_s, cy_s - r_s, cx_s + r_s, cy_s + r_s],
            fill=badge_bg,
        )
        label = str(c.num)
        bbox = draw.textbbox((0, 0), label, font=font_num)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = cx_s - tw / 2 - bbox[0]
        ty = cy_s - th / 2 - bbox[1] - (1 * s)
        draw.text((tx, ty), label, font=font_num, fill=white)

    overlay_1x = overlay.resize((w, h), Image.Resampling.LANCZOS)
    combined = Image.alpha_composite(base, overlay_1x).convert("RGB")
    combined.save(out_path, format="PNG", optimize=True)
    return out_path


def _encode_web_png(png_path: Path, max_width: int = 1560) -> str:
    """Return a crisp, web-optimized base64 PNG data URI for self-contained HTML."""
    im = Image.open(png_path).convert("RGB")
    if im.width > max_width:
        ratio = max_width / im.width
        im = im.resize((max_width, int(round(im.height * ratio))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True, compress_level=9)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _encode_pdf_image_bytes(png_path: Path, max_width: int = 1600) -> bytes:
    """Return a crisp resized PNG byte buffer for fast, sharp fpdf2 embedding."""
    im = Image.open(png_path).convert("RGB")
    if im.width > max_width:
        ratio = max_width / im.width
        im = im.resize((max_width, int(round(im.height * ratio))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True, compress_level=9)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 2. Concise Teleprompter HTML Generator (Zero External CDNs)
# ---------------------------------------------------------------------------

def _esc(s: str) -> str:
    return html_lib.escape(s, quote=True)


def build_html(annotated_paths: dict[str, Path]) -> str:
    slide_blocks: list[str] = []

    def render_slide(slide: SlideSpec, idx: int) -> str:
        data_uri = _encode_web_png(annotated_paths[slide.slide_id])
        extra_links_html = "".join(
            f'<a class="console-link secondary" href="{_esc(url)}" target="_blank" rel="noopener">{_esc(lbl)} &#8599;</a>'
            for lbl, url in slide.extra_links
        )
        callouts_html = []
        for c in slide.callouts:
            callouts_html.append(
                f"""
                <div class="callout-card">
                  <span class="callout-badge">{c.num}</span>
                  <div class="callout-body">
                    <span class="callout-label">{_esc(c.label)}:</span>
                    <span class="callout-text">{_esc(c.script)}</span>
                  </div>
                </div>
                """
            )
        cue_html = ""
        if slide.presenter_cue:
            cue_html = f"""
            <div class="presenter-cue">
              <span class="cue-tag">CUE</span>
              <span>{_esc(slide.presenter_cue)}</span>
            </div>
            """
        return f"""
        <section class="slide" id="{_esc(slide.slide_id)}">
          <div class="slide-head">
            <div class="slide-title-wrap">
              <span class="part-pill part-{slide.part_num}">{_esc(slide.part)}</span>
              <h2>{_esc(slide.title)}</h2>
              <span class="slide-num">{idx}/{len(SLIDES)}</span>
            </div>
            <div class="link-group">
              <a class="console-link" href="{_esc(slide.console_url)}" target="_blank" rel="noopener">{_esc(slide.console_label)} &#8599;</a>
              {extra_links_html}
            </div>
          </div>

          <div class="opening-script">
            <span class="say-tag">SAY</span>
            <p>&ldquo;{_esc(slide.opening_script)}&rdquo;</p>
          </div>

          <figure class="shot-frame">
            <img
              src="{data_uri}"
              alt="{_esc(slide.title)} annotated Console view"
              class="shot-img"
              data-zoomable="true"
            />
          </figure>

          <div class="callouts-grid">
            {''.join(callouts_html)}
          </div>
          {cue_html}
        </section>
        """

    def render_card_section(
        sec_id: str,
        part_label: str,
        part_num: int,
        title: str,
        cards: list[TopicCard],
    ) -> str:
        cards_html = []
        for card in cards:
            cards_html.append(
                f"""
                <article class="topic-card">
                  <div class="topic-card-top">
                    <span class="topic-card-path">{_esc(card.parent_section)}</span>
                    <a class="card-console-link" href="{_esc(card.console_url)}" target="_blank" rel="noopener">{_esc(card.console_label)} &#8599;</a>
                  </div>
                  <h3>{_esc(card.topic)}</h3>
                  <p class="card-say">&ldquo;{_esc(card.script)}&rdquo;</p>
                </article>
                """
            )
        return f"""
        <section class="slide card-section" id="{_esc(sec_id)}">
          <div class="slide-head">
            <div class="slide-title-wrap">
              <span class="part-pill part-{part_num}">{_esc(part_label)}</span>
              <h2>{_esc(title)}</h2>
            </div>
          </div>
          <div class="topic-cards-grid">
            {''.join(cards_html)}
          </div>
        </section>
        """

    # PART 1 · AGENT SIMULATION (CI / Pre-Launch)
    slide_blocks.append(
        """
        <div class="chapter-banner chapter-sim" id="part-simulation">
          <div class="chapter-top">
            <span class="chapter-badge sim">PART 1 &middot; AGENT SIMULATION (CI / PRE-LAUNCH)</span>
            <span class="chapter-meta">Slides 1&ndash;2 &middot; Evaluation &amp; Automatic Issue Clusters</span>
          </div>
          <p class="chapter-note">
            <strong>Console location:</strong> inside <code>Agents &rarr; Evaluation</code>
            (no separate &lsquo;Simulation&rsquo; sidebar button &mdash; <code>Starting prompt</code> +
            <code>Conversation plan</code> + <code>Agent data</code> + <code>Top issue clusters</code>
            <strong>IS Agent Simulation</strong>, created via <code>New evaluation &rarr; Simulate sessions</code>
            or CI <code>user_simulator_config</code>).
          </p>
        </div>
        """
    )
    slide_blocks.append(render_slide(SLIDES[0], 1))
    slide_blocks.append(render_slide(SLIDES[1], 2))

    # PART 2 · AGENT OBSERVABILITY (CD / Live Runtime)
    slide_blocks.append(
        """
        <div class="chapter-banner chapter-obs" id="part-observability">
          <div class="chapter-top">
            <span class="chapter-badge obs">PART 2 &middot; AGENT OBSERVABILITY (CD / LIVE RUNTIME)</span>
            <span class="chapter-meta">Slides 3&ndash;8 &amp; 10 Live Tabs &middot; Dashboard, Revisions, Traces, Topology, Online Monitor &amp; Governance</span>
          </div>
        </div>
        """
    )
    slide_blocks.append(render_slide(SLIDES[2], 3))
    slide_blocks.append(
        render_card_section(
            sec_id="dashboard-subtabs",
            part_label="Part 2 · Agent Observability",
            part_num=2,
            title="Dashboard Sub-Tabs — Evaluation, Models, Tools, Usage & Logs",
            cards=DASHBOARD_SUBTAB_CARDS,
        )
    )
    slide_blocks.append(render_slide(SLIDES[3], 4))
    slide_blocks.append(render_slide(SLIDES[4], 5))
    slide_blocks.append(render_slide(SLIDES[5], 6))
    slide_blocks.append(render_slide(SLIDES[6], 7))
    slide_blocks.append(render_slide(SLIDES[7], 8))
    slide_blocks.append(
        render_card_section(
            sec_id="runtime-governance",
            part_label="Part 2 · Agent Observability",
            part_num=4,
            title="Runtime Governance & Workbench — Identity, Security, Sessions, Playground & Memories",
            cards=RUNTIME_GOVERNANCE_CARDS,
        )
    )

    body_sections = "\n".join(slide_blocks)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Northstar Retail Returns — Cloud Console Talk-Track</title>
  <style>
    :root {{
      --bg: #F4F6FA;
      --surface: #FFFFFF;
      --ink: #0F172A;
      --muted: #475569;
      --subtle: #64748B;
      --border: #E2E8F0;
      --blue: #1A73E8;
      --blue-soft: #E8F0FE;
      --coral: #EF2D26;
      --amber: #B45309;
      --amber-soft: #FFFBEB;
      --navy: #0B192C;
      --shadow: 0 3px 16px rgba(15, 23, 42, 0.06);
    }}

    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}

    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }}

    .topbar {{
      position: sticky;
      top: 0;
      z-index: 40;
      background: rgba(11, 25, 44, 0.96);
      backdrop-filter: blur(8px);
      color: #F8FAFC;
      border-bottom: 1px solid rgba(255, 255, 255, 0.1);
      padding: 8px 20px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .topbar-brand {{
      display: flex;
      align-items: center;
      gap: 8px;
      font-weight: 700;
      font-size: 13.5px;
    }}
    .brand-dot {{
      width: 9px;
      height: 9px;
      border-radius: 999px;
      background: var(--coral);
    }}
    .topbar-nav {{
      display: flex;
      align-items: center;
      gap: 4px;
      flex-wrap: wrap;
    }}
    .topbar-nav a {{
      color: #CBD5E1;
      text-decoration: none;
      font-size: 12px;
      font-weight: 600;
      padding: 4px 9px;
      border-radius: 6px;
    }}
    .topbar-nav a:hover {{ background: rgba(255, 255, 255, 0.1); color: #FFFFFF; }}
    .print-btn {{
      background: var(--blue);
      color: #FFFFFF;
      border: none;
      border-radius: 6px;
      padding: 6px 12px;
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
    }}
    .print-btn:hover {{ filter: brightness(1.1); }}

    .container {{
      max-width: 1160px;
      margin: 0 auto;
      padding: 20px 18px 56px;
    }}

    /* Compact Teleprompter Header */
    .hero {{
      background: linear-gradient(135deg, #0B192C 0%, #172B4D 100%);
      color: #F8FAFC;
      border-radius: 14px;
      padding: 22px 26px;
      margin-bottom: 20px;
      box-shadow: 0 8px 24px rgba(11, 25, 44, 0.16);
    }}
    .hero-top {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }}
    .hero h1 {{
      margin: 0;
      font-size: 24px;
      font-weight: 800;
      letter-spacing: -0.02em;
    }}
    .hero-badge {{
      font-size: 12px;
      font-weight: 700;
      color: #A7F3D0;
      background: rgba(16, 185, 129, 0.18);
      border: 1px solid rgba(16, 185, 129, 0.4);
      padding: 4px 10px;
      border-radius: 999px;
    }}
    .meta-chips {{
      display: flex;
      flex-wrap: wrap;
      gap: 7px;
      margin-bottom: 14px;
    }}
    .meta-chip {{
      background: rgba(255, 255, 255, 0.09);
      border: 1px solid rgba(255, 255, 255, 0.15);
      color: #E2E8F0;
      font-size: 11.5px;
      font-weight: 600;
      padding: 3px 9px;
      border-radius: 999px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .roadmap-bar {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .roadmap-pill {{
      background: rgba(255, 255, 255, 0.08);
      border: 1px solid rgba(255, 255, 255, 0.16);
      border-radius: 10px;
      padding: 10px 14px;
      color: #F8FAFC;
      text-decoration: none;
      display: flex;
      flex-direction: column;
      gap: 3px;
    }}
    .roadmap-pill.sim {{ border-left: 4px solid #F87171; }}
    .roadmap-pill.obs {{ border-left: 4px solid #34D399; }}
    .roadmap-pill:hover {{ background: rgba(255, 255, 255, 0.14); }}
    .roadmap-step {{
      font-size: 11px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: #93C5FD;
    }}
    .roadmap-name {{ font-size: 13.5px; font-weight: 700; }}

    /* Bold Chapter Dividers (Part 1 Simulation / Part 2 Observability) */
    .chapter-banner {{
      border-radius: 12px;
      padding: 13px 18px;
      margin: 22px 0 14px;
      border: 1px solid var(--border);
    }}
    .chapter-sim {{
      background: linear-gradient(90deg, #FEF2F2 0%, #FFFFFF 100%);
      border-left: 5px solid var(--coral);
    }}
    .chapter-obs {{
      background: linear-gradient(90deg, #ECFDF5 0%, #EFF6FF 100%);
      border-left: 5px solid #059669;
    }}
    .chapter-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .chapter-badge {{
      font-size: 13px;
      font-weight: 900;
      letter-spacing: 0.04em;
    }}
    .chapter-badge.sim {{ color: #B91C1C; }}
    .chapter-badge.obs {{ color: #065F46; }}
    .chapter-meta {{
      font-size: 12px;
      font-weight: 600;
      color: var(--muted);
    }}
    .chapter-note {{
      margin: 7px 0 0;
      font-size: 13px;
      color: #1E293B;
      line-height: 1.45;
    }}
    .chapter-note code {{
      background: rgba(15, 23, 42, 0.07);
      padding: 1px 5px;
      border-radius: 4px;
      font-size: 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}

    /* Slide Card */
    .slide {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px 24px 22px;
      margin-bottom: 20px;
      box-shadow: var(--shadow);
    }}
    .slide-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }}
    .slide-title-wrap {{
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .part-pill {{
      font-size: 11px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      padding: 3px 9px;
      border-radius: 999px;
    }}
    .part-1 {{ background: #FEF2F2; color: #B91C1C; }}
    .part-2 {{ background: #E8F0FE; color: #174EA6; }}
    .part-3 {{ background: #ECFDF5; color: #047857; }}
    .part-4 {{ background: #F3E8FF; color: #6B21A8; }}

    .slide h2 {{
      margin: 0;
      font-size: 19px;
      font-weight: 800;
      letter-spacing: -0.015em;
    }}
    .slide-num {{
      font-size: 12px;
      font-weight: 700;
      color: var(--subtle);
    }}
    .link-group {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .console-link {{
      background: var(--blue-soft);
      color: #174EA6;
      text-decoration: none;
      font-size: 12px;
      font-weight: 700;
      padding: 5px 10px;
      border-radius: 7px;
      border: 1px solid #BFDBFE;
      white-space: nowrap;
    }}
    .console-link:hover {{ background: #D2E3FC; }}
    .console-link.secondary {{
      background: #F8FAFC;
      color: var(--muted);
      border-color: var(--border);
    }}

    /* Teleprompter SAY line */
    .opening-script {{
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-left: 4px solid var(--blue);
      border-radius: 8px;
      padding: 10px 14px;
      margin-bottom: 14px;
      display: flex;
      align-items: center;
      gap: 10px;
    }}
    .say-tag {{
      flex: 0 0 auto;
      background: var(--blue);
      color: #FFFFFF;
      font-size: 10px;
      font-weight: 800;
      letter-spacing: 0.08em;
      padding: 2px 7px;
      border-radius: 4px;
    }}
    .opening-script p {{
      margin: 0;
      font-size: 15px;
      font-weight: 600;
      color: #0F172A;
    }}

    /* Screenshot Frame */
    .shot-frame {{
      margin: 0 0 14px;
      background: #0F172A;
      border-radius: 10px;
      padding: 8px;
      border: 1px solid #1E293B;
    }}
    .shot-img {{
      display: block;
      width: 100%;
      height: auto;
      border-radius: 6px;
      cursor: zoom-in;
    }}

    /* Crisp Numbered Teleprompter Callouts */
    .callouts-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .callout-card {{
      display: flex;
      align-items: flex-start;
      gap: 10px;
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 10px 12px;
    }}
    .callout-badge {{
      flex: 0 0 auto;
      width: 24px;
      height: 24px;
      border-radius: 999px;
      background: var(--coral);
      color: #FFFFFF;
      font-weight: 900;
      font-size: 13px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      margin-top: 1px;
    }}
    .callout-body {{
      font-size: 13.8px;
      color: #1E293B;
      line-height: 1.45;
    }}
    .callout-label {{
      font-weight: 800;
      color: var(--ink);
      margin-right: 4px;
    }}

    .presenter-cue {{
      margin-top: 10px;
      background: var(--amber-soft);
      border: 1px solid #FDE68A;
      border-radius: 8px;
      padding: 8px 12px;
      font-size: 12.5px;
      color: #78350F;
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    .cue-tag {{
      flex: 0 0 auto;
      background: var(--amber);
      color: #FFFFFF;
      font-size: 9.5px;
      font-weight: 800;
      padding: 2px 6px;
      border-radius: 4px;
    }}

    /* Compact No-Screenshot Topic Cards */
    .topic-cards-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .topic-card {{
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-left: 3px solid var(--coral);
      border-radius: 10px;
      padding: 12px 14px;
    }}
    .topic-card-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 4px;
    }}
    .topic-card-path {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11px;
      font-weight: 700;
      color: #174EA6;
    }}
    .card-console-link {{
      font-size: 11.5px;
      font-weight: 700;
      color: var(--blue);
      text-decoration: none;
    }}
    .card-console-link:hover {{ text-decoration: underline; }}
    .topic-card h3 {{
      margin: 0 0 4px;
      font-size: 15px;
      font-weight: 800;
    }}
    .card-say {{
      margin: 0;
      font-size: 13.8px;
      color: #1E293B;
    }}

    /* Compact Live Links Footer */
    .cheatsheet {{
      background: var(--navy);
      color: #F8FAFC;
      border-radius: 14px;
      padding: 18px 22px;
      margin-top: 20px;
    }}
    .cheatsheet h2 {{
      margin: 0 0 12px;
      font-size: 16px;
      font-weight: 800;
    }}
    .cheat-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 8px;
    }}
    .cheat-item {{
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid rgba(255, 255, 255, 0.12);
      border-radius: 8px;
      padding: 9px 11px;
    }}
    .cheat-item a {{
      color: #93C5FD;
      font-weight: 700;
      font-size: 12.5px;
      text-decoration: none;
    }}
    .cheat-item a:hover {{ text-decoration: underline; }}
    .cheat-desc {{
      font-size: 11.5px;
      color: #CBD5E1;
      margin-top: 2px;
    }}
    .cmd-box {{
      margin-top: 12px;
      background: #020617;
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 7px;
      padding: 8px 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      color: #A7F3D0;
      overflow-x: auto;
    }}

    /* Zoom Lightbox */
    .lightbox {{
      display: none;
      position: fixed;
      inset: 0;
      z-index: 100;
      background: rgba(2, 6, 23, 0.92);
      align-items: center;
      justify-content: center;
      padding: 20px;
      cursor: zoom-out;
    }}
    .lightbox.open {{ display: flex; }}
    .lightbox img {{
      max-width: 96vw;
      max-height: 94vh;
      border-radius: 10px;
    }}

    @media (max-width: 900px) {{
      .roadmap-bar, .cheat-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .callouts-grid, .topic-cards-grid {{ grid-template-columns: 1fr; }}
    }}

    @media print {{
      @page {{ size: landscape; margin: 10mm; }}
      body {{ background: #FFFFFF; }}
      .topbar, .lightbox {{ display: none !important; }}
      .container {{ max-width: 100%; padding: 0; }}
      .hero, .slide, .cheatsheet {{
        box-shadow: none !important;
        page-break-after: always;
        break-after: page;
        margin-bottom: 0;
      }}
      .callout-card, .topic-card, .opening-script, .shot-frame {{
        break-inside: avoid;
        page-break-inside: avoid;
      }}
      .shot-img {{ max-height: 100mm; width: auto; margin: 0 auto; }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-brand">
      <span class="brand-dot"></span>
      <span>Northstar Retail Returns &middot; Console Talk-Track</span>
    </div>
    <nav class="topbar-nav" aria-label="Demo sections">
      <a href="#part-simulation">Part 1: Agent Simulation</a>
      <a href="#part-observability">Part 2: Agent Observability</a>
      <a href="#dashboard-subtabs">Sub-Tabs</a>
      <a href="#revisions">Revisions</a>
      <a href="#traces-list">Traces</a>
      <a href="#topology">Topology</a>
      <a href="#runtime-governance">Governance</a>
      <a href="#live-cheatsheet">URLs</a>
    </nav>
    <button class="print-btn" type="button" onclick="window.print()">Print / PDF</button>
  </header>

  <main class="container">
    <section class="hero">
      <div class="hero-top">
        <h1>Northstar Retail Returns — Cloud Console Talk-Track</h1>
        <span class="hero-badge">17/17 Topics &middot; PR #1 59.2% &rarr; PR #2 100.0%</span>
      </div>
      <div class="meta-chips">
        <span class="meta-chip">{PROJECT_ID}</span>
        <span class="meta-chip">{AGENT_NAME} (runtimeRevisions/3)</span>
        <span class="meta-chip">Engine {ENGINE_ID} · us-central1</span>
        <span class="meta-chip">{MODEL_NAME} @ global</span>
      </div>
      <div class="roadmap-bar">
        <a class="roadmap-pill sim" href="#part-simulation">
          <span class="roadmap-step">Part 1 &middot; Agent Simulation (CI / Pre-Launch)</span>
          <span class="roadmap-name">Agents &rarr; Evaluation: PR #1 FAIL vs PR #2 PASS &amp; Issue Clusters</span>
        </a>
        <a class="roadmap-pill obs" href="#part-observability">
          <span class="roadmap-step">Part 2 &middot; Agent Observability (CD / Live Runtime)</span>
          <span class="roadmap-name">Dashboard, Sub-Tabs, Revisions, Traces, Topology &amp; Governance</span>
        </a>
      </div>
    </section>

    {body_sections}

    <section class="cheatsheet" id="live-cheatsheet">
      <h2>Live Demo URLs ({PROJECT_ID})</h2>
      <div class="cheat-grid">
        <div class="cheat-item">
          <a href="{_esc(URLS['pr1_fail'])}" target="_blank" rel="noopener">PR #1 FAIL (8752886613282914304) &#8599;</a>
          <div class="cheat-desc">59.2% Task &middot; 81.2% Tool &middot; 4 clusters</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['pr2_pass'])}" target="_blank" rel="noopener">PR #2 PASS (6074370734904311808) &#8599;</a>
          <div class="cheat-desc">100.0% Task &middot; 94.4% Tool &middot; 0 clusters</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['dashboard'])}" target="_blank" rel="noopener">Runtime Dashboard ({ENGINE_ID}) &#8599;</a>
          <div class="cheat-desc">northstar-retail-returns &middot; runtimeRevisions/3</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['traces'])}" target="_blank" rel="noopener">Traces Explorer &#8599;</a>
          <div class="cheat-desc">DAG, Waterfall, PII-safe spans, 503s</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['topology'])}" target="_blank" rel="noopener">Agent Topology &#8599;</a>
          <div class="cheat-desc">Auto-discovered workload &amp; <a href="{_esc(URLS['registry'])}" target="_blank" rel="noopener">Registry &#8599;</a></div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['online_monitors'])}" target="_blank" rel="noopener">Online Monitor (996808445648699392) &#8599;</a>
          <div class="cheat-desc"><a href="{_esc(URLS['drift_alert'])}" target="_blank" rel="noopener">Drift Alert (1199465423024850191) &#8599;</a> &lt; 80%</div>
        </div>
      </div>
      <div class="cmd-box">
        T-15m warmup: cd retail-returns-assistant &amp;&amp; uv run python scripts/prepopulate_observability.py --sessions 10
      </div>
    </section>
  </main>

  <div class="lightbox" id="lightbox" role="dialog" aria-label="Full-size screenshot preview">
    <img id="lightbox-img" src="" alt="Expanded annotated screenshot" />
  </div>

  <script>
    (function () {{
      var lb = document.getElementById("lightbox");
      var lbImg = document.getElementById("lightbox-img");
      var imgs = document.querySelectorAll('img[data-zoomable="true"]');
      for (var i = 0; i < imgs.length; i++) {{
        imgs[i].addEventListener("click", function (ev) {{
          lbImg.src = ev.currentTarget.src;
          lb.classList.add("open");
        }});
      }}
      lb.addEventListener("click", function () {{
        lb.classList.remove("open");
      }});
      document.addEventListener("keydown", function (ev) {{
        if (ev.key === "Escape") {{
          lb.classList.remove("open");
        }}
      }});
    }})();
  </script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 3. Crisp Landscape Executive PDF Generator (fpdf2 + Unicode Lato Fonts)
# ---------------------------------------------------------------------------

class TalkTrackPDF(FPDF):
    def __init__(self) -> None:
        super().__init__(orientation="L", unit="mm", format="Letter")
        self.set_auto_page_break(auto=False)
        self.set_margins(12, 10, 12)
        self.add_font("Lato", "", FONT_LATO_REGULAR)
        self.add_font("Lato", "B", FONT_LATO_BOLD)
        self.add_font("Lato", "I", FONT_LATO_ITALIC)
        self.add_font("LatoHeavy", "", FONT_LATO_HEAVY)
        self.add_font("Mono", "", FONT_MONO)

    def draw_footer(self, page_num: int, total_pages: int) -> None:
        self.set_y(207.5)
        self.set_draw_color(226, 232, 240)
        self.set_line_width(0.25)
        self.line(12, 206.5, 267.4, 206.5)
        self.set_font("Lato", "", 7.5)
        self.set_text_color(100, 116, 139)
        self.set_xy(12, 207.5)
        self.cell(
            180,
            4,
            f"Northstar Retail Returns  ·  Google Cloud Agent Platform Customer Talk-Track  ·  Project {PROJECT_ID}",
            align="L",
        )
        self.set_xy(215, 207.5)
        self.cell(52.4, 4, f"Page {page_num} of {total_pages}", align="R")

    def draw_badge(self, cx: float, cy: float, r: float, num: int) -> None:
        self.set_fill_color(239, 45, 38)
        self.set_draw_color(239, 45, 38)
        self.ellipse(cx - r, cy - r, r * 2, r * 2, style="F")
        self.set_font("LatoHeavy", "", 8.5)
        self.set_text_color(255, 255, 255)
        self.set_xy(cx - r, cy - r + 0.5)
        self.cell(r * 2, r * 2 - 0.8, str(num), align="C")


def build_pdf(annotated_paths: dict[str, Path], out_pdf: Path) -> None:
    pdf = TalkTrackPDF()
    total_pages = 1 + len(SLIDES) + 3
    page_w = 279.4
    margin_x = 12.0
    content_w = page_w - 2 * margin_x

    # Page 1: Cover
    pdf.add_page()
    pdf.set_fill_color(11, 25, 44)
    pdf.rect(0, 0, page_w, 86, style="F")
    pdf.set_fill_color(239, 45, 38)
    pdf.rect(0, 86, page_w, 2.2, style="F")

    pdf.set_xy(margin_x, 14)
    pdf.set_font("Lato", "B", 9.5)
    pdf.set_text_color(147, 197, 253)
    pdf.cell(content_w, 5, "GOOGLE CLOUD AGENT PLATFORM  ·  CUSTOMER WALKTHROUGH SCRIPT")

    pdf.set_xy(margin_x, 22)
    pdf.set_font("LatoHeavy", "", 24)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(content_w, 11, "Northstar Retail Returns — Cloud Console Talk-Track")

    chip_rows = [
        [
            (f"Project: {PROJECT_ID}", False),
            (f"Agent: {AGENT_NAME} (runtimeRevisions/3)", False),
            (f"Model: {MODEL_NAME} @ global", False),
            ("Runtime: us-central1", False),
        ],
        [
            ("PR #1: 59.2% (4 clusters) → PR #2: 100.0% (0 clusters)", True),
            ("17/17 Console Topics Covered", True),
        ],
    ]
    for row_i, row_chips in enumerate(chip_rows):
        cx = margin_x
        cy = 52.0 + row_i * 11.0
        for ch, is_accent in row_chips:
            pdf.set_font("Mono", "", 8.0)
            tw = pdf.get_string_width(ch) + 8
            if is_accent:
                pdf.set_fill_color(6, 78, 59)
                pdf.set_text_color(167, 243, 208)
            else:
                pdf.set_fill_color(30, 41, 59)
                pdf.set_text_color(226, 232, 240)
            pdf.rect(cx, cy, tw, 7.2, style="F", round_corners=True, corner_radius=2)
            pdf.set_xy(cx, cy + 1.3)
            pdf.cell(tw, 4.8, ch, align="C")
            cx += tw + 3.5

    pdf.draw_footer(1, total_pages)

    part_colors = {
        1: ((185, 28, 28), (254, 242, 242)),
        2: ((23, 78, 166), (232, 240, 254)),
        3: ((4, 120, 87), (236, 253, 245)),
        4: ((107, 33, 168), (243, 232, 255)),
    }

    for slide_idx, slide in enumerate(SLIDES, start=1):
        pdf.add_page()
        page_num = 1 + slide_idx
        fg, bg = part_colors[slide.part_num]
        pdf.set_fill_color(*bg)
        pdf.set_font("Lato", "B", 7.5)
        part_w = pdf.get_string_width(slide.part.upper()) + 6
        pdf.rect(margin_x, 8.5, part_w, 5.2, style="F", round_corners=True, corner_radius=1.5)
        pdf.set_xy(margin_x, 9.1)
        pdf.set_text_color(*fg)
        pdf.cell(part_w, 4, slide.part.upper(), align="C")

        pdf.set_xy(margin_x, 15.2)
        pdf.set_font("LatoHeavy", "", 14.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(content_w, 6.8, slide.title)

        say_y, say_h = 22.8, 10.5
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(226, 232, 240)
        pdf.rect(margin_x, say_y, content_w, say_h, style="FD", round_corners=True, corner_radius=2)
        pdf.set_xy(margin_x + 4, say_y + 2.5)
        pdf.set_font("Lato", "", 8.8)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(content_w - 8, 4.2, f"“{slide.opening_script}”")

        rows_needed = (len(slide.callouts) + 1) // 2
        row_box_h = 14.5
        callouts_total_h = rows_needed * row_box_h + (rows_needed - 1) * 2.2
        callouts_start_y = 204.2 - callouts_total_h

        img_top_y = say_y + say_h + 2.6
        avail_img_h = callouts_start_y - img_top_y - 3.0
        png_path = annotated_paths[slide.slide_id]
        with Image.open(png_path) as im:
            iw, ih = im.size
        aspect = iw / ih
        draw_h = avail_img_h
        draw_w = draw_h * aspect
        if draw_w > content_w - 4.0:
            draw_w = content_w - 4.0
            draw_h = draw_w / aspect
        img_x = margin_x + (content_w - draw_w) / 2
        img_y = img_top_y + (avail_img_h - draw_h) / 2
        pdf.image(io.BytesIO(_encode_pdf_image_bytes(png_path)), x=img_x, y=img_y, w=draw_w, h=draw_h)

        c_col_w = (content_w - 4.0) / 2
        for idx_c, c in enumerate(slide.callouts):
            col = idx_c % 2
            row = idx_c // 2
            cx = margin_x if (len(slide.callouts) % 2 == 1 and idx_c == len(slide.callouts) - 1) else margin_x + col * (c_col_w + 4.0)
            cw = content_w if (len(slide.callouts) % 2 == 1 and idx_c == len(slide.callouts) - 1) else c_col_w
            cy = callouts_start_y + row * (row_box_h + 2.2)
            pdf.set_fill_color(255, 255, 255)
            pdf.set_draw_color(226, 232, 240)
            pdf.rect(cx, cy, cw, row_box_h, style="FD", round_corners=True, corner_radius=2)
            pdf.draw_badge(cx + 5.2, cy + 5.4, 3.0, c.num)
            pdf.set_xy(cx + 10.0, cy + 1.8)
            pdf.set_font("Lato", "B", 8.2)
            pdf.set_text_color(15, 23, 42)
            pdf.cell(cw - 12.0, 3.6, c.label)
            pdf.set_xy(cx + 10.0, cy + 5.6)
            pdf.set_font("Lato", "", 7.8)
            pdf.set_text_color(51, 65, 85)
            pdf.multi_cell(cw - 12.0, 3.6, c.script)

        pdf.draw_footer(page_num, total_pages)

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_pdf))


def _ensure_symlink(link_path: Path, target_path: Path) -> None:
    rel_target = os.path.relpath(target_path, link_path.parent)
    if link_path.is_symlink() or link_path.exists():
        link_path.unlink()
    link_path.symlink_to(rel_target)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate annotated Cloud Console talk-track guide.")
    parser.add_argument(
        "--html-only",
        action="store_true",
        help="Regenerate ONLY console_talk_track.html, reusing existing annotated PNGs and leaving PDF untouched.",
    )
    parser.add_argument(
        "--redraw-screenshots",
        action="store_true",
        help="Force redrawing annotated screenshots even when --html-only is set.",
    )
    args = parser.parse_args()

    annotated_paths: dict[str, Path] = {}
    for slide in SLIDES:
        existing_png = ANNOTATED_DIR / slide.out_png
        if args.html_only and not args.redraw_screenshots and existing_png.exists():
            annotated_paths[slide.slide_id] = existing_png
        else:
            out_png = annotate_screenshot(slide)
            annotated_paths[slide.slide_id] = out_png
            print(f"  [ok] {out_png.name} ({out_png.stat().st_size / 1024:.1f} KB)")

    if args.html_only and not args.redraw_screenshots:
        print(f"Reused {len(annotated_paths)} verified annotated screenshots in {ANNOTATED_DIR}.")

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Building concise self-contained HTML talk-track deck...")
    html_content = build_html(annotated_paths)
    HTML_OUT.write_text(html_content, encoding="utf-8")
    _ensure_symlink(HTML_SYMLINK, HTML_OUT)
    print(f"  [ok] {HTML_OUT} ({HTML_OUT.stat().st_size / (1024 * 1024):.2f} MB)")

    if args.html_only:
        print("Skipping PDF generation (--html-only); existing PDF left untouched.")
        return

    print("Building landscape executive PDF talk-track deck...")
    build_pdf(annotated_paths, PDF_OUT)
    _ensure_symlink(PDF_SYMLINK, PDF_OUT)
    print(f"  [ok] {PDF_OUT} ({PDF_OUT.stat().st_size / (1024 * 1024):.2f} MB)")


if __name__ == "__main__":
    main()
