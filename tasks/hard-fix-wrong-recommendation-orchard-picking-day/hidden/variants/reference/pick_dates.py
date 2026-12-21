from datetime import timedelta


def picking_day(stamp, offset_minutes):
    return (stamp + timedelta(minutes=offset_minutes)).date()
