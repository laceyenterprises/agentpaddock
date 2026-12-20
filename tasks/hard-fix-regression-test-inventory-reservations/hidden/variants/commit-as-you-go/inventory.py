def reserve(stock, lines):
    for sku, units in lines:
        if stock.get(sku, 0) < units:
            return False
        stock[sku] -= units
    return True
