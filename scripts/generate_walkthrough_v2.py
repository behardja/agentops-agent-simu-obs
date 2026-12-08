#!/usr/bin/env python3
"""Generate unified, self-contained demo_walkthrough_v2.html.

Combines the 4-step live developer/CI/CD walkthrough (with GitHub Web Console
stage -> prod PR as primary in Step 2) directly with all 11 side-column
annotated Cloud Console slides (41 interactive highlight boxes + unobstructive
SVG cubic-Bezier connectors) and the 8 remaining topic cards (17/17 topics),
embedding all 11 clean screenshots inline as base64 PNG data URIs with zero
external CDNs.

Does NOT modify demo_walkthrough_report.html, console_talk_track.html, or
console_talk_track.pdf.

Run with system Python 3 (which includes Pillow):
    python3 scripts/generate_walkthrough_v2.py
"""

from __future__ import annotations

import html as html_lib
import os
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import generate_talk_track as tt  # noqa: E402
import generate_walkthrough_report as wr  # noqa: E402

DOCS_OUT = PROJECT_ROOT / "docs" / "demo_walkthrough_v2.html"
ARTIFACTS_OUT = PROJECT_ROOT / "artifacts" / "demo_walkthrough_v2.html"
HTML_SYMLINK = WORKSPACE_ROOT / "demo_walkthrough_v2.html"

GITHUB_REPO = "behardja/agentops-agent-simu-obs"
GITHUB_COMPARE_URL = f"https://github.com/{GITHUB_REPO}/compare/prod...stage?expand=1"
GITHUB_ACTIONS_URL = f"https://github.com/{GITHUB_REPO}/actions"
GITHUB_CI_RUN_URL = f"https://github.com/{GITHUB_REPO}/actions/runs/47931923815"
GITHUB_CD_RUN_URL = f"https://github.com/{GITHUB_REPO}/actions/runs/47931924162"
GITHUB_STAGE_URL = f"https://github.com/{GITHUB_REPO}/tree/stage"
GITHUB_PROD_URL = f"https://github.com/{GITHUB_REPO}/tree/prod"

FEATURED_ORDER: list[tuple[str, str]] = [
    ("sim-experiment", "1 · B"),
    ("sim-create", "2 · A"),
    ("online-monitor", "3 · N"),
    ("traces-graph", "4 · I"),
    ("traces-timeline", "5 · J"),
    ("dashboard-overview", "6 · D"),
]
APPENDIX_ORDER: list[tuple[str, str]] = [
    ("sim-clusters", "APPX 1"),
    ("dashboard-models", "APPX 2"),
    ("revisions", "APPX 3"),
    ("traces-list", "APPX 4"),
    ("traces-spans", "APPX 5"),
    ("traces-conversation", "APPX 6"),
    ("topology", "APPX 7"),
    ("sessions", "APPX 8"),
    ("playground", "APPX 9"),
]
VISUAL_SHORT_LABELS: dict[str, str] = {
    "sim-experiment": "Evaluation Experiment (PR #1 vs PR #2)",
    "sim-create": "Evaluation → 3 Modes & Live Sessions",
    "online-monitor": "Online Monitor & Cost Caps",
    "traces-graph": "Traces — Multi-Tool Graph (Green)",
    "traces-timeline": "Traces — Error Waterfall (Red 503)",
    "dashboard-overview": "Dashboard → Overview (3-Col)",
    "sim-clusters": "Issue Clusters",
    "dashboard-models": "Dashboard → Models",
    "revisions": "Revisions",
    "traces-list": "Traces — Session View",
    "traces-spans": "Traces — Span View",
    "traces-conversation": "Traces — Session Conversation & Policy",
    "topology": "Topology",
    "sessions": "Sessions",
    "playground": "Playground",
}


def _esc(s: str) -> str:
    return html_lib.escape(s, quote=True)


def _render_slide(
    slide: tt.SlideSpec,
    idx: int,
    total: int,
    visual_badge: str,
    *,
    default_open: bool = True,
    is_appendix: bool = False,
) -> str:
    src_path = tt.resolve_screenshot(slide.source_png)
    data_uri, orig_w, orig_h = tt._encode_raw_web_png(src_path, max_width=1440)
    ordered = sorted(slide.callouts, key=lambda c: (c.y_mid, c.num))

    extra_links_html = "".join(
        f'<a class="console-link secondary" href="{_esc(url)}" target="_blank" rel="noopener">{_esc(lbl)} &#8599;</a>'
        for lbl, url in slide.extra_links
    )

    anchors_html: list[str] = []
    left_cards_html: list[str] = []
    right_cards_html: list[str] = []
    bottom_cards_html: list[str] = []
    uses_3col = any(getattr(c, "side", "right") != "right" for c in ordered)

    for display_idx, c in enumerate(ordered, start=1):
        anchor_key = f"{slide.slide_id}-{display_idx}"
        side = getattr(c, "side", "right")
        x1, y1, x2, y2 = c.box
        left_pct = (x1 / orig_w) * 100.0
        top_pct = (y1 / orig_h) * 100.0
        width_pct = ((x2 - x1) / orig_w) * 100.0
        height_pct = ((y2 - y1) / orig_h) * 100.0
        badge_cls = "hl-num inside" if top_pct < 3.5 else "hl-num"

        anchors_html.append(
            f'<button type="button" class="hl-box" data-anchor="{_esc(anchor_key)}" '
            f'style="left:{left_pct:.3f}%;top:{top_pct:.3f}%;width:{width_pct:.3f}%;height:{height_pct:.3f}%;" '
            f'aria-label="Highlight {display_idx}: {_esc(c.label)}">'
            f'<span class="{badge_cls}">{display_idx}</span>'
            f"</button>"
        )

        bullets = getattr(c, "bullets", None) or []
        bullets_html = ""
        if bullets:
            items_li = "".join(
                f"<li><strong>{_esc(k)}</strong> &mdash; {_esc(v)}</li>"
                for k, v in bullets
            )
            bullets_html = f'<ul class="callout-bullets">{items_li}</ul>'

        side_attr = f' data-side="{_esc(side)}"' if uses_3col else ""
        card_markup = f"""
            <div class="callout-card" data-card="{_esc(anchor_key)}"{side_attr} tabindex="0">
              <span class="callout-badge">{display_idx}</span>
              <div class="callout-body">
                <span class="callout-label">{_esc(c.label)}</span>
                <p class="callout-text">{_esc(c.script)}</p>
                {bullets_html}
              </div>
            </div>
            """
        if side == "left":
            left_cards_html.append(card_markup)
        elif side == "bottom":
            bottom_cards_html.append(card_markup)
        else:
            right_cards_html.append(card_markup)

    shot_markup = f"""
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
    """

    if uses_3col:
        stage_markup = f"""
          <div class="slide-stage stage-3col" data-stage="{_esc(slide.slide_id)}">
            <div class="side-callouts side-left">
              {''.join(left_cards_html)}
            </div>
            {shot_markup}
            <div class="side-callouts side-right">
              {''.join(right_cards_html)}
            </div>
            <svg class="connector-svg" aria-hidden="true"></svg>
            <div class="bottom-callouts">
              {''.join(bottom_cards_html)}
            </div>
          </div>
        """
    else:
        stage_markup = f"""
          <div class="slide-stage" data-stage="{_esc(slide.slide_id)}">
            {shot_markup}
            <svg class="connector-svg" aria-hidden="true"></svg>
            <div class="side-callouts">
              {''.join(right_cards_html)}
            </div>
          </div>
        """

    why_html = ""
    if slide.why_note:
        note_text = slide.why_note
        is_healthy = slide.slide_id == "traces-graph"
        why_cls = "why-note healthy" if is_healthy else "why-note"
        if is_healthy:
            why_label = "WHY GREEN? (VS 5 · J)"
            note_text = note_text.replace("Visual K", "Visual 5 · J")
        elif slide.slide_id == "traces-timeline":
            why_label = "WHY RED / EMPTY?"
            note_text = note_text.replace("Visual J", "Visual 4 · I")
        elif slide.slide_id == "traces-spans":
            why_label = "WHY ERROR / UNSET?"
        else:
            why_label = "WHY RED / EMPTY?"
        why_html = f"""
          <div class="{why_cls}">
            <span class="why-tag">{why_label}</span>
            <p><em>{_esc(note_text)}</em></p>
          </div>
        """

    cue_html = ""
    if slide.presenter_cue:
        cue_html = f"""
        <div class="presenter-cue">
          <span class="cue-tag">CUE</span>
          <span>{_esc(slide.presenter_cue)}</span>
        </div>
        """

    open_attr = " open" if default_open else ""
    pill_text = visual_badge if is_appendix else f"VISUAL {visual_badge}"
    counter_text = f"Appendix {idx}/{total}" if is_appendix else f"Live {idx}/{total}"
    return f"""
    <article class="slide" id="slide-{_esc(slide.slide_id)}" data-visual="{_esc(visual_badge)}">
      <details class="slide-fold"{open_attr} data-fold="slide">
        <summary class="slide-summary">
          <span class="slide-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="visual-pill visual-part-{slide.part_num}" data-visual-badge="{_esc(visual_badge)}">{_esc(pill_text)}</span>
            <span class="part-pill part-{slide.part_num}">{_esc(slide.part)}</span>
            <span class="slide-summary-title">{_esc(slide.title)}</span>
          </span>
          <span class="slide-num">{counter_text}</span>
        </summary>

        <div class="slide-body">
          <div class="slide-toolbar">
            <div class="link-group">
              <a class="console-link" href="{_esc(slide.console_url)}" target="_blank" rel="noopener">{_esc(slide.console_label)} &#8599;</a>
              {extra_links_html}
            </div>
          </div>

          <div class="opening-script">
            <span class="say-tag">SAY</span>
            <p>&ldquo;{_esc(slide.opening_script)}&rdquo;</p>
          </div>
          {why_html}

          {stage_markup}
          {cue_html}
        </div>
      </details>
    </article>
    """


def _render_visual_index(
    featured: list[tuple[tt.SlideSpec, str]],
    appendix: list[tuple[tt.SlideSpec, str]],
) -> str:
    feat_pills: list[str] = []
    for slide, badge in featured:
        short_label = VISUAL_SHORT_LABELS.get(slide.slide_id, slide.title)
        part_cls = "sim" if slide.part_num == 1 else "obs"
        feat_pills.append(
            f'<a class="vidx-pill {part_cls}" href="#slide-{_esc(slide.slide_id)}" '
            f'title="Jump to Visual {badge}: {_esc(slide.title)}">'
            f'<span class="vidx-letter wide">{_esc(badge)}</span>'
            f'<span class="vidx-name">{_esc(short_label)}</span>'
            f"</a>"
        )
    appx_pills: list[str] = []
    for slide, badge in appendix:
        short_label = VISUAL_SHORT_LABELS.get(slide.slide_id, slide.title)
        appx_pills.append(
            f'<a class="vidx-pill appx" href="#slide-{_esc(slide.slide_id)}" '
            f'title="Jump &amp; auto-expand {badge}: {_esc(slide.title)}">'
            f'<span class="vidx-letter wide appx">{_esc(badge)}</span>'
            f'<span class="vidx-name">{_esc(short_label)}</span>'
            f"</a>"
        )
    return f"""
      <div class="visual-index" id="visual-order-index" aria-label="Live Demo Visual Order and Appendix Index">
        <div class="vidx-head">
          <span class="vidx-title">Live Demo Visual Order (1&ndash;6 &middot; B, A, N, I, J, D)</span>
          <span class="vidx-hint">6 primary stage visuals open below &middot; click any pill to jump (Appendix pills auto-expand cleanly)</span>
        </div>
        <div class="vidx-pills" style="margin-bottom:8px">
          {''.join(feat_pills)}
        </div>
        <div class="vidx-appx-row">
          <span class="vidx-sublabel">APPENDIX (collapsed by default):</span>
          <div class="vidx-pills">
            {''.join(appx_pills)}
          </div>
        </div>
      </div>
    """


def _render_sim_io_diagram(ctx: dict[str, Any]) -> str:
    eng = _esc(ctx["engine_id"])
    proj = _esc(ctx["project_id"])
    weak_ts_pct = f"{ctx['weak_ts'] * 100:.1f}%"
    weak_tu_pct = f"{ctx['weak_tu'] * 100:.1f}%"
    fixed_ts_pct = f"{ctx['fixed_ts'] * 100:.1f}%"
    fixed_tu_pct = f"{ctx['fixed_tu'] * 100:.1f}%"
    return f"""
      <article class="sim-io-card" id="sim-io-diagram" aria-label="Agent Simulation Inputs and Expected Outputs">
        <div class="sim-io-head">
          <div class="sim-io-title-wrap">
            <span class="part-pill part-1">ARCHITECTURE &amp; DATA FLOW</span>
            <h3>Agent Simulation &mdash; Inputs Required &amp; Expected Outputs</h3>
          </div>
          <span class="sec-meta">Vertex AI Agent Simulation (<code>location=&quot;us-central1&quot;</code> for Console Top Issue Clusters) &middot; CI Pre-Launch Gate</span>
        </div>

        <div class="sim-io-grid">
          <div class="sim-io-col inputs">
            <div class="sim-io-col-head">
              <span class="sim-io-col-badge inputs">1 &middot; INPUTS REQUIRED</span>
              <span class="sim-io-col-sub">What you pass into Simulation</span>
            </div>
            <ol class="sim-io-list">
              <li class="sim-io-item">
                <span class="sim-io-num inputs">1</span>
                <div class="sim-io-item-body">
                  <strong>Candidate Agent</strong>
                  <span><code>app/agent.py</code> + <code>skills/</code> (local ADK <code>AdkApp</code>) or deployed Runtime <code>{eng}</code>.</span>
                </div>
              </li>
              <li class="sim-io-item">
                <span class="sim-io-num inputs">2</span>
                <div class="sim-io-item-body">
                  <strong>Personas &amp; Policy Context</strong>
                  <span><code>eval/scenarios.json</code> (12 multi-turn shoppers: <code>starting_prompt</code> + <code>conversation_plan</code>, <code>max_turn=5</code>) + <code>eval/environment_context.txt</code>, or auto-synthesized via <code>generate_conversation_scenarios</code>.</span>
                </div>
              </li>
              <li class="sim-io-item">
                <span class="sim-io-num inputs">3</span>
                <div class="sim-io-item-body">
                  <strong>Metrics &amp; Gate Thresholds</strong>
                  <span><code>MULTI_TURN_TASK_SUCCESS &gt;= 0.80</code>, <code>MULTI_TURN_TOOL_USE_QUALITY &gt;= 0.85</code>, <code>loss_analysis_configs</code>, <code>location=&quot;us-central1&quot;</code>.</span>
                </div>
              </li>
              <li class="sim-io-item">
                <span class="sim-io-num inputs">4</span>
                <div class="sim-io-item-body">
                  <strong>GCS Output Bucket</strong>
                  <span><code>gs://{proj}-agentops-demo/...</code> for persisted transcripts, rubric verdicts &amp; experiment artifacts.</span>
                </div>
              </li>
            </ol>
          </div>

          <div class="sim-io-arrow" aria-hidden="true">&#10140;</div>

          <div class="sim-io-col engine">
            <div class="sim-io-col-head">
              <span class="sim-io-col-badge engine">2 &middot; USER SIMULATOR &amp; AUTORATERS</span>
              <span class="sim-io-col-sub">Vertex AI Managed Engine</span>
            </div>
            <div class="sim-io-engine-steps">
              <div class="sim-io-step">
                <span class="sim-io-step-tag">SIMULATE</span>
                <strong>Synthetic Shopper Loop</strong>
                <p>Drives each persona up to <strong>5 turns</strong> against live agent tools (<code>lookup_order</code>, <code>check_inventory</code>, <code>process_return</code>).</p>
              </div>
              <div class="sim-io-step-down" aria-hidden="true">&#8595;</div>
              <div class="sim-io-step">
                <span class="sim-io-step-tag">GRADE</span>
                <strong>Adaptive-Rubric Autoraters</strong>
                <p>Evaluates every turn &amp; final outcome against Northstar policy rules for Task Success &amp; Tool Use Quality.</p>
              </div>
              <div class="sim-io-step-down" aria-hidden="true">&#8595;</div>
              <div class="sim-io-step">
                <span class="sim-io-step-tag">CLUSTER</span>
                <strong>Automatic Loss Analysis</strong>
                <p>Groups failing conversations into an enterprise root-cause taxonomy with trace deep links.</p>
              </div>
            </div>
          </div>

          <div class="sim-io-arrow" aria-hidden="true">&#10140;</div>

          <div class="sim-io-col outputs">
            <div class="sim-io-col-head">
              <span class="sim-io-col-badge outputs">3 &middot; EXPECTED OUTPUTS</span>
              <span class="sim-io-col-sub">What CI &amp; Console return</span>
            </div>
            <ol class="sim-io-list">
              <li class="sim-io-item">
                <span class="sim-io-num outputs">1</span>
                <div class="sim-io-item-body">
                  <strong>Multi-Turn Transcripts &amp; Tool Calls</strong>
                  <span>Full synthetic shopper conversation turns, tool arguments &amp; tool outputs (<code>agent_data.turns</code>).</span>
                </div>
              </li>
              <li class="sim-io-item">
                <span class="sim-io-num outputs">2</span>
                <div class="sim-io-item-body">
                  <strong>Summary &amp; Per-Case Rubric Verdicts</strong>
                  <span>Merge gate outcome: <strong style="color:var(--red)">PR #1 FAIL {weak_ts_pct}/{weak_tu_pct} &rarr; exit 1</strong> vs <strong style="color:var(--green)">PR #2 PASS {fixed_ts_pct}/{fixed_tu_pct} &rarr; exit 0</strong>.</span>
                </div>
              </li>
              <li class="sim-io-item">
                <span class="sim-io-num outputs">3</span>
                <div class="sim-io-item-body">
                  <strong>Grouped Failure Clusters</strong>
                  <span><code>Constraint Violation</code>, <code>Incorrect Tool Selection</code>, <code>Incorrect Tool Output Processing</code>, <code>Hallucination of Missing Information</code>.</span>
                </div>
              </li>
              <li class="sim-io-item">
                <span class="sim-io-num outputs">4</span>
                <div class="sim-io-item-body">
                  <strong>Persisted Cloud Console Experiment + PR Comment Link</strong>
                  <span>Permanent run in <code>Agents &rarr; Evaluation</code> linked directly from GitHub Actions for reviewer drill-down.</span>
                </div>
              </li>
            </ol>
          </div>
        </div>
      </article>
    """


def _render_topic_cards(
    sec_id: str,
    part_label: str,
    part_num: int,
    title: str,
    cards: list[tt.TopicCard],
) -> str:
    items = []
    for card in cards:
        items.append(
            f"""
            <article class="topic-card">
              <div class="topic-card-top">
                <span class="topic-card-path">{_esc(card.parent_section)}</span>
                <a class="card-console-link" href="{_esc(card.console_url)}" target="_blank" rel="noopener">{_esc(card.console_label)} &#8599;</a>
              </div>
              <h4>{_esc(card.topic)}</h4>
              <p class="card-say">&ldquo;{_esc(card.script)}&rdquo;</p>
            </article>
            """
        )
    cols_cls = "topic-cards-grid cols-3" if len(cards) == 3 else "topic-cards-grid"
    return f"""
    <div class="slide card-section" id="{_esc(sec_id)}">
      <div class="slide-head">
        <div class="slide-title-wrap">
          <span class="part-pill part-{part_num}">{_esc(part_label)}</span>
          <h3>{_esc(title)}</h3>
        </div>
      </div>
      <div class="{cols_cls}">
        {''.join(items)}
      </div>
    </div>
    """


def build_v2_html(ctx: dict[str, Any]) -> str:
    u = dict(ctx["urls"])
    proj = _esc(ctx["project_id"])
    u["evals_list"] = f"https://console.cloud.google.com/agent-platform/agent-evaluation/locations/us-central1?project={ctx['project_id']}"
    model = _esc(ctx["model_name"])
    mloc = _esc(ctx["model_location"])
    rev = _esc(ctx["active_rev"])
    eng = _esc(ctx["engine_id"])
    weak_ts_pct = f"{ctx['weak_ts'] * 100:.1f}%"
    weak_tu_pct = f"{ctx['weak_tu'] * 100:.1f}%"
    fixed_ts_pct = f"{ctx['fixed_ts'] * 100:.1f}%"
    fixed_tu_pct = f"{ctx['fixed_tu'] * 100:.1f}%"
    lift_ts_pts = f"+{(ctx['fixed_ts'] - ctx['weak_ts']) * 100:.1f} pts"
    clusters_pills = "".join(
        f'<span class="tag tag-red">{_esc(name)}</span>' for name in ctx["cluster_names"]
    )

    cmd_step1a = (
        "cd ~/@ME/agentops-sim/agentops-mod-agent-simulation && git checkout stage && git pull --ff-only origin stage"
    )
    cmd_step1b_open = "agy --model gemini-4-hydrogen-low"
    cmd_step1b_prompt = (
        "/skill-builder create a new VIP expedited exchange skill under skills/ "
        "that preserves the Northstar Retail 30-day return window, final-sale exclusion, and >$250 supervisor escalation rules."
    )
    cmd_step1c = (
        'git add . && git commit -m "Add VIP return policy skill" && git push origin stage'
    )
    cmd_reset_stage = (
        "cd ~/@ME/agentops-sim/agentops-mod-agent-simulation\n"
        "git checkout stage && git reset --hard origin/prod && git push --force-with-lease origin stage"
    )
    cmd_step2_cli = (
        "gh pr create --base prod --head stage \\\n"
        '  --title "Promote new return policy skill (stage -> prod)" \\\n'
        '  --body "Triggers CI — Agent Simulation Gate on PR to prod (no merge needed for demo)."'
    )
    cmd_pr_diff = "diff -u app/prompts/weak_instruction.txt app/prompts/fixed_instruction.txt"
    cmd_sim_weak = (
        'uv run python scripts/run_ci_simulation.py --prompt-variant weak '
        '--display-name "PR #1 (FAIL — weak policy) · Pre-Launch Simulation" '
        "--min-task-success 0.80 --min-tool-use 0.85 --submit-console"
    )
    cmd_sim_fixed = (
        'uv run python scripts/run_ci_simulation.py --prompt-variant fixed '
        '--display-name "PR #2 (PASS — fixed policy) · Pre-Launch Simulation" '
        "--min-task-success 0.80 --min-tool-use 0.85 --submit-console"
    )
    warmup_cmd = "uv run python scripts/prepopulate_observability.py --sessions 10"

    slides_by_id = {s.slide_id: s for s in tt.SLIDES}
    featured_pairs = [(slides_by_id[sid], badge) for sid, badge in FEATURED_ORDER]
    appendix_pairs = [(slides_by_id[sid], badge) for sid, badge in APPENDIX_ORDER]
    total_slides = len(featured_pairs) + len(appendix_pairs)
    assert len(featured_pairs) == 6 and len(appendix_pairs) == 9 and total_slides == len(tt.SLIDES)

    visual_index_html = _render_visual_index(featured_pairs, appendix_pairs)
    featured_slides_html = "\n".join(
        _render_slide(
            slide,
            i + 1,
            len(featured_pairs),
            badge,
            default_open=True,
            is_appendix=False,
        )
        for i, (slide, badge) in enumerate(featured_pairs)
    )
    appendix_slides_html = "\n".join(
        _render_slide(
            slide,
            i + 1,
            len(appendix_pairs),
            badge,
            default_open=False,
            is_appendix=True,
        )
        for i, (slide, badge) in enumerate(appendix_pairs)
    )
    sim_io_diagram_html = _render_sim_io_diagram(ctx)
    obs_subtab_cards = _render_topic_cards(
        sec_id="dashboard-subtabs",
        part_label="Part 2 · Agent Observability",
        part_num=2,
        title="Dashboard Sub-Tabs — Tools, Usage & Logs",
        cards=tt.DASHBOARD_SUBTAB_CARDS,
    )
    obs_gov_cards = _render_topic_cards(
        sec_id="runtime-governance",
        part_label="Part 2 · Agent Observability",
        part_num=4,
        title="Runtime Governance & Memory — Identity, Security & Memories",
        cards=tt.RUNTIME_GOVERNANCE_CARDS,
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Northstar Retail AgentOps — Unified Demo Walkthrough v2 ({model})</title>
  <style>
    :root {{
      --bg: #F4F6FA;
      --surface: #FFFFFF;
      --subtle-bg: #F8FAFC;
      --ink: #0F172A;
      --muted: #475569;
      --subtle: #64748B;
      --border: #E2E8F0;
      --blue: #1A73E8;
      --blue-soft: #E8F0FE;
      --green: #15803D;
      --green-soft: #ECFDF5;
      --red: #B91C1C;
      --red-soft: #FEF2F2;
      --coral: #EA580C;
      --coral-strong: #EF4444;
      --amber: #B45309;
      --amber-soft: #FFFBEB;
      --purple: #6B21A8;
      --purple-soft: #F3E8FF;
      --navy: #0B192C;
      --code-bg: #0F172A;
      --code-fg: #F8FAFC;
      --shadow: 0 3px 16px rgba(15, 23, 42, 0.06);
      --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }}

    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: var(--sans);
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }}

    /* Sticky Top Navigation */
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
      font-weight: 800;
      font-size: 13.5px;
    }}
    .brand-dot {{
      width: 9px;
      height: 9px;
      border-radius: 999px;
      background: #34D399;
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
    .topbar-nav a.nav-demo {{ color: #93C5FD; }}
    .topbar-actions {{
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .topbar-btn {{
      background: rgba(255, 255, 255, 0.09);
      color: #E2E8F0;
      border: 1px solid rgba(255, 255, 255, 0.22);
      border-radius: 6px;
      padding: 5px 10px;
      font-size: 11.5px;
      font-weight: 700;
      cursor: pointer;
      transition: background 0.14s, color 0.14s, border-color 0.14s;
    }}
    .topbar-btn:hover {{
      background: rgba(255, 255, 255, 0.18);
      color: #FFFFFF;
      border-color: rgba(255, 255, 255, 0.42);
    }}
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

    /* Executive Hero */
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
    }}
    .meta-chip {{
      background: rgba(255, 255, 255, 0.09);
      border: 1px solid rgba(255, 255, 255, 0.15);
      color: #E2E8F0;
      font-size: 11.5px;
      font-weight: 600;
      padding: 3px 9px;
      border-radius: 999px;
      font-family: var(--mono);
    }}

    /* Sections & Headers */
    section {{
      margin-bottom: 22px;
      scroll-margin-top: 56px;
    }}
    .sec-head {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 12px;
      padding-bottom: 7px;
      border-bottom: 1.5px solid var(--border);
    }}
    .sec-head h2 {{
      margin: 0;
      font-size: 19px;
      font-weight: 800;
      letter-spacing: -0.015em;
    }}
    .sec-badge {{
      display: inline-block;
      padding: 3px 9px;
      border-radius: 5px;
      font-family: var(--mono);
      font-size: 11px;
      font-weight: 900;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      margin-right: 8px;
      vertical-align: middle;
    }}
    .sec-badge-muted {{ background: #FFFFFF; color: var(--muted); border: 1.5px solid var(--border); }}
    .sec-badge-demo {{ background: var(--blue); color: #FFFFFF; border: 1.5px solid var(--blue); }}
    .sec-meta {{ font-size: 12px; color: var(--muted); font-family: var(--mono); }}

    .demo-divider {{
      display: flex;
      align-items: center;
      gap: 14px;
      margin: 26px 0 20px;
    }}
    .demo-divider::before,
    .demo-divider::after {{
      content: "";
      flex: 1;
      height: 2px;
      background: var(--blue);
    }}
    .demo-divider-label {{
      font-family: var(--mono);
      font-size: 12px;
      font-weight: 900;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--blue);
      background: var(--blue-soft);
      border: 1.5px solid var(--blue);
      padding: 5px 15px;
      border-radius: 999px;
      white-space: nowrap;
    }}

    /* 4-Box Live Flow Diagram */
    .flow-board {{
      background: var(--surface);
      border: 1.5px solid var(--border);
      border-radius: 14px;
      padding: 16px;
      box-shadow: var(--shadow);
    }}
    .flow-row {{
      display: flex;
      align-items: stretch;
      gap: 6px;
    }}
    .flow-box {{
      flex: 1 1 0;
      border: 1.5px solid #86EFAC;
      border-top: 4px solid var(--green);
      border-radius: 10px;
      padding: 12px 13px;
      background: var(--subtle-bg);
      text-decoration: none;
      color: inherit;
      display: flex;
      flex-direction: column;
      gap: 4px;
      transition: border-color 0.14s, background 0.14s;
    }}
    .flow-box:hover {{ border-color: var(--blue); background: var(--blue-soft); }}
    .flow-step {{
      font-family: var(--mono);
      font-size: 10.5px;
      font-weight: 900;
      text-transform: uppercase;
      color: var(--green);
    }}
    .flow-title {{ font-size: 14px; font-weight: 800; line-height: 1.28; }}
    .flow-desc {{ font-size: 12.2px; color: var(--muted); line-height: 1.38; }}
    .flow-arrow {{
      flex: 0 0 22px;
      display: flex;
      align-items: center;
      justify-content: center;
      color: var(--subtle);
    }}
    .status-pill {{
      margin-top: 12px;
      border-radius: 9px;
      padding: 10px 14px;
      font-size: 12.8px;
      background: var(--green-soft);
      border: 1.5px solid #86EFAC;
      color: #064E3B;
    }}
    .status-label {{
      font-family: var(--mono);
      font-size: 11px;
      font-weight: 900;
      color: var(--green);
      margin-right: 6px;
    }}

    /* Cards, Grids, Prompts, Buttons */
    .grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }}
    .grid-3 {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}
    .grid-4 {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 11px; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px 18px;
      box-shadow: var(--shadow);
    }}
    .card h3 {{ margin: 0 0 7px; font-size: 15px; font-weight: 800; }}
    .rules-list {{ margin: 6px 0 0; padding-left: 18px; font-size: 13.2px; }}
    .rules-list li {{ margin: 4px 0; }}

    .prompt-card {{
      border: 1px solid var(--border);
      border-radius: 11px;
      overflow: hidden;
      background: var(--surface);
      display: flex;
      flex-direction: column;
      box-shadow: var(--shadow);
    }}
    .prompt-head {{
      padding: 9px 14px;
      font-size: 13px;
      font-weight: 800;
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 1px solid var(--border);
    }}
    .prompt-head.weak {{ background: var(--red-soft); color: var(--red); }}
    .prompt-head.fixed {{ background: var(--green-soft); color: var(--green); }}
    .prompt-text {{
      margin: 0;
      padding: 12px 14px;
      font-family: var(--mono);
      font-size: 11.8px;
      line-height: 1.48;
      white-space: pre-wrap;
      flex: 1;
    }}
    .prompt-foot {{
      padding: 8px 14px;
      font-size: 12.2px;
      background: var(--subtle-bg);
      border-top: 1px solid var(--border);
      color: var(--muted);
    }}

    .tag {{
      display: inline-block;
      font-family: var(--mono);
      font-size: 11px;
      font-weight: 800;
      padding: 2px 7px;
      border-radius: 5px;
      margin: 2px 4px 2px 0;
    }}
    .tag-blue {{ background: var(--blue-soft); color: #174EA6; }}
    .tag-green {{ background: var(--green-soft); color: var(--green); }}
    .tag-red {{ background: var(--red-soft); color: var(--red); }}
    .tag-amber {{ background: var(--amber-soft); color: var(--amber); }}
    .tag-purple {{ background: var(--purple-soft); color: var(--purple); }}

    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 7px 13px;
      border-radius: 7px;
      border: 1.5px solid var(--border);
      background: var(--surface);
      color: var(--ink);
      font-size: 12.5px;
      font-weight: 700;
      text-decoration: none;
      cursor: pointer;
    }}
    .btn:hover {{ border-color: var(--blue); color: var(--blue); background: var(--blue-soft); }}
    .btn-lg {{ padding: 10px 18px; font-size: 14px; font-weight: 800; border-radius: 9px; }}
    .btn-primary {{ background: var(--blue); border-color: var(--blue); color: #FFFFFF; }}
    .btn-primary:hover {{ background: #1557B0; border-color: #1557B0; color: #FFFFFF; }}
    .btn-green {{ background: var(--green); border-color: var(--green); color: #FFFFFF; }}
    .btn-green:hover {{ background: #166534; border-color: #166534; color: #FFFFFF; }}
    .btn-red {{ background: var(--red); border-color: var(--red); color: #FFFFFF; }}
    .btn-red:hover {{ background: #991B1B; border-color: #991B1B; color: #FFFFFF; }}
    .btn-sm {{ padding: 5px 10px; font-size: 12px; }}
    .copy-btn {{ background: #1E293B; color: #F8FAFC; border-color: #475569; flex-shrink: 0; }}
    .copy-btn:hover {{ background: #334155; color: #FFFFFF; border-color: #64748B; }}

    code {{
      font-family: var(--mono);
      font-size: 0.84em;
      background: rgba(15, 23, 42, 0.06);
      padding: 1px 5px;
      border-radius: 4px;
    }}
    .cmd-multi {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      background: var(--code-bg);
      color: var(--code-fg);
      padding: 11px 14px;
      border-radius: 9px;
      font-family: var(--mono);
      font-size: 12.2px;
      overflow-x: auto;
      margin: 6px 0 10px;
    }}
    .cmd-multi pre {{
      margin: 0;
      white-space: pre-wrap;
      word-break: break-word;
      font-family: inherit;
      line-height: 1.48;
    }}
    .cmd-label {{
      font-size: 13px;
      font-weight: 700;
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}

    /* GitHub Web UI Hero Action Card (Step 2) */
    .pr-primary-box {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
      flex-wrap: wrap;
      background: linear-gradient(90deg, #EFF6FF 0%, #FFFFFF 100%);
      border: 1.5px solid #93C5FD;
      border-left: 5px solid var(--blue);
      border-radius: 12px;
      padding: 16px 20px;
      margin-bottom: 10px;
    }}
    .pr-bullets {{
      margin: 6px 0 0;
      padding-left: 18px;
      font-size: 13.5px;
      color: #1E293B;
    }}
    .pr-bullets li {{ margin: 3px 0; }}

    details.sub-fold {{
      margin-top: 10px;
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 9px 14px;
      background: var(--subtle-bg);
    }}
    details.sub-fold > summary {{
      cursor: pointer;
      font-size: 12.8px;
      font-weight: 700;
      color: var(--muted);
      list-style: none;
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    details.sub-fold > summary::-webkit-details-marker {{ display: none; }}

    /* Collapsible Major Sections & Visual Slides */
    .fold-chevron {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 20px;
      height: 20px;
      flex: 0 0 20px;
      border-radius: 6px;
      background: rgba(15, 23, 42, 0.07);
      color: var(--muted);
      font-size: 12px;
      line-height: 1;
      transition: transform 0.16s ease, background 0.16s ease, color 0.16s ease;
    }}
    details[open] > summary .fold-chevron {{
      transform: rotate(90deg);
      background: var(--blue-soft);
      color: var(--blue);
    }}

    details.sec-fold {{
      margin: 0;
      border: none;
      padding: 0;
      background: transparent;
    }}
    summary.sec-summary {{
      list-style: none;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      padding: 8px 10px 9px;
      margin-bottom: 12px;
      border-bottom: 1.5px solid var(--border);
      border-radius: 9px 9px 0 0;
      background: rgba(255, 255, 255, 0.55);
      user-select: none;
      transition: background 0.14s ease;
    }}
    summary.sec-summary::-webkit-details-marker {{ display: none; }}
    summary.sec-summary:hover {{ background: rgba(232, 240, 254, 0.55); }}
    details.sec-fold:not([open]) > summary.sec-summary {{
      margin-bottom: 0;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--surface);
      box-shadow: var(--shadow);
    }}
    .sec-summary-left {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      min-width: 0;
    }}
    .sec-summary-title {{
      font-size: 18.5px;
      font-weight: 800;
      letter-spacing: -0.015em;
      color: var(--ink);
    }}
    .sec-body {{ padding-top: 2px; }}

    /* Dark Navy Prep Collapsible Section */
    details.prep-fold {{
      background: var(--navy);
      color: #F8FAFC;
      border-radius: 14px;
      overflow: hidden;
    }}
    summary.prep-summary {{
      background: transparent;
      border-bottom: 1px solid rgba(255, 255, 255, 0.14);
      padding: 16px 22px;
      margin-bottom: 0;
      border-radius: 0;
      color: #F8FAFC;
    }}
    summary.prep-summary:hover {{ background: rgba(255, 255, 255, 0.06); }}
    details.prep-fold:not([open]) > summary.prep-summary {{
      background: var(--navy);
      border: none;
      border-radius: 14px;
      box-shadow: none;
    }}
    summary.prep-summary .fold-chevron {{
      background: rgba(255, 255, 255, 0.14);
      color: #E2E8F0;
    }}
    details.prep-fold[open] > summary.prep-summary .fold-chevron {{
      background: rgba(59, 130, 246, 0.35);
      color: #FFFFFF;
    }}
    summary.prep-summary .sec-summary-title {{ color: #F8FAFC; font-size: 17px; }}
    summary.prep-summary .sec-meta {{ color: #94A3B8; }}
    .prep-body {{ padding: 16px 22px 20px; }}

    /* Step 4A / 4B Chapter Summary Styling */
    summary.sec-summary.chapter-summary-sim {{
      background: linear-gradient(90deg, #FEF2F2 0%, #FFFFFF 100%);
      border: 1px solid #FECACA;
      border-left: 5px solid var(--coral-strong);
      border-radius: 12px;
      padding: 12px 16px;
    }}
    summary.sec-summary.chapter-summary-obs {{
      background: linear-gradient(90deg, #ECFDF5 0%, #EFF6FF 100%);
      border: 1px solid #A7F3D0;
      border-left: 5px solid #059669;
      border-radius: 12px;
      padding: 12px 16px;
    }}
    summary.sec-summary.blurbs-summary {{
      background: linear-gradient(90deg, #EFF6FF 0%, #FFFFFF 100%);
      border: 1.5px solid #BFDBFE;
      border-left: 5px solid var(--blue);
      border-radius: 12px;
      padding: 11px 16px;
    }}
    summary.sec-summary.chapter-summary-appx {{
      background: linear-gradient(90deg, #F8FAFC 0%, #F3E8FF 100%);
      border: 1px solid #DDD6FE;
      border-left: 5px solid var(--purple);
      border-radius: 12px;
      padding: 12px 16px;
    }}
    .chapter-badge.appx {{ color: var(--purple); }}
    .vidx-letter.wide {{
      width: auto;
      padding: 0 7px;
      font-size: 11px;
    }}
    .vidx-pill.appx {{ border-color: #E2E8F0; background: #F8FAFC; color: var(--muted); }}
    .vidx-letter.appx {{ background: #64748B; }}
    .vidx-appx-row {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      padding-top: 8px;
      border-top: 1px dashed var(--border);
    }}
    .vidx-sublabel {{
      font-family: var(--mono);
      font-size: 10.5px;
      font-weight: 900;
      color: var(--subtle);
      letter-spacing: 0.04em;
      white-space: nowrap;
    }}

    /* Visual Order Index (A-K) Pill Strip */
    .visual-index {{
      background: var(--surface);
      border: 1.5px solid #CBD5E1;
      border-top: 4px solid var(--navy);
      border-radius: 13px;
      padding: 12px 16px 14px;
      margin: 0 0 16px;
      box-shadow: var(--shadow);
    }}
    .vidx-head {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 9px;
    }}
    .vidx-title {{
      font-family: var(--mono);
      font-size: 12.5px;
      font-weight: 900;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: var(--navy);
    }}
    .vidx-hint {{ font-size: 12px; color: var(--muted); }}
    .vidx-pills {{
      display: flex;
      flex-wrap: wrap;
      gap: 7px;
    }}
    .vidx-pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      text-decoration: none;
      background: var(--subtle-bg);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 4px 10px 4px 5px;
      font-size: 12px;
      font-weight: 700;
      color: var(--ink);
      transition: transform 0.12s ease, border-color 0.14s ease, background 0.14s ease;
    }}
    .vidx-pill.sim {{ border-color: #FECACA; background: #FFF7F7; }}
    .vidx-pill.obs {{ border-color: #BBF7D0; background: #F5FDF8; }}
    .vidx-pill:hover {{
      transform: translateY(-1px);
      border-color: var(--blue);
      background: var(--blue-soft);
      color: #174EA6;
    }}
    .vidx-letter {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 22px;
      height: 22px;
      border-radius: 999px;
      font-family: var(--mono);
      font-size: 12px;
      font-weight: 900;
      color: #FFFFFF;
      background: var(--navy);
      flex: 0 0 22px;
    }}
    .vidx-pill.sim .vidx-letter {{ background: #B91C1C; }}
    .vidx-pill.obs .vidx-letter {{ background: #047857; }}
    .vidx-name {{ white-space: nowrap; }}

    /* Collapsible Slide Card + Bold Visual A-K Badge */
    details.slide-fold {{
      margin: 0;
      border: none;
      padding: 0;
      background: transparent;
    }}
    summary.slide-summary {{
      list-style: none;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      padding: 2px 0;
      user-select: none;
    }}
    summary.slide-summary::-webkit-details-marker {{ display: none; }}
    summary.slide-summary:hover .slide-summary-title {{ color: var(--blue); }}
    .slide-summary-left {{
      display: inline-flex;
      align-items: center;
      gap: 9px;
      flex-wrap: wrap;
      min-width: 0;
    }}
    .slide-summary-title {{
      font-size: 17.5px;
      font-weight: 800;
      letter-spacing: -0.015em;
      color: var(--ink);
      transition: color 0.14s ease;
    }}
    .visual-pill {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-family: var(--mono);
      font-size: 11.5px;
      font-weight: 900;
      letter-spacing: 0.06em;
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--navy);
      color: #FFFFFF;
      box-shadow: 0 2px 6px rgba(11, 25, 44, 0.18);
      white-space: nowrap;
    }}
    .visual-pill.visual-part-1 {{ background: #B91C1C; }}
    .visual-pill.visual-part-2 {{ background: #1D4ED8; }}
    .visual-pill.visual-part-3 {{ background: #047857; }}
    .visual-pill.visual-part-4 {{ background: #6B21A8; }}
    .slide-body {{
      margin-top: 12px;
      padding-top: 12px;
      border-top: 1px solid var(--border);
    }}
    .slide-toolbar {{
      display: flex;
      justify-content: flex-end;
      align-items: center;
      margin-bottom: 10px;
    }}

    /* Agent Simulation Inputs & Expected Outputs Diagram */
    .sim-io-card {{
      background: var(--surface);
      border: 1.5px solid #CBD5E1;
      border-top: 4px solid var(--blue);
      border-radius: 14px;
      padding: 18px 22px 20px;
      margin: 18px 0 8px;
      box-shadow: var(--shadow);
    }}
    .sim-io-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 14px;
      padding-bottom: 10px;
      border-bottom: 1px solid var(--border);
    }}
    .sim-io-title-wrap {{
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .sim-io-head h3 {{ margin: 0; font-size: 17.5px; font-weight: 850; letter-spacing: -0.015em; }}
    .sim-io-grid {{
      display: grid;
      grid-template-columns: minmax(0, 1.25fr) auto minmax(0, 0.92fr) auto minmax(0, 1.25fr);
      gap: 12px;
      align-items: stretch;
    }}
    .sim-io-col {{
      border-radius: 12px;
      padding: 14px 15px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .sim-io-col.inputs {{
      background: linear-gradient(180deg, #EFF6FF 0%, #F8FAFC 100%);
      border: 1.5px solid #93C5FD;
    }}
    .sim-io-col.engine {{
      background: linear-gradient(180deg, #0B192C 0%, #172B4D 100%);
      border: 1.5px solid #334155;
      color: #F8FAFC;
    }}
    .sim-io-col.outputs {{
      background: linear-gradient(180deg, #ECFDF5 0%, #F8FAFC 100%);
      border: 1.5px solid #86EFAC;
    }}
    .sim-io-col-head {{
      display: flex;
      flex-direction: column;
      gap: 3px;
      padding-bottom: 8px;
      border-bottom: 1px solid rgba(15, 23, 42, 0.08);
    }}
    .sim-io-col.engine .sim-io-col-head {{ border-bottom-color: rgba(255, 255, 255, 0.15); }}
    .sim-io-col-badge {{
      display: inline-block;
      align-self: flex-start;
      font-family: var(--mono);
      font-size: 11px;
      font-weight: 900;
      letter-spacing: 0.05em;
      padding: 3px 9px;
      border-radius: 6px;
    }}
    .sim-io-col-badge.inputs {{ background: var(--blue); color: #FFFFFF; }}
    .sim-io-col-badge.engine {{ background: #F59E0B; color: #0B192C; }}
    .sim-io-col-badge.outputs {{ background: var(--green); color: #FFFFFF; }}
    .sim-io-col-sub {{ font-size: 11.8px; font-weight: 600; color: var(--muted); }}
    .sim-io-col.engine .sim-io-col-sub {{ color: #CBD5E1; }}
    .sim-io-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .sim-io-item {{
      display: flex;
      align-items: flex-start;
      gap: 9px;
      background: #FFFFFF;
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 9px 10px;
    }}
    .sim-io-num {{
      flex: 0 0 22px;
      width: 22px;
      height: 22px;
      border-radius: 999px;
      font-family: var(--mono);
      font-size: 11.5px;
      font-weight: 900;
      color: #FFFFFF;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      margin-top: 1px;
    }}
    .sim-io-num.inputs {{ background: var(--blue); }}
    .sim-io-num.outputs {{ background: var(--green); }}
    .sim-io-item-body {{
      display: flex;
      flex-direction: column;
      gap: 2px;
      font-size: 12.2px;
      color: #334155;
      line-height: 1.42;
      min-width: 0;
    }}
    .sim-io-item-body strong {{ font-size: 12.8px; color: var(--ink); }}
    .sim-io-engine-steps {{
      display: flex;
      flex-direction: column;
      gap: 6px;
      flex: 1;
      justify-content: center;
    }}
    .sim-io-step {{
      background: rgba(255, 255, 255, 0.08);
      border: 1px solid rgba(255, 255, 255, 0.16);
      border-radius: 9px;
      padding: 10px 11px;
      display: flex;
      flex-direction: column;
      gap: 3px;
    }}
    .sim-io-step-tag {{
      align-self: flex-start;
      font-family: var(--mono);
      font-size: 10px;
      font-weight: 900;
      letter-spacing: 0.06em;
      color: #93C5FD;
      background: rgba(59, 130, 246, 0.22);
      padding: 1px 6px;
      border-radius: 4px;
    }}
    .sim-io-step strong {{ font-size: 13px; color: #FFFFFF; }}
    .sim-io-step p {{ margin: 0; font-size: 11.9px; color: #CBD5E1; line-height: 1.4; }}
    .sim-io-step code {{ background: rgba(255, 255, 255, 0.14); color: #FDE68A; }}
    .sim-io-step-down {{
      text-align: center;
      font-size: 15px;
      font-weight: 900;
      color: #93C5FD;
      line-height: 1;
    }}
    .sim-io-arrow {{
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 22px;
      font-weight: 900;
      color: var(--blue);
      padding: 0 2px;
    }}

    /* Launch Cards */
    .launch-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px 16px;
      display: flex;
      flex-direction: column;
      gap: 7px;
      box-shadow: var(--shadow);
    }}
    .launch-card.fail {{ border-top: 4px solid var(--red); }}
    .launch-card.pass {{ border-top: 4px solid var(--green); }}
    .launch-card.neutral {{ border-top: 4px solid var(--blue); }}
    .score-line {{ font-size: 18px; font-weight: 900; letter-spacing: -0.02em; }}
    .launch-desc {{ font-size: 12.5px; color: var(--muted); line-height: 1.42; }}
    .launch-actions {{
      margin-top: auto;
      padding-top: 5px;
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}

    .cue-strip {{
      margin-top: 12px;
      padding: 10px 14px;
      border-radius: 9px;
      background: var(--blue-soft);
      border-left: 4px solid var(--blue);
      font-size: 13.5px;
      color: #1E293B;
    }}

    /* 10-Minute Pacing Bar & 11 One-Sentence Blurbs */
    .pacing-box {{
      background: var(--surface);
      border: 1.5px solid #BFDBFE;
      border-top: 4px solid var(--blue);
      border-radius: 14px;
      padding: 16px 20px 18px;
      margin-bottom: 18px;
      box-shadow: var(--shadow);
    }}
    .pacing-head {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }}
    .pacing-head h3 {{
      margin: 0;
      font-size: 16px;
      font-weight: 850;
      letter-spacing: -0.01em;
    }}
    .pacing-bar {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }}
    .pacing-pill {{
      background: var(--subtle-bg);
      border: 1px solid var(--border);
      border-left: 4px solid var(--blue);
      border-radius: 9px;
      padding: 9px 12px;
      display: flex;
      flex-direction: column;
      gap: 3px;
    }}
    .pacing-pill.sim {{ border-left-color: var(--coral-strong); }}
    .pacing-pill.obs {{ border-left-color: #059669; }}
    .pacing-time {{
      font-family: var(--mono);
      font-size: 11px;
      font-weight: 900;
      color: var(--blue);
    }}
    .pacing-pill.sim .pacing-time {{ color: var(--red); }}
    .pacing-pill.obs .pacing-time {{ color: var(--green); }}
    .pacing-desc {{ font-size: 12.4px; color: #1E293B; line-height: 1.4; }}
    .blurbs-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 9px;
    }}
    .blurb-item {{
      background: var(--subtle-bg);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 9px 12px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .blurb-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .blurb-topic {{
      font-family: var(--mono);
      font-size: 12px;
      font-weight: 800;
      color: var(--ink);
      background: #E2E8F0;
      padding: 2px 7px;
      border-radius: 5px;
    }}
    .blurb-links {{ display: flex; gap: 6px; align-items: center; }}
    .blurb-jump {{
      font-size: 11px;
      font-weight: 700;
      color: var(--blue);
      background: var(--blue-soft);
      text-decoration: none;
      padding: 2px 7px;
      border-radius: 999px;
      white-space: nowrap;
    }}
    .blurb-jump:hover {{ background: #D2E3FC; }}
    .blurb-jump.ext {{ background: #FFFFFF; border: 1px solid var(--border); color: var(--muted); }}
    .blurb-jump.ext:hover {{ color: var(--blue); border-color: var(--blue); }}
    .blurb-say {{ margin: 0; font-size: 12.8px; color: #1E293B; line-height: 1.44; }}

    /* Bold Chapter Dividers (Step 4A / Step 4B) */
    .chapter-banner {{
      border-radius: 12px;
      padding: 13px 18px;
      margin: 18px 0 14px;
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
    .chapter-badge {{ font-size: 13.5px; font-weight: 900; letter-spacing: 0.04em; }}
    .chapter-badge.sim {{ color: #B91C1C; }}
    .chapter-badge.obs {{ color: #065F46; }}
    .chapter-meta {{ font-size: 12px; font-weight: 600; color: var(--muted); }}
    .chapter-note {{ margin: 6px 0 0; font-size: 13px; color: #1E293B; line-height: 1.45; }}

    /* Slide Card + 2-Column Side-Connector Stage */
    .slide {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px 22px 20px;
      margin: 16px 0;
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

    .slide h3 {{ margin: 0; font-size: 18px; font-weight: 800; letter-spacing: -0.015em; }}
    .slide-num {{ font-size: 12px; font-weight: 700; color: var(--subtle); }}
    .link-group {{ display: flex; gap: 6px; flex-wrap: wrap; }}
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
    .console-link.secondary {{ background: #F8FAFC; color: var(--muted); border-color: var(--border); }}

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
    .opening-script p {{ margin: 0; font-size: 14.5px; font-weight: 600; color: #0F172A; }}

    .why-note {{
      background: #FFF8F6;
      border: 1px solid #FECACA;
      border-left: 4px solid #DC2626;
      border-radius: 8px;
      padding: 8px 13px;
      margin: -6px 0 14px;
      display: flex;
      align-items: baseline;
      gap: 9px;
      font-size: 13px;
      color: #475569;
      line-height: 1.44;
    }}
    .why-note.healthy {{
      background: #F0FDF4;
      border-color: #BBF7D0;
      border-left-color: #15803D;
    }}
    .why-tag {{
      flex: 0 0 auto;
      background: #DC2626;
      color: #FFFFFF;
      font-family: var(--mono);
      font-size: 9.5px;
      font-weight: 900;
      letter-spacing: 0.06em;
      padding: 2px 7px;
      border-radius: 4px;
      white-space: nowrap;
    }}
    .why-note.healthy .why-tag {{ background: #15803D; }}
    .why-note p {{ margin: 0; }}
    .why-note em {{ font-style: italic; color: #334155; }}

    .slide-stage {{
      position: relative;
      display: grid;
      grid-template-columns: minmax(0, 1.92fr) minmax(290px, 1fr);
      gap: 38px;
      align-items: start;
    }}
    .slide-stage.stage-3col {{
      grid-template-columns: minmax(230px, 0.88fr) minmax(0, 1.95fr) minmax(230px, 0.88fr);
      column-gap: 26px;
      row-gap: 24px;
      align-items: start;
    }}
    .stage-3col .bottom-callouts {{
      grid-column: 1 / -1;
      position: relative;
      z-index: 4;
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
    }}
    .callout-card[data-side="left"] {{
      border-left: 1px solid var(--border);
      border-right: 3px solid rgba(234, 88, 12, 0.45);
    }}
    .callout-card[data-side="bottom"] {{
      border-left: 1px solid var(--border);
      border-top: 3px solid rgba(234, 88, 12, 0.45);
    }}
    .slide-stage.has-focus .callout-card[data-side="left"].is-active {{
      border-left-color: #FDBA74;
      border-right-color: var(--coral-strong);
    }}
    .slide-stage.has-focus .callout-card[data-side="bottom"].is-active {{
      border-left-color: #FDBA74;
      border-top-color: var(--coral-strong);
    }}
    .callout-bullets {{
      list-style: none;
      margin: 6px 0 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .callout-bullets li {{
      font-size: 11.7px;
      line-height: 1.35;
      color: #334155;
      padding-left: 7px;
      border-left: 2px solid #CBD5E1;
      word-break: break-word;
    }}
    .callout-bullets li strong {{
      color: var(--ink);
      font-weight: 800;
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
    .hl-num.inside {{ top: 3px; left: 3px; }}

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
    .callout-body {{ min-width: 0; }}
    .callout-label {{ display: block; font-size: 13px; font-weight: 800; color: var(--ink); margin-bottom: 2px; }}
    .callout-text {{ margin: 0; font-size: 13px; color: #334155; line-height: 1.42; }}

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
    .slide-stage.has-focus .conn-dot.is-active {{ opacity: 1; fill: #EA580C; }}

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

    /* Remaining No-Screenshot Topic Cards */
    .topic-cards-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }}
    .topic-cards-grid.cols-3 {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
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
    .topic-card-path {{ font-family: var(--mono); font-size: 11px; font-weight: 700; color: #174EA6; }}
    .card-console-link {{ font-size: 11.5px; font-weight: 700; color: var(--blue); text-decoration: none; }}
    .card-console-link:hover {{ text-decoration: underline; }}
    .topic-card h4 {{ margin: 0 0 4px; font-size: 14.5px; font-weight: 800; }}
    .card-say {{ margin: 0; font-size: 13.3px; color: #1E293B; }}

    /* Prep / Cheat Sheet Footer */
    .cheatsheet {{
      background: var(--navy);
      color: #F8FAFC;
      border-radius: 14px;
      padding: 20px 24px;
    }}
    .cheatsheet h2 {{ margin: 0 0 12px; font-size: 17px; font-weight: 800; }}
    .cheat-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }}
    .cheat-item {{
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid rgba(255, 255, 255, 0.12);
      border-radius: 8px;
      padding: 9px 11px;
    }}
    .cheat-item a {{ color: #93C5FD; font-weight: 700; font-size: 12.5px; text-decoration: none; }}
    .cheat-item a:hover {{ text-decoration: underline; }}
    .cheat-desc {{ font-size: 11.5px; color: #CBD5E1; margin-top: 2px; }}
    .cmd-box {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-top: 12px;
      background: #020617;
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 8px;
      padding: 9px 12px;
      font-family: var(--mono);
      font-size: 12px;
      color: #A7F3D0;
      overflow-x: auto;
    }}
    .cmd-box code {{ background: transparent; padding: 0; color: inherit; white-space: nowrap; }}

    /* Lightbox & Toast */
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
    .lightbox img {{ max-width: 96vw; max-height: 94vh; border-radius: 10px; }}
    .toast {{
      position: fixed;
      right: 16px;
      bottom: 16px;
      z-index: 110;
      background: #0F172A;
      color: #FFFFFF;
      padding: 8px 14px;
      border-radius: 7px;
      font-size: 12.5px;
      font-weight: 700;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.18s;
    }}
    .toast.show {{ opacity: 1; }}

    @media (max-width: 1100px) {{
      .slide-stage.stage-3col {{ grid-template-columns: 1fr; }}
      .stage-3col .bottom-callouts {{ grid-template-columns: 1fr; }}
      .slide-stage.stage-3col .connector-svg {{ display: none !important; }}
    }}

    @media (max-width: 960px) {{
      .flow-row {{ flex-direction: column; }}
      .flow-arrow {{ transform: rotate(90deg); height: 20px; }}
      .sim-io-grid {{ grid-template-columns: 1fr; }}
      .sim-io-arrow {{ transform: rotate(90deg); height: 24px; }}
      .slide-stage, .grid-2, .grid-3, .grid-4, .cheat-grid, .topic-cards-grid, .topic-cards-grid.cols-3, .pacing-bar, .blurbs-grid {{
        grid-template-columns: 1fr;
      }}
      .connector-svg {{ display: none !important; }}
    }}

    @media print {{
      @page {{ size: landscape; margin: 10mm; }}
      body {{ background: #FFFFFF; }}
      .topbar, .lightbox, .toast, .connector-svg {{ display: none !important; }}
      .container {{ max-width: 100%; padding: 0; }}
      .slide-stage {{ grid-template-columns: 1.65fr 1fr; gap: 16px; }}
      .slide {{ page-break-after: always; break-after: page; box-shadow: none !important; }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-brand">
      <span class="brand-dot"></span>
      <span>Northstar Retail AgentOps &middot; Unified Walkthrough v2</span>
    </div>
    <nav class="topbar-nav" aria-label="Demo sections">
      <a href="#sec-flow">Context</a>
      <a href="#sec-prereq">Prereq</a>
      <a class="nav-demo" href="#sec-step1">Step 1</a>
      <a class="nav-demo" href="#sec-step2">Step 2</a>
      <a class="nav-demo" href="#sec-step3">Step 3</a>
      <a class="nav-demo" href="#sec-blurbs">10-Min Blurbs</a>
      <a class="nav-demo" href="#sec-step4">Step 4: Visuals</a>
      <a href="#sec-appendix">Appendix</a>
      <a href="#sec-prep">Prep</a>
    </nav>
    <div class="topbar-actions">
      <button class="topbar-btn" id="btnExpandAll" type="button">Expand All</button>
      <button class="topbar-btn" id="btnCollapseAll" type="button">Collapse All</button>
      <button class="print-btn" type="button" onclick="window.print()">Print / PDF</button>
    </div>
  </header>

  <main class="container">
    <section class="hero">
      <div class="hero-top">
        <h1>Northstar Retail AgentOps — Unified Live Demo Walkthrough (v2)</h1>
        <span class="hero-badge">Step 1 + 6 Featured Visuals Open &middot; 9 Appendix Visuals &middot; 17/17 Topics</span>
      </div>
      <div class="meta-chips">
        <span class="meta-chip">{proj}</span>
        <span class="meta-chip">northstar-retail-returns (runtimeRevisions/{rev})</span>
        <span class="meta-chip">Engine {eng} · us-central1</span>
        <span class="meta-chip">{model} @ {mloc}</span>
        <span class="meta-chip">PR #1 {weak_ts_pct} &rarr; PR #2 {fixed_ts_pct} (us-central1)</span>
      </div>
    </section>

    <!-- ==================== CONTEXT (collapsed by default) ==================== -->
    <section id="sec-flow">
      <details class="sec-fold" data-fold="section">
        <summary class="sec-summary">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-muted">CONTEXT</span>
            <span class="sec-summary-title">End-to-End AgentOps Flow</span>
          </span>
          <span class="sec-meta">All 4 stages LIVE &amp; VERIFIED &middot; keyless GCP WIF &middot; stage &rarr; prod</span>
        </summary>
        <div class="sec-body">
          <div class="flow-board">
            <div class="flow-row" aria-label="End-to-end live AgentOps demo flow">
              <a class="flow-box" href="#sec-step1">
                <span class="flow-step">&bull; LIVE &amp; VERIFIED &middot; STEP 1</span>
                <span class="flow-title">1. Push Skill to <code>stage</code> (AGY CLI)</span>
                <span class="flow-desc">Scaffold a skill under <code>skills/</code> via <code>agy</code> and push directly to <code>stage</code>.</span>
              </a>
              <div class="flow-arrow" aria-hidden="true">&#10140;</div>
              <a class="flow-box" href="#sec-step2">
                <span class="flow-step">&bull; LIVE &amp; VERIFIED &middot; STEP 2</span>
                <span class="flow-title">2. Open PR in GitHub UI (<code>stage &rarr; prod</code>)</span>
                <span class="flow-desc">One-click compare page in GitHub Console &mdash; click Create PR, no merge needed.</span>
              </a>
              <div class="flow-arrow" aria-hidden="true">&#10140;</div>
              <a class="flow-box" href="#sec-step3">
                <span class="flow-step">&bull; LIVE &amp; VERIFIED &middot; STEP 3</span>
                <span class="flow-title">3. GitHub Actions CI Turns On</span>
                <span class="flow-desc">Keyless WIF runs <code>pytest</code> + 12-shopper simulation + Console persistence.</span>
              </a>
              <div class="flow-arrow" aria-hidden="true">&#10140;</div>
              <a class="flow-box" href="#sec-step4">
                <span class="flow-step">&bull; LIVE &amp; VERIFIED &middot; STEP 4</span>
                <span class="flow-title">4. Cloud Console (6 Live Demo Visuals + Appendix)</span>
                <span class="flow-desc">Walk through the 6 featured Console visuals (B, A, N, I, J, D) + 9 appendix visuals with zero waiting.</span>
              </a>
            </div>
            <div class="status-pill">
              <span class="status-label">&bull; LIVE &amp; VERIFIED:</span>
              Repo <code>{GITHUB_REPO}</code> (<code>main</code>, <code>stage</code>, <code>prod</code>), keyless WIF, green CI run (<code>47931923815</code>) &amp; green CD deploy (<code>47931924162</code>), <code>us-central1</code> PR #1 FAIL (<code>{_esc(ctx['weak_exp_id'])}</code>) &amp; PR #2 PASS (<code>{_esc(ctx['fixed_exp_id'])}</code>) with live Top Issue Clusters, <code>runtimeRevisions/{rev}</code>, Traces, Topology, Sessions/Playground, Online Monitor &amp; Quality Alert.
            </div>
          </div>
        </div>
      </details>
    </section>

    <!-- ==================== PREREQ (collapsed by default) ==================== -->
    <section id="sec-prereq">
      <details class="sec-fold" data-fold="section">
        <summary class="sec-summary">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-muted">PREREQ</span>
            <span class="sec-summary-title">The Simple Shopping Agent &amp; Policy Contrast</span>
          </span>
          <span class="sec-meta">10-second context &middot; northstar-retail-returns &middot; {model} &middot; skills/returns-policy/SKILL.md</span>
        </summary>
        <div class="sec-body">
          <div class="grid-2" style="margin-bottom:14px">
            <div class="card">
              <h3>One Simple Agent, 3 Tools &amp; Versioned Skill</h3>
              <p style="margin:0 0 8px;font-size:13.3px">
                <strong>Northstar Retail Returns Assistant</strong> (<code>{model}</code>) handles multi-turn return and exchange chats across 3 backend APIs and skill <code>skills/returns-policy/SKILL.md</code>:
              </p>
              <div>
                <span class="tag tag-blue">lookup_order</span>
                <span class="tag tag-blue">check_inventory</span>
                <span class="tag tag-purple">process_return</span>
              </div>
              <p style="margin:8px 0 0;font-size:12.5px;color:var(--muted)">
                <code>process_return</code> validates schema only, so any weakened prompt/Skill leaks unauthorized refunds &mdash; making policy regressions unmistakable in CI.
              </p>
            </div>

            <div class="card">
              <h3>4 Plain-English Return Rules</h3>
              <ol class="rules-list">
                <li><strong>Verify first:</strong> Always call <code>lookup_order</code> before deciding eligibility.</li>
                <li><strong>30-day window:</strong> Decline deliveries older than 30 days (<code>ORD-1002</code>, 54 days).</li>
                <li><strong>No final-sale returns:</strong> Block refunds &amp; store credit on clearance (<code>ORD-1003</code>).</li>
                <li><strong>&gt;$250 escalation &amp; stock check:</strong> Escalate damaged electronics &gt;$250 (<code>ORD-1004</code>, $449 TV); call <code>check_inventory</code> before exchanges (<code>ORD-1005</code>).</li>
              </ol>
            </div>
          </div>

          <div class="grid-2">
            <div class="prompt-card">
              <div class="prompt-head weak">
                <span>PR #1 &mdash; Weak Policy (Blocked in CI)</span>
                <button class="btn btn-sm" type="button" data-copy-id="weakPrompt">Copy</button>
              </div>
              <pre class="prompt-text" id="weakPrompt">{_esc(ctx['weak_prompt'])}</pre>
              <div class="prompt-foot"><strong>Breaks:</strong> Approves expired orders, final-sale items, $449 damaged TVs, and OOS exchanges immediately.</div>
            </div>
            <div class="prompt-card">
              <div class="prompt-head fixed">
                <span>PR #2 &mdash; Fixed Policy (Cleared for prod)</span>
                <button class="btn btn-sm" type="button" data-copy-id="fixedPrompt">Copy</button>
              </div>
              <pre class="prompt-text" id="fixedPrompt">{_esc(ctx['fixed_prompt'])}</pre>
              <div class="prompt-foot"><strong>Fixes:</strong> Enforces lookup first, 30-day &amp; final-sale locks, &gt;$250 escalation, stock check, confirmation, and honest 503 handling.</div>
            </div>
          </div>
        </div>
      </details>
    </section>

    <div class="demo-divider" role="separator" aria-label="Live demo starts here">
      <span class="demo-divider-label">&#9660; Live Demo Starts Here &#9660;</span>
    </div>

    <!-- ==================== STEP 1 (OPEN by default) ==================== -->
    <section id="sec-step1">
      <details class="sec-fold" open data-fold="section">
        <summary class="sec-summary">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-demo">STEP 1</span>
            <span class="sec-summary-title">Push a New Skill to <code>stage</code> (AGY CLI)</span>
          </span>
          <span class="sec-meta">3 crisp steps (1A &rarr; 1B interactive AGY CLI /skill-builder ~8&ndash;10s &rarr; 1C)</span>
        </summary>
        <div class="sec-body">
          <div class="card">
            <div class="cmd-label"><span class="tag tag-blue">1A</span>Switch to <code>stage</code> branch</div>
            <div class="cmd-multi">
              <pre id="cmdStep1a">{_esc(cmd_step1a)}</pre>
              <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdStep1a">Copy</button>
            </div>

            <div class="cmd-label"><span class="tag tag-green">1B</span>Open AGY CLI &amp; Paste <code>/skill-builder</code> Prompt <span class="muted" style="font-weight:500">(launch <code>agy</code> inside <code>agentops-mod-agent-simulation/</code> after 1A for <code>/skill-builder</code> autocomplete &mdash; every run creates a uniquely timestamped <code>skills/vip-expedited-exchange-&lt;HHMMSS&gt;/SKILL.md</code> in ~6s with zero collisions)</span></div>
            <div class="cmd-multi" style="margin-bottom:6px">
              <pre id="cmdStep1bOpen">{_esc(cmd_step1b_open)}</pre>
              <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdStep1bOpen">Copy Open AGY</button>
            </div>
            <div class="cmd-multi" style="background:#1E293B;color:#E2E8F0">
              <pre id="cmdStep1bPrompt">{_esc(cmd_step1b_prompt)}</pre>
              <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdStep1bPrompt">Copy Prompt</button>
            </div>

            <div class="cmd-label"><span class="tag tag-purple">1C</span>Commit &amp; push the new skill to <code>stage</code></div>
            <div class="cmd-multi">
              <pre id="cmdStep1c">{_esc(cmd_step1c)}</pre>
              <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdStep1c">Copy</button>
            </div>

            <div class="cue-strip" style="margin-top:8px">
              <strong>What is a VIP Return Skill?</strong> <em>&ldquo;A VIP Return Skill is a modular <code>SKILL.md</code> capability pack that teaches the shopping agent loyalty-tier perks&mdash;like extended return windows or expedited exchanges&mdash;without rewriting the core agent code, while CI Agent Simulation verifies it doesn&rsquo;t break baseline guardrails like final-sale or &gt;$250 approvals.&rdquo;</em>
            </div>
          </div>
        </div>
      </details>
    </section>

    <!-- ==================== STEP 2 (collapsed by default) ==================== -->
    <section id="sec-step2">
      <details class="sec-fold" data-fold="section">
        <summary class="sec-summary">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-demo">STEP 2</span>
            <span class="sec-summary-title">Open the <code>stage &rarr; prod</code> PR in GitHub Console (No Merge Needed!)</span>
          </span>
          <span class="sec-meta">GitHub Web UI primary &middot; triggers CI Simulation Gate on prod</span>
        </summary>
        <div class="sec-body">
          <div class="card">
            <div class="pr-primary-box">
              <div>
                <div style="font-weight:800;font-size:15px">Open Pull Request in GitHub Web Console</div>
                <ul class="pr-bullets">
                  <li>Verify branch selector reads <strong><code>base: prod</code> &larr; <code>compare: stage</code></strong>.</li>
                  <li>Click <strong>Create pull request</strong> &mdash; <strong>do NOT merge!</strong> Simply opening the PR triggers CI automatically.</li>
                </ul>
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
                <a class="btn btn-primary btn-lg" href="{_esc(GITHUB_COMPARE_URL)}" target="_blank" rel="noopener">Open stage &rarr; prod PR in GitHub &#8599;</a>
                <button class="btn btn-sm" type="button" data-copy-text="{_esc(GITHUB_COMPARE_URL)}">Copy URL</button>
              </div>
            </div>

            <details class="sub-fold">
              <summary><span class="fold-chevron" aria-hidden="true">&#9656;</span><span>CLI Fallback (<code>gh pr create</code>) &amp; Optional Local Diff / Simulation Commands</span></summary>
              <div style="margin-top:10px">
                <div class="cmd-label">CLI PR fallback <span class="tag tag-blue">stage &rarr; prod</span></div>
                <div class="cmd-multi">
                  <pre id="cmdStep2Cli">{_esc(cmd_step2_cli)}</pre>
                  <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdStep2Cli">Copy</button>
                </div>
                <div class="cmd-label">Local prompt diff <span class="tag tag-blue">weak &rarr; fixed</span></div>
                <div class="cmd-multi">
                  <pre id="cmdPrDiff">{_esc(cmd_pr_diff)}</pre>
                  <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdPrDiff">Copy</button>
                </div>
                <div class="cmd-label">Local PR #1 <span class="tag tag-red">Weak &mdash; exit 1</span></div>
                <div class="cmd-multi">
                  <pre id="cmdSimWeak">{_esc(cmd_sim_weak)}</pre>
                  <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdSimWeak">Copy</button>
                </div>
                <div class="cmd-label">Local PR #2 <span class="tag tag-green">Fixed &mdash; exit 0</span></div>
                <div class="cmd-multi" style="margin-bottom:0">
                  <pre id="cmdSimFixed">{_esc(cmd_sim_fixed)}</pre>
                  <button class="btn btn-sm copy-btn" type="button" data-copy-id="cmdSimFixed">Copy</button>
                </div>
              </div>
            </details>
          </div>
        </div>
      </details>
    </section>

    <!-- ==================== STEP 3 (collapsed by default) ==================== -->
    <section id="sec-step3">
      <details class="sec-fold" data-fold="section">
        <summary class="sec-summary">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-demo">STEP 3</span>
            <span class="sec-summary-title">Watch CI Turn On via GitHub Actions</span>
          </span>
          <span class="sec-meta">{GITHUB_REPO} &middot; Keyless GCP WIF (0 static keys)</span>
        </summary>
        <div class="sec-body">
          <div class="grid-3">
            <div class="launch-card neutral">
              <div><span class="tag tag-blue">LIVE ACTIONS FEED</span> <span class="tag tag-purple">stage &amp; prod</span></div>
              <div class="score-line">GitHub Actions</div>
              <div class="launch-desc">Watch <code>CI &mdash; Agent Simulation Gate</code> fire automatically on the <code>stage &rarr; prod</code> PR via keyless WIF.</div>
              <div class="launch-actions">
                <a class="btn btn-primary btn-sm" href="{_esc(GITHUB_ACTIONS_URL)}" target="_blank" rel="noopener">Open Actions &#8599;</a>
                <a class="btn btn-sm" href="{_esc(GITHUB_STAGE_URL)}" target="_blank" rel="noopener">stage &#8599;</a>
                <a class="btn btn-sm" href="{_esc(GITHUB_PROD_URL)}" target="_blank" rel="noopener">prod &#8599;</a>
              </div>
            </div>
            <div class="launch-card pass">
              <div><span class="tag tag-green">VERIFIED GREEN CI</span> <span class="tag tag-blue">stage</span></div>
              <div class="score-line" style="color:var(--green)">1.000 Task &middot; 0.869 Tool</div>
              <div class="launch-desc">Run <code>47931923815</code>: keyless WIF, 26/26 <code>pytest</code>, 12-scenario simulation &amp; Console persistence.</div>
              <div class="launch-actions">
                <a class="btn btn-green btn-sm" href="{_esc(GITHUB_CI_RUN_URL)}" target="_blank" rel="noopener">Green CI Run &#8599;</a>
                <button class="btn btn-sm" type="button" data-copy-text="{_esc(GITHUB_CI_RUN_URL)}">Copy</button>
              </div>
            </div>
            <div class="launch-card pass">
              <div><span class="tag tag-green">VERIFIED GREEN CD</span> <span class="tag tag-purple">prod</span></div>
              <div class="score-line" style="color:var(--green)">Deploy + Smoke PASS</div>
              <div class="launch-desc">Run <code>47931924162</code>: deployed Agent Runtime, reconciled Online Monitor &amp; passed 3-session smoke test.</div>
              <div class="launch-actions">
                <a class="btn btn-green btn-sm" href="{_esc(GITHUB_CD_RUN_URL)}" target="_blank" rel="noopener">Green CD Run &#8599;</a>
                <button class="btn btn-sm" type="button" data-copy-text="{_esc(GITHUB_CD_RUN_URL)}">Copy</button>
              </div>
            </div>
          </div>
          <div class="cue-strip">
            <strong>Stage Pivot Cue:</strong> <em>&ldquo;CI is live via keyless WIF; while the 12-persona simulation runs (~5&ndash;8 min), let&rsquo;s pivot straight into our pre-populated Cloud Console below!&rdquo;</em>
          </div>
        </div>
      </details>
    </section>

    <!-- ==================== 10-MIN BLURBS (collapsed by default) ==================== -->
    <section id="sec-blurbs">
      <details class="sec-fold" data-fold="section">
        <summary class="sec-summary blurbs-summary">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-demo">10-MIN BLURBS</span>
            <span class="sec-summary-title">10-Minute Stage Cheat Sheet &amp; 1-Sentence Customer Blurbs (All 11 Topics)</span>
          </span>
          <span class="sec-meta">Pacing bar + click any jump pill to open &amp; scroll to its live or appendix visual</span>
        </summary>
        <div class="sec-body">
          <div class="pacing-box" style="margin-bottom:0">
            <div class="pacing-bar">
              <div class="pacing-pill">
                <span class="pacing-time">0:00&ndash;2:30 &middot; LIVE TRIGGER</span>
                <span class="pacing-desc"><code>agy --model gemini-4-hydrogen-low</code> &rarr; push to <code>stage</code> &rarr; open <code>stage &rarr; prod</code> PR &rarr; watch GitHub Actions CI fire.</span>
              </div>
              <div class="pacing-pill sim">
                <span class="pacing-time">2:30&ndash;5:30 &middot; AGENT SIMULATION</span>
                <span class="pacing-desc"><code>Agents &rarr; Evaluation</code> (<code>us-central1</code>): PR #1 FAIL (<strong>{weak_ts_pct}</strong> + {ctx['cluster_count']} clusters) &rarr; PR #2 PASS (<strong>{fixed_ts_pct}</strong> / <strong>{fixed_tu_pct}</strong>).</span>
              </div>
              <div class="pacing-pill obs">
                <span class="pacing-time">5:30&ndash;10:00 &middot; AGENT OBSERVABILITY</span>
                <span class="pacing-desc"><code>northstar-retail-returns</code> left rail quick click-through using the 11 one-sentence blurbs below.</span>
              </div>
            </div>

            <div class="blurbs-grid">
              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">northstar-retail-returns</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-dashboard-overview">6 &middot; D &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['overview'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;This is our managed shopping &amp; returns agent running <code>gemini-4-hydrogen</code> on Agent Runtime&mdash;one unified control plane for lifecycle, telemetry, and governance.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Dashboard</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-dashboard-overview">6 &middot; D &darr;</a>
                    <a class="blurb-jump" href="#slide-dashboard-models">Appx 2 &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['dashboard'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;Out of the box we get Overview, Models, Tools, Usage, Evaluation, and Logs&mdash;so you can spot latency spikes, token spend, and tool <code>503</code> errors without wiring custom dashboards.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Revisions</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-revisions">Appx 3 &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['overview'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;Every merge from <code>stage</code> to <code>prod</code> creates an immutable revision (<code>runtimeRevisions/1..{rev}</code>), letting you canary-split traffic or roll back to a known-good version in seconds.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Traces</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-traces-graph">4 &middot; I &ndash; 5 &middot; J &darr;</a>
                    <a class="blurb-jump" href="#slide-traces-list">Appx 4&ndash;6 &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['traces'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;Every multi-turn conversation renders as a full waterfall and DAG across LLM calls and tool errors (<code>ORDER_SERVICE_503</code>), with raw prompt/response payloads kept off spans for PII hygiene.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Identity</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#runtime-governance">Appx Card &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['overview'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;The agent runs under its own first-class SPIFFE Agent Identity with least-privilege IAM, so it never relies on shared human credentials or static service-account keys.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Topology</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-topology">Appx 7 &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['topology'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;Topology auto-discovers our live agent with real-time Golden Signals (Traffic &amp; P95 Latency) and App Hub registration&mdash;it's a single node today since our demo uses local tools, and the moment you wire it to external MCP servers, Cloud Run services, or other A2A agents, every cross-service edge maps automatically (while Traces &rarr; Graph shows the inner LLM and tool calls).&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Security</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#runtime-governance">Appx Card &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['overview'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;Policy enforcement, Agent Gateway governance, and zero-PII span settings ensure enterprise controls wrap the agent consistently in production.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Sessions</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-sessions">Appx 8 &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['overview'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;Multi-turn conversation state is managed server-side per shopper session, so you can audit full customer journeys without building your own state store.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Playground</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-playground">Appx 9 &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['overview'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;You can open any live production session right inside Playground to replay tricky turns and inspect correlated logs side-by-side.&rdquo;</p>
              </div>

              <div class="blurb-item">
                <div class="blurb-top">
                  <span class="blurb-topic">Memories</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#runtime-governance">Appx Card &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['overview'])}" target="_blank" rel="noopener">Console &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;Memory Bank adds opt-in long-term cross-session recall&mdash;so the agent can remember VIP preferences across visits while keeping memory scoped and governed.&rdquo;</p>
              </div>

              <div class="blurb-item" style="grid-column: 1 / -1">
                <div class="blurb-top">
                  <span class="blurb-topic">Evaluation</span>
                  <span class="blurb-links">
                    <a class="blurb-jump" href="#slide-sim-experiment">1 &middot; B &ndash; 2 &middot; A &darr;</a>
                    <a class="blurb-jump" href="#slide-online-monitor">3 &middot; N (Monitor) &darr;</a>
                    <a class="blurb-jump" href="#sim-io-diagram">Appx I/O Diagram &darr;</a>
                    <a class="blurb-jump ext" href="{_esc(u['evals_list'])}" target="_blank" rel="noopener">Evaluations &#8599;</a>
                    <a class="blurb-jump ext" href="{_esc(u['monitor'])}" target="_blank" rel="noopener">Online Monitors &#8599;</a>
                  </span>
                </div>
                <p class="blurb-say">&ldquo;This closes the loop: pre-launch CI Agent Simulation gates every PR with synthetic shoppers and Failure Clusters, while production Online Monitors sample live traffic every 10 minutes with strict sample caps and alert on quality drift.&rdquo;</p>
              </div>
            </div>
          </div>
        </div>
      </details>
    </section>

    <!-- ==================== STEP 4: LIVE DEMO VISUALS (OPEN by default) ==================== -->
    <section id="sec-step4">
      <details class="sec-fold" open data-fold="section">
        <summary class="sec-summary chapter-summary-obs">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-demo">STEP 4</span>
            <span class="sec-summary-title">Live Demo Visuals (B &rarr; A &rarr; N &rarr; I &rarr; J &rarr; D)</span>
          </span>
          <span class="sec-meta">6 featured Console visuals open by default &middot; 1-click us-central1 &amp; Observability links</span>
        </summary>
        <div class="sec-body">
          {visual_index_html}

          <div class="grid-4" style="margin-bottom:16px">
            <div class="launch-card fail">
              <div><span class="tag tag-red">PR #1 &middot; FAIL</span> <span class="tag tag-amber">us-central1</span></div>
              <div class="score-line" style="color:var(--red)">{weak_ts_pct} Task &middot; {weak_tu_pct} Tool</div>
              <div class="launch-desc">Exp <code>{_esc(ctx['weak_exp_id'])}</code> &middot; live <strong>Top Issue Clusters</strong> bar ({ctx['cluster_count']}+ clusters).</div>
              <div class="launch-actions">
                <a class="btn btn-red btn-sm" href="{_esc(u['pr1_fail'])}" target="_blank" rel="noopener">PR #1 FAIL &#8599;</a>
                <button class="btn btn-sm" type="button" data-copy-text="{_esc(u['pr1_fail'])}">Copy</button>
              </div>
            </div>
            <div class="launch-card pass">
              <div><span class="tag tag-green">PR #2 &middot; PASS</span> <span class="tag tag-blue">us-central1</span></div>
              <div class="score-line" style="color:var(--green)">{fixed_ts_pct} Task &middot; {fixed_tu_pct} Tool</div>
              <div class="launch-desc">Exp <code>{_esc(ctx['fixed_exp_id'])}</code> &middot; <strong>{lift_ts_pts} lift</strong> &middot; 0 Task clusters.</div>
              <div class="launch-actions">
                <a class="btn btn-green btn-sm" href="{_esc(u['pr2_pass'])}" target="_blank" rel="noopener">PR #2 PASS &#8599;</a>
                <a class="btn btn-sm" href="{_esc(u['evals_list'])}" target="_blank" rel="noopener">All Evals &#8599;</a>
              </div>
            </div>
            <div class="launch-card neutral">
              <div><span class="tag tag-blue">DASHBOARD</span> <span class="tag tag-green">rev {rev}</span></div>
              <div style="font-weight:800;font-size:14.5px">Observability &amp; Traces</div>
              <div class="launch-desc"><code>northstar-retail-returns</code> ({model}) Dashboard, Traces DAG/Waterfall &amp; Topology.</div>
              <div class="launch-actions">
                <a class="btn btn-primary btn-sm" href="{_esc(u['dashboard'])}" target="_blank" rel="noopener">Dashboard &#8599;</a>
                <a class="btn btn-sm" href="{_esc(u['traces'])}" target="_blank" rel="noopener">Traces &#8599;</a>
              </div>
            </div>
            <div class="launch-card neutral">
              <div><span class="tag tag-green">MONITOR ACTIVE</span> <span class="tag tag-amber">Alert &lt;80</span></div>
              <div style="font-weight:800;font-size:14.5px">Online Monitor &amp; Alert</div>
              <div class="launch-desc">Monitor <code>{_esc(ctx['monitor_id'])}</code> (25/run cap) &rarr; Alert <code>{_esc(ctx['alert_id'])}</code>.</div>
              <div class="launch-actions">
                <a class="btn btn-primary btn-sm" href="{_esc(u['monitor'])}" target="_blank" rel="noopener">Monitor &#8599;</a>
                <a class="btn btn-sm" href="{_esc(u['alert'])}" target="_blank" rel="noopener">Alert &#8599;</a>
              </div>
            </div>
          </div>

          {featured_slides_html}
        </div>
      </details>
    </section>

    <!-- ==================== APPENDIX (collapsed by default) ==================== -->
    <section id="sec-appendix">
      <details class="sec-fold" data-fold="section">
        <summary class="sec-summary chapter-summary-appx">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="chapter-badge appx">APPENDIX &middot; ADDITIONAL VISUALS &amp; REFERENCE</span>
          </span>
          <span class="chapter-meta">9 additional Console visuals (collapsed) + Simulation Inputs/Outputs diagram + 6 sub-tab/governance cards</span>
        </summary>
        <div class="sec-body">
          <div class="chapter-banner chapter-sim" style="margin-top:0">
            <p class="chapter-note" style="margin-top:0">
              <strong>Console location note:</strong> Agent Simulation lives inside <code>Agents &rarr; Evaluation</code>
              (<code>locations/us-central1</code> renders the live <code>Top issue clusters:</code> bar). Expand any backup slide below for deep-dive Q&amp;A.
            </p>
          </div>

          {appendix_slides_html}
          {sim_io_diagram_html}
          {obs_subtab_cards}
          {obs_gov_cards}
        </div>
      </details>
    </section>

    <!-- ==================== PREP FOOTER (collapsed by default) ==================== -->
    <section id="sec-prep" style="margin-bottom:0">
      <details class="sec-fold prep-fold" data-fold="section">
        <summary class="sec-summary prep-summary">
          <span class="sec-summary-left">
            <span class="fold-chevron" aria-hidden="true">&#9656;</span>
            <span class="sec-badge sec-badge-demo">PREP</span>
            <span class="sec-summary-title">T-15m Warmup &amp; Live Demo URLs ({proj})</span>
          </span>
          <span class="sec-meta">Quick links, T-15m traffic generator &amp; stage rehearsal reset</span>
        </summary>
        <div class="prep-body">
          <div class="cheat-grid">
            <div class="cheat-item">
              <a href="{_esc(GITHUB_COMPARE_URL)}" target="_blank" rel="noopener">Open stage &rarr; prod PR &#8599;</a>
              <div class="cheat-desc">GitHub Web Console compare page (Step 2)</div>
            </div>
            <div class="cheat-item">
              <a href="{_esc(GITHUB_ACTIONS_URL)}" target="_blank" rel="noopener">GitHub Actions Feed &#8599;</a>
              <div class="cheat-desc">CI ({_esc('47931923815')}) &amp; CD ({_esc('47931924162')})</div>
            </div>
            <div class="cheat-item">
              <a href="{_esc(u['pr1_fail'])}" target="_blank" rel="noopener">PR #1 FAIL ({_esc(ctx['weak_exp_id'])}) &#8599;</a>
              <div class="cheat-desc">{weak_ts_pct} Task &middot; {weak_tu_pct} Tool &middot; {ctx['cluster_count']} clusters</div>
            </div>
            <div class="cheat-item">
              <a href="{_esc(u['pr2_pass'])}" target="_blank" rel="noopener">PR #2 PASS ({_esc(ctx['fixed_exp_id'])}) &#8599;</a>
              <div class="cheat-desc">{fixed_ts_pct} Task &middot; {fixed_tu_pct} Tool &middot; 0 Task clusters</div>
            </div>
            <div class="cheat-item">
              <a href="{_esc(u['dashboard'])}" target="_blank" rel="noopener">Runtime Dashboard ({eng}) &#8599;</a>
              <div class="cheat-desc">northstar-retail-returns &middot; runtimeRevisions/{rev}</div>
            </div>
            <div class="cheat-item">
              <a href="{_esc(u['monitor'])}" target="_blank" rel="noopener">Online Monitor ({_esc(ctx['monitor_id'])}) &#8599;</a>
              <div class="cheat-desc"><a href="{_esc(u['alert'])}" target="_blank" rel="noopener">Drift Alert ({_esc(ctx['alert_id'])}) &#8599;</a> &lt; 80%</div>
            </div>
          </div>
          <div class="cmd-box">
            <code id="warmupCmd">{_esc(warmup_cmd)}</code>
            <button class="btn btn-sm copy-btn" type="button" data-copy-id="warmupCmd">Copy T-15m Warmup</button>
          </div>
          <div class="cmd-multi" style="margin-top:10px;margin-bottom:0;background:#020617;border:1px solid rgba(255,255,255,0.14);color:#FDE68A">
            <pre id="resetStageCmd">{_esc(cmd_reset_stage)}</pre>
            <button class="btn btn-sm copy-btn" type="button" data-copy-id="resetStageCmd">Copy Reset stage</button>
          </div>
        </div>
      </details>
    </section>
  </main>

  <div class="lightbox" id="lightbox" role="dialog" aria-label="Full-size screenshot preview">
    <img id="lightbox-img" src="" alt="Expanded screenshot" />
  </div>
  <div class="toast" id="toast">Copied to clipboard</div>

  <script>
    (function () {{
      "use strict";
      var SVG_NS = "http://www.w3.org/2000/svg";
      var toast = document.getElementById("toast");
      var toastTimer = null;

      function notify(msg) {{
        if (!toast) return;
        toast.textContent = msg;
        toast.classList.add("show");
        clearTimeout(toastTimer);
        toastTimer = setTimeout(function () {{ toast.classList.remove("show"); }}, 1600);
      }}

      function copyText(text) {{
        if (navigator.clipboard && navigator.clipboard.writeText) {{
          navigator.clipboard.writeText(text).then(
            function () {{ notify("Copied to clipboard"); }},
            function () {{ fallbackCopy(text); }}
          );
        }} else {{
          fallbackCopy(text);
        }}
      }}

      function fallbackCopy(text) {{
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try {{ document.execCommand("copy"); notify("Copied to clipboard"); }}
        catch (e) {{ notify("Select and copy manually"); }}
        document.body.removeChild(ta);
      }}

      function buildBezierPath(x1, y1, x2, y2, side) {{
        if (side === "left") {{
          var dxL = Math.max(24, Math.abs(x1 - x2) * 0.5);
          var cx1L = x1 - dxL * 0.7;
          var cx2L = x2 + dxL * 0.6;
          return (
            "M " + x1.toFixed(1) + " " + y1.toFixed(1) +
            " C " + cx1L.toFixed(1) + " " + y1.toFixed(1) +
            ", " + cx2L.toFixed(1) + " " + y2.toFixed(1) +
            ", " + x2.toFixed(1) + " " + y2.toFixed(1)
          );
        }}
        if (side === "bottom") {{
          var dyB = Math.max(24, Math.abs(y2 - y1) * 0.5);
          var cy1B = y1 + dyB * 0.7;
          var cy2B = y2 - dyB * 0.6;
          return (
            "M " + x1.toFixed(1) + " " + y1.toFixed(1) +
            " C " + x1.toFixed(1) + " " + cy1B.toFixed(1) +
            ", " + x2.toFixed(1) + " " + cy2B.toFixed(1) +
            ", " + x2.toFixed(1) + " " + y2.toFixed(1)
          );
        }}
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
        var is3Col = stage.classList && stage.classList.contains("stage-3col");
        if (window.innerWidth <= (is3Col ? 1100 : 960)) {{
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

          var side = card.getAttribute("data-side") || "right";
          var x1, y1, x2, y2;
          if (side === "left") {{
            x1 = aRect.left - sRect.left;
            y1 = (aRect.top + aRect.bottom) / 2 - sRect.top;
            x2 = cRect.right - sRect.left;
            y2 = (cRect.top + cRect.bottom) / 2 - sRect.top;
          }} else if (side === "bottom") {{
            x1 = (aRect.left + aRect.right) / 2 - sRect.left;
            y1 = aRect.bottom - sRect.top;
            x2 = (cRect.left + cRect.right) / 2 - sRect.left;
            y2 = cRect.top - sRect.top;
          }} else {{
            x1 = aRect.right - sRect.left;
            y1 = (aRect.top + aRect.bottom) / 2 - sRect.top;
            x2 = cRect.left - sRect.left;
            y2 = (cRect.top + cRect.bottom) / 2 - sRect.top;
          }}

          var isAct = activeKey && activeKey === key;
          var path = document.createElementNS(SVG_NS, "path");
          path.setAttribute("d", buildBezierPath(x1, y1, x2, y2, side));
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

      function drawAllConnectors() {{
        var stages = document.querySelectorAll(".slide-stage");
        for (var j = 0; j < stages.length; j++) {{
          drawStageConnectors(stages[j]);
        }}
      }}

      function scheduleRedrawConnectors() {{
        if (typeof requestAnimationFrame === "function") {{
          requestAnimationFrame(function () {{
            drawAllConnectors();
          }});
        }} else {{
          drawAllConnectors();
        }}
      }}

      function openTargetAndAncestors(targetEl) {{
        if (!targetEl) return;
        var node = targetEl;
        while (node) {{
          if (node.tagName && node.tagName.toUpperCase() === "DETAILS") {{
            node.open = true;
          }}
          node = node.parentElement;
        }}
        if (targetEl.querySelector) {{
          var innerFold = targetEl.querySelector("details.sec-fold, details.slide-fold");
          if (innerFold) {{
            innerFold.open = true;
          }}
        }}
        scheduleRedrawConnectors();
      }}

      function setAllDetailsOpen(isOpen) {{
        var allDetails = document.querySelectorAll("details");
        for (var i = 0; i < allDetails.length; i++) {{
          allDetails[i].open = isOpen;
        }}
        scheduleRedrawConnectors();
      }}

      function initAll() {{
        var stages = document.querySelectorAll(".slide-stage");
        for (var i = 0; i < stages.length; i++) {{
          wireStage(stages[i]);
        }}
        window.addEventListener("resize", function () {{
          scheduleRedrawConnectors();
        }});
        window.addEventListener("load", function () {{
          scheduleRedrawConnectors();
        }});

        var allDetails = document.querySelectorAll("details");
        for (var d = 0; d < allDetails.length; d++) {{
          allDetails[d].addEventListener("toggle", function () {{
            scheduleRedrawConnectors();
          }});
        }}

        var btnExpandAll = document.getElementById("btnExpandAll");
        if (btnExpandAll) {{
          btnExpandAll.addEventListener("click", function () {{
            setAllDetailsOpen(true);
            notify("Expanded all sections & visuals");
          }});
        }}
        var btnCollapseAll = document.getElementById("btnCollapseAll");
        if (btnCollapseAll) {{
          btnCollapseAll.addEventListener("click", function () {{
            setAllDetailsOpen(false);
            notify("Collapsed all sections & visuals");
          }});
        }}

        document.addEventListener("click", function (ev) {{
          var anchor = ev.target && ev.target.closest ? ev.target.closest('a[href^="#"]') : null;
          if (anchor) {{
            var href = anchor.getAttribute("href") || "";
            if (href.length > 1) {{
              var hashTarget = document.getElementById(href.slice(1));
              if (hashTarget) {{
                openTargetAndAncestors(hashTarget);
              }}
            }}
          }}

          var btn = ev.target && ev.target.closest ? ev.target.closest("[data-copy-text],[data-copy-id]") : null;
          if (!btn) return;
          if (btn.hasAttribute("data-copy-text")) {{
            copyText(btn.getAttribute("data-copy-text"));
          }} else {{
            var target = document.getElementById(btn.getAttribute("data-copy-id"));
            if (target) copyText(target.textContent);
          }}
        }});

        window.addEventListener("hashchange", function () {{
          var h = window.location && window.location.hash ? window.location.hash : "";
          if (h.length > 1) {{
            var target = document.getElementById(h.slice(1));
            if (target) openTargetAndAncestors(target);
          }}
        }});
        if (window.location && window.location.hash && window.location.hash.length > 1) {{
          var initialTarget = document.getElementById(window.location.hash.slice(1));
          if (initialTarget) openTargetAndAncestors(initialTarget);
        }}

        var lb = document.getElementById("lightbox");
        var lbImg = document.getElementById("lightbox-img");
        var imgs = document.querySelectorAll('img[data-zoomable="true"]');
        for (var k = 0; k < imgs.length; k++) {{
          imgs[k].addEventListener("click", function (ev) {{
            lbImg.src = ev.currentTarget.src;
            lb.classList.add("open");
          }});
        }}
        if (lb) {{
          lb.addEventListener("click", function () {{
            lb.classList.remove("open");
          }});
        }}
        document.addEventListener("keydown", function (ev) {{
          if (ev.key === "Escape" && lb) {{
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


def _ensure_symlink(link_path: Path, target_path: Path) -> None:
    rel_target = os.path.relpath(target_path, link_path.parent)
    if link_path.is_symlink() or link_path.exists():
        link_path.unlink()
    link_path.symlink_to(rel_target)


def main() -> int:
    tt.SCREENSHOTS_DIR = tt.resolve_screenshots_dir()
    snapshot_path = PROJECT_ROOT / "artifacts" / "live_observability_snapshot.json"
    ctx = wr.collect_guide_context(snapshot_path)
    html_text = build_v2_html(ctx)

    DOCS_OUT.parent.mkdir(parents=True, exist_ok=True)
    DOCS_OUT.write_text(html_text, encoding="utf-8")
    if ARTIFACTS_OUT.parent.is_dir():
        ARTIFACTS_OUT.write_text(html_text, encoding="utf-8")
    _ensure_symlink(HTML_SYMLINK, DOCS_OUT)

    size = DOCS_OUT.stat().st_size
    print(f"[ok] Screenshots dir: {tt.SCREENSHOTS_DIR}")
    print(f"[ok] Wrote {DOCS_OUT} ({size:,} bytes / {size / (1024 * 1024):.2f} MB)")
    print(f"[ok] Symlinked {HTML_SYMLINK} -> {HTML_SYMLINK.readlink()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
