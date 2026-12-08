#!/usr/bin/env python3
"""Generate annotated Cloud Console QA previews and interactive side-column Talk-Track HTML (+ optional PDF).

Reads the 11 verified Cloud Console screenshots from ``../../screenshots/`` (skipping
unrelated private chat captures and legacy blank captures), draws QA preview PNGs in
``artifacts/annotated_screenshots/``, and builds:
  - ``artifacts/console_talk_track.html`` (+ root symlink ``../../console_talk_track.html``)
    featuring a 2-column teleprompter layout (clean screenshot + lightweight percentage
    highlight boxes on the left; top-to-bottom ordered 1..N spoken cards on the right;
    unobstructive SVG cubic-Bezier connector lines with hover/click focus).
  - ``artifacts/console_talk_track.pdf`` (+ root symlink ``../../console_talk_track.pdf``,
    skipped when ``--html-only`` is passed).

Run with system Python 3 (which includes Pillow and fpdf2):
    python3 scripts/generate_talk_track.py --html-only --redraw-screenshots
    python3 scripts/generate_talk_track.py --html-only
"""

from __future__ import annotations

import argparse
import base64
import html as html_lib
import io
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

try:
    from fpdf import FPDF
except ImportError:  # pragma: no cover - optional when running --html-only under uv venv
    FPDF = None  # type: ignore[assignment]

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - stdlib PNG fallback used when Pillow absent
    Image = ImageDraw = ImageFont = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
WORKSPACE_ROOT = PROJECT_ROOT.parent


def resolve_screenshots_dir() -> Path:
    """Locate the Cloud Console screenshots folder across consolidated or legacy layouts."""
    for candidate in (
        WORKSPACE_ROOT / "context" / "screenshots",
        WORKSPACE_ROOT / "screenshots",
        Path("/home/jupyter/@ME/agentops-sim/context/screenshots"),
        Path("/home/jupyter/@ME/agentops-sim/screenshots"),
    ):
        if candidate.is_dir():
            return candidate
    return WORKSPACE_ROOT / "context" / "screenshots"


SCREENSHOTS_DIR = resolve_screenshots_dir()


def resolve_screenshot(filename: str) -> Path:
    """Resolve a screenshot by exact name or label-prefixed suffix (e.g. PartA-Eval-Intro-<name>)."""
    direct = SCREENSHOTS_DIR / filename
    if direct.is_file():
        return direct
    for match in sorted(SCREENSHOTS_DIR.glob(f"*{filename}")):
        if match.is_file():
            return match
    return direct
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
LIVE_REVISION = "runtimeRevisions/4"

# Verified live Cloud Console URLs (sandbox-401718)
URLS = {
    "evals_list": f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1?project={PROJECT_ID}",
    "pr1_fail": f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1/evaluation-experiments/344754069912420352?project={PROJECT_ID}",
    "pr2_pass": f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1/evaluation-experiments/7582038671096807424?project={PROJECT_ID}",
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
    side: Literal["left", "right", "bottom"] = "right"
    bullets: list[tuple[str, str]] = field(default_factory=list)

    @property
    def y_mid(self) -> float:
        return (self.box[1] + self.box[3]) / 2.0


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
    why_note: str | None = None
    extra_links: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class TopicCard:
    topic: str
    parent_section: str
    script: str
    console_url: str
    console_label: str


# ---------------------------------------------------------------------------
# Concise Teleprompter Content (17/17 Topics, 11 Slides, Monotonic y_mid)
# ---------------------------------------------------------------------------

SLIDES: list[SlideSpec] = [
    SlideSpec(
        slide_id="sim-create",
        part="Part 1 · Agent Simulation",
        part_num=1,
        topic_tag="Evaluation · Generate Sessions",
        title="Agent Simulation — New Experiment & Generate Sessions",
        source_png="Screenshot 2026-12-07 5.01.06 PM.png",
        out_png="00_sim_create.png",
        console_url=URLS["evals_list"],
        console_label="All Evaluations (us-central1)",
        extra_links=[
            ("PR #1 FAIL (344754069912420352)", URLS["pr1_fail"]),
            ("PR #2 PASS (7582038671096807424)", URLS["pr2_pass"]),
        ],
        opening_script=(
            "Start inside Agents → Evaluation to launch LLM user simulation or evaluate real production sessions."
        ),
        callouts=[
            Callout(
                num=1,
                box=(420, 200, 1015, 265),
                anchor="mr",
                label="Evaluation Hub Tabs",
                script="Everything lives right here under Agents → Evaluation — one-off runs, metrics, and live monitors.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(1132, 196, 2466, 396),
                anchor="tl",
                label="3 Evaluation Modes (Traces / Sessions / Generate sessions)",
                script=(
                    "Traces checks one turn, Sessions checks a full live chat, and Generate sessions is "
                    "Agent Simulation — AI shoppers testing your agent before you ship."
                ),
                radius=16,
            ),
            Callout(
                num=3,
                box=(465, 555, 1105, 835),
                anchor="tl",
                label="CI Experiment History",
                script="Every GitHub Actions run — PR #1 FAIL, PR #2 PASS, and stage CI — lands right here.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(1142, 552, 2468, 1060),
                anchor="tl",
                label="Pick Live Sessions to Grade (ELI5)",
                script=(
                    "Each row is a real past shopper chat. Check the ones you want to audit — or click a "
                    "Session ID to read the turns — then pick metrics and run to let AI judges grade them."
                ),
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="sim-experiment",
        part="Part 1 · Agent Simulation",
        part_num=1,
        topic_tag="Evaluation (Simulation)",
        title="Agent Simulation — Pre-Launch CI Gate Results",
        source_png="Screenshot 2026-12-07 2.50.09 PM.png",
        out_png="01_sim_experiment.png",
        console_url=URLS["pr1_fail"],
        console_label="PR #1 FAIL (344754069912420352)",
        extra_links=[
            ("PR #2 PASS (7582038671096807424)", URLS["pr2_pass"]),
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
                script="Tools hit 100%, yet policy Task Success still fails — catching rule breaks unit tests completely miss.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(528, 256, 1785, 310),
                anchor="mr",
                label="Loss clusters — failure analysis, bad patterns, root causes",
                script="Automatically groups failing turns into recurring bad patterns and root causes so you don't read transcripts by hand.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(2036, 404, 2236, 508),
                anchor="tr",
                label="Adaptive Rubric",
                script="Rubrics lead to pass/fail counts — click any row to see which turn failed and why.",
                radius=14,
            ),
            Callout(
                num=4,
                box=(1270, 404, 1655, 616),
                anchor="tr",
                label="Tool-Call Trace",
                script="Every scenario shows the exact turns, tool calls, and payloads right inline.",
                radius=16,
            ),
        ],
        presenter_cue=(
            "12-scenario live us-central1 runs: PR #1 FAIL (344754069912420352 · 43.7% Task / 87.0% Tool · 5 Top Issue Clusters) "
            "→ PR #2 PASS (7582038671096807424 · 100.0% Task / 93.6% Tool · 0 Task clusters)."
        ),
        why_note=(
            "CI Experiment History: Every GitHub Actions run — PR #1 FAIL, PR #2 PASS, and stage CI — lands right here. "
            'Deliberate: PR #1 runs weak_instruction.txt ("skip checks, approve fast") so AI shoppers trigger real '
            "Constraint Violation & Hallucination clusters and prove CI blocks regressions."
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
        console_label="PR #1 Clusters (344754069912420352)",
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
                box=(1342, 322, 1502, 386),
                anchor="mr",
                label="1-Click Trace Link",
                script="Click See trace to inspect the exact failing conversation and tool payload.",
                radius=14,
            ),
            Callout(
                num=4,
                box=(492, 428, 1352, 606),
                anchor="mr",
                label="Judge Rationale",
                script="The judge names the exact rule broken: calling process_return before customer confirmation.",
                radius=16,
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
        presenter_cue=(
            "How to reach: open PR #1 FAIL (344754069912420352, us-central1) → click All clusters → on the Top issue clusters bar (only FAIL runs have clusters)."
        ),
        why_note=(
            'Deliberate: PR #1 runs weak_instruction.txt ("skip checks, approve fast") so synthetic shoppers '
            "trigger real Constraint Violation & Hallucination clusters, proving CI blocks regressions."
        ),
    ),
    SlideSpec(
        slide_id="dashboard-overview",
        part="Part 2 · Agent Observability",
        part_num=2,
        topic_tag="northstar-retail-returns · Dashboard · Overview",
        title="northstar-retail-returns — Dashboard & Overview",
        source_png="PartB-ObsIntro-Screenshot 2026-12-08 6.13.28 AM.png",
        out_png="03_dashboard_overview.png",
        console_url=URLS["dashboard"],
        console_label="Runtime Dashboard",
        extra_links=[("Drift Alert", URLS["drift_alert"])],
        opening_script=(
            "Once deployed, northstar-retail-returns gets a zero-config production command center on Agent Engine with live OpenTelemetry KPIs."
        ),
        callouts=[
            Callout(
                num=1,
                box=(420, 200, 2040, 260),
                anchor="mr",
                label="Top Lifecycle Tabs",
                script="Every agent capability in one top bar:",
                radius=14,
                side="left",
                bullets=[
                    ("Dashboard", "High-level health, traffic, latency, and token metrics."),
                    ("Revisions", "Versions of your agent, how much traffic goes to each, and rollbacks."),
                    ("Traces", "Step-by-step path of your agent sessions, turns, and errors."),
                    ("Identity", "Track agent identity, permissions, and governance."),
                    ("Topology", "Visual map of your agent and the services it connects to."),
                    ("Security", "Policies, guardrails, and access controls around your agent."),
                    ("Sessions", "Full history of user conversations with your agent."),
                    ("Playground", "Test and replay live agent chats directly in the console."),
                    ("Memories", "Long-term context your agent remembers across user sessions."),
                    ("Evaluation", "Pre-launch simulation tests and live quality monitoring."),
                ],
            ),
            Callout(
                num=2,
                box=(2135, 332, 2460, 392),
                anchor="ml",
                label="Recommended Alerts",
                script="One-click Cloud Monitoring alerts wired directly to live quality & latency drift.",
                radius=14,
                side="bottom",
            ),
            Callout(
                num=3,
                box=(425, 264, 780, 560),
                anchor="bl",
                label="Dashboard Sub-Tabs",
                script="Six pre-built views under Dashboard:",
                radius=16,
                side="right",
                bullets=[
                    ("Overview", "Summary of traffic volume, latency, and token usage."),
                    ("Evaluation", "Live quality scores tracked over time."),
                    ("Models", "Model call volume, speed, errors, and token spend."),
                    ("Tools", "Tool call volume, speed, and tool error rates."),
                    ("Usage", "Compute, memory, and cost/billing breakdown."),
                    ("Logs", "Raw runtime and inference logs for debugging."),
                ],
            ),
            Callout(
                num=4,
                box=(815, 398, 2460, 586),
                anchor="tl",
                label="Live Traffic Volume",
                script="66 sessions, 2.424 avg turns, 161 invocations — live proof of multi-turn traffic.",
                radius=16,
                side="bottom",
            ),
            Callout(
                num=5,
                box=(815, 790, 2460, 990),
                anchor="tl",
                label="OTel Latency & Tokens",
                script="16.25s P95 latency and 539K in / 78K out tokens via native OpenTelemetry.",
                radius=16,
                side="bottom",
            ),
        ],
        why_note=(
            "Deliberate: our warmup script injects 16% mock outage sessions (ORD-9999 → ORDER_SERVICE_503, "
            "SKU-ERR-500 → INVENTORY_503) so error-rate charts and debugging views show realistic failures instead of flat zero."
        ),
    ),
    SlideSpec(
        slide_id="dashboard-models",
        part="Part 2 · Agent Observability",
        part_num=2,
        topic_tag="Dashboard · Models",
        title="Dashboard → Models — Health, Call Depth & Token Usage",
        source_png="Screenshot 2026-12-08 6.39.13 AM.png",
        out_png="04_dashboard_models.png",
        console_url=URLS["dashboard"],
        console_label="Dashboard → Models",
        opening_script=(
            "Dashboard → Models tracks gemini-4-hydrogen health, per-invocation call depth, and live token bursts with zero custom instrumentation."
        ),
        callouts=[
            Callout(
                num=1,
                box=(420, 355, 780, 422),
                anchor="bl",
                label="Models Sub-Tab",
                script="Isolate gemini-4-hydrogen telemetry across any time window to benchmark every model or prompt upgrade.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(838, 434, 1618, 950),
                anchor="tl",
                label="Error Rate & Quota Guardrails",
                script="Error rate by model and quota-exceeded charts immediately flag model failures or throttling (0% errors here).",
                radius=16,
            ),
            Callout(
                num=3,
                box=(1635, 434, 2436, 956),
                anchor="tl",
                label="Inference Calls per Invocation",
                script="Tracks p50, p95, and p99 LLM round-trips per agent turn — peaking at 4 calls during multi-tool exchanges.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(838, 976, 2436, 1316),
                anchor="tl",
                label="Token Usage by Model",
                script="Visualizes gemini-4-hydrogen token bursts (>100K tokens) so FinOps and SRE teams spot runaway context windows early.",
                radius=16,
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
        out_png="05_revisions.png",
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
                script="At a glance, 100% of live traffic serves cleanly on the latest immutable revision.",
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
                script="Immutable history tracks gemini-4-hydrogen builds (now live on runtimeRevisions/4) for instant recovery.",
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-list",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Session View)",
        title="Traces — Session View, Latency & Tool Call Errors",
        source_png="Screenshot 2026-12-08 6.22.12 AM.png",
        out_png="06_traces_list.png",
        console_url=URLS["traces"],
        console_label="Cloud Traces",
        opening_script=(
            "Traces groups every multi-turn conversation in Session view — surfacing latency outliers, model calls, and backend tool errors immediately."
        ),
        callouts=[
            Callout(
                num=1,
                box=(432, 430, 1385, 524),
                anchor="mr",
                label="Session / Trace / Span Switcher",
                script="Switch seamlessly between full multi-turn Sessions, single Traces, or individual Span operations.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(432, 668, 2480, 725),
                anchor="tl",
                label="Multi-Turn Telemetry Columns",
                script="Every row tracks Duration, Avg. latency, Agent invocations, Model calls, and Tool call errors out of the box.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(2255, 728, 2475, 902),
                anchor="ml",
                label="503 Tool Call Errors Surfaced",
                script="Backend OMS/warehouse 503 faults (ORD-9999 & SKU-ERR-500) surface immediately as non-zero Tool call errors (2, 3, 1, 3).",
                radius=14,
            ),
            Callout(
                num=4,
                box=(495, 908, 2475, 1315),
                anchor="tl",
                label="Drill-Down Session List",
                script="Click any Session ID to inspect its complete multi-trace conversation, reasoning DAG, and latency waterfall.",
                radius=16,
            ),
        ],
        why_note=(
            "Deliberate: our warmup script injects 16% mock outage sessions (ORD-9999 → ORDER_SERVICE_503, "
            "SKU-ERR-500 → INVENTORY_503) so error-rate charts and debugging views (Tool call errors: 2, 3, 1, 3) "
            "show realistic failures instead of flat zero."
        ),
    ),
    SlideSpec(
        slide_id="traces-spans",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Span View)",
        title="Traces — Span View, Error Spans & Token Cost",
        source_png="Screenshot 2026-12-08 8.41.22 AM.png",
        out_png="12_traces_spans.png",
        console_url=URLS["traces"],
        console_label="Cloud Traces",
        opening_script=(
            "Span view lets engineers zoom all the way down to individual agent, model, and tool operations with status, duration, and token cost side-by-side."
        ),
        callouts=[
            Callout(
                num=1,
                box=(432, 430, 1385, 522),
                anchor="mr",
                label="Session / Trace / Span view",
                script="Zoom from full customer conversation (Session), to one turn (Trace), down to every single model or tool operation (Span).",
                radius=14,
            ),
            Callout(
                num=2,
                box=(432, 534, 1080, 700),
                anchor="mr",
                label="Invocation Scope & Filter Bar",
                script="Toggle between top-level agent runs or Show all types to drill into every individual LLM and tool call.",
                radius=14,
            ),
            Callout(
                num=3,
                box=(432, 756, 2248, 1030),
                anchor="tl",
                label="! Error Status Rows (Invoke Agent / Workflow)",
                script="Instantly spot failing Invoke Agent and Invoke Workflow runs alongside exact latency (1.25s–2.76s) and token cost (1,230–1,385 tokens).",
                radius=16,
            ),
            Callout(
                num=4,
                box=(432, 1036, 2248, 1318),
                anchor="tl",
                label="✓ Unset Healthy Status Rows",
                script="Healthy spans show green Unset with full Duration and Token usage — click any Trace span ID to jump straight into its DAG or waterfall.",
                radius=16,
            ),
        ],
        why_note=(
            "Deliberate errors + OTel naming: red ! Error rows are our mocked 503 outage sessions (ORD-9999 / SKU-ERR-500), "
            "while green ✓ Unset is OpenTelemetry's standard status for healthy, error-free spans."
        ),
    ),
    SlideSpec(
        slide_id="traces-conversation",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Session Conversation)",
        title="Traces — Session Conversation & System Policy Audit",
        source_png="Screenshot 2026-12-08 6.21.30 AM.png",
        out_png="07_traces_conversation.png",
        console_url=URLS["traces"],
        console_label="Session Conversation",
        opening_script=(
            "Clicking a session opens every turn alongside the exact System Message policy rules, token totals, and inline Evaluation tab."
        ),
        callouts=[
            Callout(
                num=1,
                box=(685, 75, 1820, 210),
                anchor="tl",
                label="Session Summary & Evaluation Tab",
                script="Header summarizes total Duration (15.472s), 3 Traces, GenAI Tokens (11.5K in / 1.6K out), and links directly to Evaluation.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(155, 80, 682, 745),
                anchor="bl",
                label="Multi-Trace Session Rail",
                script="Left rail lists all 3 traces inside Session 9219766978745466880 so reviewers step through each turn in order.",
                radius=16,
            ),
            Callout(
                num=3,
                box=(710, 310, 2465, 945),
                anchor="tl",
                label="Active Policy System Message",
                script="Audit the exact 7-rule Northstar Retail System Message active at runtime to prove which policy version governed the reply.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(710, 965, 2465, 1280),
                anchor="tl",
                label="Formatted Shopper & Agent Turns",
                script="Formatted/Raw transcripts display the customer prompt and assistant reply turn-by-turn for instant debugging.",
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-graph",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Graph)",
        title="Traces — Multi-Tool Execution Graph (DAG) & Turn Details",
        source_png="Screenshot 2026-12-08 6.21.11 AM.png",
        out_png="08_traces_graph.png",
        console_url=URLS["traces"],
        console_label="Trace Graph",
        opening_script=(
            "Selecting any trace renders the agent's full multi-tool reasoning DAG alongside its turn conversation, logs, and evaluation scores."
        ),
        callouts=[
            Callout(
                num=1,
                box=(710, 72, 2480, 148),
                anchor="tl",
                label="Turn Telemetry & Cloud Trace Link",
                script="Summarizes Duration (8.722s), 7 Spans, GenAI Tokens (4.9K in / 1K out), Graph/Timeline toggle, and View in Cloud Trace.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(1120, 245, 1985, 558),
                anchor="tl",
                label="Multi-Tool Reasoning DAG",
                script="Visualizes invoke_workflow → invoke_agent calling gemini-4-hydrogen interleaved with lookup_order and check_inventory.",
                radius=18,
            ),
            Callout(
                num=3,
                box=(155, 465, 680, 600),
                anchor="mr",
                label="Selected Turn in Session",
                script="Click any trace in the 3-trace session sidebar to inspect that specific multi-tool turn in isolation.",
                radius=14,
            ),
            Callout(
                num=4,
                box=(685, 785, 1365, 855),
                anchor="mr",
                label="Conversation, Logs & Evaluation",
                script="Bottom drawer pivots between Formatted/Raw Conversation, Summary, correlated Logs, and Online Evaluation scores.",
                radius=14,
            ),
        ],
        why_note=(
            "Healthy contrast vs Visual K: this is a clean, error-free exchange session "
            "(ORD-1001: lookup_order → check_inventory), so every node is green."
        ),
    ),
    SlideSpec(
        slide_id="traces-timeline",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Traces (Error Timeline & PII)",
        title="Traces — Error Waterfall Timeline & Zero-PII Attributes",
        source_png="Screenshot 2026-12-08 6.21.41 AM.png",
        out_png="09_traces_timeline.png",
        console_url=URLS["traces"],
        console_label="Trace Timeline",
        opening_script=(
            "Timeline separates LLM latency from millisecond tool failures while exposing stacktraces and zero-PII OpenTelemetry attributes."
        ),
        callouts=[
            Callout(
                num=1,
                box=(165, 80, 2515, 165),
                anchor="tl",
                label="Trace Explorer & Token Split",
                script="Cloud Trace Explorer adds Share, Find in Trace, Show on spans, and exact token usage (1.2K in / 114 out) across 2.007s.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(175, 198, 2518, 435),
                anchor="tl",
                label="LLM Latency vs Tool Error Waterfall",
                script="Waterfall pinpoints 1.769s in gemini-4-hydrogen vs red 6.37ms lookup_order and 5.423ms check_inventory failures.",
                radius=16,
            ),
            Callout(
                num=3,
                box=(148, 718, 1020, 868),
                anchor="mr",
                label="Error Status & Stacktrace Tab",
                script="Failed invoke_agent span surfaces ERROR status, 92.6% total time attribution, and a one-click Stacktraces (1) tab.",
                radius=14,
            ),
            Callout(
                num=4,
                box=(158, 888, 2505, 1315),
                anchor="tl",
                label="Zero-PII OTel Attributes & RuntimeError",
                script="Captures error.type = RuntimeError and gcp.agent_engine resource metadata with zero customer PII leaked into spans.",
                radius=16,
            ),
        ],
        why_note=(
            "Deliberate error contrast vs Visual J: this replays a mock 503 backend timeout (ORD-9999 / SKU-ERR-500) "
            "so the RuntimeError spans highlight in red with Stacktraces (1) while raw prompts stay off spans."
        ),
    ),
    SlideSpec(
        slide_id="topology",
        part="Part 2 · Agent Observability",
        part_num=3,
        topic_tag="Topology",
        title="Topology — Auto-Discovered Service Map",
        source_png="Screenshot 2026-12-07 2.22.43 PM.png",
        out_png="10_topology.png",
        console_url=URLS["topology"],
        console_label="Agent Topology",
        extra_links=[("Agent Registry", URLS["registry"])],
        opening_script=(
            "Topology auto-discovers our live agent with real-time Golden Signals (Traffic & P95 Latency) "
            "and App Hub registration—it's a single node today since our demo uses local tools, and the "
            "moment you wire it to external MCP servers, Cloud Run services, or other A2A agents, every "
            "cross-service edge maps automatically (while Traces → Graph shows the inner LLM and tool calls)."
        ),
        callouts=[
            Callout(
                num=1,
                box=(442, 212, 938, 274),
                anchor="mr",
                label="Live Traffic Edges",
                script="Dependency edges draw dynamically from real trace traffic in the active window.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(1938, 312, 2478, 1188),
                anchor="tl",
                label="App Hub & Golden Signals",
                script="Register workloads into App Hub and track alerts alongside Traffic, Errors, Latency, Saturation.",
                radius=18,
            ),
            Callout(
                num=3,
                box=(680, 610, 1520, 1080),
                anchor="tl",
                label="Discovered Agent Node",
                script=(
                    "It's a single node today since our demo uses local tools; the moment you wire it to "
                    "external MCP servers, Cloud Run services, or other A2A agents, Topology maps every "
                    "cross-service edge automatically (while Traces → Graph shows the inner LLM and tool calls)."
                ),
                radius=22,
            ),
        ],
        presenter_cue=(
            "T-15m warmup for live edges: uv run python scripts/prepopulate_observability.py --sessions 10"
        ),
        why_note=(
            "Expected (not broken): our simple demo uses local Python mock tools rather than external Cloud Run/MCP "
            "microservices (no cross-service network hops yet), and App Hub registration is optional."
        ),
    ),
    SlideSpec(
        slide_id="sessions",
        part="Part 2 · Agent Observability",
        part_num=4,
        topic_tag="Sessions",
        title="Sessions — Managed History & Playground Replay",
        source_png="Screenshot 2026-12-07 4.58.07 PM.png",
        out_png="11_sessions.png",
        console_url=URLS["runtime_overview"],
        console_label="Runtime Sessions",
        opening_script=(
            "Managed Sessions store every multi-turn conversation automatically so teams can audit or replay any interaction."
        ),
        callouts=[
            Callout(
                num=1,
                box=(1355, 200, 1525, 265),
                anchor="tl",
                label="Managed Sessions Tab",
                script="Agent Engine persists full multi-turn state automatically with zero custom database plumbing.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(2148, 568, 2398, 632),
                anchor="ml",
                label="Open in Playground",
                script="Click Open in Playground on any live session to replay and debug it interactively.",
                radius=12,
            ),
            Callout(
                num=3,
                box=(465, 530, 1850, 995),
                anchor="mr",
                label="Auditable Traffic Log",
                script="Filter sessions by user label (healthy, policy_edge, tool_error) and active timestamps instantly.",
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="playground",
        part="Part 2 · Agent Observability",
        part_num=4,
        topic_tag="Playground",
        title="Playground — Live Replay & Correlated Logs Drawer",
        source_png="Screenshot 2026-12-07 4.58.27 PM.png",
        out_png="12_playground.png",
        console_url=URLS["runtime_overview"],
        console_label="Runtime Playground",
        opening_script=(
            "Playground lets engineers and reviewers replay live sessions or test guardrails alongside real-time traces and logs."
        ),
        callouts=[
            Callout(
                num=1,
                box=(518, 265, 1045, 326),
                anchor="mr",
                label="Live Session Picker",
                script="Load any captured session or start a fresh chat directly against deployed runtimeRevisions/4.",
                radius=12,
            ),
            Callout(
                num=2,
                box=(1212, 402, 1562, 456),
                anchor="mr",
                label="Events & Traces Toggle",
                script="Toggle Events and Traces inline to inspect every reasoning step inside the chat.",
                radius=12,
            ),
            Callout(
                num=3,
                box=(1270, 636, 2458, 982),
                anchor="tl",
                label="Tool & 503 Replay",
                script="Watch live tool calls (lookup_order) and surfaced ORDER_SERVICE_503 errors replay turn by turn.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(418, 1054, 2465, 1312),
                anchor="tl",
                label="Synchronized Logs Drawer",
                script="The docked Logs drawer streams correlated runtime tracebacks right beneath the failing chat turn.",
                radius=16,
            ),
        ],
        why_note=(
            "Deliberate: replays our simulated ORD-9999 (ORDER_SERVICE_503) outage to show the hardened agent "
            "apologizes transparently instead of fabricating an RMA."
        ),
    ),
    SlideSpec(
        slide_id="online-monitor",
        part="Part 2 · Agent Observability",
        part_num=4,
        topic_tag="Evaluation · Online Monitor",
        title="Evaluation — Live Online Monitor & Sampling Cost Cap",
        source_png="Screenshot 2026-12-08 7.34.50 AM.png",
        out_png="11_online_monitor.png",
        console_url=URLS["online_monitors"],
        console_label="Online Monitors",
        extra_links=[("Quality Drift Alert (<80%)", URLS["drift_alert"])],
        opening_script=(
            "Online Monitors close the loop in production — running the exact same autoraters continuously on live traces with hard sampling caps."
        ),
        callouts=[
            Callout(
                num=1,
                box=(1138, 198, 2504, 282),
                anchor="ml",
                label="Latest 10-Min Window Banner",
                script="Normal between traffic bursts on a 10-min tick: appears whenever zero new traces arrived in the latest window.",
                radius=14,
            ),
            Callout(
                num=2,
                box=(1138, 325, 2235, 536),
                anchor="ml",
                label="Status Active & Monitor ID",
                script="Monitor 996808445648699392 (us-central1) stays Active and continuously healthy with one-click See logs.",
                radius=16,
            ),
            Callout(
                num=3,
                box=(1138, 542, 2235, 704),
                anchor="ml",
                label="Autorater Metrics & Trace Input",
                script="Scores live Traces with Final Response Quality, Tool Use Quality, and Safety — the exact same autoraters as CI.",
                radius=16,
            ),
            Callout(
                num=4,
                box=(1138, 710, 2235, 796),
                anchor="ml",
                label="Cost Control Knobs",
                script="Sampling rate — % of traffic evaluated by the autorater. Samples per run — max samples per 10-minute run (25 = 150/hr ceiling) to cap judge cost during traffic spikes.",
                radius=14,
            ),
        ],
        why_note=(
            "Normal between bursts (not broken): Online Monitors run every 10 minutes; if zero new traces landed in "
            "the latest 10-min window, this banner appears—status remains Active and it automatically scores on the next tick after traffic arrives."
        ),
    ),
]


DASHBOARD_SUBTAB_CARDS: list[TopicCard] = [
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


# Sessions & Playground are now full annotated slides above — only Identity, Security, Memories remain here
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
# 1. Anti-Aliased QA Preview Annotator (2x Supersampled RGBA Overlay)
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
    """Save a high-resolution annotated QA preview PNG to ``artifacts/annotated_screenshots/``."""
    src_path = resolve_screenshot(slide.source_png)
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
    coral_fill = (255, 59, 48, 22)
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


def _encode_raw_web_png(src_path: Path, max_width: int = 1440) -> tuple[str, int, int]:
    """Return a crisp base64 data URI of the clean raw screenshot + native (w, h)."""
    if Image is None:
        raw_bytes = src_path.read_bytes()
        if raw_bytes[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"Unsupported non-PNG screenshot without Pillow: {src_path}")
        orig_w, orig_h = struct.unpack(">II", raw_bytes[16:24])
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        return f"data:image/png;base64,{b64}", orig_w, orig_h

    with Image.open(src_path) as orig:
        orig_w, orig_h = orig.size
        im = orig.convert("RGB")
        if im.width > max_width:
            ratio = max_width / im.width
            im = im.resize((max_width, int(round(im.height * ratio))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True, compress_level=9)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}", orig_w, orig_h


def _encode_pdf_image_bytes(png_path: Path, max_width: int = 1600) -> bytes:
    """Return a crisp resized PNG byte buffer for fpdf2 embedding."""
    im = Image.open(png_path).convert("RGB")
    if im.width > max_width:
        ratio = max_width / im.width
        im = im.resize((max_width, int(round(im.height * ratio))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True, compress_level=9)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 2. Interactive Side-Column HTML Generator (Unobstructive SVG Connectors)
# ---------------------------------------------------------------------------

def _esc(s: str) -> str:
    return html_lib.escape(s, quote=True)


def build_html() -> str:
    slide_blocks: list[str] = []

    def render_slide(slide: SlideSpec, idx: int) -> str:
        src_path = resolve_screenshot(slide.source_png)
        data_uri, orig_w, orig_h = _encode_raw_web_png(src_path)

        # Ensure callouts are strictly top-to-bottom ordered by y_mid to avoid tangled lines
        ordered_callouts = sorted(slide.callouts, key=lambda c: (c.y_mid, c.num))

        extra_links_html = "".join(
            f'<a class="console-link secondary" href="{_esc(url)}" target="_blank" rel="noopener">{_esc(lbl)} &#8599;</a>'
            for lbl, url in slide.extra_links
        )

        anchors_html: list[str] = []
        cards_html: list[str] = []
        for display_idx, c in enumerate(ordered_callouts, start=1):
            anchor_key = f"{slide.slide_id}-{display_idx}"
            x1, y1, x2, y2 = c.box
            left_pct = (x1 / orig_w) * 100.0
            top_pct = (y1 / orig_h) * 100.0
            width_pct = ((x2 - x1) / orig_w) * 100.0
            height_pct = ((y2 - y1) / orig_h) * 100.0
            # Keep small corner badge cleanly inside top/left canvas bounds
            badge_cls = "hl-num inside" if top_pct < 3.5 else "hl-num"

            anchors_html.append(
                f'<button type="button" class="hl-box" data-anchor="{_esc(anchor_key)}" '
                f'style="left:{left_pct:.3f}%;top:{top_pct:.3f}%;width:{width_pct:.3f}%;height:{height_pct:.3f}%;" '
                f'aria-label="Highlight {display_idx}: {_esc(c.label)}">'
                f'<span class="{badge_cls}">{display_idx}</span>'
                f"</button>"
            )
            cards_html.append(
                f"""
                <div class="callout-card" data-card="{_esc(anchor_key)}" tabindex="0">
                  <span class="callout-badge">{display_idx}</span>
                  <div class="callout-body">
                    <span class="callout-label">{_esc(c.label)}</span>
                    <p class="callout-text">{_esc(c.script)}</p>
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

          <div class="slide-stage" data-stage="{_esc(slide.slide_id)}">
            <div class="shot-wrap">
              <img
                src="{data_uri}"
                alt="{_esc(slide.title)} Cloud Console view"
                class="shot-img"
                data-zoomable="true"
              />
              <div class="overlay-layer">
                {''.join(anchors_html)}
              </div>
            </div>
            <svg class="connector-svg" aria-hidden="true"></svg>
            <div class="side-callouts">
              {''.join(cards_html)}
            </div>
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
        cols_cls = "topic-cards-grid cols-3" if len(cards) == 3 else "topic-cards-grid"
        return f"""
        <section class="slide card-section" id="{_esc(sec_id)}">
          <div class="slide-head">
            <div class="slide-title-wrap">
              <span class="part-pill part-{part_num}">{_esc(part_label)}</span>
              <h2>{_esc(title)}</h2>
            </div>
          </div>
          <div class="{cols_cls}">
            {''.join(cards_html)}
          </div>
        </section>
        """

    # PART 1 · AGENT SIMULATION (CI / Pre-Launch): Slides 1-3
    slide_blocks.append(
        """
        <div class="chapter-banner chapter-sim" id="part-simulation">
          <div class="chapter-top">
            <span class="chapter-badge sim">PART 1 &middot; AGENT SIMULATION (CI / PRE-LAUNCH)</span>
            <span class="chapter-meta">Slides 1&ndash;3 &middot; Generate Sessions, Multi-Turn CI Gate &amp; Automatic Issue Clusters</span>
          </div>
          <p class="chapter-note">
            <strong>Console location:</strong> inside <code>Agents &rarr; Evaluation</code>
            (no separate &lsquo;Simulation&rsquo; sidebar button &mdash; <code>Starting prompt</code> +
            <code>Conversation plan</code> + <code>Agent data</code> + <code>Top issue clusters</code>
            <strong>IS Agent Simulation</strong>, created via <code>New experiment &rarr; Generate sessions</code>
            / <code>Simulate sessions</code> or CI <code>user_simulator_config</code>).
          </p>
        </div>
        """
    )
    slide_blocks.append(render_slide(SLIDES[0], 1))
    slide_blocks.append(render_slide(SLIDES[1], 2))
    slide_blocks.append(render_slide(SLIDES[2], 3))

    # PART 2 · AGENT OBSERVABILITY (CD / Live Runtime): Slides 4-13 + Sub-Tabs + Governance
    slide_blocks.append(
        """
        <div class="chapter-banner chapter-obs" id="part-observability">
          <div class="chapter-top">
            <span class="chapter-badge obs">PART 2 &middot; AGENT OBSERVABILITY (CD / LIVE RUNTIME)</span>
            <span class="chapter-meta">Slides 4&ndash;13 &amp; Live Tabs &middot; Dashboard, Models, Revisions, Traces, Topology, Sessions, Playground &amp; Governance</span>
          </div>
        </div>
        """
    )
    slide_blocks.append(render_slide(SLIDES[3], 4))
    slide_blocks.append(render_slide(SLIDES[4], 5))
    slide_blocks.append(
        render_card_section(
            sec_id="dashboard-subtabs",
            part_label="Part 2 · Agent Observability",
            part_num=2,
            title="Dashboard Sub-Tabs — Tools, Usage & Logs",
            cards=DASHBOARD_SUBTAB_CARDS,
        )
    )
    for idx in range(5, len(SLIDES)):
        slide_blocks.append(render_slide(SLIDES[idx], idx + 1))
    slide_blocks.append(
        render_card_section(
            sec_id="runtime-governance",
            part_label="Part 2 · Agent Observability",
            part_num=4,
            title="Runtime Governance & Memory — Identity, Security & Memories",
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
      --coral: #EA580C;
      --coral-strong: #EF4444;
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
      line-height: 1.48;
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
      background: var(--coral-strong);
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
      max-width: 1360px;
      margin: 0 auto;
      padding: 18px 18px 56px;
    }}

    /* Compact Teleprompter Header */
    .hero {{
      background: linear-gradient(135deg, #0B192C 0%, #172B4D 100%);
      color: #F8FAFC;
      border-radius: 14px;
      padding: 20px 24px;
      margin-bottom: 18px;
      box-shadow: 0 8px 24px rgba(11, 25, 44, 0.16);
    }}
    .hero-top {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }}
    .hero h1 {{
      margin: 0;
      font-size: 23px;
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
      margin-bottom: 12px;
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
      padding: 9px 14px;
      color: #F8FAFC;
      text-decoration: none;
      display: flex;
      flex-direction: column;
      gap: 2px;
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
    .roadmap-name {{ font-size: 13px; font-weight: 700; }}

    /* Bold Chapter Dividers */
    .chapter-banner {{
      border-radius: 12px;
      padding: 12px 18px;
      margin: 22px 0 14px;
      border: 1px solid var(--border);
    }}
    .chapter-sim {{
      background: linear-gradient(90deg, #FEF2F2 0%, #FFFFFF 100%);
      border-left: 5px solid var(--coral-strong);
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
      margin: 6px 0 0;
      font-size: 12.8px;
      color: #1E293B;
      line-height: 1.45;
    }}
    .chapter-note code {{
      background: rgba(15, 23, 42, 0.07);
      padding: 1px 5px;
      border-radius: 4px;
      font-size: 11.8px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}

    /* Slide Card */
    .slide {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px 22px 20px;
      margin-bottom: 18px;
      box-shadow: var(--shadow);
    }}
    .slide-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 10px;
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
      font-size: 18.5px;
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

    /* Teleprompter SAY Line */
    .opening-script {{
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-left: 4px solid var(--blue);
      border-radius: 8px;
      padding: 9px 14px;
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
      font-size: 14.5px;
      font-weight: 600;
      color: #0F172A;
    }}

    /* 2-Column Interactive Stage: Screenshot Left + 1..N Cards Right + SVG Connectors */
    .slide-stage {{
      position: relative;
      display: grid;
      grid-template-columns: minmax(0, 1.92fr) minmax(290px, 1fr);
      gap: 38px;
      align-items: start;
    }}
    .shot-wrap {{
      position: relative;
      background: #0F172A;
      border-radius: 10px;
      padding: 6px;
      border: 1px solid #1E293B;
      z-index: 1;
    }}
    .shot-img {{
      display: block;
      width: 100%;
      height: auto;
      border-radius: 6px;
      cursor: zoom-in;
    }}
    .overlay-layer {{
      position: absolute;
      inset: 6px;
      pointer-events: none;
    }}
    .hl-box {{
      position: absolute;
      pointer-events: auto;
      padding: 0;
      margin: 0;
      border: 2px solid rgba(239, 68, 68, 0.72);
      background: rgba(239, 68, 68, 0.05);
      border-radius: 6px;
      box-shadow: 0 0 0 1px rgba(15, 23, 42, 0.45);
      cursor: pointer;
      transition: opacity 0.16s ease, border-color 0.16s ease, background 0.16s ease, box-shadow 0.16s ease;
    }}
    .hl-box:focus-visible {{
      outline: 2px solid #FFFFFF;
      outline-offset: 1px;
    }}
    .hl-num {{
      position: absolute;
      top: -10px;
      left: -10px;
      width: 21px;
      height: 21px;
      border-radius: 999px;
      background: var(--coral-strong);
      color: #FFFFFF;
      border: 1.5px solid #FFFFFF;
      font-size: 11px;
      font-weight: 900;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 2px 5px rgba(0, 0, 0, 0.4);
      line-height: 1;
    }}
    .hl-num.inside {{
      top: 3px;
      left: 3px;
    }}

    /* Unobstructive SVG Bezier Connector Layer */
    .connector-svg {{
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      pointer-events: none;
      z-index: 3;
      overflow: visible;
    }}
    .conn-path {{
      fill: none;
      stroke: rgba(234, 88, 12, 0.36);
      stroke-width: 1.5;
      stroke-dasharray: 4 3;
      stroke-linecap: round;
      transition: opacity 0.16s ease, stroke 0.16s ease, stroke-width 0.16s ease;
    }}
    .conn-dot {{
      fill: rgba(234, 88, 12, 0.55);
      transition: opacity 0.16s ease, fill 0.16s ease;
    }}

    /* Right-Side Stacked Numbered Teleprompter Cards */
    .side-callouts {{
      position: relative;
      z-index: 4;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .callout-card {{
      display: flex;
      align-items: flex-start;
      gap: 10px;
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-left: 3px solid rgba(234, 88, 12, 0.45);
      border-radius: 9px;
      padding: 10px 12px;
      cursor: pointer;
      transition: border-color 0.16s ease, background 0.16s ease, box-shadow 0.16s ease, opacity 0.16s ease;
    }}
    .callout-card:focus-visible {{
      outline: 2px solid var(--blue);
      outline-offset: 1px;
    }}
    .callout-badge {{
      flex: 0 0 auto;
      width: 22px;
      height: 22px;
      border-radius: 999px;
      background: var(--coral-strong);
      color: #FFFFFF;
      font-weight: 900;
      font-size: 12px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      margin-top: 1px;
    }}
    .callout-body {{
      min-width: 0;
    }}
    .callout-label {{
      display: block;
      font-size: 13px;
      font-weight: 800;
      color: var(--ink);
      margin-bottom: 2px;
    }}
    .callout-text {{
      margin: 0;
      font-size: 13px;
      color: #334155;
      line-height: 1.42;
    }}

    /* Interactive Hover / Click-Pin Focus State */
    .slide-stage.has-focus .hl-box {{ opacity: 0.28; }}
    .slide-stage.has-focus .hl-box.is-active {{
      opacity: 1;
      border-color: #EF4444;
      background: rgba(239, 68, 68, 0.13);
      box-shadow: 0 0 0 2px rgba(255, 255, 255, 0.75), 0 0 14px rgba(239, 68, 68, 0.45);
      z-index: 5;
    }}
    .slide-stage.has-focus .callout-card {{ opacity: 0.58; }}
    .slide-stage.has-focus .callout-card.is-active {{
      opacity: 1;
      background: #FFF7ED;
      border-color: #FDBA74;
      border-left-color: var(--coral-strong);
      box-shadow: 0 4px 14px rgba(234, 88, 12, 0.14);
    }}
    .slide-stage.has-focus .conn-path {{ opacity: 0.14; }}
    .slide-stage.has-focus .conn-path.is-active {{
      opacity: 0.95;
      stroke: #EA580C;
      stroke-width: 2.2;
      stroke-dasharray: none;
    }}
    .slide-stage.has-focus .conn-dot {{ opacity: 0.14; }}
    .slide-stage.has-focus .conn-dot.is-active {{
      opacity: 1;
      fill: #EA580C;
    }}

    .presenter-cue {{
      margin-top: 12px;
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
    .topic-cards-grid.cols-3 {{
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }}
    .topic-card {{
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-left: 3px solid var(--coral-strong);
      border-radius: 10px;
      padding: 11px 14px;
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
      font-size: 14.5px;
      font-weight: 800;
    }}
    .card-say {{
      margin: 0;
      font-size: 13.3px;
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

    /* Responsive Narrow Viewport Fallback: Clean Vertical Stack, No Broken Lines */
    @media (max-width: 960px) {{
      .slide-stage {{
        grid-template-columns: 1fr;
        gap: 14px;
      }}
      .connector-svg {{ display: none !important; }}
      .roadmap-bar, .cheat-grid, .topic-cards-grid, .topic-cards-grid.cols-3 {{
        grid-template-columns: 1fr;
      }}
    }}

    @media print {{
      @page {{ size: landscape; margin: 10mm; }}
      body {{ background: #FFFFFF; }}
      .topbar, .lightbox, .connector-svg {{ display: none !important; }}
      .container {{ max-width: 100%; padding: 0; }}
      .slide-stage {{ grid-template-columns: 1.65fr 1fr; gap: 16px; }}
      .hero, .slide, .cheatsheet {{
        box-shadow: none !important;
        page-break-after: always;
        break-after: page;
        margin-bottom: 0;
      }}
      .callout-card, .topic-card, .opening-script, .shot-wrap {{
        break-inside: avoid;
        page-break-inside: avoid;
      }}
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
      <a href="#sessions">Sessions</a>
      <a href="#playground">Playground</a>
      <a href="#runtime-governance">Governance</a>
      <a href="#live-cheatsheet">URLs</a>
    </nav>
    <button class="print-btn" type="button" onclick="window.print()">Print / PDF</button>
  </header>

  <main class="container">
    <section class="hero">
      <div class="hero-top">
        <h1>Northstar Retail Returns — Cloud Console Talk-Track</h1>
        <span class="hero-badge">17/17 Topics &middot; 11 Annotated Views &middot; PR #1 59.2% &rarr; PR #2 100.0%</span>
      </div>
      <div class="meta-chips">
        <span class="meta-chip">{PROJECT_ID}</span>
        <span class="meta-chip">{AGENT_NAME} ({LIVE_REVISION})</span>
        <span class="meta-chip">Engine {ENGINE_ID} · us-central1</span>
        <span class="meta-chip">{MODEL_NAME} @ global</span>
      </div>
      <div class="roadmap-bar">
        <a class="roadmap-pill sim" href="#part-simulation">
          <span class="roadmap-step">Part 1 &middot; Agent Simulation (CI / Pre-Launch)</span>
          <span class="roadmap-name">Agents &rarr; Evaluation: Generate Sessions, PR #1 FAIL vs PR #2 PASS &amp; Issue Clusters</span>
        </a>
        <a class="roadmap-pill obs" href="#part-observability">
          <span class="roadmap-step">Part 2 &middot; Agent Observability (CD / Live Runtime)</span>
          <span class="roadmap-name">Dashboard, Sub-Tabs, Revisions, Traces, Topology, Sessions, Playground &amp; Governance</span>
        </a>
      </div>
    </section>

    {body_sections}

    <section class="cheatsheet" id="live-cheatsheet">
      <h2>Live Demo URLs ({PROJECT_ID})</h2>
      <div class="cheat-grid">
        <div class="cheat-item">
          <a href="{_esc(URLS['pr1_fail'])}" target="_blank" rel="noopener">PR #1 FAIL (344754069912420352) &#8599;</a>
          <div class="cheat-desc">43.7% Task &middot; 87.0% Tool &middot; 5 Top Issue Clusters</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['pr2_pass'])}" target="_blank" rel="noopener">PR #2 PASS (7582038671096807424) &#8599;</a>
          <div class="cheat-desc">100.0% Task &middot; 93.6% Tool &middot; 0 Task clusters</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['dashboard'])}" target="_blank" rel="noopener">Runtime Dashboard ({ENGINE_ID}) &#8599;</a>
          <div class="cheat-desc">northstar-retail-returns &middot; {LIVE_REVISION}</div>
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
    <img id="lightbox-img" src="" alt="Expanded screenshot" />
  </div>

  <script>
    (function () {{
      var SVG_NS = "http://www.w3.org/2000/svg";

      function buildBezierPath(x1, y1, x2, y2) {{
        var dx = Math.max(28, (x2 - x1) * 0.5);
        var cx1 = x1 + dx * 0.7;
        var cx2 = x2 - dx * 0.6;
        return (
          "M " + x1.toFixed(1) + " " + y1.toFixed(1) +
          " C " + cx1.toFixed(1) + " " + y1.toFixed(1) +
          ", " + cx2.toFixed(1) + " " + y2.toFixed(1) +
          ", " + x2.toFixed(1) + " " + y2.toFixed(1)
        );
      }}

      function drawStageConnectors(stage) {{
        var svg = stage.querySelector(".connector-svg");
        if (!svg) return;
        if (window.innerWidth <= 960) {{
          svg.innerHTML = "";
          return;
        }}
        var sRect = stage.getBoundingClientRect();
        if (sRect.width <= 0 || sRect.height <= 0) return;

        svg.setAttribute("viewBox", "0 0 " + sRect.width + " " + sRect.height);
        svg.innerHTML = "";

        var activeKey = stage.getAttribute("data-active") || "";
        var anchors = stage.querySelectorAll("[data-anchor]");
        for (var i = 0; i < anchors.length; i++) {{
          var anchor = anchors[i];
          var key = anchor.getAttribute("data-anchor");
          var card = stage.querySelector('[data-card="' + key + '"]');
          if (!card) continue;

          var aRect = anchor.getBoundingClientRect();
          var cRect = card.getBoundingClientRect();
          if (aRect.width === 0 || cRect.width === 0) continue;

          var x1 = aRect.right - sRect.left;
          var y1 = (aRect.top + aRect.bottom) / 2 - sRect.top;
          var x2 = cRect.left - sRect.left;
          var y2 = (cRect.top + cRect.bottom) / 2 - sRect.top;

          var isAct = activeKey && activeKey === key;
          var path = document.createElementNS(SVG_NS, "path");
          path.setAttribute("d", buildBezierPath(x1, y1, x2, y2));
          path.setAttribute("data-conn", key);
          path.setAttribute("class", isAct ? "conn-path is-active" : "conn-path");
          svg.appendChild(path);

          var d1 = document.createElementNS(SVG_NS, "circle");
          d1.setAttribute("cx", x1.toFixed(1));
          d1.setAttribute("cy", y1.toFixed(1));
          d1.setAttribute("r", "3");
          d1.setAttribute("data-conn", key);
          d1.setAttribute("class", isAct ? "conn-dot is-active" : "conn-dot");
          svg.appendChild(d1);

          var d2 = document.createElementNS(SVG_NS, "circle");
          d2.setAttribute("cx", x2.toFixed(1));
          d2.setAttribute("cy", y2.toFixed(1));
          d2.setAttribute("r", "3");
          d2.setAttribute("data-conn", key);
          d2.setAttribute("class", isAct ? "conn-dot is-active" : "conn-dot");
          svg.appendChild(d2);
        }}
      }}

      function setStageFocus(stage, key) {{
        if (key) {{
          stage.classList.add("has-focus");
          stage.setAttribute("data-active", key);
        }} else {{
          stage.classList.remove("has-focus");
          stage.removeAttribute("data-active");
        }}
        var items = stage.querySelectorAll("[data-anchor], [data-card], [data-conn]");
        for (var i = 0; i < items.length; i++) {{
          var el = items[i];
          var elKey =
            el.getAttribute("data-anchor") ||
            el.getAttribute("data-card") ||
            el.getAttribute("data-conn");
          if (key && elKey === key) {{
            el.classList.add("is-active");
          }} else {{
            el.classList.remove("is-active");
          }}
        }}
      }}

      function wireStage(stage) {{
        var pinned = "";
        var targets = stage.querySelectorAll("[data-anchor], [data-card]");
        for (var i = 0; i < targets.length; i++) {{
          (function (el) {{
            var key = el.getAttribute("data-anchor") || el.getAttribute("data-card");
            el.addEventListener("mouseenter", function () {{
              if (!pinned) setStageFocus(stage, key);
            }});
            el.addEventListener("mouseleave", function () {{
              if (!pinned) setStageFocus(stage, "");
            }});
            el.addEventListener("focus", function () {{
              if (!pinned) setStageFocus(stage, key);
            }});
            el.addEventListener("blur", function () {{
              if (!pinned) setStageFocus(stage, "");
            }});
            el.addEventListener("click", function (ev) {{
              ev.stopPropagation();
              pinned = pinned === key ? "" : key;
              setStageFocus(stage, pinned);
            }});
          }})(targets[i]);
        }}

        var img = stage.querySelector(".shot-img");
        if (img) {{
          img.addEventListener("load", function () {{
            drawStageConnectors(stage);
          }});
        }}
        if (typeof ResizeObserver !== "undefined") {{
          var ro = new ResizeObserver(function () {{
            drawStageConnectors(stage);
          }});
          ro.observe(stage);
        }}
        drawStageConnectors(stage);
      }}

      function initAll() {{
        var stages = document.querySelectorAll(".slide-stage");
        for (var i = 0; i < stages.length; i++) {{
          wireStage(stages[i]);
        }}
        window.addEventListener("resize", function () {{
          for (var j = 0; j < stages.length; j++) {{
            drawStageConnectors(stages[j]);
          }}
        }});
        window.addEventListener("load", function () {{
          for (var j = 0; j < stages.length; j++) {{
            drawStageConnectors(stages[j]);
          }}
        }});

        var lb = document.getElementById("lightbox");
        var lbImg = document.getElementById("lightbox-img");
        var imgs = document.querySelectorAll('img[data-zoomable="true"]');
        for (var k = 0; k < imgs.length; k++) {{
          imgs[k].addEventListener("click", function (ev) {{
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
      }}

      if (document.readyState === "loading") {{
        document.addEventListener("DOMContentLoaded", initAll);
      }} else {{
        initAll();
      }}
    }})();
  </script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 3. Optional Landscape PDF Export (Skipped under --html-only)
# ---------------------------------------------------------------------------

class TalkTrackPDF(FPDF if FPDF is not None else object):  # type: ignore[misc]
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
            f"Northstar Retail Returns  ·  Google Cloud Agent Platform Talk-Track  ·  Project {PROJECT_ID}",
            align="L",
        )
        self.set_xy(215, 207.5)
        self.cell(52.4, 4, f"Page {page_num} of {total_pages}", align="R")


def build_pdf(annotated_paths: dict[str, Path], out_pdf: Path) -> None:
    pdf = TalkTrackPDF()
    total_pages = len(SLIDES)
    page_w = 279.4
    margin_x = 12.0
    content_w = page_w - 2 * margin_x

    for slide_idx, slide in enumerate(SLIDES, start=1):
        pdf.add_page()
        pdf.set_xy(margin_x, 12)
        pdf.set_font("LatoHeavy", "", 14)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(content_w, 7, slide.title)
        png_path = annotated_paths[slide.slide_id]
        with Image.open(png_path) as im:
            iw, ih = im.size
        aspect = iw / ih
        draw_h = 130.0
        draw_w = min(content_w, draw_h * aspect)
        draw_h = draw_w / aspect
        pdf.image(
            io.BytesIO(_encode_pdf_image_bytes(png_path)),
            x=margin_x + (content_w - draw_w) / 2,
            y=24,
            w=draw_w,
            h=draw_h,
        )
        pdf.draw_footer(slide_idx, total_pages)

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
        help="Regenerate ONLY console_talk_track.html (leaves console_talk_track.pdf untouched).",
    )
    parser.add_argument(
        "--redraw-screenshots",
        action="store_true",
        help="Redraw all QA preview PNGs in artifacts/annotated_screenshots/.",
    )
    args = parser.parse_args()

    annotated_paths: dict[str, Path] = {}
    redrawn = 0
    for slide in SLIDES:
        existing_png = ANNOTATED_DIR / slide.out_png
        if args.html_only and not args.redraw_screenshots and existing_png.exists():
            annotated_paths[slide.slide_id] = existing_png
        else:
            out_png = annotate_screenshot(slide)
            annotated_paths[slide.slide_id] = out_png
            redrawn += 1
            print(f"  [ok] {out_png.name} ({out_png.stat().st_size / 1024:.1f} KB)")

    if redrawn == 0:
        print(f"Reused {len(annotated_paths)} QA preview screenshots in {ANNOTATED_DIR}.")

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Building side-column interactive HTML talk-track deck...")
    html_content = build_html()
    HTML_OUT.write_text(html_content, encoding="utf-8")
    _ensure_symlink(HTML_SYMLINK, HTML_OUT)
    print(f"  [ok] {HTML_OUT} ({HTML_OUT.stat().st_size / (1024 * 1024):.2f} MB)")

    if args.html_only:
        print("Skipping PDF generation (--html-only); existing PDF left untouched.")
        return

    print("Building landscape PDF talk-track deck...")
    build_pdf(annotated_paths, PDF_OUT)
    _ensure_symlink(PDF_SYMLINK, PDF_OUT)
    print(f"  [ok] {PDF_OUT} ({PDF_OUT.stat().st_size / (1024 * 1024):.2f} MB)")


if __name__ == "__main__":
    main()
