"""Leave rules, kept separate from the web routes."""
from datetime import timedelta

SUNDAY = 6  # date.weekday(): Monday is 0, Sunday is 6


def count_leave_days(from_date, to_date):
    """Count days from from_date to to_date (inclusive), skipping Sundays."""
    total_days = (to_date - from_date).days + 1
    return sum(
        1
        for offset in range(total_days)
        if (from_date + timedelta(days=offset)).weekday() != SUNDAY
    )


def has_overlap(db, user_id, from_date, to_date):
    """True if a Pending or Approved leave shares any date with this range."""
    row = db.execute(
        "SELECT 1 FROM leave_requests WHERE user_id = ? "
        "AND status IN ('Pending', 'Approved') "
        "AND from_date <= ? AND to_date >= ?",
        (user_id, to_date.isoformat(), from_date.isoformat()),
    ).fetchone()
    return row is not None


def validate_request(db, user_id, from_date, to_date, reason, today):
    """Return an error message, or None if the request is acceptable."""
    if not reason:
        return "Please enter a reason."
    if from_date < today:
        return "The from date cannot be in the past."
    if to_date < from_date:
        return "The to date cannot be before the from date."
    if (to_date - from_date).days > 365:
        return "A request cannot be longer than one year."
    if count_leave_days(from_date, to_date) == 0:
        return "The selected dates contain only a Sunday."
    if has_overlap(db, user_id, from_date, to_date):
        return "These dates overlap with a Pending or Approved leave."
    return None
