from decimal import ROUND_HALF_UP, Decimal


def minor_total(lines, minor_digits):
    quantum = Decimal(1).scaleb(-minor_digits)
    minor_units = 0
    for price, quantity in lines:
        rounded = (Decimal(price) * quantity).quantize(quantum, rounding=ROUND_HALF_UP)
        minor_units += int(rounded.scaleb(minor_digits))
    return minor_units
