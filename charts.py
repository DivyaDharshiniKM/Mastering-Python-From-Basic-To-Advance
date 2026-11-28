"""Prepare the numbers shown in the dashboard charts."""
from datetime import date

STATUSES = ("Pending", "Approved", "Rejected")


def status_chart(db, user_id=None):
    """Count requests by status, for one employee or (None) for everyone."""
    rows = db.execute(
        "SELECT status, COUNT(*) AS total FROM leave_requests "
        "WHERE ? IS NULL OR user_id = ? GROUP BY status", (user_id, user_id)
    ).fetchall()
    totals = {row["status"]: row["total"] for row in rows}
    return _add_widths([(name, totals.get(name, 0)) for name in STATUSES])


def monthly_chart(db, user_id=None):
    """Approved leave days, grouped by the month in which the leave starts."""
    rows = db.execute(
        "SELECT substr(from_date, 1, 7) AS month, SUM(days) AS total "
        "FROM leave_requests WHERE status = 'Approved' "
        "AND (? IS NULL OR user_id = ?) GROUP BY month ORDER BY month DESC "
        "LIMIT 6", (user_id, user_id)
    ).fetchall()
    return _add_widths([
        (date.fromisoformat(row["month"] + "-01").strftime("%b %Y"), row["total"])
        for row in reversed(rows)
    ])


def _add_widths(pairs):
    """Give each bar a width in percent, relative to the largest value."""
    largest = max((value for _, value in pairs), default=0) or 1
    return [{"label": label, "value": value,
             "width": round(value * 100 / largest)} for label, value in pairs]
