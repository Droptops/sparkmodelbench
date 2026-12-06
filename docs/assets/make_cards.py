#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Render SparkModelBench repo banner and 1280x640 social preview cards.

Reads live scores from site/data/leaderboard.json and embeds the official
Enntity Labs logo SVG so the cards stay aligned with the leaderboard site.

Usage:
    python3 docs/assets/make_cards.py
"""
import base64
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DATA_PATH = ROOT / "site" / "data" / "leaderboard.json"
LOGO_PATH = ROOT / "site" / "assets" / "enntity_logo_dark.svg"
DOCS_ASSETS = ROOT / "docs" / "assets"
SITE_ASSETS = ROOT / "site" / "assets"

PILLARS = [
    ("quality", "Quality", 25, "#34d399"),
    ("fidelity", "Needles & ΔNLL", 20, "#2dd4bf"),
    ("c4", "Staggered C4", 20, "#00e5ff"),
    ("prefill", "Prefill & Replay", 15, "#a78bfa"),
    ("decode", "Decode", 12, "#ff9f1c"),
    ("concurrency", "Concurrency", 8, "#f472b6"),
]

GITHUB_SVG = (
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M12 .5C5.65.5.5 5.65.5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.56v-2'
    'c-3.2.7-3.87-1.54-3.87-1.54-.52-1.33-1.28-1.69-1.28-1.69-1.05-.72.08-.7.08-.7 1.16.08 '
    '1.77 1.19 1.77 1.19 1.03 1.76 2.7 1.25 3.36.96.1-.75.4-1.25.73-1.54-2.55-.29-5.23-1.28-'
    '5.23-5.68 0-1.25.45-2.28 1.19-3.08-.12-.29-.52-1.46.11-3.04 0 0 .97-.31 3.18 1.18a11.1 '
    '11.1 0 0 1 5.79 0c2.21-1.49 3.18-1.18 3.18-1.18.63 1.58.23 2.75.11 3.04.74.8 1.19 1.83 '
    '1.19 3.08 0 4.41-2.69 5.39-5.25 5.67.41.36.78 1.06.78 2.14v3.17c0 .31.21.68.8.56A11.51 '
    '11.51 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5Z"/></svg>'
)


def find_chrome():
    candidates = [
        os.environ.get("CHROME_BIN"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    raise RuntimeError("No Chrome/Chromium binary found (set CHROME_BIN)")


def load_summary():
    data = json.loads(DATA_PATH.read_text())
    runs = data["runs"]
    by_family = {}
    for r in runs:
        by_family.setdefault(r["model_family"], []).append(r)

    # Order: TP=2 tier first (highest score first), then TP=1 tier (highest score first)
    tier_order = {t["id"]: i for i, t in enumerate(data["tiers"])}
    leaders = []
    for fam, fam_runs in by_family.items():
        fam_runs.sort(key=lambda x: (-x["composite"]["total"], x["id"]))
        top = fam_runs[0]
        leaders.append({
            "family": fam,
            "tp_tier": top["tp_tier"],
            "tp_badge": "TP=2" if top["tp_tier"].startswith("tp2") else "TP=1",
            "is_tp1": top["tp_tier"].startswith("tp1"),
            "engine": top["engine_display"],
            "count": len(fam_runs),
            "score": top["composite"]["total"],
            "pillars": top["composite"]["pillars"],
            "tier_rank": tier_order.get(top["tp_tier"], 99),
        })
    leaders.sort(key=lambda x: (x["tier_rank"], -x["score"], x["family"]))
    return {
        "run_count": data["run_count"],
        "model_count": len(by_family),
        "leaders": leaders,
    }


def build_rows_html(leaders, compact=False):
    rows = []
    for item in leaders:
        segs = "".join(
            f'<span class="p-seg" style="width:{max(0.0, item["pillars"].get(key, 0.0)):.1f}%;background:{color}"></span>'
            for key, _, _, color in PILLARS
        )
        tp_cls = "tp1" if item["is_tp1"] else "tp2"
        engine_label = item["engine"].replace(" (8x262k)", "").replace(" (27b-max)", "").replace(" (Spark)", "")
        cnt = f'{item["count"]} engines'
        rows.append(
            f'<div class="lb-row">'
            f'  <div class="lb-left">'
            f'    <div class="lb-fam-line">'
            f'      <span class="lb-fam">{html.escape(item["family"])}</span>'
            f'      <span class="tp-chip {tp_cls}">{item["tp_badge"]}</span>'
            f'    </div>'
            f'    <div class="lb-sub">'
            f'      <span class="lb-eng">{html.escape(engine_label)}</span>'
            f'      <span class="lb-sep">·</span>'
            f'      <span>{cnt}</span>'
            f'    </div>'
            f'  </div>'
            f'  <div class="lb-right">'
            f'    <div class="lb-bar-track"><div class="lb-bar">{segs}</div></div>'
            f'    <div class="lb-score">{item["score"]:.1f}</div>'
            f'  </div>'
            f'</div>'
        )
    return "\n".join(rows)


def render_html(variant, summary, logo_data_uri):
    is_banner = variant == "banner"
    w, h = (1800, 600) if is_banner else (1280, 640)
    rows_html = build_rows_html(summary["leaders"], compact=not is_banner)

    prop_segs = "".join(
        f'<span class="prop-seg" style="width:{pts}%;background:{color}"></span>'
        for _, _, pts, color in PILLARS
    )
    pillar_chips = "".join(
        f'<span class="p-chip"><span class="p-dot" style="background:{color}"></span>'
        f'<strong>{pts}%</strong> {html.escape(label)}</span>'
        for _, label, pts, color in PILLARS
    )

    def size(banner, social):
        return banner if is_banner else social

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {w}px;
    height: {h}px;
    overflow: hidden;
    background: #03050a;
    color: #f1f5f9;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}

  .canvas {{
    position: relative;
    width: {w}px;
    height: {h}px;
    padding: 16px;
    background: #03050a;
  }}

  /* Cyber grid + ambient lighting from site/styles.css */
  .bg-grid {{
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(to right, rgba(0, 229, 255, 0.08) 1px, transparent 1px),
      linear-gradient(to bottom, rgba(0, 229, 255, 0.08) 1px, transparent 1px);
    background-size: 42px 42px;
    mask-image: radial-gradient(ellipse 94% 90% at 52% 48%, #000 50%, transparent 100%);
    -webkit-mask-image: radial-gradient(ellipse 94% 90% at 52% 48%, #000 50%, transparent 100%);
  }}

  .glow-a {{
    position: absolute;
    left: -120px;
    top: -150px;
    width: 780px;
    height: 560px;
    background: radial-gradient(circle, rgba(0, 229, 255, 0.25), transparent 68%);
  }}
  .glow-b {{
    position: absolute;
    right: -90px;
    bottom: -160px;
    width: 820px;
    height: 560px;
    background: radial-gradient(circle, rgba(255, 159, 28, 0.22), transparent 68%);
  }}
  .glow-c {{
    position: absolute;
    left: 36%;
    top: -170px;
    width: 660px;
    height: 480px;
    background: radial-gradient(circle, rgba(167, 139, 250, 0.19), transparent 70%);
  }}

  /* Framed HUD outer shell */
  .frame {{
    position: relative;
    z-index: 2;
    width: 100%;
    height: 100%;
    border-radius: 22px;
    padding: {size("22px 34px 18px", "26px 34px 22px")};
    background: linear-gradient(155deg, rgba(11, 16, 28, 0.88) 0%, rgba(5, 9, 18, 0.94) 100%);
    border: 1.5px solid rgba(0, 229, 255, 0.28);
    box-shadow:
      inset 0 0 0 1px rgba(255, 255, 255, 0.04),
      0 0 42px rgba(0, 229, 255, 0.12),
      0 24px 60px rgba(0, 0, 0, 0.65);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    overflow: hidden;
  }}
  .frame::before {{
    content: "";
    position: absolute;
    inset: 0 36px auto 36px;
    height: 2px;
    background: linear-gradient(90deg, transparent, #00e5ff 28%, #a78bfa 56%, #ff9f1c 82%, transparent);
    opacity: 0.95;
  }}
  .frame::after {{
    content: "";
    position: absolute;
    inset: auto 48px 0 48px;
    height: 1px;
    background: linear-gradient(90deg, transparent, rgba(0, 229, 255, 0.45), rgba(255, 159, 28, 0.45), transparent);
  }}

  .main-grid {{
    display: grid;
    grid-template-columns: {size("1.06fr 0.94fr", "1.02fr 0.98fr")};
    gap: {size("38px", "30px")};
    align-items: center;
    flex: 1;
    min-height: 0;
  }}

  /* Left hero column */
  .hero {{
    display: flex;
    flex-direction: column;
    gap: {size("17px", "20px")};
  }}

  .brand-row {{
    display: flex;
    align-items: center;
    gap: 13px;
  }}
  .brand-logo {{
    height: {size("46px", "44px")};
    width: auto;
    display: block;
    filter: drop-shadow(0 0 12px rgba(0, 229, 255, 0.35));
  }}
  .brand-div {{
    width: 1px;
    height: 24px;
    background: rgba(148, 163, 184, 0.34);
  }}
  .brand-meta {{
    display: flex;
    flex-direction: column;
    gap: 2px;
  }}
  .brand-labs {{
    font-family: "JetBrains Mono", monospace;
    font-size: 12.5px;
    font-weight: 700;
    letter-spacing: 0.18em;
    color: #00e5ff;
  }}
  .brand-tag {{
    font-family: "JetBrains Mono", monospace;
    font-size: 10.5px;
    font-weight: 500;
    letter-spacing: 0.08em;
    color: #94a3b8;
  }}

  .title-wrap {{
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  h1 {{
    font-family: "Space Grotesk", sans-serif;
    font-size: {size("78px", "62px")};
    font-weight: 700;
    letter-spacing: -0.035em;
    line-height: 1.0;
    display: flex;
    align-items: baseline;
  }}
  .t-spark {{
    background: linear-gradient(180deg, #ffe082 0%, #ff9f1c 58%, #ff6b2b 100%);
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
    filter: drop-shadow(0 0 22px rgba(255, 159, 28, 0.35));
  }}
  .t-rest {{
    background: linear-gradient(180deg, #ffffff 0%, #dbeafe 78%, #93c5fd 100%);
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
  }}

  .subtitle {{
    font-size: {size("20.5px", "18px")};
    font-weight: 500;
    color: #cbd5e1;
    line-height: 1.38;
    max-width: 96%;
  }}
  .subtitle strong {{
    color: #f8fafc;
    font-weight: 600;
  }}

  /* SparkIndex pillar summary */
  .pillars-block {{
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: {13 if is_banner else 12}px {16 if is_banner else 14}px;
    border-radius: 13px;
    background: rgba(15, 23, 42, 0.62);
    border: 1px solid rgba(148, 163, 184, 0.16);
  }}
  .pillars-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-family: "JetBrains Mono", monospace;
    font-size: {11.5 if is_banner else 10.5}px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }}
  .pillars-head-l {{
    color: #f1f5f9;
    font-weight: 700;
  }}
  .pillars-head-r {{
    color: #94a3b8;
  }}
  .pillars-head-r em {{
    font-style: normal;
    color: #34d399;
    font-weight: 700;
  }}
  .pillars-head-r b {{
    color: #00e5ff;
    font-weight: 700;
  }}

  .prop-bar {{
    display: flex;
    width: 100%;
    height: 7px;
    border-radius: 999px;
    overflow: hidden;
    gap: 3px;
    background: rgba(15, 23, 42, 0.9);
  }}
  .prop-seg {{
    height: 100%;
    border-radius: 999px;
  }}

  .pillar-chips {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 7px;
  }}
  .p-chip {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-family: "JetBrains Mono", monospace;
    font-size: {size("12.5px", "11.5px")};
    color: #cbd5e1;
    background: rgba(18, 26, 44, 0.92);
    border: 1px solid rgba(148, 163, 184, 0.18);
    padding: {size("6px 11px", "5.5px 9px")};
    border-radius: 999px;
    white-space: nowrap;
  }}
  .p-chip strong {{ color: #f8fafc; font-weight: 700; }}
  .p-dot {{ width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }}

  /* Fidelity pills row */
  .badge-row {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .fid-badge {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-family: "JetBrains Mono", monospace;
    font-size: {11.5 if is_banner else 10.5}px;
    font-weight: 700;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    padding: 4px 10px;
    border-radius: 999px;
  }}
  .fid-lossless {{
    background: rgba(16, 185, 129, 0.16);
    color: #34d399;
    border: 1px solid rgba(16, 185, 129, 0.45);
  }}
  .fid-calibrated {{
    background: rgba(0, 229, 255, 0.13);
    color: #00e5ff;
    border: 1px solid rgba(0, 229, 255, 0.42);
  }}
  .fid-lossy {{
    background: rgba(251, 113, 133, 0.15);
    color: #fb7185;
    border: 1px solid rgba(251, 113, 133, 0.45);
  }}
  .fid-note {{
    font-family: "JetBrains Mono", monospace;
    font-size: {11.5 if is_banner else 10.5}px;
    color: #94a3b8;
    margin-left: 4px;
  }}

  /* Right HUD Leaderboard Card */
  .hud-panel {{
    position: relative;
    border-radius: 16px;
    background: rgba(11, 16, 28, 0.92);
    border: 1px solid rgba(0, 229, 255, 0.26);
    box-shadow:
      0 20px 48px rgba(0, 0, 0, 0.55),
      inset 0 1px 0 rgba(255, 255, 255, 0.06);
    overflow: hidden;
  }}
  .hud-panel::before {{
    content: "";
    position: absolute;
    inset: 0 20px auto 20px;
    height: 1.5px;
    background: linear-gradient(90deg, transparent, rgba(0, 229, 255, 0.72), rgba(255, 159, 28, 0.55), transparent);
  }}

  .hud-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: {13 if is_banner else 12}px {16 if is_banner else 14}px;
    background: rgba(18, 26, 44, 0.88);
    border-bottom: 1px solid rgba(148, 163, 184, 0.16);
  }}
  .hud-title {{
    display: flex;
    align-items: center;
    gap: 8px;
    font-family: "JetBrains Mono", monospace;
    font-size: {12.5 if is_banner else 11.5}px;
    font-weight: 700;
    letter-spacing: 0.1em;
    color: #00e5ff;
  }}
  .live-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #34d399;
    box-shadow: 0 0 10px #34d399;
  }}
  .hud-pills {{
    display: flex;
    align-items: center;
    gap: 6px;
  }}
  .stat-pill {{
    font-family: "JetBrains Mono", monospace;
    font-size: {11 if is_banner else 10}px;
    font-weight: 600;
    color: #cbd5e1;
    background: rgba(11, 16, 28, 0.9);
    border: 1px solid rgba(148, 163, 184, 0.22);
    padding: 3px 8px;
    border-radius: 999px;
  }}

  .lb-list {{
    display: flex;
    flex-direction: column;
  }}
  .lb-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    padding: {size("11px 15px", "13.5px 15px")};
    border-bottom: 1px solid rgba(148, 163, 184, 0.12);
  }}
  .lb-row:last-child {{ border-bottom: none; }}
  .lb-row:nth-child(odd) {{ background: rgba(15, 23, 42, 0.24); }}

  .lb-left {{
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }}
  .lb-fam-line {{
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .lb-fam {{
    font-family: "Space Grotesk", sans-serif;
    font-size: {size("17.5px", "16.5px")};
    font-weight: 700;
    color: #f8fafc;
    letter-spacing: -0.015em;
  }}
  .tp-chip {{
    font-family: "JetBrains Mono", monospace;
    font-size: 10px;
    font-weight: 700;
    padding: 1.5px 6px;
    border-radius: 5px;
    letter-spacing: 0.04em;
  }}
  .tp-chip.tp2 {{
    background: rgba(255, 159, 28, 0.18);
    color: #ff9f1c;
    border: 1px solid rgba(255, 159, 28, 0.42);
  }}
  .tp-chip.tp1 {{
    background: rgba(0, 229, 255, 0.14);
    color: #00e5ff;
    border: 1px solid rgba(0, 229, 255, 0.36);
  }}

  .lb-sub {{
    display: flex;
    align-items: center;
    gap: 6px;
    font-family: "JetBrains Mono", monospace;
    font-size: {size("12.5px", "12px")};
    color: #94a3b8;
  }}
  .lb-eng {{ color: #cbd5e1; font-weight: 600; }}
  .lb-sep {{ color: #475569; }}

  .lb-right {{
    display: flex;
    align-items: center;
    gap: 12px;
    flex-shrink: 0;
  }}
  .lb-bar-track {{
    width: {size("154px", "118px")};
    height: 8px;
    border-radius: 999px;
    background: rgba(30, 41, 59, 0.9);
    overflow: hidden;
    padding: 1px;
  }}
  .lb-bar {{
    display: flex;
    width: 100%;
    height: 100%;
    gap: 1.5px;
    border-radius: 999px;
    overflow: hidden;
  }}
  .p-seg {{
    height: 100%;
    border-radius: 2px;
  }}

  .lb-score {{
    font-family: "JetBrains Mono", monospace;
    font-size: {size("18.5px", "17.5px")};
    font-weight: 700;
    min-width: {58 if is_banner else 52}px;
    text-align: center;
    padding: 4px 8px;
    border-radius: 8px;
    background: linear-gradient(135deg, rgba(255, 159, 28, 0.20), rgba(0, 229, 255, 0.16));
    border: 1px solid rgba(255, 159, 28, 0.50);
    color: #ffb74d;
    font-variant-numeric: tabular-nums;
  }}

  .hud-foot {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 9px 15px;
    background: rgba(18, 26, 44, 0.72);
    border-top: 1px solid rgba(148, 163, 184, 0.14);
    font-family: "JetBrains Mono", monospace;
    font-size: {10.5 if is_banner else 9.8}px;
    color: #94a3b8;
  }}
  .hud-foot strong {{ color: #cbd5e1; }}

  /* Bottom strip */
  .footer-bar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding-top: {12 if is_banner else 14}px;
    margin-top: {8 if is_banner else 10}px;
    border-top: 1px solid rgba(148, 163, 184, 0.14);
    font-family: "JetBrains Mono", monospace;
    font-size: {size("14px", "13.5px")};
  }}
  .url-live {{
    display: inline-flex;
    align-items: center;
    gap: 9px;
    color: #00e5ff;
    font-weight: 600;
    letter-spacing: 0.01em;
  }}
  .url-gh {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    color: #a78bfa;
    font-weight: 600;
  }}
  .url-credit {{
    color: #64748b;
    font-size: {12 if is_banner else 11}px;
  }}
</style>
</head>
<body>
  <div class="canvas">
    <div class="bg-grid"></div>
    <div class="glow-a"></div>
    <div class="glow-b"></div>
    <div class="glow-c"></div>

    <div class="frame">
      <div class="main-grid">
        <div class="hero">
          <div class="brand-row">
            <img class="brand-logo" src="{logo_data_uri}" alt="Enntity Labs" />
            <span class="brand-div"></span>
            <div class="brand-meta">
              <span class="brand-labs">ENNTITY LABS</span>
              <span class="brand-tag">PER-MODEL · TP-TIERED · SPARKINDEX 0–100</span>
            </div>
          </div>

          <div class="title-wrap">
            <h1><span class="t-spark">Spark</span><span class="t-rest">ModelBench</span></h1>
            <p class="subtitle">
              Reproducible <strong>quality, long-context recall, fidelity &amp; serving</strong> rankings for inference engines on NVIDIA DGX Spark.
            </p>
          </div>

          <div class="pillars-block">
            <div class="pillars-head">
              <span class="pillars-head-l">SparkIndex 6-Pillar Breakdown</span>
              <span class="pillars-head-r"><em>45%</em> Quality &amp; Fidelity · <b>55%</b> Serving</span>
            </div>
            <div class="prop-bar">{prop_segs}</div>
            <div class="pillar-chips">{pillar_chips}</div>
          </div>

          <div class="badge-row">
            <span class="fid-badge fid-lossless">◆ Lossless</span>
            <span class="fid-badge fid-calibrated">◈ Calibrated</span>
            <span class="fid-badge fid-lossy">⚠ Lossy</span>
            <span class="fid-note">· Unedited JSON receipts</span>
          </div>
        </div>

        <div class="hud-panel">
          <div class="hud-head">
            <span class="hud-title"><span class="live-dot"></span>LIVE LEADERBOARD</span>
            <div class="hud-pills">
              <span class="stat-pill">{summary["model_count"]} MODELS</span>
              <span class="stat-pill">{summary["run_count"]} VERIFIED RUNS</span>
            </div>
          </div>
          <div class="lb-list">
            {rows_html}
          </div>
          <div class="hud-foot">
            <span>Per-model normalized serving · absolute quality &amp; ΔNLL</span>
            <span><strong>SparkIndex</strong> / 100</span>
          </div>
        </div>
      </div>

      <div class="footer-bar">
        <span class="url-live"><span class="live-dot"></span>enntity.github.io/sparkmodelbench</span>
        <span class="url-credit">Built on RigMark &amp; RigMark Quality (Alex Ellis)</span>
        <span class="url-gh">{GITHUB_SVG} github.com/Enntity/sparkmodelbench</span>
      </div>
    </div>
  </div>
</body>
</html>
"""


def screenshot(chrome, html_text, out_path, width, height):
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as tf:
        tf.write(html_text)
        html_path = Path(tf.name)
    try:
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-sandbox",
            "--force-device-scale-factor=1",
            f"--window-size={width},{height}",
            "--virtual-time-budget=4000",
            f"--screenshot={out_path}",
            html_path.as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    finally:
        html_path.unlink(missing_ok=True)


def main():
    chrome = find_chrome()
    summary = load_summary()
    logo_b64 = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
    logo_uri = f"data:image/svg+xml;base64,{logo_b64}"

    DOCS_ASSETS.mkdir(parents=True, exist_ok=True)
    SITE_ASSETS.mkdir(parents=True, exist_ok=True)

    banner_out = DOCS_ASSETS / "banner.png"
    social_out = DOCS_ASSETS / "social-preview.png"
    site_social_out = SITE_ASSETS / "social-preview.png"

    screenshot(chrome, render_html("banner", summary, logo_uri), banner_out, 1800, 600)
    screenshot(chrome, render_html("social", summary, logo_uri), social_out, 1280, 640)
    shutil.copy2(social_out, site_social_out)

    # Also export JPEG variant alongside PNG (matching sparkqwen / sparkinkling)
    try:
        from PIL import Image
        Image.open(social_out).convert("RGB").save(DOCS_ASSETS / "social-preview.jpg", quality=92, optimize=True)
    except ImportError:
        pass

    print(f"Wrote {banner_out.relative_to(ROOT)} ({banner_out.stat().st_size // 1024} KB)")
    print(f"Wrote {social_out.relative_to(ROOT)} ({social_out.stat().st_size // 1024} KB)")
    print(f"Wrote {site_social_out.relative_to(ROOT)} ({site_social_out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
