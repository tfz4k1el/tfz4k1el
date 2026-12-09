#!/usr/bin/env python3
"""Fetch GitHub GraphQL telemetry and render a terminal-styled SVG stats card."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "tfz4k1el")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_PATH = Path(os.environ.get("OUTPUT_PATH", "assets/stats.svg"))

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        name
        stargazerCount
        forkCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
              color
            }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_stats(username: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"{username}-profile-stats",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request("https://api.github.com/graphql", data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]["user"]


def compute_streaks(days: list[dict]) -> tuple[int, int]:
    """Compute current and longest contribution streaks from calendar days."""
    longest = 0
    running = 0
    for day in days:
        if day["contributionCount"] > 0:
            running += 1
            longest = max(longest, running)
        else:
            running = 0

    # Current streak: allow today to have 0 commits if yesterday had > 0
    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1
    return current, longest


def render_svg(user: dict) -> str:
    repos = user["repositories"]["nodes"]
    total_repos = user["repositories"]["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in repos)

    contrib = user["contributionsCollection"]
    commits = contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]
    prs = contrib["totalPullRequestContributions"]
    year_contribs = contrib["contributionCalendar"]["totalContributions"]

    days = [
        day
        for week in contrib["contributionCalendar"]["weeks"]
        for day in week["contributionDays"]
    ]
    current_streak, longest_streak = compute_streaks(days)

    lang_totals: dict[str, dict] = {}
    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#7aa2f7"
            size = edge["size"]
            if name not in lang_totals:
                lang_totals[name] = {"size": 0, "color": color}
            lang_totals[name]["size"] += size

    total_bytes = sum(v["size"] for v in lang_totals.values()) or 1
    top_langs = sorted(lang_totals.items(), key=lambda kv: kv[1]["size"], reverse=True)[:6]

    now_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lang_rows = []
    bar_width = 210
    for i, (name, info) in enumerate(top_langs):
        pct = (info["size"] / total_bytes) * 100.0
        fill_w = max(4.0, (pct / 100.0) * bar_width)
        y = 74 + i * 24
        safe_name = html.escape(name)
        color = html.escape(info["color"])
        lang_rows.append(
            f'<text x="478" y="{y}" class="mono label">{safe_name}</text>'
            f'<rect x="590" y="{y - 10}" width="{bar_width}" height="10" rx="2" fill="#1a1d29"/>'
            f'<rect x="590" y="{y - 10}" width="{fill_w:.1f}" height="10" rx="2" fill="{color}"/>'
            f'<text x="872" y="{y}" text-anchor="end" class="mono pct">{pct:4.1f}%</text>'
        )

    # Mini 28-day activity sparkbar at bottom left
    recent_28 = days[-28:]
    max_day = max((d["contributionCount"] for d in recent_28), default=1) or 1
    spark_rects = []
    for i, day in enumerate(recent_28):
        count = day["contributionCount"]
        x = 28 + i * 14
        if count == 0:
            fill = "#1a1d29"
        elif count <= max_day * 0.33:
            fill = "#3b4261"
        elif count <= max_day * 0.66:
            fill = "#7aa2f7"
        else:
            fill = "#f34951"
        spark_rects.append(f'<rect x="{x}" y="198" width="10" height="10" rx="2" fill="{fill}"/>')

    stat_items = [
        ("commits (1y)", f"{commits:,}", "#f34951"),
        ("contributions (1y)", f"{year_contribs:,}", "#9ece6a"),
        ("public repos", f"{total_repos}", "#7aa2f7"),
        ("stars earned", f"{total_stars}", "#e0af68"),
        ("pull requests", f"{prs}", "#bb9af7"),
        ("streak (cur / max)", f"{current_streak}d / {longest_streak}d", "#7dcfff"),
    ]
    stat_rows = []
    for i, (label, val, col) in enumerate(stat_items):
        y = 74 + i * 20
        stat_rows.append(
            f'<text x="28" y="{y}" class="mono dim">│</text>'
            f'<text x="44" y="{y}" class="mono label">{html.escape(label)}</text>'
            f'<text x="418" y="{y}" text-anchor="end" class="mono val" fill="{col}">{html.escape(val)}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="242" viewBox="0 0 900 242" fill="none">
  <defs>
    <style>
      .mono {{ font-family: 'Hack', 'JetBrains Mono', 'Fira Code', ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace; }}
      .pane-title {{ font-size: 12px; fill: #7aa2f7; font-weight: 700; }}
      .pane-sub {{ font-size: 11px; fill: #565f89; }}
      .label {{ font-size: 12px; fill: #a9b1d6; }}
      .val {{ font-size: 12.5px; font-weight: 700; }}
      .pct {{ font-size: 11.5px; fill: #c0caf5; }}
      .dim {{ font-size: 12px; fill: #3b4261; }}
      .foot {{ font-size: 10.5px; fill: #565f89; }}
    </style>
  </defs>

  <rect x="1" y="1" width="898" height="240" rx="10" fill="#0b0c10" stroke="#262938" stroke-width="1.5"/>

  <!-- Left Pane: Git Telemetry -->
  <rect x="14" y="14" width="426" height="214" rx="8" fill="#0f1118" stroke="#1f2335" stroke-width="1"/>
  <text x="28" y="38" class="mono pane-title">$ git log --shortstat</text>
  <text x="424" y="38" text-anchor="end" class="mono pane-sub">@{html.escape(USERNAME)}</text>
  <line x1="28" y1="48" x2="424" y2="48" stroke="#1f2335" stroke-width="1"/>
  {"".join(stat_rows)}
  <text x="28" y="191" class="mono foot">28-day pulse</text>
  {"".join(spark_rects)}

  <!-- Right Pane: Language Breakdown -->
  <rect x="454" y="14" width="432" height="214" rx="8" fill="#0f1118" stroke="#1f2335" stroke-width="1"/>
  <text x="470" y="38" class="mono pane-title">$ tokei --sort bytes</text>
  <text x="872" y="38" text-anchor="end" class="mono pane-sub">top languages</text>
  <line x1="470" y1="48" x2="872" y2="48" stroke="#1f2335" stroke-width="1"/>
  {"".join(lang_rows)}
  <text x="872" y="216" text-anchor="end" class="mono foot">synced {now_str}</text>
</svg>
"""


def main() -> None:
    user = fetch_stats(USERNAME, TOKEN)
    svg = render_svg(user)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(svg, encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
