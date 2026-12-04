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
RULE_GROUPS = [
    {"name": "AI", "policy": "strict_proxy"},
    {"name": "Google", "policy": "proxy"},
    {"name": "Games", "policy": "proxy_direct"},
    {"name": "SSH", "policy": "direct_proxy"},
    {"name": "AdBlock", "policy": "reject_direct"},
]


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
    profile = mihomo_proxy_profile(sources, TIERS, REGIONS, files, RULE_GROUPS)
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
    assert "🚀 所有节点 - 自建" not in groups
    assert "🚀 所有节点 - 住宅" not in groups
    for name in groups["AI"]["proxies"]:
        if name != "REJECT":
            assert "use" in groups[name]
            assert "proxies" not in groups[name]
            assert "Direct" in groups[name]["exclude-type"]
    assert all(g["empty-fallback"] == "REJECT" for g in groups.values())


def test_only_extra_tier_defaults_to_first_region_group() -> None:
    profile = mihomo_proxy_profile(
        {"homes": AIRPORT}, [{"name": "homes", "regions": ["us"], "types": ["select"]}], REGIONS
    )
    assert profile["proxy-groups"][0]["default-selected"] == "US - homes"
    assert "🚀 所有节点 - homes" not in {group["name"] for group in profile["proxy-groups"]}


def test_default_stays_in_the_first_extra_tier() -> None:
    profile = mihomo_proxy_profile(
        {"first": AIRPORT, "second": AIRPORT},
        [
            {"name": "first", "regions": ["us"], "types": ["url-test"]},
            {"name": "second", "regions": ["jp"], "types": ["select"]},
        ],
        REGIONS,
    )
    assert profile["proxy-groups"][0]["default-selected"] == "US - first - AUTO"


def test_extra_tier_catch_all_is_opt_in() -> None:
    profile = mihomo_proxy_profile(
        {"homes": AIRPORT},
        [{"name": "homes", "regions": [], "types": ["url-test"], "catch_all": True}],
        REGIONS,
    )
    groups = {group["name"]: group for group in profile["proxy-groups"]}
    assert groups["🚀 所有节点 - homes - AUTO"]["use"] == ["homes"]
    assert profile["proxy-groups"][0]["default-selected"] == "🚀 所有节点 - homes - AUTO"


def test_extra_tier_without_regions_or_catch_all_fails() -> None:
    with pytest.raises(AnsibleFilterError, match="no regions"):
        mihomo_proxy_profile({"homes": AIRPORT}, [{"name": "homes", "regions": []}], REGIONS)


def test_empty_providers_render_direct_only_groups() -> None:
    profile = mihomo_proxy_profile({}, [], REGIONS, rule_groups=RULE_GROUPS)
    assert profile["proxy-providers"] == {}
    groups = {group["name"]: group for group in profile["proxy-groups"]}
    assert groups["PROXY"]["proxies"] == ["DIRECT"]
    assert groups["FINAL"]["proxies"] == ["PROXY", "DIRECT"]
    assert groups["AI"]["proxies"] == ["REJECT"]
    assert groups["Google"]["proxies"] == ["PROXY"]
    assert groups["Games"]["proxies"] == ["PROXY", "DIRECT"]
    assert groups["SSH"]["proxies"] == ["DIRECT", "PROXY"]
    assert groups["AdBlock"]["proxies"] == ["REJECT", "DIRECT"]
    assert "default-selected" not in groups["PROXY"]
    assert "default-selected" not in groups["AI"]
    assert all(group["empty-fallback"] == "REJECT" for group in groups.values())


def test_default_rule_groups_renders_only_core_selectors() -> None:
    profile = mihomo_proxy_profile({"airport": AIRPORT}, [], REGIONS)
    top_level = [group["name"] for group in profile["proxy-groups"] if "proxies" in group]
    assert top_level == ["PROXY", "FINAL"]


def test_declarative_rule_group_policies_and_defaults() -> None:
    profile = mihomo_proxy_profile({"airport": AIRPORT}, [], REGIONS, rule_groups=RULE_GROUPS)
    groups = {group["name"]: group for group in profile["proxy-groups"]}
    leaves = [group["name"] for group in profile["proxy-groups"] if "use" in group]
    assert groups["AI"]["proxies"] == [*leaves, "REJECT"]
    assert groups["AI"]["default-selected"] == "🚀 所有节点"
    assert groups["Google"]["proxies"] == ["PROXY", *leaves]
    assert "default-selected" not in groups["Google"]
    assert groups["Games"]["proxies"] == ["PROXY", "DIRECT", *leaves]
    assert groups["SSH"]["proxies"] == ["DIRECT", "PROXY", *leaves]
    assert groups["AdBlock"]["proxies"] == ["REJECT", "DIRECT"]


@pytest.mark.parametrize(
    ("rule_groups", "error"),
    [
        ("not-a-list", "list of mappings"),
        ([{"name": "AI"}], "invalid policy"),
        ([{"name": "AI", "policy": "unknown"}], "invalid policy"),
        ([{"name": "", "policy": "proxy"}], "non-empty name"),
        ([{"name": "PROXY", "policy": "proxy"}], "reserved"),
        ([{"name": "AI", "policy": "proxy", "extra": 1}], "invalid rule group"),
        ([{"name": "AI", "policy": "proxy"}, {"name": "AI", "policy": "direct_proxy"}], "duplicate"),
    ],
)
def test_invalid_rule_groups(rule_groups: Any, error: str) -> None:
    with pytest.raises(AnsibleFilterError, match=error):
        mihomo_proxy_profile({"airport": AIRPORT}, [], REGIONS, rule_groups=rule_groups)


@pytest.mark.parametrize("kind", ["http", "file"])
@pytest.mark.parametrize(
    "rename",
    [
        {"additional-prefix": "JP-"},
        {"additional-suffix": "-JP"},
        {"proxy-name": [{"pattern": "^US-", "target": "JP-"}]},
    ],
)
def test_dynamic_providers_reject_renames_with_region_dialers(kind: str, rename: dict) -> None:
    homes = {
        "type": kind,
        "dialer_by_region": {"us": "US - AUTO"},
        "override": rename,
    }
    if kind == "http":
        homes.update({"url": "https://homes.example/sub"})
    else:
        homes.update({"path": "./providers/homes.yaml"})
    with pytest.raises(AnsibleFilterError, match="cannot be combined"):
        mihomo_proxy_profile(
            {"airport": AIRPORT, "homes": homes},
            [{"name": "homes", "regions": ["us"]}],
            REGIONS,
        )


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
    for label in ("PROXY", "DIRECT", "REJECT", "CustomRule"):
        with pytest.raises(AnsibleFilterError, match="reserved"):
            mihomo_proxy_profile(
                {"airport": AIRPORT},
                [],
                {"us": {"label": label, "regex": "US"}},
                rule_groups=[{"name": "CustomRule", "policy": "proxy"}],
            )
    for name in ("AI", "CustomRule", "DIRECT", "REJECT", "default"):
        with pytest.raises(AnsibleFilterError, match="reserved"):
            mihomo_proxy_profile(
                {name: AIRPORT},
                [],
                REGIONS,
                rule_groups=[{"name": "AI", "policy": "strict_proxy"}, {"name": "CustomRule", "policy": "proxy"}],
            )


def test_regions_must_be_a_mapping() -> None:
    invalid_regions: Any = []
    with pytest.raises(AnsibleFilterError, match="regions"):
        mihomo_proxy_profile({"airport": AIRPORT}, [], invalid_regions)


@pytest.mark.parametrize(
    ("tiers", "error"),
    [
        ([{"name": "p"}], "explicit regions"),
        ([{"name": "a", "providers": ["p"], "regions": ["us"]}, {"name": "b", "providers": ["p"]}], "exclusively"),
        ([{"name": "p", "regions": ["xx"]}], "unknown region"),
        ([{"name": "p", "regions": ["us"], "catch_all": "yes"}], "catch_all"),
        ([{"name": "p", "types": ["relay"]}], "types"),
    ],
)
def test_invalid_tiers(tiers: list, error: str) -> None:
    with pytest.raises(AnsibleFilterError, match=error):
        mihomo_proxy_profile({"p": AIRPORT}, tiers, REGIONS)


@pytest.mark.parametrize("use_override", [False, True])
@pytest.mark.parametrize(("target", "message"), [("AI", "unsafe"), ("US - AUTO", "recursive")])
def test_unsafe_dialers(target: str, message: str, use_override: bool) -> None:
    dialer = {"dialer-proxy": target}
    options = {"override": dialer} if use_override else dialer
    with pytest.raises(AnsibleFilterError, match=message):
        mihomo_proxy_profile({"p": {**AIRPORT, **options}}, [], REGIONS, rule_groups=RULE_GROUPS)


def test_provider_wide_dialer_for_inline_landings() -> None:
    homes = {"type": "inline", "dialer-proxy": "US", "payload": [{"name": "US-home", "type": "socks5"}]}
    sources = {"airport": AIRPORT, "homes": homes}
    profile = mihomo_proxy_profile(sources, [{"name": "homes"}], REGIONS)
    assert profile["proxy-providers"]["homes"]["override"]["dialer-proxy"] == "US"
    assert "dialer-proxy" not in profile["proxy-providers"]["homes"]

    for conflict in (
        {"override": {"dialer-proxy": "JP"}},
        {"dialer_by_region": {"us": "US"}},
        {"chain_variants": {"protocols": ["ss"]}},
        {"payload": [{"name": "US-home", "type": "socks5", "dialer-proxy": "JP"}]},
    ):
        with pytest.raises(AnsibleFilterError, match="conflict|override"):
            mihomo_proxy_profile({**sources, "homes": {**homes, **conflict}}, [{"name": "homes"}], REGIONS)


@pytest.mark.parametrize("rename", [{"additional-prefix": "JP-"}, {"additional-suffix": "-JP"}])
def test_inline_regions_and_dialers_use_display_names(rename: dict) -> None:
    homes = {
        "type": "inline",
        "payload": [{"name": "edge", "type": "socks5"}],
        "override": rename,
        "dialer_by_region": {"jp": "JP"},
    }
    profile = mihomo_proxy_profile({"airport": AIRPORT, "homes": homes}, [{"name": "homes"}], REGIONS)
    assert profile["proxy-providers"]["homes"]["payload"][0]["dialer-proxy"] == "JP"
    assert "JP - homes" in [group["name"] for group in profile["proxy-groups"]]


def test_native_name_replacement_allows_explicit_regions_and_dialers() -> None:
    homes = {
        "type": "inline",
        "payload": [{"name": "US-edge", "type": "socks5", "dialer-proxy": "JP"}],
        "override": {"proxy-name": [{"pattern": "^US-", "target": "JP-"}]},
    }
    sources = {"airport": AIRPORT, "homes": homes}
    with pytest.raises(AnsibleFilterError, match="explicit tier regions"):
        mihomo_proxy_profile(sources, [{"name": "homes"}], REGIONS)
    profile = mihomo_proxy_profile(sources, [{"name": "homes", "regions": ["jp"]}], REGIONS)
    assert "JP - homes" in [group["name"] for group in profile["proxy-groups"]]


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
