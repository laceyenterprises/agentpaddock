from pick_dates import picking_day


def label(stamp, offset_minutes):
    """Return the ISO date used to file a picking record.

    The timestamp is an aware UTC datetime. Each record stores its signed
    offset from UTC in integer minutes as observed at picking time.
    Positive offsets are east of UTC and can include part of an hour.
    The same orchard may record a different offset later in the season.
    """
    return picking_day(stamp, offset_minutes).isoformat()
