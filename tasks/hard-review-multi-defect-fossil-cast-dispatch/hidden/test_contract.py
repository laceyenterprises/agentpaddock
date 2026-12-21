from cast_ledger import Cast, DispatchRequest
from packing import Cabinet, make_manifest


def test_exact_dispatch_limit_is_rejected():
    ledger = [Cast("ridge", "7", 200, (1, 1, 1))]
    cabinet = Cabinet("drawer", (2, 2, 2), 50, 1000)
    plan = make_manifest([DispatchRequest("ridge", "7")], ledger, [cabinet], 250)
    assert not plan.accepted
    assert plan.rejected[0].reason == "over dispatch limit"


def test_ledger_collision_changes_the_packed_cast():
    ledger = [Cast("ridge", "7", 200, (1, 1, 1)), Cast("basin", "7", 500, (1, 1, 1))]
    cabinet = Cabinet("drawer", (2, 2, 2), 50, 1000)
    plan = make_manifest(
        [DispatchRequest("ridge", "7"), DispatchRequest("basin", "7")],
        ledger,
        [cabinet],
        1000,
    )
    assert [load.gross_g for load in plan.accepted] == [550, 550]
    assert [cast.mass_g + cabinet.tare_g for cast in ledger] == [250, 550]


def test_tare_moves_the_unpacked_cast_into_the_wrong_band():
    from cabinets import handling_band

    cast = Cast("ridge", "7", 2980, (1, 1, 1))
    cabinet = Cabinet("drawer", (2, 2, 2), 50, 4000)
    plan = make_manifest([DispatchRequest("ridge", "7")], [cast], [cabinet], 4000)
    assert plan.accepted[0].handling == "pair"
    assert handling_band(cast.mass_g) == "solo"
