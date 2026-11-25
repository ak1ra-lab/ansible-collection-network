# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for plugins/filter/networkd_conflicts.py."""

from __future__ import annotations

import base64

import pytest
from ansible.errors import AnsibleFilterError
from ansible_collections.ak1ra_lab.network.plugins.filter.networkd_conflicts import (
    FilterModule,
    networkd_conflicts,
)

MARKER = "ak1ra_lab.network.systemd_bridge"


def _pairs(*entries: tuple[str, str]) -> list[list[str]]:
    return [[path, base64.b64encode(content.encode()).decode()] for path, content in entries]


def test_registered_filters() -> None:
    assert set(FilterModule().filters()) == {"networkd_conflicts"}


def test_exact_and_glob_matches_are_reported() -> None:
    pairs = _pairs(
        ("/etc/systemd/network/10-lan.network", "[Match]\nName=eth0\n"),
        ("/etc/systemd/network/20-glob.network", "[Match]\nName=enp* eth*\n"),
        ("/usr/lib/systemd/network/80-container-ve.network", "[Match]\nName=ve-*\n"),
    )
    assert networkd_conflicts(pairs, MARKER, ["eth0"]) == [
        "/etc/systemd/network/10-lan.network",
        "/etc/systemd/network/20-glob.network",
    ]


def test_negated_pattern_excludes_matching_device() -> None:
    pairs = _pairs(
        ("/etc/systemd/network/10-wildcard.network", "[Match]\nName=* !eth0\n"),
    )
    assert networkd_conflicts(pairs, MARKER, ["eth0"]) == []
    assert networkd_conflicts(pairs, MARKER, ["eth0", "eth1"]) == [
        "/etc/systemd/network/10-wildcard.network",
    ]


def test_negation_only_pattern_matches_other_devices() -> None:
    pairs = _pairs(
        ("/etc/systemd/network/10-all-except-lo.network", "[Match]\nName=!lo\n"),
    )
    assert networkd_conflicts(pairs, MARKER, ["eth0"]) == [
        "/etc/systemd/network/10-all-except-lo.network",
    ]
    assert networkd_conflicts(pairs, MARKER, ["lo"]) == []


def test_empty_name_resets_previous_patterns() -> None:
    pairs = _pairs(
        ("/etc/systemd/network/10-reset.network", "[Match]\nName=eth0\nName=\nName=eth1\n"),
    )
    assert networkd_conflicts(pairs, MARKER, ["eth0"]) == []
    assert networkd_conflicts(pairs, MARKER, ["eth1"]) == ["/etc/systemd/network/10-reset.network"]


def test_netdev_section_name_is_matched() -> None:
    pairs = _pairs(
        ("/etc/systemd/network/10-br0.netdev", "[NetDev]\nName=br0\nKind=bridge\n"),
    )
    assert networkd_conflicts(pairs, MARKER, ["br0"]) == ["/etc/systemd/network/10-br0.netdev"]
    assert networkd_conflicts(pairs, MARKER, ["eth0"]) == []


def test_non_match_sections_and_comments_are_ignored() -> None:
    pairs = _pairs(
        ("/etc/systemd/network/10-comment.network", "[Match]\n# Name=eth0\n; Name=eth0\n"),
        ("/etc/systemd/network/20-link.network", "[Link]\nName=eth0\n"),
    )
    assert networkd_conflicts(pairs, MARKER, ["eth0"]) == []


def test_marker_skips_role_owned_files_only_when_non_empty() -> None:
    owned = _pairs(("/etc/systemd/network/10-br0.network", f"# {MARKER}\n[Match]\nName=eth0\n"))
    foreign = _pairs(("/etc/systemd/network/20-other.network", "[Match]\nName=eth0\n"))
    assert networkd_conflicts(owned, MARKER, ["eth0"]) == []
    assert networkd_conflicts(foreign, "", ["eth0"]) == ["/etc/systemd/network/20-other.network"]


def test_invalid_base64_is_ignored() -> None:
    assert networkd_conflicts([["/etc/systemd/network/10-bad.network", None]], MARKER, ["eth0"]) == []


@pytest.mark.parametrize(
    ("pairs", "marker", "devices", "match"),
    [
        ("not-a-list", MARKER, ["eth0"], "pairs must be a list"),
        ([["only-one"]], MARKER, ["eth0"], r"pairs\[0\]"),
        ([], 123, ["eth0"], "marker must be a string"),
        ([], MARKER, "eth0", "devices must be a list"),
        ([], MARKER, [""], r"devices\[0\]"),
    ],
)
def test_invalid_inputs_raise_filter_error(pairs: object, marker: object, devices: object, match: str) -> None:
    with pytest.raises(AnsibleFilterError, match=match):
        networkd_conflicts(pairs, marker, devices)
