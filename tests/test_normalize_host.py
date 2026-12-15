"""Host normalization for PowerChute config input."""

from custom_components.powerchute.client import (
    base_url,
    host_unique_id,
    normalize_host,
)


def test_normalize_host() -> None:
    assert normalize_host("https://ups.example/login") == "ups.example"
    assert normalize_host("ups.example:6547") == "ups.example"
    assert normalize_host("http://192.168.1.10:6547/") == "192.168.1.10"
    assert normalize_host("fd00::20") == "[fd00::20]"
    assert normalize_host("[2001:db8::1]:6547") == "[2001:db8::1]"
    assert normalize_host("https://[2001:db8::1]:6547/") == "[2001:db8::1]"
    assert host_unique_id("[2001:0db8::1]") == "[2001:db8::1]"
    assert host_unique_id("[2001:0db8::1]") == host_unique_id("[2001:db8::1]")


def test_base_url_uses_normalize_host() -> None:
    assert base_url("https://ups.example/path", 6547) == "https://ups.example:6547/"
    assert base_url("[2001:db8::1]:6547", 6547) == "https://[2001:db8::1]:6547/"
