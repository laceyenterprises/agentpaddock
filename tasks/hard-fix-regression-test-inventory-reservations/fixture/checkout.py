from inventory import reserve


def place_order(stock, cart_lines):
    """Try to reserve a complete order, returning True or False.

    A cart can contain separate bundle components with the same SKU.
    All counts are positive integers, and cart_lines may be one-shot.
    If the full order fits, subtract every line from the live stock
    mapping. Keep depleted entries at zero. Missing SKUs have no units.
    If any line cannot be fulfilled, leave every stock entry untouched.
    An empty order succeeds without touching stock.
    """
    return reserve(stock, cart_lines)
