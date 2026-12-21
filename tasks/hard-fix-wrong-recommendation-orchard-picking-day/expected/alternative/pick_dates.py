from datetime import timedelta, timezone


def picking_day(stamp, offset_minutes):
    orchard_zone = timezone(timedelta(minutes=offset_minutes))
    return stamp.astimezone(orchard_zone).date()
