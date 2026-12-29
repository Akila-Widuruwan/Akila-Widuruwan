#!/usr/bin/env python3
"""Generate a self-hosted contribution activity chart (SVG) for the profile README.

Data source: GitHub GraphQL `contributionsCollection` when a token is available,
falling back to the public contribution graph HTML at github.com/users/<user>/contributions.

Usage:
    python scripts/generate_activity.py --user Akila-Widuruwan --out assets/activity.svg
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys
import urllib.request
from pathlib import Path

GRAPHQL_URL = "https://api.github.com/graphql"
CONTRIB_HTML_URL = "https://github.com/users/{user}/contributions"
USER_AGENT = "profile-activity-chart/1.0"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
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

# Palette matched to the tokyonight cards used in the rest of the README.
BG = "#1a1b26"
BORDER = "#2a2e42"
TEXT = "#c0caf5"
ACCENT = "#7aa2f7"
ACCENT_2 = "#38bdf8"
MUTED = "#565f89"
GRID = "#24283b"


def fetch_graphql(user: str, token: str) -> list[tuple[dt.date, int]]:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": user}}).encode()
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError(f"GraphQL errors: {data['errors'][:1]}")
    weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    days: dict[str, int] = {}
    for week in weeks:
        for day in week["contributionDays"]:
            days[day["date"]] = int(day["contributionCount"])
    return sorted((dt.date.fromisoformat(d), c) for d, c in days.items())


def fetch_html(user: str) -> list[tuple[dt.date, int]]:
    req = urllib.request.Request(
        CONTRIB_HTML_URL.format(user=user), headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8", "ignore")
    cells = re.findall(
        r'<td[^>]*data-date="([\d-]+)"[^>]*id="(contribution-day-component-[\d-]+)"', html
    )
    tips = dict(
        re.findall(
            r'<tool-tip[^>]*for="(contribution-day-component-[\d-]+)"[^>]*>([^<]+)</tool-tip>',
            html,
        )
    )
    days: dict[str, int] = {}
    for date, cid in cells:
        match = re.search(r"(\d[\d,]*)\s+contributions?", tips.get(cid, ""))
        days[date] = int(match.group(1).replace(",", "")) if match else 0
    if not days:
        raise RuntimeError("could not parse contribution cells from GitHub HTML")
    return sorted((dt.date.fromisoformat(d), c) for d, c in days.items())


def collect_days(user: str, token: str | None) -> tuple[list[tuple[dt.date, int]], str]:
    if token:
        try:
            return fetch_graphql(user, token), "graphql"
        except Exception as exc:  # noqa: BLE001 - fall back to the public page
            print(f"warning: GraphQL fetch failed ({exc}); using HTML fallback", file=sys.stderr)
    return fetch_html(user), "html"


def nice_ceiling(value: int) -> int:
    if value <= 4:
        return 4
    exp = 10 ** int(math.floor(math.log10(value)))
    for mult in (1, 2, 2.5, 5, 10):
        if value <= mult * exp:
            return int(math.ceil(mult * exp))
    return value


def build_svg(days: list[tuple[dt.date, int]], updated: dt.date) -> str:
    days = [(d, c) for d, c in days if d <= updated]
    if not days:
        raise RuntimeError("no contribution days to chart")

    total = sum(c for _, c in days)
    best_day = max(c for _, c in days)
    active_days = sum(1 for _, c in days if c > 0)

    # Weekly buckets starting on Sunday (GitHub's contribution graph convention).
    weeks: list[tuple[dt.date, int]] = []
    current_key: dt.date | None = None
    for day, count in days:
        key = day - dt.timedelta(days=(day.weekday() + 1) % 7)
        if key != current_key:
            weeks.append((key, 0))
            current_key = key
        weeks[-1] = (weeks[-1][0], weeks[-1][1] + count)

    width, height = 760, 256
    left, right = 46.0, width - 26.0
    top, bottom = 60.0, 196.0
    plot_h = bottom - top
    n = len(weeks)
    slot = (right - left) / n
    bar_w = max(4.0, min(9.0, slot * 0.62))

    y_max = nice_ceiling(max(c for _, c in weeks))

    def y_of(value: float) -> float:
        return bottom - (value / y_max) * plot_h

    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Contribution activity: {total} contributions in the last 12 months">'
    )
    parts.append(
        "<title>Contribution activity</title>"
        "<defs>"
        '<linearGradient id="bar" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{ACCENT}"/>'
        f'<stop offset="1" stop-color="{ACCENT_2}" stop-opacity="0.55"/>'
        "</linearGradient>"
        "</defs>"
    )
    font = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
    parts.append(
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" '
        f'fill="{BG}" stroke="{BORDER}"/>'
    )

    # Header
    parts.append(
        f'<text x="24" y="32" font-family="{font}" font-size="15" font-weight="600" '
        f'fill="{TEXT}">Contribution Activity</text>'
    )
    parts.append(
        f'<text x="{width - 24}" y="32" text-anchor="end" font-family="{font}" '
        f'font-size="11" fill="{ACCENT}">Last 12 months &#183; {total} contributions</text>'
    )

    # Grid + y labels
    for frac in (0.0, 0.5, 1.0):
        value = y_max * frac
        y = y_of(value)
        parts.append(
            f'<line x1="{left:.1f}" y1="{y:.1f}" x2="{right:.1f}" y2="{y:.1f}" '
            f'stroke="{GRID}" stroke-width="1" stroke-dasharray="3 4"/>'
        )
        parts.append(
            f'<text x="{left - 8:.1f}" y="{y + 3.5:.1f}" text-anchor="end" '
            f'font-family="{font}" font-size="9" fill="{MUTED}">{int(value)}</text>'
        )

    # Bars
    for i, (week_start, count) in enumerate(weeks):
        x = left + i * slot + (slot - bar_w) / 2
        if count <= 0:
            parts.append(
                f'<rect x="{x:.1f}" y="{bottom - 1.5:.1f}" width="{bar_w:.1f}" height="1.5" '
                f'rx="0.75" fill="{GRID}"/>'
            )
            continue
        h = max(3.0, (count / y_max) * plot_h)
        y = bottom - h
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" '
            f'rx="2" fill="url(#bar)"><title>{count} contributions &#183; week of '
            f'{week_start.isoformat()}</title></rect>'
        )

    # Month labels at the first week of each month (skip a partial first month,
    # and keep labels at least 30px apart so short months never collide).
    prev_month = None
    last_label_x = -1e9
    for i, (week_start, _) in enumerate(weeks):
        if week_start.month == prev_month:
            continue
        prev_month = week_start.month
        if i == 0 and len(weeks) > 1 and weeks[1][0].month != week_start.month:
            continue  # first bucket is only a few days of a month — not worth a label
        x = left + i * slot + slot / 2
        if i == 0:
            x = left
        if x - last_label_x < 30:
            continue
        label = week_start.strftime("%b")
        parts.append(
            f'<text x="{x:.1f}" y="{bottom + 18:.1f}" font-family="{font}" '
            f'font-size="10" fill="{ACCENT}" opacity="0.85">{label}</text>'
        )
        last_label_x = x

    # Footer stats
    footer_y = height - 20
    parts.append(
        f'<text x="{left:.0f}" y="{footer_y}" font-family="{font}" font-size="10" '
        f'fill="{MUTED}">Total <tspan fill="{TEXT}" font-weight="600">{total}</tspan> '
        f'contributions</text>'
    )
    parts.append(
        f'<text x="250" y="{footer_y}" font-family="{font}" font-size="10" '
        f'fill="{MUTED}">Best day <tspan fill="{TEXT}" font-weight="600">{best_day}</tspan></text>'
    )
    parts.append(
        f'<text x="410" y="{footer_y}" font-family="{font}" font-size="10" '
        f'fill="{MUTED}">Active days <tspan fill="{TEXT}" font-weight="600">{active_days}'
        f'/{len(days)}</tspan></text>'
    )
    parts.append(
        f'<text x="{width - 26}" y="{footer_y}" text-anchor="end" font-family="{font}" '
        f'font-size="10" fill="{MUTED}">Updated {updated.isoformat()}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--user", default=os.environ.get("GITHUB_REPOSITORY", "/").split("/")[0] or "Akila-Widuruwan")
    parser.add_argument("--out", default="assets/activity.svg")
    parser.add_argument("--token", default=os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
    parser.add_argument("--date", help="Override 'today' (YYYY-MM-DD) for reproducible output.")
    args = parser.parse_args(argv)

    today = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(dt.timezone.utc).date()
    days, source = collect_days(args.user, args.token)
    svg = build_svg(days, today)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8", newline="\n")
    print(f"Wrote {out} ({len(svg)} bytes) from {source} for {args.user}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
