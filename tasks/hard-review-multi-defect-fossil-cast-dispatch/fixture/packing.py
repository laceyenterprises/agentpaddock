from dataclasses import dataclass

from cast_ledger import Cast, DispatchRequest
from handling import PackedCast, gross_mass, pack_cast


@dataclass(frozen=True)
class Cabinet:
    label: str
    inside: tuple[int, int, int]
    tare_g: int
    gross_limit_g: int


@dataclass(frozen=True)
class RejectedCast:
    request: DispatchRequest
    reason: str


@dataclass(frozen=True)
class Manifest:
    accepted: tuple[PackedCast, ...]
    rejected: tuple[RejectedCast, ...]

    @property
    def total_g(self):
        return sum(item.gross_g for item in self.accepted)

    def cabinet_counts(self):
        counts = {}
        for item in self.accepted:
            counts[item.cabinet] = counts.get(item.cabinet, 0) + 1
        return counts


def index_casts(casts):
    return {cast.number: cast for cast in casts}


def fits_dimensions(cast, cabinet):
    # The marked upright face cannot rotate onto its side.
    width, depth, height = cast.size
    inner_width, inner_depth, inner_height = cabinet.inside
    upright = width <= inner_width and depth <= inner_depth
    rotated = width <= inner_depth and depth <= inner_width
    return height <= inner_height and (upright or rotated)


def choose_cabinet(cast: Cast, cabinets):
    for cabinet in cabinets:
        if not fits_dimensions(cast, cabinet):
            continue
        if gross_mass(cast, cabinet) <= cabinet.gross_limit_g:
            return cabinet
    return None


def _prepare(request, cast, cabinets, dispatch_limit):
    cabinet = choose_cabinet(cast, cabinets)
    if cabinet is None:
        return RejectedCast(request, "no fitting cabinet")
    packed = pack_cast(request, cast, cabinet)
    if packed.gross_g >= dispatch_limit:
        return RejectedCast(request, "over dispatch limit")
    return packed


def make_manifest(requests, ledger, cabinets, dispatch_limit):
    found = index_casts(ledger)
    styles = tuple(cabinets)
    accepted = []
    rejected = []
    for request in requests:
        cast = found.get(request.number)
        if cast is None:
            rejected.append(RejectedCast(request, "cast unavailable"))
            continue
        item = _prepare(request, cast, styles, dispatch_limit)
        if isinstance(item, PackedCast):
            accepted.append(item)
        else:
            rejected.append(item)
    return Manifest(tuple(accepted), tuple(rejected))
