def _preview(stock, lines):
    remaining = {}
    for sku, units in lines:
        left = remaining.get(sku, stock.get(sku, 0)) - units
        if left < 0:
            return None
        remaining[sku] = left
    return remaining


def reserve(stock, lines):
    remaining = _preview(stock, lines)
    if remaining is None:
        return False
    stock.update(remaining)
    return True
