"""Build printable sign pages from sorted floor runs."""

import csv
from dataclasses import asdict, dataclass
from io import StringIO

from shelving import by_floor


@dataclass(frozen=True)
class Label:
    accession: str
    mark: str
    copy: int
    title: str
    creator: str


@dataclass(frozen=True)
class SignPage:
    floor: str
    number: int
    labels: tuple[Label, ...]

    @property
    def first_mark(self):
        return self.labels[0].mark

    @property
    def last_mark(self):
        return self.labels[-1].mark


def label_for(holding):
    mark = holding.mark if holding.mark is not None else "—"
    return Label(holding.accession, mark, holding.copy, holding.title, holding.creator)


def paginate(holdings, slots):
    """Start numbering from one on each floor with up to slots labels."""
    if slots <= 0:
        raise ValueError("the page size must be positive")
    for run in by_floor(holdings):
        for page, first in enumerate(range(0, len(run), slots), 1):
            labels = tuple(
                label_for(holding) for holding in run.holdings[first : first + slots]
            )
            yield SignPage(run.floor, page, labels)


def as_manifest(pages):
    """Preserve page summaries as well as the exact label sequence."""
    return [
        {
            "floor": page.floor,
            "number": page.number,
            "first": page.first_mark,
            "last": page.last_mark,
            "labels": [asdict(label) for label in page.labels],
        }
        for page in pages
    ]


def page_counts(pages):
    """Report page and label counts for the print preview's floor tabs."""
    counts = {}
    for page in pages:
        totals = counts.setdefault(page.floor, {"pages": 0, "labels": 0})
        totals["pages"] += 1
        totals["labels"] += len(page.labels)
    return counts


def labels_csv(pages):
    output = StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["floor", "page", "accession", "mark", "copy", "title", "creator"])
    for page in pages:
        for label in page.labels:
            writer.writerow(
                [
                    page.floor,
                    page.number,
                    label.accession,
                    label.mark,
                    label.copy,
                    label.title,
                    label.creator,
                ]
            )
    return output.getvalue()
