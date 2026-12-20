from decimal import Decimal


def minor_total(lines, minor_digits):
    scale = 10**minor_digits
    total = sum(Decimal(price) * quantity for price, quantity in lines)
    return int(total * scale)
