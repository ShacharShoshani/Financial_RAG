from utils import StepTimer, format_duration, peak_memory_bytes, total_memory_bytes
from utils import metrics


def test_step_timer_adds_up_repeated_steps(monkeypatch):
    clock = iter([0.0, 1.5, 10.0, 12.0, 20.0, 20.25])
    monkeypatch.setattr(metrics, "perf_counter", lambda: next(clock))
    timer = StepTimer()
    with timer.step("embed"):
        pass
    with timer.step("embed"):
        pass
    with timer.step("store"):
        pass
    assert timer.seconds == {"embed": 3.5, "store": 0.25}
    assert timer.total == 3.75


def test_step_timer_records_time_when_the_step_raises(monkeypatch):
    clock = iter([0.0, 2.0])
    monkeypatch.setattr(metrics, "perf_counter", lambda: next(clock))
    timer = StepTimer()
    try:
        with timer.step("fetch"):
            raise ValueError
    except ValueError:
        pass
    assert timer.seconds == {"fetch": 2.0}


def test_format_duration():
    assert format_duration(4.24) == "4.2s"
    assert format_duration(185) == "3m 05s"
    assert format_duration(3723) == "1h 02m 03s"


def test_memory_readings_are_plausible():
    assert 0 < peak_memory_bytes() < total_memory_bytes()


def test_step_timer_add_records_time_measured_elsewhere():
    timer = StepTimer()
    timer.add("Download dataset", 30.0)
    timer.add("Download dataset", 5.0)
    assert timer.seconds == {"Download dataset": 35.0}
