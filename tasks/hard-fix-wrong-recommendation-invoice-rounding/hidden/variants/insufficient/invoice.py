from decimal import ROUND_HALF_EVEN, Decimal


def minor_total(lines, minor_digits):
    scale = 10**minor_digits
    return sum(
        int(
            (Decimal(price) * quantity * scale).to_integral_value(
                rounding=ROUND_HALF_EVEN
            )
        )
        for price, quantity in lines
    )
