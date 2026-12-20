def reserve(stock, lines):
    """Reserve one order using the live stock mapping."""
    lines = list(lines)
    if sum(units for _, units in lines) > sum(stock.values()):
        return False
    if any(stock.get(sku, 0) < units for sku, units in lines):
        return False
    for sku, units in lines:
        stock[sku] -= units
    return True
