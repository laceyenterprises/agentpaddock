from datetime import timedelta


def picking_day(stamp, offset_minutes):
    return (stamp - timedelta(hours=4)).date()
