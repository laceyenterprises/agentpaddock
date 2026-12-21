from datetime import timedelta


def picking_day(stamp, offset_minutes):
    hours = int(offset_minutes / 60)
    return (stamp + timedelta(hours=hours)).date()
