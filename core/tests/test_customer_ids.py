from smartvision_core.tracking import CustomerIdRegistry, format_customer


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_format_customer():
    assert format_customer(1) == "Покупатель №001"
    assert format_customer(42, short=True) == "#042"


def test_number_assigned_after_confirmation():
    reg = CustomerIdRegistry(min_frames_to_confirm=3)
    assert reg.update([7]) == {7: None}
    assert reg.update([7]) == {7: None}
    assert reg.update([7]) == {7: 1}
    assert reg.update([7]) == {7: 1}


def test_short_lived_track_does_not_consume_number():
    reg = CustomerIdRegistry(min_frames_to_confirm=3)
    reg.update([100])  # «мигнувшая» ложная детекция
    for _ in range(3):
        result = reg.update([5])
    assert result == {5: 1}
    assert reg.confirmed_count == 1


def test_numbers_are_sequential_in_order_of_confirmation():
    reg = CustomerIdRegistry(min_frames_to_confirm=1)
    assert reg.update([30, 10]) == {30: 1, 10: 2}
    assert reg.update([20]) == {20: 3}
    assert reg.number_for(10) == 2


def test_reset_starts_from_one():
    reg = CustomerIdRegistry(min_frames_to_confirm=1)
    reg.update([1, 2, 3])
    reg.reset()
    assert reg.confirmed_count == 0
    assert reg.update([4]) == {4: 1}


def test_stale_entries_are_forgotten():
    clock = FakeClock()
    reg = CustomerIdRegistry(min_frames_to_confirm=1, forget_after_seconds=10, clock=clock)
    reg.update([1])
    clock.now = 11
    reg.update([2])
    assert reg.number_for(1) is None
    # Номер не переиспользуется
    assert reg.number_for(2) == 2
