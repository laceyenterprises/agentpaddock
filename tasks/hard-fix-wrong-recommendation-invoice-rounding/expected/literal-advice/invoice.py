from decimal import ROUND_HALF_UP, Decimal


def minor_total(lines, minor_digits):
    scale = 10**minor_digits
    total = sum(Decimal(price) * quantity for price, quantity in lines)
    return int(Decimal(total * scale).to_integral_value(rounding=ROUND_HALF_UP))
