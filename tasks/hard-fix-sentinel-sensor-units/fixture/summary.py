from temperature import celsius


def daily_average(samples):
    """Compute the Celsius mean of interpretable greenhouse samples.

    Logger modes C and F carry finite numeric values, or None for a
    missing reading. A missing, null, empty or unrecognized unit is
    unavailable telemetry even when its raw value is numeric. The
    conversion returns None for any unavailable sample. The mean
    ignores those samples and returns None when there are no readings.
    Zero degrees is a valid reading. Samples can be streamed once.
    """
    readings = [value for sample in samples if (value := celsius(sample)) is not None]
    return sum(readings) / len(readings) if readings else None
