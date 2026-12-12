"""The chaos drill's plan: steady traffic through every phase, no network needed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import SERVICES, Drill, plan_times


def test_traffic_is_steady_through_before_down_and_after():
    times = plan_times(10, 20, 10, 1.0)
    assert len(times) == 40 and times[0] == 0 and times[-1] == 39
    drill = Drill("issuer", 10, 20, 10)
    phases = [drill.phase(t) for t in times]
    assert phases.count("before") == 10 and phases.count("down") == 20
    assert phases.count("after") == 10


def test_each_node_is_a_compose_service():
    assert SERVICES == {"issuer": "network-issuer", "switch": "network-switch",
                        "acquirer": "simulator"}
