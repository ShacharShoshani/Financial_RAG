from utils import busiest_interface, network


def test_busiest_interface_is_the_one_that_received_most_during_the_run():
    before = {"en0": (1_000, 500), "en5": (0, 0)}
    after = {"en0": (5_000, 900), "en5": (2_000, 100), "utun3": (300, 300)}
    busiest = busiest_interface(before, after)
    assert busiest is not None
    assert (busiest.name, busiest.bytes_received, busiest.bytes_sent) == ("en0", 4_000, 400)


def test_busiest_interface_is_none_without_traffic():
    assert busiest_interface({"en0": (10, 10)}, {"en0": (10, 10)}) is None


def test_busiest_interface_treats_a_counter_reset_as_no_traffic():
    assert busiest_interface({"en0": (10_000, 10)}, {"en0": (50, 10)}) is None


def test_read_counters_leaves_out_virtual_interfaces(monkeypatch):
    class Counters:
        def __init__(self, received):
            self.bytes_recv, self.bytes_sent = received, 0

    monkeypatch.setattr(
        network.psutil,
        "net_io_counters",
        lambda pernic: {n: Counters(1) for n in ["lo0", "en0", "docker0", "veth1a2b", "br-x"]},
    )
    assert network.read_counters() == {"en0": (1, 0)}


def test_parse_hardware_ports_maps_devices_to_port_names():
    output = (
        "Hardware Port: Ethernet Adapter (en3)\nDevice: en3\nEthernet Address: aa:bb\n\n"
        "Hardware Port: Wi-Fi\nDevice: en0\nEthernet Address: cc:dd\n"
    )
    assert network.parse_hardware_ports(output) == {
        "en3": "Ethernet Adapter (en3)",
        "en0": "Wi-Fi",
    }
