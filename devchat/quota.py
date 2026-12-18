from datetime import date, datetime, time, timedelta, timezone


def pacific_quota_window(now=None):
    now = now or datetime.now(timezone.utc)

    def sunday(month, occurrence):
        first = date(now.year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + (occurrence - 1) * 7)

    # US Pacific time changes on the second Sunday in March and first in November.
    spring, autumn = sunday(3, 2), sunday(11, 1)
    start = datetime.combine(spring, time(10), timezone.utc)
    end = datetime.combine(autumn, time(9), timezone.utc)
    local_day = (now - timedelta(hours=7 if start <= now < end else 8)).date()
    next_day = local_day + timedelta(days=1)
    # Those Sundays start before the clocks change at 02:00 local time.
    reset = datetime.combine(next_day, time(7 if spring < next_day <= autumn else 8), timezone.utc)
    return local_day.isoformat(), reset.timestamp()
