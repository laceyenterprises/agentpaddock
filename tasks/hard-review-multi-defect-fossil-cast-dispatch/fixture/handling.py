from dataclasses import dataclass

from cabinets import handling_band
from cast_ledger import DispatchRequest


@dataclass(frozen=True)
class PackedCast:
    request: DispatchRequest
    cabinet: str
    gross_g: int
    handling: str
    note: str


def gross_mass(cast, cabinet):
    return cast.mass_g + cabinet.tare_g


def pack_cast(request, cast, cabinet):
    packed_g = gross_mass(cast, cabinet)
    return PackedCast(
        request=request,
        cabinet=cabinet.label,
        gross_g=packed_g,
        handling=handling_band(packed_g),
        note=request.note,
    )
