# Add per-card fare statements

Price taps in chronological order, preserving the input order of ties.
Tap IDs are unique only within a card. The first tap for a card and ID
wins over later copies. Use the tariff's interchange rules, measuring
from the last base-fare tap. A free transfer does not start a new period.
The exact end of the transfer period is eligible. Cap each card's total
per service day, and include zero charges on statements for reconciliation.
Input ticks are nonnegative integer minutes. Fare and cap values are cents.
