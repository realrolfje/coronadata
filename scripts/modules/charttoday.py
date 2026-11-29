from datetime import timedelta

from modules.buildtime import build_datetime


def mark_today(ax, date_range, last_days):
    today = build_datetime().date()
    start = date_range[0].date()
    if last_days > 0:
        start = today - timedelta(days=last_days - 1)
    end = max(date_range[-1].date(), today + timedelta(days=6))
    ax.set_xlim(start, end)
    ax.axvline(today, color="red", linewidth=0.5, gid="vandaag")
    # Draw above both axes in charts with a secondary y-axis.
    ax.figure.text(
        ax.convert_xunits(today), 0, today.strftime("%d"), transform=ax.get_xaxis_transform(),
        color="white", fontsize=8, ha="center", va="center", zorder=10,
        gid="vandaag-dagnummer",
        bbox=dict(boxstyle="round,pad=0.1", facecolor="red", edgecolor="red"),
    )
