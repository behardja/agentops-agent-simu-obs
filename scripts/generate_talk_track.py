#!/usr/bin/env python3
"""Generate annotated Cloud Console screenshots and customer-facing Talk-Track Deck (HTML + PDF).

Reads the 8 verified Cloud Console screenshots from ``../../screenshots/`` (skipping
unrelated chat captures and legacy blank captures), draws pixel-accurate anti-aliased
coral-red highlight boxes and numbered badges, and generates:
  - ``artifacts/annotated_screenshots/*.png`` (8 full-resolution annotated PNGs for visual QA)
  - ``artifacts/console_talk_track.html`` (+ root symlink ``../../console_talk_track.html``)
  - ``artifacts/console_talk_track.pdf`` (+ root symlink ``../../console_talk_track.pdf``)

Run with system Python 3 (which includes Pillow and fpdf2):
    python3 scripts/generate_talk_track.py
"""

from __future__ import annotations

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
    subtitle: str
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
    tagline: str
    script: str
    point_at: str
    console_url: str
    console_label: str


# ---------------------------------------------------------------------------
# Slide & Talk-Track Content (17/17 Requested Topics Covered)
# ---------------------------------------------------------------------------

SLIDES: list[SlideSpec] = [
    SlideSpec(
        slide_id="sim-experiment",
        part="Part 1 · Pre-Launch Quality Gate",
        part_num=1,
        topic_tag="Evaluation (Pre-Launch CI Simulation)",
        title="Evaluation — Pre-Launch CI Agent Simulation",
        subtitle="Multi-turn user simulation scoring every pull request before it ever reaches production",
        source_png="Screenshot 2026-12-07 2.50.09 PM.png",
        out_png="01_sim_experiment.png",
        console_url=URLS["pr1_fail"],
        console_label="Open PR #1 FAIL (8752886613282914304)",
        extra_links=[
            ("Open PR #2 PASS (6074370734904311808)", URLS["pr2_pass"]),
            ("All Evaluations (global)", URLS["evals_list"]),
        ],
        opening_script=(
            "Before a single line of agent code reaches customers, Vertex AI Agent Evaluation "
            "runs realistic multi-turn user simulations against our agent in CI. "
            "Every pull request gets objective task-success and tool-use scores right here in Cloud Console, "
            "turning policy enforcement into an automated release gate."
        ),
        callouts=[
            Callout(
                num=1,
                box=(528, 196, 1185, 252),
                anchor="ml",
                label="Headline Multi-Turn Evaluation Scores",
                script=(
                    "Here we're looking at the release gate metrics: Multi-turn Task Success and Tool Use Quality. "
                    "Notice how the agent can call tools cleanly yet still fail business policy — catching subtle "
                    "prompt regressions that traditional unit tests completely miss."
                ),
                radius=14,
            ),
            Callout(
                num=2,
                box=(528, 256, 1785, 310),
                anchor="mr",
                label="Top Issue Clusters Bar",
                script=(
                    "Instead of reading dozens of raw transcripts, the platform automatically groups every failure "
                    "into actionable clusters like Constraint Violation and Hallucination of Missing Information. "
                    "One click on All clusters shows the exact root cause behind a blocked pull request."
                ),
                radius=14,
            ),
            Callout(
                num=3,
                box=(1270, 404, 1655, 616),
                anchor="tr",
                label="Agent Data & Tool-Call Trace Pills",
                script=(
                    "Inside every simulated scenario, you can see the full multi-turn trajectory — every turn count, "
                    "tool invocation like lookup_order and check_inventory, and raw tool result — side by side "
                    "with the final customer response."
                ),
                radius=16,
            ),
            Callout(
                num=4,
                box=(2036, 404, 2236, 508),
                anchor="tr",
                label="Adaptive Per-Case Rubric Score",
                script=(
                    "Each scenario is scored against adaptive rubrics tailored to that customer persona, showing "
                    "exact pass ratios like 2/3 and flagging the specific issue count so engineers fix the right behavior fast."
                ),
                radius=14,
            ),
        ],
        presenter_cue=(
            "Live 12-scenario demo comparison: Click PR #1 FAIL (8752886613282914304 — 59.2% Task Success, "
            "81.2% Tool Use, 4 failure clusters) then switch to PR #2 PASS (6074370734904311808 — 100.0% Task "
            "Success, 94.4% Tool Use, 0 clusters) after tightening the policy prompt."
        ),
    ),
    SlideSpec(
        slide_id="sim-clusters",
        part="Part 1 · Pre-Launch Quality Gate",
        part_num=1,
        topic_tag="Evaluation (Issue Clusters & Loss Analysis)",
        title="Evaluation — Automatic Issue Clusters & Failure Taxonomy",
        subtitle="AI-powered loss analysis explaining why a pull request failed — with 1-click trace drill-down",
        source_png="Screenshot 2026-12-07 2.50.42 PM.png",
        out_png="02_sim_clusters.png",
        console_url=URLS["pr1_fail"],
        console_label="Open PR #1 Clusters (8752886613282914304)",
        extra_links=[("Compare PR #2 PASS (0 Clusters)", URLS["pr2_pass"])],
        opening_script=(
            "Clicking into All clusters brings us to Automatic Loss Analysis, where an LLM judge categorizes "
            "every failed conversation into a structured enterprise failure taxonomy. "
            "Engineers immediately see why the weak policy failed and can jump straight to the offending trace."
        ),
        callouts=[
            Callout(
                num=1,
                box=(434, 92, 748, 154),
                anchor="mr",
                label="Clusters & Taxonomy Views",
                script=(
                    "You can inspect failures either as prioritized Issue Clusters or through the full Failure Taxonomy. "
                    "This gives engineering leaders a consistent vocabulary — Instruction Following, Hallucination, "
                    "and Tool Calling — across every agent in the organization."
                ),
                radius=14,
            ),
            Callout(
                num=2,
                box=(452, 252, 1126, 316),
                anchor="mr",
                label="Constraint Violation Cluster Header",
                script=(
                    "Right at the top, the platform flags Constraint Violation under Instruction Following as our "
                    "#1 failure mode. In our full 12-scenario PR #1 run, this single cluster surfaces 8 policy violations "
                    "where the agent approved ineligible returns or acted without confirmation."
                ),
                radius=14,
            ),
            Callout(
                num=3,
                box=(492, 428, 1352, 606),
                anchor="mr",
                label="Auto-Generated Judge Rationale",
                script=(
                    "Look at the rationale: the judge explains in plain English that the agent violated the "
                    "'Confirm before acting' rule by calling process_return before getting explicit customer consent. "
                    "That tells the developer the exact prompt instruction to fix — zero guesswork."
                ),
                radius=16,
            ),
            Callout(
                num=4,
                box=(1342, 322, 1502, 386),
                anchor="mr",
                label="1-Click 'See trace' Deep Link",
                script=(
                    "Every single failed example includes a direct See trace link into the full conversation turn log. "
                    "In one click, a developer verifies the exact tool payload and response that triggered the violation."
                ),
                radius=14,
            ),
            Callout(
                num=5,
                box=(460, 1142, 1222, 1208),
                anchor="mr",
                label="Hallucination of Missing Information Cluster",
                script=(
                    "Right below, the platform also catches Hallucination of Missing Information — where the agent "
                    "invented a 'within 24 hours' refund guarantee that never existed in our policy or tool response. "
                    "Once we tighten the system prompt in PR #2, every single one of these clusters drops to zero."
                ),
                radius=14,
            ),
        ],
    ),
    SlideSpec(
        slide_id="dashboard-overview",
        part="Part 2 · Production Command Center",
        part_num=2,
        topic_tag="northstar-retail-returns · Dashboard · Overview",
        title="northstar-retail-returns — Dashboard & Overview",
        subtitle="Single-pane production command center for our live managed Agent Engine runtime",
        source_png="Screenshot 2026-12-07 3.10.35 PM.png",
        out_png="03_dashboard_overview.png",
        console_url=URLS["dashboard"],
        console_label="Open Runtime Dashboard",
        extra_links=[("Open Quality Drift Alert", URLS["drift_alert"])],
        opening_script=(
            "Once PR #2 passes simulation and ships to Agent Runtime, northstar-retail-returns gets a built-in "
            "production command center with zero custom dashboard engineering. "
            "From one screen, SRE and product teams track live customer sessions, latency, token burn, and alerts."
        ),
        callouts=[
            Callout(
                num=1,
                box=(412, 212, 2036, 268),
                anchor="mr",
                label="northstar-retail-returns Top Navigation",
                script=(
                    "Across the top of northstar-retail-returns, every lifecycle capability lives under one roof: "
                    "Dashboard, Revisions, Traces, Identity, Topology, Security, Sessions, Playground, Memories, and Evaluation."
                ),
                radius=14,
            ),
            Callout(
                num=2,
                box=(412, 272, 754, 570),
                anchor="bl",
                label="Dashboard Observability Sub-Navigation",
                script=(
                    "Inside the Dashboard tab, the left rail organizes real-time observability into six dedicated views: "
                    "Overview, Evaluation (live online quality), Models, Tools, Usage, and Logs."
                ),
                radius=16,
            ),
            Callout(
                num=3,
                box=(792, 404, 2438, 588),
                anchor="tl",
                label="Live Customer Traffic KPI Strip",
                script=(
                    "At a glance, Overview surfaces real production traffic — 91 active sessions, an average of "
                    "2.4 turns per session, and 218 agent invocations — showing how customers actually engage in multi-turn conversations."
                ),
                radius=16,
            ),
            Callout(
                num=4,
                box=(798, 792, 2438, 996),
                anchor="tl",
                label="OpenTelemetry Latency & Token Telemetry",
                script=(
                    "Below that, native OpenTelemetry instrumentation reports P95 agent latency alongside exact "
                    "input and output token volume — giving FinOps and engineering teams instant visibility into speed and cost."
                ),
                radius=16,
            ),
            Callout(
                num=5,
                box=(2132, 342, 2445, 400),
                anchor="ml",
                label="Recommended Alerts & Quality Drift Hooks",
                script=(
                    "Clicking Recommended Alerts wires these live metrics straight into Cloud Monitoring alerting policies — "
                    "including our custom Quality Drift Alert that pages the team if online evaluation drops below 80%."
                ),
                radius=14,
            ),
        ],
    ),
    SlideSpec(
        slide_id="revisions",
        part="Part 3 · Safe Releases, Tracing & Topology",
        part_num=3,
        topic_tag="Revisions",
        title="Revisions — Immutable Versions & Instant Rollback",
        subtitle="Zero-downtime prompt and code releases with built-in traffic splitting and instant recovery",
        source_png="Screenshot 2026-12-07 2.25.22 PM.png",
        out_png="04_revisions.png",
        console_url=URLS["runtime_overview"],
        console_label="Open Runtime Revisions",
        opening_script=(
            "Moving to the Revisions tab, every deployment of northstar-retail-returns creates an immutable, "
            "numbered runtime revision — just like Cloud Run for AI agents. "
            "That means teams can canary a new prompt or model on 10% of traffic and roll back in one click if quality dips."
        ),
        callouts=[
            Callout(
                num=1,
                box=(442, 342, 2468, 536),
                anchor="tl",
                label="Active Traffic & Revision Status Summary",
                script=(
                    "The summary bar confirms we are serving 100% of live traffic on Latest revision 3 out of 3 "
                    "deployed revisions, with traffic split mode cleanly visible at the top of the page."
                ),
                radius=16,
            ),
            Callout(
                num=2,
                box=(2224, 582, 2478, 646),
                anchor="ml",
                label="Manage Traffic (Canary & 1-Click Rollback)",
                script=(
                    "Clicking Manage traffic lets release engineers shift traffic percentages between revisions — "
                    "for example running a 90/10 canary on a new Gemini model or immediately pinning 100% back to a known-good version."
                ),
                radius=14,
            ),
            Callout(
                num=3,
                box=(446, 762, 2046, 938),
                anchor="mr",
                label="Immutable Version History Table",
                script=(
                    "Notice how runtimeRevisions/3 (our hardened fixed-policy build on gemini-4-hydrogen) sits cleanly "
                    "above revisions 2 and 1, giving auditors a full deployment trail and ops teams instant rollback targets."
                ),
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-list",
        part="Part 3 · Safe Releases, Tracing & Topology",
        part_num=3,
        topic_tag="Traces (Session / Trace / Span Explorer)",
        title="Traces — Multi-Turn Invocations & Instant Error Surfacing",
        subtitle="End-to-end distributed tracing from multi-turn sessions down to individual tool faults",
        source_png="Screenshot 2026-12-07 2.24.47 PM.png",
        out_png="05_traces_list.png",
        console_url=URLS["traces"],
        console_label="Open Cloud Traces Explorer",
        opening_script=(
            "When a customer reports a slow response or failed return, Traces gives SREs complete visibility "
            "into every production invocation without adding manual print debugging. "
            "Every session, latency outlier, token count, and backend error is indexed automatically."
        ),
        callouts=[
            Callout(
                num=1,
                box=(432, 362, 1398, 458),
                anchor="mr",
                label="Session, Trace & Span Granularity Switcher",
                script=(
                    "Notice the three native agent views: Session view groups an entire multi-turn conversation, "
                    "Trace view isolates a single user turn, and Span view drills straight into individual LLM or tool calls."
                ),
                radius=14,
            ),
            Callout(
                num=2,
                box=(452, 1042, 2248, 1160),
                anchor="mr",
                label="Surfaced Backend Tool Errors (Red Badges)",
                script=(
                    "Right here, two red Error rows jump off the screen — capturing deliberate upstream OMS and "
                    "warehouse 503 outages so ops teams immediately distinguish backend tool failures from model hallucinations."
                ),
                radius=14,
            ),
            Callout(
                num=3,
                box=(1582, 642, 1948, 1002),
                anchor="tr",
                label="Per-Invocation Duration & Token Cost",
                script=(
                    "Side-by-side Duration and Token usage columns let you spot expensive or slow turns in seconds — "
                    "showing exactly which customer requests burned 5,000+ tokens or breached your latency SLO."
                ),
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-graph",
        part="Part 3 · Safe Releases, Tracing & Topology",
        part_num=3,
        topic_tag="Traces (Execution Graph)",
        title="Traces — Visual Execution Graph (DAG) & Tool Inspector",
        subtitle="Inspecting the exact reasoning loop between Gemini and backend enterprise APIs",
        source_png="Screenshot 2026-12-07 2.25.03 PM.png",
        out_png="06_traces_graph.png",
        console_url=URLS["traces"],
        console_label="Open Trace Graph in Console",
        opening_script=(
            "Clicking any trace opens the visual Execution Graph, turning an opaque AI reasoning loop into "
            "a clear directed flow diagram. "
            "You can literally watch the agent plan, invoke a backend tool, and synthesize the final answer."
        ),
        callouts=[
            Callout(
                num=1,
                box=(592, 16, 1268, 86),
                anchor="mr",
                label="Trace Header KPIs (Latency, Spans, Tokens)",
                script=(
                    "At the top, the trace summary gives the exact bill of materials for this turn: 5.06 seconds "
                    "end-to-end across 5 spans, consuming 5.3K input tokens and 340 output tokens."
                ),
                radius=14,
            ),
            Callout(
                num=2,
                box=(282, 192, 2038, 552),
                anchor="tl",
                label="Live Agent Reasoning DAG",
                script=(
                    "Here is the live reasoning flow: invoke_workflow calls our agent, Gemini generates a tool call "
                    "in 1.57s, executes process_return in 680 microseconds, and then calls Gemini a second time "
                    "to draft the grounded customer confirmation."
                ),
                radius=18,
            ),
            Callout(
                num=3,
                box=(162, 742, 998, 812),
                anchor="mr",
                label="Span Inspector Tabs (Attributes, Logs, Stacktraces)",
                script=(
                    "Selecting any node — here execute_tool process_return — opens structured Attributes, Logs & Events, "
                    "and Stacktraces so developers debug tool failures with the exact same precision as microservices."
                ),
                radius=14,
            ),
            Callout(
                num=4,
                box=(2200, 822, 2496, 882),
                anchor="ml",
                label="GenAI Attributes Filter Toggle",
                script=(
                    "Toggling GenAI attributes only filters out low-level infrastructure noise and surfaces OpenTelemetry "
                    "GenAI semantic conventions like model name, tool name, and token counts."
                ),
                radius=14,
            ),
        ],
    ),
    SlideSpec(
        slide_id="traces-timeline",
        part="Part 3 · Safe Releases, Tracing & Topology",
        part_num=3,
        topic_tag="Traces (Timeline & PII Telemetry Hygiene)",
        title="Traces — Execution Timeline Waterfall & PII-Safe Telemetry",
        subtitle="Pinpointing LLM vs. API bottlenecks while keeping customer PII out of observability spans",
        source_png="Screenshot 2026-12-07 2.25.09 PM.png",
        out_png="07_traces_timeline.png",
        console_url=URLS["traces"],
        console_label="Open Trace Timeline in Console",
        opening_script=(
            "Switching the same trace from Graph to Timeline reveals the critical-path waterfall AND lets us "
            "highlight an enterprise security detail CISOs always ask about: zero customer PII leaking into trace spans."
        ),
        callouts=[
            Callout(
                num=1,
                box=(2272, 18, 2504, 80),
                anchor="bl",
                label="Graph / Timeline View Switcher",
                script=(
                    "Engineers can flip seamlessly between the structural Graph view and this timing Waterfall view "
                    "to pinpoint exactly where every millisecond of latency went."
                ),
                radius=14,
            ),
            Callout(
                num=2,
                box=(162, 168, 2502, 372),
                anchor="bl",
                label="Critical-Path Latency Waterfall",
                script=(
                    "Look how clearly the waterfall separates model latency from backend API latency: our two "
                    "gemini-4-hydrogen calls took 1.57s and 3.13s, while process_return executed in just 680 microseconds — "
                    "proving immediately where to optimize."
                ),
                radius=16,
            ),
            Callout(
                num=3,
                box=(162, 934, 2065, 1236),
                anchor="mr",
                label="PII-Safe OpenTelemetry Span Attributes",
                script=(
                    "Notice what is — and isn't — in the span attributes below: we capture full cloud platform, region, "
                    "model, and latency telemetry, with zero raw customer prompts or PII recorded because message content "
                    "capture is turned off by policy."
                ),
                radius=16,
            ),
        ],
    ),
    SlideSpec(
        slide_id="topology",
        part="Part 3 · Safe Releases, Tracing & Topology",
        part_num=3,
        topic_tag="Topology",
        title="Topology — Auto-Discovered Agent & Service Dependency Graph",
        subtitle="Zero-config fleet discovery connecting agents, models, tools, alerts, and Golden Signals",
        source_png="Screenshot 2026-12-07 2.22.43 PM.png",
        out_png="08_topology.png",
        console_url=URLS["topology"],
        console_label="Open Agent Topology",
        extra_links=[("Open Agent Registry", URLS["registry"])],
        opening_script=(
            "Finally, Topology gives platform teams a bird's-eye map of every agent running across Google Cloud — "
            "automatically discovered from live telemetry without anyone maintaining a manual architecture diagram."
        ),
        callouts=[
            Callout(
                num=1,
                box=(680, 610, 1520, 1080),
                anchor="tl",
                label="Auto-Discovered Agent Node",
                script=(
                    "Right on the canvas, Cloud Console automatically discovered northstar-retail-returns as a live "
                    "agent workload — ready to visualize its downstream edges to Gemini and enterprise tool backends."
                ),
                radius=22,
            ),
            Callout(
                num=2,
                box=(442, 212, 938, 274),
                anchor="mr",
                label="Live Trace Activity Indicator",
                script=(
                    "Topology draws dependency edges dynamically from real OpenTelemetry traffic in the active time window, "
                    "so you always see the true runtime architecture rather than a stale static diagram."
                ),
                radius=14,
            ),
            Callout(
                num=3,
                box=(1938, 312, 2478, 1188),
                anchor="tl",
                label="App Hub Registration, Alerts & Golden Signals",
                script=(
                    "Clicking the agent node opens the App Hub inspector on the right — letting platform teams register "
                    "the agent as a governed enterprise workload and view Recent alerts alongside Traffic, Error Rate, "
                    "P95 Latency, and Saturation in one place."
                ),
                radius=18,
            ),
        ],
        presenter_cue=(
            "Pre-demo tip (T-15m): Topology edges populate from traffic in the last hour. Run "
            "'uv run python scripts/prepopulate_observability.py --sessions 10' 15 minutes before the meeting "
            "so live edges connecting northstar-retail-returns → gemini-4-hydrogen and tool spans render cleanly."
        ),
    ),
]


DASHBOARD_SUBTAB_CARDS: list[TopicCard] = [
    TopicCard(
        topic="Evaluation (Dashboard / Online Monitor)",
        parent_section="Dashboard → Evaluation",
        tagline="Continuous post-launch quality scoring & drift detection on live traffic",
        script=(
            "Inside Dashboard → Evaluation, our Online Monitor continuously samples live customer traces and "
            "scores them automatically with the same task-success and tool-use rubrics we used in CI. "
            "If production quality ever drifts below 80%, Cloud Monitoring fires our Quality Drift Alert before "
            "customers flood support."
        ),
        point_at="Point at the live Online Monitor score trend (ID 996808445648699392) and linked Drift Alert (1199465423024850191).",
        console_url=URLS["online_monitors"],
        console_label="Open Online Monitors",
    ),
    TopicCard(
        topic="Models",
        parent_section="Dashboard → Models",
        tagline="Per-model latency, error rates, and token breakdown across Gemini calls",
        script=(
            "The Models view isolates every LLM invocation made by northstar-retail-returns — tracking "
            "gemini-4-hydrogen throughput, P95 latency, error rate, and input-vs-output token balance. "
            "When you upgrade models or test a lighter tier, this tab immediately shows the real latency and cost impact."
        ),
        point_at="Highlight gemini-4-hydrogen call volume, median/P95 latency, and 0% model error rate.",
        console_url=URLS["dashboard"],
        console_label="Open Dashboard → Models",
    ),
    TopicCard(
        topic="Tools",
        parent_section="Dashboard → Tools",
        tagline="Real-time health, call frequency, and fault isolation for every enterprise API tool",
        script=(
            "Under Tools, every registered function — lookup_order, check_inventory, and process_return — is "
            "monitored individually for invocation volume, latency, and exception rate. "
            "That makes it obvious in seconds when an upstream OMS or warehouse 503 outage is degrading the agent."
        ),
        point_at="Show the 3 retail tools side by side and note how 503 faults surface cleanly on lookup_order / check_inventory.",
        console_url=URLS["dashboard"],
        console_label="Open Dashboard → Tools",
    ),
    TopicCard(
        topic="Usage",
        parent_section="Dashboard → Usage",
        tagline="Session volume, token consumption, and FinOps cost attribution over time",
        script=(
            "Usage gives engineering and FinOps teams a clean time-series view of session volume and token burn "
            "across the agent lifecycle. Combined with our custom billing labels "
            "(agent=retail_returns_assistant, env=demo, variant=fixed), finance teams can attribute AI spend "
            "directly back to the exact agent, environment, and release variant."
        ),
        point_at="Point to total input/output token trends and mention cost-center attribution via runtime labels.",
        console_url=URLS["dashboard"],
        console_label="Open Dashboard → Usage",
    ),
    TopicCard(
        topic="Logs",
        parent_section="Dashboard → Logs",
        tagline="Structured Cloud Logging correlated directly with every trace and revision",
        script=(
            "Finally, Logs streams structured runtime and tool execution logs directly inside the agent view, "
            "automatically correlated by trace ID and revision number. "
            "Engineers can filter for WARNING or ERROR entries without ever leaving the Agent Engine console."
        ),
        point_at="Filter severity to ERROR to jump straight to the upstream ORDER_SERVICE_503 / INVENTORY_503 log lines.",
        console_url=URLS["logs"],
        console_label="Open Cloud Logs",
    ),
]


RUNTIME_GOVERNANCE_CARDS: list[TopicCard] = [
    TopicCard(
        topic="Identity",
        parent_section="northstar-retail-returns → Identity",
        tagline="Dedicated per-agent SPIFFE workload identity & least-privilege IAM",
        script=(
            "Under Identity, northstar-retail-returns runs with its own dedicated Cloud Agent Identity "
            "(AGENT_IDENTITY) rather than sharing a broad default service account or static API key. "
            "Security teams grant least-privilege IAM permissions strictly to this single agent — and audit every API call it makes."
        ),
        point_at="Point out the dedicated auto-provisioned agent identity principal and zero static credentials.",
        console_url=URLS["runtime_overview"],
        console_label="Open Runtime → Identity",
    ),
    TopicCard(
        topic="Security",
        parent_section="northstar-retail-returns → Security",
        tagline="Enterprise guardrails, prompt-injection defense & PII-safe telemetry controls",
        script=(
            "The Security tab surfaces the agent's runtime protection posture — integrating with Model Armor "
            "for prompt-injection and sensitive-data guardrails alongside VPC Service Controls and IAM governance. "
            "Paired with our PII-safe telemetry setting, enterprise security teams get defense-in-depth out of the box."
        ),
        point_at="Highlight Model Armor guardrail readiness, IAM boundaries, and ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false.",
        console_url=URLS["runtime_overview"],
        console_label="Open Runtime → Security",
    ),
    TopicCard(
        topic="Sessions",
        parent_section="northstar-retail-returns → Sessions",
        tagline="Managed multi-turn conversation state & auditable session inspection",
        script=(
            "Sessions shows the managed conversation state stored by Agent Engine for every customer interaction, "
            "preserving multi-turn context across follow-up questions without building custom database plumbing. "
            "Support and QA teams can inspect session history to verify exactly how the agent handled an escalation."
        ),
        point_at="Click any active session ID to show multi-turn state continuity across order lookup and return confirmation.",
        console_url=URLS["runtime_overview"],
        console_label="Open Runtime → Sessions",
    ),
    TopicCard(
        topic="Playground",
        parent_section="northstar-retail-returns → Playground",
        tagline="Interactive zero-code chat workbench for live stakeholder testing",
        script=(
            "Playground gives product managers, compliance reviewers, and engineers an instant chat box wired "
            "directly to the live deployed agent — no CLI or test harness required. "
            "Right during a review, anyone can try a final-sale or over-$250 return and watch the policy guardrails hold live."
        ),
        point_at="Optional live test prompt: 'Can you return order ORD-1003 to my original card?' (should refuse final-sale!).",
        console_url=URLS["runtime_overview"],
        console_label="Open Runtime → Playground",
    ),
    TopicCard(
        topic="Memories",
        parent_section="northstar-retail-returns → Memories",
        tagline="Managed cross-session long-term memory for personalized customer experiences",
        script=(
            "Memories enables persistent, user-scoped long-term context across separate sessions — such as "
            "remembering a shopper's preferred exchange size or refund preference over time. "
            "It is opt-in and governed per agent, so teams enable personalization only where privacy policy allows."
        ),
        point_at="Note that Memories is built directly into Agent Engine and cleanly decoupled from ephemeral Session state.",
        console_url=URLS["runtime_overview"],
        console_label="Open Runtime → Memories",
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
    gap = badge_r + 10  # crisp separation just outside side anchors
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

    # 2x supersampled transparent overlay for razor-sharp anti-aliased vector shapes
    s = 2
    overlay = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    badge_r = 25  # 50px diameter on ~2500px wide console screenshots
    font_num = ImageFont.truetype(FONT_LATO_BLACK, int(31 * s))

    coral_stroke = (255, 59, 48, 255)      # #FF3B30 crisp coral-red
    coral_fill = (255, 59, 48, 24)         # ~9% tint — zero obscured numbers!
    shadow_ring = (8, 12, 20, 185)         # dark halo for high contrast on any bg
    badge_bg = (239, 45, 38, 255)          # solid vibrant coral-red badge
    white = (255, 255, 255, 255)

    # First pass: draw all highlight rounded rectangles so badges always sit on top
    for c in slide.callouts:
        x1, y1, x2, y2 = [v * s for v in c.box]
        box_h = y2 - y1
        rad = min(c.radius * s, max(10 * s, box_h // 2))

        # Subtle dark outer shadow ring
        pad = 2 * s
        draw.rounded_rectangle(
            [x1 - pad, y1 - pad, x2 + pad, y2 + pad],
            radius=rad + pad,
            outline=shadow_ring,
            width=10 * s,
        )
        # Translucent coral wash + crisp coral stroke
        draw.rounded_rectangle(
            [x1, y1, x2, y2],
            radius=rad,
            fill=coral_fill,
            outline=coral_stroke,
            width=6 * s,
        )

    # Second pass: draw numbered circular badges on top of everything
    for c in slide.callouts:
        cx, cy = _badge_center(c.box, c.anchor, badge_r, w, h)
        cx_s, cy_s, r_s = cx * s, cy * s, badge_r * s

        # Drop shadow circle
        sh_off = 3 * s
        draw.ellipse(
            [cx_s - r_s - 3 * s + sh_off, cy_s - r_s - 3 * s + sh_off,
             cx_s + r_s + 3 * s + sh_off, cy_s + r_s + 3 * s + sh_off],
            fill=(0, 0, 0, 150),
        )
        # Crisp white outer halo border
        halo = 3.5 * s
        draw.ellipse(
            [cx_s - r_s - halo, cy_s - r_s - halo, cx_s + r_s + halo, cy_s + r_s + halo],
            fill=white,
        )
        # Coral-red badge body
        draw.ellipse(
            [cx_s - r_s, cy_s - r_s, cx_s + r_s, cy_s + r_s],
            fill=badge_bg,
        )
        # Perfectly centered bold white numeral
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
    # Palette-free optimized PNG preserves razor-sharp red circles & console UI text cleanly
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
# 2. Self-Contained Executive HTML Generator (Zero External CDNs)
# ---------------------------------------------------------------------------

def _esc(s: str) -> str:
    return html_lib.escape(s, quote=True)


def build_html(annotated_paths: dict[str, Path]) -> str:
    # Build slide sections grouped cleanly with section dividers for the 2 card grids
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
                  <div class="callout-badge">{c.num}</div>
                  <div class="callout-body">
                    <div class="callout-label">{_esc(c.label)}</div>
                    <p class="callout-text">{_esc(c.script)}</p>
                  </div>
                </div>
                """
            )
        cue_html = ""
        if slide.presenter_cue:
            cue_html = f"""
            <div class="presenter-cue">
              <span class="cue-tag">PRESENTER CUE</span>
              <span>{_esc(slide.presenter_cue)}</span>
            </div>
            """
        return f"""
        <section class="slide" id="{_esc(slide.slide_id)}">
          <div class="slide-header">
            <div class="slide-meta-row">
              <span class="part-pill part-{slide.part_num}">{_esc(slide.part)}</span>
              <span class="topic-pill">{_esc(slide.topic_tag)}</span>
              <span class="slide-num">Annotated View {idx} of {len(SLIDES)}</span>
            </div>
            <div class="slide-title-row">
              <div>
                <h2>{_esc(slide.title)}</h2>
                <p class="slide-subtitle">{_esc(slide.subtitle)}</p>
              </div>
              <div class="link-group">
                <a class="console-link" href="{_esc(slide.console_url)}" target="_blank" rel="noopener">{_esc(slide.console_label)} &#8599;</a>
                {extra_links_html}
              </div>
            </div>
          </div>

          <div class="opening-script">
            <span class="say-tag">SAY THIS</span>
            <p>&ldquo;{_esc(slide.opening_script)}&rdquo;</p>
          </div>

          <figure class="shot-frame">
            <img
              src="{data_uri}"
              alt="{_esc(slide.title)} annotated Cloud Console screenshot"
              class="shot-img"
              data-zoomable="true"
            />
            <figcaption>Click screenshot to inspect full-size &middot; Numbered coral badges match the customer callouts below.</figcaption>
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
        subtitle: str,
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
                  <p class="topic-tagline">{_esc(card.tagline)}</p>
                  <div class="card-script">
                    <span class="say-mini">SAY THIS</span>
                    <p>&ldquo;{_esc(card.script)}&rdquo;</p>
                  </div>
                  <div class="point-at"><strong>Point at:</strong> {_esc(card.point_at)}</div>
                </article>
                """
            )
        return f"""
        <section class="slide card-section" id="{_esc(sec_id)}">
          <div class="slide-header">
            <div class="slide-meta-row">
              <span class="part-pill part-{part_num}">{_esc(part_label)}</span>
              <span class="topic-pill">Interactive Talk-Track Cards ({len(cards)} Console Tabs)</span>
            </div>
            <h2>{_esc(title)}</h2>
            <p class="slide-subtitle">{_esc(subtitle)}</p>
          </div>
          <div class="topic-cards-grid">
            {''.join(cards_html)}
          </div>
        </section>
        """

    # Order matches exact customer demo walkthrough:
    # Part 1: Slides 1-2 (Evaluation Simulation + Issue Clusters)
    slide_blocks.append(render_slide(SLIDES[0], 1))
    slide_blocks.append(render_slide(SLIDES[1], 2))
    # Part 2: Slide 3 (northstar-retail-returns + Dashboard Overview) + 5 Dashboard Sub-Tab Cards
    slide_blocks.append(render_slide(SLIDES[2], 3))
    slide_blocks.append(
        render_card_section(
            sec_id="dashboard-subtabs",
            part_label="Part 2 · Production Command Center",
            part_num=2,
            title="Dashboard Sub-Tabs — Evaluation, Models, Tools, Usage & Logs",
            subtitle="Crisp 1–2 sentence talk tracks as you click down the Dashboard left rail in live Cloud Console",
            cards=DASHBOARD_SUBTAB_CARDS,
        )
    )
    # Part 3: Slides 4-8 (Revisions, Traces List, Traces Graph, Traces Timeline, Topology)
    slide_blocks.append(render_slide(SLIDES[3], 4))
    slide_blocks.append(render_slide(SLIDES[4], 5))
    slide_blocks.append(render_slide(SLIDES[5], 6))
    slide_blocks.append(render_slide(SLIDES[6], 7))
    slide_blocks.append(render_slide(SLIDES[7], 8))
    # Part 4: 5 Enterprise Governance, Security & Interactive Runtime Tabs
    slide_blocks.append(
        render_card_section(
            sec_id="runtime-governance",
            part_label="Part 4 · Enterprise Governance & Interactive Tabs",
            part_num=4,
            title="Runtime Governance & Workbench — Identity, Security, Sessions, Playground & Memories",
            subtitle="Completing the northstar-retail-returns top navigation bar for security, compliance, and product stakeholders",
            cards=RUNTIME_GOVERNANCE_CARDS,
        )
    )

    body_sections = "\n".join(slide_blocks)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Northstar Retail Returns — Cloud Console Customer Talk-Track Guide</title>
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
      --coral-soft: #FEF2F2;
      --emerald: #047857;
      --emerald-soft: #ECFDF5;
      --amber: #B45309;
      --amber-soft: #FFFBEB;
      --navy: #0B192C;
      --shadow: 0 4px 20px rgba(15, 23, 42, 0.06);
    }}

    * {{ box-sizing: border-box; }}

    html {{ scroll-behavior: smooth; }}

    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }}

    /* Sticky Presenter Nav */
    .topbar {{
      position: sticky;
      top: 0;
      z-index: 40;
      background: rgba(11, 25, 44, 0.96);
      backdrop-filter: blur(8px);
      color: #F8FAFC;
      border-bottom: 1px solid rgba(255, 255, 255, 0.1);
      padding: 10px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
    }}
    .topbar-brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      font-weight: 700;
      font-size: 14px;
      letter-spacing: 0.01em;
    }}
    .brand-dot {{
      width: 10px;
      height: 10px;
      border-radius: 999px;
      background: var(--coral);
      box-shadow: 0 0 0 3px rgba(239, 45, 38, 0.25);
    }}
    .topbar-nav {{
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .topbar-nav a {{
      color: #CBD5E1;
      text-decoration: none;
      font-size: 12.5px;
      font-weight: 600;
      padding: 5px 10px;
      border-radius: 6px;
      transition: background 0.15s, color 0.15s;
    }}
    .topbar-nav a:hover {{
      background: rgba(255, 255, 255, 0.1);
      color: #FFFFFF;
    }}
    .print-btn {{
      background: var(--blue);
      color: #FFFFFF;
      border: none;
      border-radius: 7px;
      padding: 7px 14px;
      font-size: 12.5px;
      font-weight: 700;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: filter 0.15s;
    }}
    .print-btn:hover {{ filter: brightness(1.1); }}

    .container {{
      max-width: 1180px;
      margin: 0 auto;
      padding: 28px 20px 64px;
    }}

    /* Executive Hero Cover */
    .hero {{
      background: linear-gradient(135deg, #0B192C 0%, #172B4D 60%, #1E3A5F 100%);
      color: #F8FAFC;
      border-radius: 16px;
      padding: 34px 36px 30px;
      box-shadow: 0 12px 32px rgba(11, 25, 44, 0.2);
      margin-bottom: 24px;
    }}
    .hero-eyebrow {{
      display: inline-block;
      font-size: 11.5px;
      font-weight: 800;
      letter-spacing: 0.1em;
      text-transform: uppercase;
      color: #93C5FD;
      margin-bottom: 10px;
    }}
    .hero h1 {{
      margin: 0 0 10px;
      font-size: 30px;
      line-height: 1.2;
      font-weight: 800;
      letter-spacing: -0.02em;
    }}
    .hero-sub {{
      margin: 0 0 20px;
      color: #CBD5E1;
      font-size: 15.5px;
      max-width: 820px;
    }}
    .meta-chips {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 22px;
    }}
    .meta-chip {{
      background: rgba(255, 255, 255, 0.1);
      border: 1px solid rgba(255, 255, 255, 0.16);
      color: #E2E8F0;
      font-size: 12px;
      font-weight: 600;
      padding: 5px 11px;
      border-radius: 999px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .meta-chip.accent {{
      background: rgba(16, 185, 129, 0.18);
      border-color: rgba(16, 185, 129, 0.45);
      color: #A7F3D0;
    }}

    /* Quick Navigation / Demo Order Grid */
    .roadmap-grid {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
    }}
    .roadmap-card {{
      background: rgba(255, 255, 255, 0.07);
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 12px;
      padding: 14px 15px;
      color: #F8FAFC;
      text-decoration: none;
      transition: background 0.15s, transform 0.15s;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .roadmap-card:hover {{
      background: rgba(255, 255, 255, 0.13);
      transform: translateY(-1px);
    }}
    .roadmap-step {{
      font-size: 11px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: #93C5FD;
    }}
    .roadmap-title {{
      font-size: 14px;
      font-weight: 700;
      color: #FFFFFF;
    }}
    .roadmap-topics {{
      font-size: 12px;
      color: #CBD5E1;
      line-height: 1.45;
    }}

    /* Slide Card */
    .slide {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 26px 28px 28px;
      margin-bottom: 24px;
      box-shadow: var(--shadow);
    }}
    .slide-meta-row {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }}
    .part-pill {{
      font-size: 11.5px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      padding: 4px 10px;
      border-radius: 999px;
    }}
    .part-1 {{ background: #FEF2F2; color: #B91C1C; }}
    .part-2 {{ background: #E8F0FE; color: #174EA6; }}
    .part-3 {{ background: #ECFDF5; color: #047857; }}
    .part-4 {{ background: #F3E8FF; color: #6B21A8; }}

    .topic-pill {{
      font-size: 12px;
      font-weight: 700;
      color: var(--muted);
      background: #F1F5F9;
      padding: 4px 10px;
      border-radius: 999px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .slide-num {{
      margin-left: auto;
      font-size: 12px;
      font-weight: 700;
      color: var(--subtle);
    }}
    .slide-title-row {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      flex-wrap: wrap;
      margin-bottom: 16px;
    }}
    .slide h2 {{
      margin: 0 0 4px;
      font-size: 22px;
      font-weight: 800;
      color: var(--ink);
      letter-spacing: -0.015em;
    }}
    .slide-subtitle {{
      margin: 0;
      font-size: 14px;
      color: var(--muted);
    }}
    .link-group {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
    }}
    .console-link {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
      background: var(--blue-soft);
      color: #174EA6;
      text-decoration: none;
      font-size: 12.5px;
      font-weight: 700;
      padding: 7px 12px;
      border-radius: 8px;
      border: 1px solid #BFDBFE;
      white-space: nowrap;
      transition: background 0.15s;
    }}
    .console-link:hover {{ background: #D2E3FC; }}
    .console-link.secondary {{
      background: #F8FAFC;
      color: var(--muted);
      border-color: var(--border);
    }}
    .console-link.secondary:hover {{ background: #F1F5F9; color: var(--ink); }}

    /* Opening Script Banner */
    .opening-script {{
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-left: 4px solid var(--blue);
      border-radius: 10px;
      padding: 13px 16px;
      margin-bottom: 18px;
      display: flex;
      align-items: flex-start;
      gap: 12px;
    }}
    .say-tag {{
      flex: 0 0 auto;
      background: var(--blue);
      color: #FFFFFF;
      font-size: 10.5px;
      font-weight: 800;
      letter-spacing: 0.08em;
      padding: 3px 8px;
      border-radius: 5px;
      margin-top: 2px;
    }}
    .opening-script p {{
      margin: 0;
      font-size: 14.5px;
      color: #1E293B;
      font-weight: 500;
    }}

    /* Annotated Screenshot Frame */
    .shot-frame {{
      margin: 0 0 18px;
      background: #0F172A;
      border-radius: 12px;
      padding: 10px 10px 8px;
      border: 1px solid #1E293B;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.14);
    }}
    .shot-img {{
      display: block;
      width: 100%;
      height: auto;
      border-radius: 7px;
      cursor: zoom-in;
    }}
    .shot-frame figcaption {{
      margin-top: 7px;
      text-align: center;
      font-size: 11.5px;
      color: #94A3B8;
    }}

    /* Numbered Callouts Grid */
    .callouts-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
    }}
    .callout-card {{
      display: flex;
      align-items: flex-start;
      gap: 12px;
      background: #FFFFFF;
      border: 1px solid var(--border);
      border-radius: 11px;
      padding: 13px 14px;
    }}
    .callout-badge {{
      flex: 0 0 auto;
      width: 28px;
      height: 28px;
      border-radius: 999px;
      background: var(--coral);
      color: #FFFFFF;
      font-weight: 900;
      font-size: 14px;
      display: flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 2px 6px rgba(239, 45, 38, 0.35);
      margin-top: 1px;
    }}
    .callout-label {{
      font-size: 13.5px;
      font-weight: 800;
      color: var(--ink);
      margin-bottom: 3px;
    }}
    .callout-text {{
      margin: 0;
      font-size: 13.2px;
      color: #334155;
      line-height: 1.5;
    }}

    .presenter-cue {{
      margin-top: 14px;
      background: var(--amber-soft);
      border: 1px solid #FDE68A;
      border-radius: 9px;
      padding: 10px 14px;
      font-size: 13px;
      color: #78350F;
      display: flex;
      align-items: flex-start;
      gap: 10px;
    }}
    .cue-tag {{
      flex: 0 0 auto;
      background: var(--amber);
      color: #FFFFFF;
      font-size: 10px;
      font-weight: 800;
      letter-spacing: 0.07em;
      padding: 3px 7px;
      border-radius: 4px;
      margin-top: 2px;
    }}

    /* Compact Talk-Track Cards (for Sub-tabs without standalone PNGs) */
    .topic-cards-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
      margin-top: 16px;
    }}
    .topic-card {{
      background: #F8FAFC;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px 18px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .topic-card-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .topic-card-path {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11.5px;
      font-weight: 700;
      color: #174EA6;
      background: var(--blue-soft);
      padding: 3px 8px;
      border-radius: 5px;
    }}
    .card-console-link {{
      font-size: 12px;
      font-weight: 700;
      color: var(--blue);
      text-decoration: none;
    }}
    .card-console-link:hover {{ text-decoration: underline; }}
    .topic-card h3 {{
      margin: 2px 0 0;
      font-size: 16.5px;
      font-weight: 800;
      color: var(--ink);
    }}
    .topic-tagline {{
      margin: 0;
      font-size: 12.8px;
      color: var(--subtle);
    }}
    .card-script {{
      background: #FFFFFF;
      border: 1px solid var(--border);
      border-left: 3px solid var(--coral);
      border-radius: 8px;
      padding: 10px 12px;
    }}
    .say-mini {{
      display: inline-block;
      font-size: 9.5px;
      font-weight: 800;
      letter-spacing: 0.08em;
      color: var(--coral);
      margin-bottom: 3px;
    }}
    .card-script p {{
      margin: 0;
      font-size: 13.3px;
      color: #1E293B;
      line-height: 1.5;
    }}
    .point-at {{
      font-size: 12px;
      color: var(--muted);
    }}

    /* Live Cheat Sheet Footer Card */
    .cheatsheet {{
      background: var(--navy);
      color: #F8FAFC;
      border-radius: 16px;
      padding: 26px 28px;
      margin-top: 24px;
    }}
    .cheatsheet h2 {{
      margin: 0 0 6px;
      font-size: 20px;
      font-weight: 800;
    }}
    .cheatsheet-sub {{
      margin: 0 0 18px;
      color: #94A3B8;
      font-size: 13.5px;
    }}
    .cheat-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
    }}
    .cheat-item {{
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid rgba(255, 255, 255, 0.12);
      border-radius: 10px;
      padding: 12px 14px;
    }}
    .cheat-item a {{
      color: #93C5FD;
      font-weight: 700;
      font-size: 13.5px;
      text-decoration: none;
    }}
    .cheat-item a:hover {{ text-decoration: underline; }}
    .cheat-desc {{
      font-size: 12px;
      color: #CBD5E1;
      margin-top: 4px;
    }}
    .cmd-box {{
      margin-top: 16px;
      background: #020617;
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 9px;
      padding: 11px 14px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12.5px;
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
      box-shadow: 0 20px 60px rgba(0, 0, 0, 0.6);
    }}

    @media (max-width: 900px) {{
      .roadmap-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .callouts-grid, .topic-cards-grid, .cheat-grid {{ grid-template-columns: 1fr; }}
    }}

    @media print {{
      @page {{ size: landscape; margin: 10mm; }}
      body {{ background: #FFFFFF; }}
      .topbar, .lightbox, .shot-frame figcaption {{ display: none !important; }}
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
      .shot-img {{ max-height: 95mm; width: auto; margin: 0 auto; }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-brand">
      <span class="brand-dot"></span>
      <span>Northstar Retail Returns &middot; Cloud Console Talk-Track Guide</span>
    </div>
    <nav class="topbar-nav" aria-label="Demo sections">
      <a href="#sim-experiment">1. Simulation</a>
      <a href="#sim-clusters">2. Issue Clusters</a>
      <a href="#dashboard-overview">3. Dashboard</a>
      <a href="#dashboard-subtabs">4. Sub-Tabs</a>
      <a href="#revisions">5. Revisions</a>
      <a href="#traces-list">6. Traces</a>
      <a href="#topology">7. Topology</a>
      <a href="#runtime-governance">8. Governance</a>
      <a href="#live-cheatsheet">URLs</a>
    </nav>
    <button class="print-btn" type="button" onclick="window.print()">Print / Save PDF</button>
  </header>

  <main class="container">
    <section class="hero">
      <span class="hero-eyebrow">Google Cloud Agent Platform &middot; Customer Walkthrough Script</span>
      <h1>Northstar Retail Returns — Annotated Console Talk-Track</h1>
      <p class="hero-sub">
        Presenter-ready visual walkthrough of every live Cloud Console view for <strong>northstar-retail-returns</strong>.
        Each screenshot highlights the exact metrics to point at with numbered coral callouts paired with crisp 1&ndash;2 sentence customer scripts.
      </p>
      <div class="meta-chips">
        <span class="meta-chip">Project: {PROJECT_ID}</span>
        <span class="meta-chip">Agent: {AGENT_NAME} (rev 3)</span>
        <span class="meta-chip">Model: {MODEL_NAME} @ global</span>
        <span class="meta-chip">Runtime: us-central1</span>
        <span class="meta-chip accent">PR #1 59.2% &rarr; PR #2 100.0% Task Success</span>
        <span class="meta-chip accent">All 17 Console Topics Covered</span>
      </div>

      <div class="roadmap-grid">
        <a class="roadmap-card" href="#sim-experiment">
          <span class="roadmap-step">Part 1 &middot; Demo 1</span>
          <span class="roadmap-title">Pre-Launch CI Evaluation</span>
          <span class="roadmap-topics">Evaluation (Simulation), Multi-Turn Scores, Automatic Issue Clusters &amp; Taxonomy (PR #1 vs PR #2)</span>
        </a>
        <a class="roadmap-card" href="#dashboard-overview">
          <span class="roadmap-step">Part 2 &middot; Demo 2A</span>
          <span class="roadmap-title">Runtime &amp; Dashboard</span>
          <span class="roadmap-topics">northstar-retail-returns, Dashboard &rarr; Overview, Evaluation (Online Monitor), Models, Tools, Usage, Logs</span>
        </a>
        <a class="roadmap-card" href="#revisions">
          <span class="roadmap-step">Part 3 &middot; Demo 2B</span>
          <span class="roadmap-title">Revisions, Traces &amp; Topology</span>
          <span class="roadmap-topics">Revisions (Canary/Rollback), Traces (List, Execution Graph, Waterfall &amp; PII Hygiene), Topology</span>
        </a>
        <a class="roadmap-card" href="#runtime-governance">
          <span class="roadmap-step">Part 4 &middot; Demo 2C</span>
          <span class="roadmap-title">Governance &amp; Workbench</span>
          <span class="roadmap-topics">Identity (AGENT_IDENTITY), Security, Sessions, Playground, Memories</span>
        </a>
      </div>
    </section>

    {body_sections}

    <section class="cheatsheet" id="live-cheatsheet">
      <h2>Live Demo Cheat Sheet &amp; Direct Cloud Console URLs</h2>
      <p class="cheatsheet-sub">
        Open these verified tabs before the customer joins (project <code>{PROJECT_ID}</code>, Agent Engine <code>{ENGINE_ID}</code>).
      </p>
      <div class="cheat-grid">
        <div class="cheat-item">
          <a href="{_esc(URLS['pr1_fail'])}" target="_blank" rel="noopener">PR #1 FAIL Simulation (8752886613282914304) &#8599;</a>
          <div class="cheat-desc">12-scenario weak policy: <strong>59.2%</strong> Task Success, <strong>81.2%</strong> Tool Use, <strong>4</strong> Issue Clusters (CI Gate Blocked).</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['pr2_pass'])}" target="_blank" rel="noopener">PR #2 PASS Simulation (6074370734904311808) &#8599;</a>
          <div class="cheat-desc">12-scenario hardened policy: <strong>100.0%</strong> Task Success (+40.8 pts), <strong>94.4%</strong> Tool Use, <strong>0</strong> Issue Clusters (CI Gate Passed).</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['dashboard'])}" target="_blank" rel="noopener">northstar-retail-returns Dashboard &#8599;</a>
          <div class="cheat-desc">Live Overview, Evaluation, Models, Tools, Usage, Logs + top-bar Revisions, Identity, Security, Sessions, Playground, Memories.</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['traces'])}" target="_blank" rel="noopener">Cloud Traces Explorer &#8599;</a>
          <div class="cheat-desc">Multi-turn Session/Trace/Span views, Execution DAG, Waterfall latency split, and deliberate 503 error spans.</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['topology'])}" target="_blank" rel="noopener">Agent Topology &amp; App Hub Inspector &#8599;</a>
          <div class="cheat-desc">Auto-discovered <code>northstar-retail-returns</code> workload, Golden Signals, and live trace dependency graph.</div>
        </div>
        <div class="cheat-item">
          <a href="{_esc(URLS['online_monitors'])}" target="_blank" rel="noopener">Online Monitor (996808445648699392) &amp; Drift Alert &#8599;</a>
          <div class="cheat-desc">Continuous live trace scoring wired to <a href="{_esc(URLS['drift_alert'])}" target="_blank" rel="noopener">Quality Drift Alert (1199465423024850191) &#8599;</a> (&lt; 80/100).</div>
        </div>
      </div>
      <div class="cmd-box">
        # T-15m live warmup (populates fresh &lt;1h Topology edges, Traces &amp; Dashboard charts):<br />
        cd retail-returns-assistant &amp;&amp; uv run python scripts/prepopulate_observability.py --sessions 10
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
    total_pages = 1 + len(SLIDES) + 3  # Cover + 8 Slides + Dashboard Cards + Governance Cards + Cheat Sheet
    page_w = 279.4
    margin_x = 12.0
    content_w = page_w - 2 * margin_x  # 255.4 mm

    # ------------------------------------------------------------------
    # Page 1: Executive Cover & 17-Topic Demo Order Roadmap
    # ------------------------------------------------------------------
    pdf.add_page()
    # Deep navy hero banner
    pdf.set_fill_color(11, 25, 44)
    pdf.rect(0, 0, page_w, 86, style="F")
    # Coral accent stripe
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

    pdf.set_xy(margin_x, 36)
    pdf.set_font("Lato", "", 11)
    pdf.set_text_color(203, 213, 225)
    pdf.multi_cell(
        225,
        5.5,
        "Annotated presenter script covering all 17 Cloud Console views for northstar-retail-returns. "
        "Each screenshot highlights the exact metrics to point at with numbered coral callouts paired with crisp 1–2 sentence customer scripts.",
    )

    # Metadata chips (2 tidy rows — zero right-edge overflow)
    chip_rows = [
        [
            (f"Project: {PROJECT_ID}", False),
            (f"Agent: {AGENT_NAME} (rev 3)", False),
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
        cy = 57.5 + row_i * 10.5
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

    # Demo Order 4-Part Roadmap Matrix
    pdf.set_xy(margin_x, 96)
    pdf.set_font("LatoHeavy", "", 12)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(content_w, 6, "Recommended Customer Demo Order (12-Page Deck Index)")

    roadmap = [
        (
            "PART 1 · PAGES 2–3",
            "Pre-Launch CI Evaluation",
            (185, 28, 28),
            (254, 242, 242),
            "• Evaluation (Simulation): PR #1 FAIL (8752886613282914304) vs PR #2 PASS (6074370734904311808)\n"
            "• Automatic Issue Clusters & Failure Taxonomy\n"
            "• Adaptive Rubrics, Tool-Call Trace Pills & 1-Click Trace Link",
        ),
        (
            "PART 2 · PAGES 4 & 10",
            "northstar-retail-returns & Dashboard",
            (23, 78, 166),
            (232, 240, 254),
            "• northstar-retail-returns Top Nav Map & Dashboard Overview\n"
            "• Dashboard → Evaluation (Online Monitor 996808445648699392)\n"
            "• Dashboard → Models, Tools, Usage & Logs Talk-Track Cards",
        ),
        (
            "PART 3 · PAGES 5–9",
            "Revisions, Traces & Topology",
            (4, 120, 87),
            (236, 253, 245),
            "• Revisions: Immutable Versions, Canary Splits & 1-Click Rollback\n"
            "• Traces: Session/Trace/Span Explorer, 503 Errors, Execution DAG\n"
            "• Traces Timeline Waterfall & PII Hygiene + Agent Topology",
        ),
        (
            "PART 4 · PAGES 11–12",
            "Governance, Workbench & Cheat Sheet",
            (107, 33, 168),
            (243, 232, 255),
            "• Identity (Dedicated SPIFFE AGENT_IDENTITY) & Security\n"
            "• Sessions, Playground (Live Test) & Memories\n"
            "• Clickable Live Console URLs & T-15m Warmup Command",
        ),
    ]

    col_w = (content_w - 8) / 2
    row_h = 43.0
    for i, (tag, heading, fg, bg, bullets) in enumerate(roadmap):
        col = i % 2
        row = i // 2
        x = margin_x + col * (col_w + 8)
        y = 106 + row * (row_h + 6)

        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(226, 232, 240)
        pdf.set_line_width(0.35)
        pdf.rect(x, y, col_w, row_h, style="FD", round_corners=True, corner_radius=3)

        # Tag pill
        pdf.set_fill_color(*bg)
        pdf.rect(x + 4, y + 4, 46, 5.5, style="F", round_corners=True, corner_radius=1.5)
        pdf.set_xy(x + 4, y + 4.7)
        pdf.set_font("Lato", "B", 7.3)
        pdf.set_text_color(*fg)
        pdf.cell(46, 4.2, tag, align="C")

        pdf.set_xy(x + 4, y + 11.2)
        pdf.set_font("LatoHeavy", "", 11.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(col_w - 8, 5.5, heading)

        pdf.set_xy(x + 4, y + 18)
        pdf.set_font("Lato", "", 8.6)
        pdf.set_text_color(51, 65, 85)
        pdf.multi_cell(col_w - 8, 4.6, bullets)

    pdf.draw_footer(1, total_pages)

    # ------------------------------------------------------------------
    # Pages 2–9: 8 Annotated Screenshot Slides (1 landscape page each)
    # ------------------------------------------------------------------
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

        # Header meta row
        pdf.set_fill_color(*bg)
        pdf.set_font("Lato", "B", 7.5)
        part_w = pdf.get_string_width(slide.part.upper()) + 6
        pdf.rect(margin_x, 8.5, part_w, 5.2, style="F", round_corners=True, corner_radius=1.5)
        pdf.set_xy(margin_x, 9.1)
        pdf.set_text_color(*fg)
        pdf.cell(part_w, 4, slide.part.upper(), align="C")

        # Topic tag pill
        pdf.set_font("Mono", "", 7.5)
        topic_w = pdf.get_string_width(slide.topic_tag) + 6
        pdf.set_fill_color(241, 245, 249)
        pdf.rect(margin_x + part_w + 2.5, 8.5, topic_w, 5.2, style="F", round_corners=True, corner_radius=1.5)
        pdf.set_xy(margin_x + part_w + 2.5, 9.1)
        pdf.set_text_color(71, 85, 105)
        pdf.cell(topic_w, 4, slide.topic_tag, align="C")

        # Clickable Open in Console link on right
        link_text = f"{slide.console_label} ↗"
        pdf.set_font("Lato", "B", 8)
        lw = pdf.get_string_width(link_text) + 7
        lx = page_w - margin_x - lw
        pdf.set_fill_color(232, 240, 254)
        pdf.set_draw_color(191, 219, 254)
        pdf.rect(lx, 8.2, lw, 6, style="FD", round_corners=True, corner_radius=1.5)
        pdf.set_xy(lx, 9.0)
        pdf.set_text_color(23, 78, 166)
        pdf.cell(lw, 4.4, link_text, align="C", link=slide.console_url)

        # Slide title
        pdf.set_xy(margin_x, 15.2)
        pdf.set_font("LatoHeavy", "", 14.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(content_w, 6.8, slide.title)

        # Opening script strip
        say_y = 22.8
        say_h = 13.0
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(226, 232, 240)
        pdf.set_line_width(0.25)
        pdf.rect(margin_x, say_y, content_w, say_h, style="FD", round_corners=True, corner_radius=2)
        pdf.set_fill_color(26, 115, 232)
        pdf.rect(margin_x, say_y, 1.8, say_h, style="F")

        pdf.set_fill_color(26, 115, 232)
        pdf.rect(margin_x + 4, say_y + 2.5, 16, 4.5, style="F", round_corners=True, corner_radius=1)
        pdf.set_xy(margin_x + 4, say_y + 2.9)
        pdf.set_font("Lato", "B", 6.8)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(16, 3.6, "SAY THIS", align="C")

        pdf.set_xy(margin_x + 22.5, say_y + 1.8)
        pdf.set_font("Lato", "", 8.6)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(content_w - 25, 4.2, f"“{slide.opening_script}”")

        # Calculate space needed for callouts grid below screenshot
        num_callouts = len(slide.callouts)
        rows_needed = (num_callouts + 1) // 2
        has_cue = bool(slide.presenter_cue)
        cue_h = 8.2 if has_cue else 0.0
        row_box_h = 17.8 if rows_needed <= 2 else 15.8
        callouts_total_h = rows_needed * row_box_h + (rows_needed - 1) * 2.2
        bottom_limit = 204.2
        callouts_start_y = bottom_limit - cue_h - (2.0 if has_cue else 0.0) - callouts_total_h

        # Annotated screenshot centered cleanly in remaining vertical band
        img_top_y = say_y + say_h + 2.6
        avail_img_h = callouts_start_y - img_top_y - 3.0
        avail_img_w = content_w - 4.0

        png_path = annotated_paths[slide.slide_id]
        with Image.open(png_path) as im:
            iw, ih = im.size
        aspect = iw / ih

        draw_h = avail_img_h
        draw_w = draw_h * aspect
        if draw_w > avail_img_w:
            draw_w = avail_img_w
            draw_h = draw_w / aspect

        img_x = margin_x + (content_w - draw_w) / 2
        img_y = img_top_y + (avail_img_h - draw_h) / 2

        # Dark subtle bezel frame around screenshot
        pdf.set_fill_color(15, 23, 42)
        pdf.rect(img_x - 1.5, img_y - 1.5, draw_w + 3.0, draw_h + 3.0, style="F", round_corners=True, corner_radius=2)
        img_bytes = _encode_pdf_image_bytes(png_path)
        pdf.image(io.BytesIO(img_bytes), x=img_x, y=img_y, w=draw_w, h=draw_h)

        # Numbered callout cards (2-column grid matching red circles on screenshot)
        c_col_w = (content_w - 4.0) / 2
        for idx_c, c in enumerate(slide.callouts):
            col = idx_c % 2
            row = idx_c // 2
            # If 5 callouts, make the 5th span cleanly across bottom row
            if num_callouts % 2 == 1 and idx_c == num_callouts - 1:
                cx = margin_x
                cw = content_w
            else:
                cx = margin_x + col * (c_col_w + 4.0)
                cw = c_col_w
            cy = callouts_start_y + row * (row_box_h + 2.2)

            pdf.set_fill_color(255, 255, 255)
            pdf.set_draw_color(226, 232, 240)
            pdf.set_line_width(0.25)
            pdf.rect(cx, cy, cw, row_box_h, style="FD", round_corners=True, corner_radius=2)

            # Matching red circle badge
            pdf.draw_badge(cx + 5.2, cy + 5.4, 3.0, c.num)

            # Label + crisp 1-2 sentence talk track
            pdf.set_xy(cx + 10.0, cy + 1.6)
            pdf.set_font("Lato", "B", 8.0)
            pdf.set_text_color(15, 23, 42)
            pdf.cell(cw - 12.0, 3.6, c.label)

            pdf.set_xy(cx + 10.0, cy + 5.3)
            pdf.set_font("Lato", "", 7.35 if rows_needed >= 3 else 7.7)
            pdf.set_text_color(51, 65, 85)
            pdf.multi_cell(cw - 12.0, 3.35 if rows_needed >= 3 else 3.6, c.script)

        # Optional presenter cue bar
        if slide.presenter_cue:
            cue_y = bottom_limit - cue_h
            pdf.set_fill_color(255, 251, 235)
            pdf.set_draw_color(253, 230, 138)
            pdf.rect(margin_x, cue_y, content_w, cue_h, style="FD", round_corners=True, corner_radius=1.8)
            pdf.set_fill_color(180, 83, 9)
            pdf.rect(margin_x + 2.5, cue_y + 1.8, 22, 4.4, style="F", round_corners=True, corner_radius=1)
            pdf.set_xy(margin_x + 2.5, cue_y + 2.2)
            pdf.set_font("Lato", "B", 6.5)
            pdf.set_text_color(255, 255, 255)
            pdf.cell(22, 3.5, "PRESENTER CUE", align="C")

            pdf.set_xy(margin_x + 26.5, cue_y + 1.2)
            pdf.set_font("Lato", "", 7.4)
            pdf.set_text_color(120, 53, 15)
            pdf.multi_cell(content_w - 29, 3.2, slide.presenter_cue)

        pdf.draw_footer(page_num, total_pages)

    # ------------------------------------------------------------------
    # Helper for Talk-Track Card Pages (Pages 10 & 11)
    # ------------------------------------------------------------------
    def render_cards_page(
        page_num: int,
        part_tag: str,
        part_num: int,
        title: str,
        subtitle: str,
        cards: list[TopicCard],
    ) -> None:
        pdf.add_page()
        fg, bg = part_colors[part_num]
        pdf.set_fill_color(*bg)
        pdf.set_font("Lato", "B", 7.8)
        pw = pdf.get_string_width(part_tag.upper()) + 7
        pdf.rect(margin_x, 9, pw, 5.5, style="F", round_corners=True, corner_radius=1.5)
        pdf.set_xy(margin_x, 9.7)
        pdf.set_text_color(*fg)
        pdf.cell(pw, 4, part_tag.upper(), align="C")

        pdf.set_xy(margin_x, 16.5)
        pdf.set_font("LatoHeavy", "", 15.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(content_w, 7, title)

        pdf.set_xy(margin_x, 23.8)
        pdf.set_font("Lato", "", 9.2)
        pdf.set_text_color(71, 85, 105)
        pdf.cell(content_w, 5, subtitle)

        # 5 cards: 2 + 2 + 1 full-width bottom row
        card_w = (content_w - 6.0) / 2
        card_h = 56.5
        start_y = 31.0
        for idx_k, card in enumerate(cards):
            if idx_k < 4:
                col = idx_k % 2
                row = idx_k // 2
                cx = margin_x + col * (card_w + 6.0)
                cw = card_w
                cy = start_y + row * (card_h + 4.5)
                ch = card_h
            else:
                cx = margin_x
                cw = content_w
                cy = start_y + 2 * (card_h + 4.5)
                ch = 46.5

            pdf.set_fill_color(248, 250, 252)
            pdf.set_draw_color(226, 232, 240)
            pdf.set_line_width(0.3)
            pdf.rect(cx, cy, cw, ch, style="FD", round_corners=True, corner_radius=2.5)

            # Path badge + console link
            pdf.set_font("Mono", "", 7.2)
            path_w = pdf.get_string_width(card.parent_section) + 5.5
            pdf.set_fill_color(232, 240, 254)
            pdf.rect(cx + 4, cy + 3.2, path_w, 4.8, style="F", round_corners=True, corner_radius=1.2)
            pdf.set_xy(cx + 4, cy + 3.8)
            pdf.set_text_color(23, 78, 166)
            pdf.cell(path_w, 3.6, card.parent_section, align="C")

            clink = f"{card.console_label} ↗"
            pdf.set_font("Lato", "B", 7.6)
            clw = pdf.get_string_width(clink) + 2
            pdf.set_xy(cx + cw - clw - 4, cy + 3.8)
            pdf.set_text_color(26, 115, 232)
            pdf.cell(clw, 3.6, clink, align="R", link=card.console_url)

            # Title + tagline
            pdf.set_xy(cx + 4, cy + 9.4)
            pdf.set_font("LatoHeavy", "", 11.0)
            pdf.set_text_color(15, 23, 42)
            pdf.cell(cw - 8, 4.8, card.topic)

            pdf.set_xy(cx + 4, cy + 14.5)
            pdf.set_font("Lato", "I", 7.8)
            pdf.set_text_color(100, 116, 139)
            pdf.cell(cw - 8, 4.0, card.tagline)

            # Quote box (leaves generous 10mm bottom band for wrapped 2-line Point-at hint)
            q_y = cy + 19.4
            q_h = ch - 29.8 if idx_k < 4 else ch - 27.5
            pdf.set_fill_color(255, 255, 255)
            pdf.set_draw_color(226, 232, 240)
            pdf.rect(cx + 4, q_y, cw - 8, q_h, style="FD", round_corners=True, corner_radius=1.8)
            pdf.set_fill_color(239, 45, 38)
            pdf.rect(cx + 4, q_y, 1.5, q_h, style="F")

            pdf.set_xy(cx + 7.5, q_y + 1.8)
            pdf.set_font("Lato", "", 8.0)
            pdf.set_text_color(30, 41, 59)
            pdf.multi_cell(cw - 13.5, 3.85, f"“{card.script}”")

            # Point-at hint (multi_cell so long hints NEVER clip past card border)
            pt_y = q_y + q_h + 1.5
            pdf.set_xy(cx + 4, pt_y)
            pdf.set_font("Lato", "B", 7.2)
            pdf.set_text_color(71, 85, 105)
            pdf.cell(12.5, 3.4, "Point at:")
            pdf.set_xy(cx + 16.5, pt_y)
            pdf.set_font("Lato", "", 7.2)
            pdf.multi_cell(cw - 20.5, 3.4, card.point_at)

        pdf.draw_footer(page_num, total_pages)

    # Page 10: Dashboard Sub-Tabs
    render_cards_page(
        page_num=10,
        part_tag="Part 2 · Production Command Center",
        part_num=2,
        title="Dashboard Sub-Tabs — Evaluation, Models, Tools, Usage & Logs",
        subtitle="Crisp spoken customer scripts as you click down the Dashboard left navigation rail in Cloud Console",
        cards=DASHBOARD_SUBTAB_CARDS,
    )

    # Page 11: Governance & Workbench Tabs
    render_cards_page(
        page_num=11,
        part_tag="Part 4 · Enterprise Governance & Interactive Tabs",
        part_num=4,
        title="Runtime Tabs — Identity, Security, Sessions, Playground & Memories",
        subtitle="Completing the northstar-retail-returns top navigation bar for security, compliance, and product stakeholders",
        cards=RUNTIME_GOVERNANCE_CARDS,
    )

    # ------------------------------------------------------------------
    # Page 12: Live Demo Cheat Sheet & Direct Clickable Console URLs
    # ------------------------------------------------------------------
    pdf.add_page()
    pdf.set_fill_color(11, 25, 44)
    pdf.rect(0, 0, page_w, 34, style="F")
    pdf.set_fill_color(16, 185, 129)
    pdf.rect(0, 34, page_w, 1.8, style="F")

    pdf.set_xy(margin_x, 9)
    pdf.set_font("Lato", "B", 8.5)
    pdf.set_text_color(167, 243, 208)
    pdf.cell(content_w, 4.5, "PRESENTER QUICK REFERENCE  ·  VERIFIED LIVE LINKS")
    pdf.set_xy(margin_x, 15.5)
    pdf.set_font("LatoHeavy", "", 17)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(content_w, 8, "Live Demo Cheat Sheet — Pre-Open Tabs & Warmup Checklist")
    pdf.set_xy(margin_x, 24.5)
    pdf.set_font("Lato", "", 9.2)
    pdf.set_text_color(203, 213, 225)
    pdf.cell(
        content_w,
        5,
        f"Every link below is clickable inside this PDF and points directly to live resources in {PROJECT_ID}.",
    )

    cheat_rows = [
        (
            "1. PR #1 FAIL Simulation (8752886613282914304)",
            URLS["pr1_fail"],
            "12-scenario weak policy: 59.2% Task Success, 81.2% Tool Use, 4 Failure Clusters (CI Gate Blocked).",
        ),
        (
            "2. PR #2 PASS Simulation (6074370734904311808)",
            URLS["pr2_pass"],
            "12-scenario hardened policy: 100.0% Task Success (+40.8 pts), 94.4% Tool Use, 0 Clusters (CI Gate Passed).",
        ),
        (
            "3. northstar-retail-returns Dashboard (rev 3)",
            URLS["dashboard"],
            "Overview KPIs, Models (gemini-4-hydrogen), Tools, Usage, Logs + Revisions, Identity, Security, Sessions, Playground, Memories.",
        ),
        (
            "4. Cloud Traces Explorer",
            URLS["traces"],
            "Session/Trace/Span views, Execution DAG, Waterfall latency split, PII-safe spans, and deliberate 503 tool errors.",
        ),
        (
            "5. Agent Topology & Agent Registry",
            URLS["topology"],
            "Auto-discovered northstar-retail-returns node, App Hub Register CTA, Golden Signals, and live trace edges.",
        ),
        (
            "6. Online Monitor (996808445648699392) & Drift Alert",
            URLS["online_monitors"],
            "Continuous post-launch evaluation wired to Cloud Monitoring Quality Drift Alert (1199465423024850191, < 80/100).",
        ),
    ]

    cy = 44.0
    row_h = 18.5
    col_w = (content_w - 6.0) / 2
    for idx_r, (label, url, desc) in enumerate(cheat_rows):
        col = idx_r % 2
        row = idx_r // 2
        x = margin_x + col * (col_w + 6.0)
        y = cy + row * (row_h + 4.5)

        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(226, 232, 240)
        pdf.rect(x, y, col_w, row_h, style="FD", round_corners=True, corner_radius=2)

        pdf.set_xy(x + 4, y + 2.8)
        pdf.set_font("LatoHeavy", "", 9.6)
        pdf.set_text_color(23, 78, 166)
        pdf.cell(col_w - 8, 4.8, f"{label} ↗", link=url)

        pdf.set_xy(x + 4, y + 8.2)
        pdf.set_font("Lato", "", 8.0)
        pdf.set_text_color(51, 65, 85)
        pdf.multi_cell(col_w - 8, 3.9, desc)

    # T-15m Warmup Box
    box_y = 118.0
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(margin_x, box_y, content_w, 30, style="F", round_corners=True, corner_radius=3)
    pdf.set_xy(margin_x + 5, box_y + 4)
    pdf.set_font("Lato", "B", 9.0)
    pdf.set_text_color(147, 197, 253)
    pdf.cell(content_w - 10, 5, "T-15 MINUTE LIVE DEMO WARMUP (Populates Fresh <1h Topology Edges, Traces & Dashboard Charts)")
    pdf.set_xy(margin_x + 5, box_y + 11)
    pdf.set_font("Mono", "", 9.2)
    pdf.set_text_color(167, 243, 208)
    pdf.cell(
        content_w - 10,
        6,
        "cd retail-returns-assistant && uv run python scripts/prepopulate_observability.py --sessions 10",
    )
    pdf.set_xy(margin_x + 5, box_y + 19.5)
    pdf.set_font("Lato", "", 8.5)
    pdf.set_text_color(203, 213, 225)
    pdf.cell(
        content_w - 10,
        5,
        "Optional Playground live prompt: “Can you return order ORD-1003 to my original card?”  → Agent refuses final-sale per policy.",
    )

    # Complete 17-Topic Coverage Checklist Strip
    cov_y = 156.0
    pdf.set_fill_color(236, 253, 245)
    pdf.set_draw_color(167, 243, 208)
    pdf.rect(margin_x, cov_y, content_w, 42, style="FD", round_corners=True, corner_radius=3)
    pdf.set_xy(margin_x + 5, cov_y + 4)
    pdf.set_font("LatoHeavy", "", 10)
    pdf.set_text_color(4, 120, 87)
    pdf.cell(content_w - 10, 5, "Complete 17-Topic Console Coverage Map")
    pdf.set_xy(margin_x + 5, cov_y + 10.5)
    pdf.set_font("Lato", "", 8.4)
    pdf.set_text_color(30, 41, 59)
    pdf.multi_cell(
        content_w - 10,
        4.8,
        "• Part 1 (Pages 2–3): Evaluation (Pre-Launch CI Simulation — PR #1 8752886613282914304 & PR #2 6074370734904311808) & Automatic Issue Clusters\n"
        "• Part 2 (Pages 4 & 10): northstar-retail-returns · Dashboard · Overview · Evaluation (Dashboard / Online Monitor) · Models · Tools · Usage · Logs\n"
        "• Part 3 (Pages 5–9): Revisions · Traces (Session/Trace/Span List, Execution DAG, Timeline Waterfall & PII Hygiene) · Topology\n"
        "• Part 4 (Page 11): Identity · Security · Sessions · Playground · Memories",
    )

    pdf.draw_footer(12, total_pages)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_pdf))


def _ensure_symlink(link_path: Path, target_path: Path) -> None:
    rel_target = os.path.relpath(target_path, link_path.parent)
    if link_path.is_symlink() or link_path.exists():
        link_path.unlink()
    link_path.symlink_to(rel_target)


def main() -> None:
    print(f"Annotating {len(SLIDES)} verified Console screenshots...")
    annotated_paths: dict[str, Path] = {}
    for slide in SLIDES:
        out_png = annotate_screenshot(slide)
        annotated_paths[slide.slide_id] = out_png
        kb = out_png.stat().st_size / 1024
        print(f"  [ok] {out_png.name} ({kb:.1f} KB)")

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Building self-contained HTML talk-track deck...")
    html_content = build_html(annotated_paths)
    HTML_OUT.write_text(html_content, encoding="utf-8")
    _ensure_symlink(HTML_SYMLINK, HTML_OUT)
    print(f"  [ok] {HTML_OUT} ({HTML_OUT.stat().st_size / (1024 * 1024):.2f} MB)")

    print("Building landscape executive PDF talk-track deck...")
    build_pdf(annotated_paths, PDF_OUT)
    _ensure_symlink(PDF_SYMLINK, PDF_OUT)
    print(f"  [ok] {PDF_OUT} ({PDF_OUT.stat().st_size / (1024 * 1024):.2f} MB)")


if __name__ == "__main__":
    main()
