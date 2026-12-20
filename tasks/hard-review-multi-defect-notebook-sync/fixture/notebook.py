from dataclasses import dataclass


@dataclass(frozen=True)
class Note:
    """One field observation in a notebook snapshot.

    Printed numbers restart on each sheet. Several sheets can contain
    the same number, so an identity uses both sheet and number. Both
    stay fixed when editing an observation. Sheet names are opaque
    case-sensitive strings. At most one entry per identity is supplied.
    """

    sheet: str
    number: int
    text: str
    label: str = ""
    pinned: bool = False

    def sort_key(self):
        return (self.sheet, self.number)
