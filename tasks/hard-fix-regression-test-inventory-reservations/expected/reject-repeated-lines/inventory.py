def reserve(stock, lines):
    """Reserve one order using the live stock mapping."""
    needed = {}
    for sku, units in lines:
        if sku in needed:
            return False
        needed[sku] = units
    if any(stock.get(sku, 0) < units for sku, units in needed.items()):
        return False
    for sku, units in needed.items():
        stock[sku] -= units
    return True
