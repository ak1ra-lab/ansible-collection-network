# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for plugins/filter/mihomo_providers.py.

Coverage follows the mihomo-setup incident and provider contracts:

* the proxy-provider normalization (derived cache paths, reserved
  `selfhost` name, optional self-hosted file provider injection),
* the static node naming contract (optional selfhost tag, unique names, and
  the optional region-regex check), so nodes that would silently vanish
  from a caller's region groups fail the play.
"""

from __future__ import annotations

from typing import Any

import pytest
from ansible.errors import AnsibleFilterError
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_providers import (
    FilterModule,
    mihomo_proxy_providers,
    mihomo_selfhost_proxies,
)


def test_registered_filters() -> None:
    assert set(FilterModule().filters()) == {
        "mihomo_proxy_providers",
        "mihomo_selfhost_proxies",
    }


PATTERN = "selfhost|自建"
UUID_A = "11111111-1111-1111-1111-111111111111"
REGIONS = [
    {"emoji": "🇺🇸", "label": "美国节点", "regex": "(?i:\\bUS[A]?\\d*\\b|美国)"},
    {"emoji": "🚀", "label": "所有节点", "regex": ".+", "catch_all": True},
]

# ── proxy providers ──────────────────────────────────────────────────────────


def test_proxy_providers_derive_path_and_inject_selfhost() -> None:
    result = mihomo_proxy_providers(
        {
            "providers": {
                "airport-a": {
                    "type": "http",
                    "url": "https://sub.example/x",
                    "proxy": "DIRECT",
                },
                "airport-b": {
                    "type": "http",
                    "url": "https://sub.example/y",
                    "path": "./custom.yaml",
                },
            }
        }
    )
    assert list(result) == ["airport-a", "airport-b", "selfhost"]
    assert result["airport-a"]["path"] == "./providers/airport-a.yaml"
    assert result["airport-b"]["path"] == "./custom.yaml"
    assert result["selfhost"] == {"type": "file", "path": "./providers/selfhost.yaml"}


def test_proxy_providers_reserved_name_fails() -> None:
    with pytest.raises(AnsibleFilterError, match="reserved"):
        mihomo_proxy_providers({"providers": {"selfhost": {"type": "http", "url": "x"}}})
    with pytest.raises(AnsibleFilterError, match="reserved"):
        mihomo_proxy_providers({"providers": {"default": {"type": "http", "url": "x"}}})
    with pytest.raises(AnsibleFilterError, match="reserved"):
        mihomo_proxy_providers({"providers": {}, "selfhost_provider": "default"})


def test_proxy_providers_can_omit_selfhost() -> None:
    result = mihomo_proxy_providers(
        {
            "providers": {"airport-a": {"type": "http", "url": "https://sub.example/x"}},
            "include_selfhost": False,
        }
    )
    assert list(result) == ["airport-a"]


def test_proxy_providers_coerces_string_include_selfhost_and_null_options() -> None:
    result = mihomo_proxy_providers(
        {
            "providers": {"airport-a": {"type": "http", "url": "https://sub.example/x"}},
            "provider_root": None,
            "selfhost_provider": None,
            "include_selfhost": "false",
        }
    )
    assert list(result) == ["airport-a"]
    assert result["airport-a"]["path"] == "./providers/airport-a.yaml"


def test_proxy_providers_rejects_empty_selfhost_provider() -> None:
    with pytest.raises(AnsibleFilterError, match="selfhost_provider"):
        mihomo_proxy_providers({"providers": {}, "selfhost_provider": "   "})


def test_proxy_providers_must_be_mappings() -> None:
    with pytest.raises(AnsibleFilterError, match="must be a mapping"):
        mihomo_proxy_providers({"providers": {"airport-a": "https://sub.example/x"}})


# ── self-hosted naming contract ──────────────────────────────────────────────


def validate(nodes: list[dict[str, Any]], **overrides: Any) -> dict[str, Any]:
    return mihomo_selfhost_proxies({"proxies": nodes, "selfhost_pattern": PATTERN, "regions": REGIONS, **overrides})


def test_selfhost_nodes_accept_the_naming_contract() -> None:
    nodes = [
        {"name": "selfhost-US-node01-ss", "type": "ss"},
        {"name": "自建-US-hk01-trojan", "type": "trojan"},
    ]
    assert validate(nodes) == {"proxies": nodes}


def test_selfhost_node_without_tag_fails() -> None:
    with pytest.raises(AnsibleFilterError, match="self-hosted tag"):
        validate([{"name": "node01-ss"}])


def test_selfhost_node_without_region_fails() -> None:
    # The catch_all region matches every node by construction; the check must
    # skip it, otherwise this node would pass silently.
    with pytest.raises(AnsibleFilterError, match="matches no region regex"):
        validate([{"name": "selfhost-node01-ss"}])


def test_selfhost_region_check_is_optional() -> None:
    # The client role passes no region table (the region regexes live in the
    # profile template), so the contract must hold with the tag alone.
    nodes = [{"name": "selfhost-node01-ss", "type": "ss"}]
    assert mihomo_selfhost_proxies({"proxies": nodes, "selfhost_pattern": PATTERN}) == {"proxies": nodes}


def test_selfhost_duplicate_name_fails() -> None:
    node = {"name": "selfhost-US-node01-ss", "type": "ss"}
    with pytest.raises(AnsibleFilterError, match="duplicates"):
        validate([node, node])


def test_selfhost_node_without_name_fails() -> None:
    with pytest.raises(AnsibleFilterError, match="non-empty 'name'"):
        validate([{"type": "ss"}])
    with pytest.raises(AnsibleFilterError, match="non-empty 'name'"):
        validate([{"name": "   ", "type": "ss"}])


def test_selfhost_node_name_whitespace_is_normalized() -> None:
    result = validate([{"name": " selfhost-US-node01-ss ", "type": "ss"}])
    assert result == {"proxies": [{"name": "selfhost-US-node01-ss", "type": "ss"}]}
    with pytest.raises(AnsibleFilterError, match="duplicates"):
        validate(
            [
                {"name": "selfhost-US-node01-ss", "type": "ss"},
                {"name": " selfhost-US-node01-ss ", "type": "ss"},
            ]
        )


def test_selfhost_region_catch_all_accepts_string_boolean() -> None:
    regions = [{"emoji": "🚀", "label": "所有节点", "regex": ".+", "catch_all": "false"}]
    nodes = [{"name": "selfhost-node01-ss", "type": "ss"}]
    assert mihomo_selfhost_proxies({"proxies": nodes, "selfhost_pattern": PATTERN, "regions": regions}) == {
        "proxies": nodes
    }


def test_selfhost_nodes_may_be_empty() -> None:
    assert validate([]) == {"proxies": []}


# ── chain expansion ──────────────────────────────────────────────────────────


def chain_config(**overrides: Any) -> dict[str, Any]:
    config: dict[str, Any] = {
        "enabled": True,
        "protocols": ["ss", "http", "socks5"],
        "suffix": "-chain",
        "dialers": {"US": "🇺🇸 美国节点 - AUTO"},
        "default_dialer": "🚀 所有节点 - AUTO",
        "udp": False,
    }
    config.update(overrides)
    return config


def test_chain_clones_configured_protocols_and_preserves_direct_nodes() -> None:
    nodes = [
        {"name": "selfhost-US-node01-ss", "type": "ss", "udp": True, "password": "ss-pw"},
        {"name": "selfhost-US-node01-vmess", "type": "vmess", "udp": True, "uuid": UUID_A},
    ]
    # VMess is not implemented by mihomo_server; an external VMess node can
    # still opt in by adding it to chain.protocols.
    result = validate(nodes, chain=chain_config(protocols=["ss", "vmess"]))["proxies"]
    assert [node["name"] for node in result] == [
        "selfhost-US-node01-ss",
        "selfhost-US-node01-ss-chain",
        "selfhost-US-node01-vmess",
        "selfhost-US-node01-vmess-chain",
    ]
    direct_ss, chain_ss, direct_vmess, chain_vmess = result
    assert direct_ss["udp"] is True
    assert "dialer-proxy" not in direct_ss
    assert chain_ss["udp"] is False
    assert chain_ss["dialer-proxy"] == "🇺🇸 美国节点 - AUTO"
    assert direct_vmess["udp"] is True
    assert "dialer-proxy" not in direct_vmess
    assert chain_vmess["udp"] is False
    assert chain_vmess["dialer-proxy"] == "🇺🇸 美国节点 - AUTO"


def test_chain_skips_non_chainable_types() -> None:
    nodes = [
        {"name": "selfhost-US-node01-anytls", "type": "anytls"},
        {"name": "selfhost-US-node01-trojan", "type": "trojan"},
    ]
    result = validate(nodes, chain=chain_config())["proxies"]
    assert result == nodes


def test_chain_listed_http_is_chain_only() -> None:
    node = {
        "name": "selfhost-US-node01-http",
        "type": "http",
        "username": "alice",
        "password": "http-pw",
    }
    result = validate([node], chain=chain_config())["proxies"]
    assert len(result) == 1
    assert result[0]["name"] == "selfhost-US-node01-http"
    assert result[0]["dialer-proxy"] == "🇺🇸 美国节点 - AUTO"
    assert "udp" not in result[0]


def test_chain_http_ignores_the_unified_udp_switch() -> None:
    node = {"name": "selfhost-US-node01-http", "type": "http"}
    result = validate([node], chain=chain_config(udp=True))["proxies"]
    assert "udp" not in result[0]


def test_chain_listed_http_fails_without_a_dialer() -> None:
    node = {"name": "selfhost-US-node01-http", "type": "http"}
    with pytest.raises(AnsibleFilterError, match="requires a\\s+dialer-proxy"):
        validate([node])


def test_chain_default_protocols_leave_ss_direct() -> None:
    # The filter mirrors the role default: HTTP/SOCKS5 are chain-only, and no
    # other protocol is cloned until the user adds it to chain.protocols.
    nodes: list[dict[str, Any]] = [
        {"name": "selfhost-US-node01-ss", "type": "ss", "udp": True},
        {"name": "selfhost-US-node01-http", "type": "http"},
    ]
    result = validate(nodes, chain={"dialers": {"US": "🇺🇸 美国节点 - AUTO"}})["proxies"]
    assert [node["name"] for node in result] == [
        "selfhost-US-node01-ss",
        "selfhost-US-node01-http",
    ]
    assert "dialer-proxy" not in result[0]
    assert result[1]["dialer-proxy"] == "🇺🇸 美国节点 - AUTO"


def test_chain_removed_protocol_is_not_enforced() -> None:
    # The list is authoritative: removing HTTP opts out of the chain-only
    # guard for that node type.
    node = {"name": "selfhost-US-node01-http", "type": "http"}
    assert validate([node], chain=chain_config(protocols=["ss"]))["proxies"] == [node]


def test_chain_socks5_follows_the_unified_udp_switch() -> None:
    node = {"name": "selfhost-US-node01-socks5", "type": "socks5", "udp": True}
    result = validate([node], chain=chain_config(udp=True))["proxies"]
    assert len(result) == 1
    assert result[0]["udp"] is True
    assert result[0]["dialer-proxy"] == "🇺🇸 美国节点 - AUTO"


def test_chain_socks5_defaults_tcp_only() -> None:
    node = {"name": "selfhost-US-node01-socks5", "type": "socks5", "udp": True}
    result = validate([node], chain=chain_config())["proxies"]
    assert result[0]["udp"] is False


def test_chain_manual_dialer_wins_and_is_not_cloned() -> None:
    node = {
        "name": "selfhost-US-node01-ss",
        "type": "ss",
        "dialer-proxy": "✈️ 固定前置",
    }
    result = validate([node], chain=chain_config())["proxies"]
    assert result == [node]


def test_chain_rejects_a_selfhost_dialer() -> None:
    with pytest.raises(AnsibleFilterError, match="self-hosted group"):
        validate(
            [{"name": "selfhost-US-node01-ss", "type": "ss"}],
            chain=chain_config(dialers={"US": "🇺🇸 美国节点 - 自建"}),
        )


def test_chain_rejects_direct_on_a_chain_only_landing() -> None:
    node = {
        "name": "selfhost-US-node01-http",
        "type": "http",
        "dialer-proxy": "DIRECT",
    }
    with pytest.raises(AnsibleFilterError, match="must be chained"):
        validate([node], chain=chain_config())


def test_chain_clone_name_collision_fails() -> None:
    nodes = [
        {"name": "selfhost-US-node01-ss", "type": "ss"},
        {
            "name": "selfhost-US-node01-ss-chain",
            "type": "ss",
            "dialer-proxy": "✈️ 固定前置",
        },
    ]
    with pytest.raises(AnsibleFilterError, match="collides"):
        validate(nodes, chain=chain_config())


@pytest.mark.parametrize("value", ["chain", "-chain chain", "-"])
def test_chain_suffix_validation_values(value: str) -> None:
    # The suffix must be at least a hyphen plus one character: `-` alone would
    # produce a noisy `<name>-` node and is rejected by the filter.
    with pytest.raises(AnsibleFilterError, match="chain.suffix"):
        validate(
            [{"name": "selfhost-US-node01-ss", "type": "ss"}],
            chain=chain_config(suffix=value),
        )


def test_chain_default_dialer_falls_back_for_unknown_regions() -> None:
    nodes = [{"name": "selfhost-US-node01-ss", "type": "ss"}]
    result = validate(nodes, chain=chain_config(dialers={"JP": "🇯🇵 日本节点 - AUTO"}))["proxies"]
    assert result[1]["dialer-proxy"] == "🚀 所有节点 - AUTO"


def test_chain_udp_can_be_enabled_explicitly() -> None:
    nodes = [{"name": "selfhost-US-node01-ss", "type": "ss", "udp": True}]
    result = validate(nodes, chain=chain_config(udp=True))["proxies"]
    assert result[1]["udp"] is True


def test_chain_disabled_leaves_chainable_nodes_unchanged() -> None:
    nodes = [{"name": "selfhost-US-node01-ss", "type": "ss", "udp": True}]
    result = validate(nodes, chain=chain_config(enabled=False))["proxies"]
    assert result == nodes
