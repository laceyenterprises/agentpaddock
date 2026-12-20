from invoice import minor_total

MINOR_DIGITS = {"GLD": 2, "SLT": 0, "TIN": 3}


def amount_to_settle(currency, lines):
    """Return an invoice's payable total in the currency's minor units.

    The settlement journal reconciles each line independently. A line
    is (decimal unit price as a string, signed integer quantity). Round
    the extended line amount to the nearest minor unit, ties away from
    zero, for debits and credits alike. The sum of the journal integers
    must exactly match this total. Prices have at most six fractional
    and nine integral digits and quantities have magnitude below 10000.
    The exporter can stream the lines once. Empty invoices total zero.
    """
    return minor_total(lines, MINOR_DIGITS[currency])
