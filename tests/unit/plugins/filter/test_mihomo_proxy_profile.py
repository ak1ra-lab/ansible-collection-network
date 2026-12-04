# Copyright: (c) 2026, ak1ra
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

from typing import Any

import pytest
from ansible.errors import AnsibleFilterError
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_proxy_profile import mihomo_proxy_profile

REGIONS = {"us": {"label": "US", "regex": "US"}, "jp": {"label": "JP", "regex": "JP"}}
AIRPORT = {"type": "http", "url": "https://sub.example/x"}
TIERS = [{"name": "vps", "label": "自建"}, {"name": "homes", "label": "住宅", "types": ["select"]}]


def test_provider_ownership_and_static_chains() -> None:
    sources = {
        "airport": AIRPORT,
        "vps": {
            "type": "inline",
            "payload_files": ["nodes.yml"],
            "chain_variants": {"protocols": ["ss"]},
            "dialer_by_region": {"jp": "JP - AUTO"},
        },
        "homes": {
            "type": "inline",
            "payload": [{"name": "US-01", "type": "socks5"}],
            "dialer_by_region": {"us": "US - AUTO"},
        },
    }
    files = {"nodes.yml": {"proxies": [{"name": "JP-01", "type": "ss"}, {"name": "JP-02", "type": "http"}]}}
    profile = mihomo_proxy_profile(sources, TIERS, REGIONS, files)
    groups = {g["name"]: g for g in profile["proxy-groups"]}
    nodes = profile["proxy-providers"]["vps"]["payload"]
    assert [n["name"] for n in nodes] == ["JP-01", "JP-01-chain", "JP-02"]
    assert "dialer-proxy" not in nodes[0]
    assert nodes[1]["dialer-proxy"] == nodes[2]["dialer-proxy"] == "JP - AUTO"
    assert profile["proxy-providers"]["homes"]["payload"][0]["dialer-proxy"] == "US - AUTO"
    assert groups["🚀 所有节点"]["use"] == ["airport"]
    assert groups["JP - 自建 - AUTO"]["use"] == ["vps"]
    assert groups["US - 住宅"]["use"] == ["homes"]
    assert "JP - 住宅" not in groups
    assert "US - 住宅 - AUTO" not in groups
    for name in groups["AI"]["proxies"]:
        if name != "REJECT":
            assert "use" in groups[name]
            assert "proxies" not in groups[name]
            assert "Direct" in groups[name]["exclude-type"]
    assert all(g["empty-fallback"] == "REJECT" for g in groups.values())


def test_only_extra_tier_is_default() -> None:
    profile = mihomo_proxy_profile(
        {"homes": AIRPORT}, [{"name": "homes", "regions": [], "types": ["url-test"]}], REGIONS
    )
    assert profile["proxy-groups"][0]["default-selected"] == "🚀 所有节点 - homes - AUTO"


def test_http_provider_regional_dialers_emit_override_expressions() -> None:
    sources = {
        "airport": AIRPORT,
        "homes": {
            "type": "http",
            "url": "https://homes.example/sub",
            "dialer_by_region": {"us": "US - AUTO", "jp": "JP - AUTO"},
        },
    }
    tiers = [{"name": "homes", "label": "住宅", "regions": ["us", "jp"], "types": ["select", "url-test"]}]

    profile = mihomo_proxy_profile(sources, tiers, REGIONS)
    provider = profile["proxy-providers"]["homes"]
    assert provider["override"]["dialer-proxy"] == "REJECT"
    assert provider["override"]["override-expr"] == [
        '(select((.name | test("US")) and ((.name | test("JP")) | not)) | ."dialer-proxy") = "US - AUTO"',
        '(select(((.name | test("US")) | not) and (.name | test("JP"))) | ."dialer-proxy") = "JP - AUTO"',
    ]
    groups = {group["name"]: group for group in profile["proxy-groups"]}
    assert groups["US - 住宅 - AUTO"]["use"] == ["homes"]
    assert groups["JP - 住宅"]["use"] == ["homes"]
    assert groups["US - AUTO"]["use"] == ["airport"]


def test_generated_group_and_provider_names_cannot_shadow_reserved_groups() -> None:
    for label in ("PROXY", "DIRECT", "REJECT"):
        with pytest.raises(AnsibleFilterError, match="reserved"):
            mihomo_proxy_profile({"airport": AIRPORT}, [], {"us": {"label": label, "regex": "US"}})
    for name in ("AI", "DIRECT", "REJECT"):
        with pytest.raises(AnsibleFilterError, match="reserved"):
            mihomo_proxy_profile({name: AIRPORT}, [], REGIONS)


def test_regions_must_be_a_mapping() -> None:
    invalid_regions: Any = []
    with pytest.raises(AnsibleFilterError, match="regions"):
        mihomo_proxy_profile({"airport": AIRPORT}, [], invalid_regions)


@pytest.mark.parametrize(
    ("tiers", "error"),
    [
        ([{"name": "p"}], "explicit regions"),
        ([{"name": "a", "providers": ["p"], "regions": []}, {"name": "b", "providers": ["p"]}], "exclusively"),
        ([{"name": "p", "regions": ["xx"]}], "unknown region"),
        ([{"name": "p", "types": ["relay"]}], "types"),
    ],
)
def test_invalid_tiers(tiers: list, error: str) -> None:
    with pytest.raises(AnsibleFilterError, match=error):
        mihomo_proxy_profile({"p": AIRPORT}, tiers, REGIONS)


@pytest.mark.parametrize(("target", "message"), [("AI", "unsafe"), ("US - AUTO", "recursive")])
def test_unsafe_dialers(target: str, message: str) -> None:
    with pytest.raises(AnsibleFilterError, match=message):
        mihomo_proxy_profile({"p": {**AIRPORT, "override": {"dialer-proxy": target}}}, [], REGIONS)


@pytest.mark.parametrize("name", ["unknown", "US-JP"])
def test_chain_only_requires_one_matching_region(name: str) -> None:
    with pytest.raises(AnsibleFilterError, match="dialer"):
        mihomo_proxy_profile(
            {
                "homes": {
                    "type": "inline",
                    "payload": [{"name": name, "type": "http"}],
                    "dialer_by_region": {"us": "US - AUTO", "jp": "JP - AUTO"},
                }
            },
            [],
            REGIONS,
        )
