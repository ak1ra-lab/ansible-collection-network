# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the mihomo_client profile templates.

The profiles are hand-maintained templates under
roles/mihomo_client/templates/etc/mihomo: the default plain profile
(config.yaml.j2, two tiers, self-hosted nodes merged) and the selfhost-tier
profile (config.selfhost.yaml.j2, three tiers for chain-proxy deployments).
These tests render both with the shipped defaults (and payload fixtures) and
assert the structure an operator observes - the tier topology, the
conditional inline custom rule sets, the rule order, the DNS policy and the
provider injection.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jinja2
import pytest
import yaml
from ansible.plugins.filter.core import combine
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_providers import (
    mihomo_proxy_providers,
    mihomo_selfhost_proxies,
)
from ansible_collections.ak1ra_lab.network.plugins.filter.pretty_yaml import (
    to_pretty_yaml,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_DIR = REPO_ROOT / "roles" / "mihomo_client" / "templates" / "etc" / "mihomo"
TEMPLATE_PATHS = {
    "plain": TEMPLATE_DIR / "config.yaml.j2",
    "selfhost": TEMPLATE_DIR / "config.selfhost.yaml.j2",
}


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "no", "off", "0")
    return bool(value)


def _to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_profile(variables: dict[str, Any], template: str = "plain") -> dict[str, Any]:
    """Render a shipped profile template and parse it as YAML."""
    text = TEMPLATE_PATHS[template].read_text(encoding="utf-8")
    options: dict[str, bool] = {}
    if text.startswith("#jinja2:"):
        header, text = text.split("\n", 1)
        for part in header.removeprefix("#jinja2:").split(","):
            key, _separator, value = part.partition(":")
            options[key.strip()] = value.strip().lower() == "true"
    environment = jinja2.Environment(
        undefined=jinja2.StrictUndefined,
        trim_blocks=options.get("trim_blocks", False),
        lstrip_blocks=options.get("lstrip_blocks", False),
    )
    environment.filters.update(
        {
            "ansible.builtin.bool": _bool,
            "ansible.builtin.combine": combine,
            "ansible.builtin.to_json": _to_json,
            "ak1ra_lab.network.to_pretty_yaml": to_pretty_yaml,
            "ak1ra_lab.network.mihomo_proxy_providers": mihomo_proxy_providers,
        }
    )
    rendered = environment.from_string(text).render(**variables)
    return yaml.safe_load(rendered)


def profile_vars(defaults: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    variables = {key: value for key, value in defaults.items() if key.startswith("mihomo_client_")}
    variables["mihomo_client_proxy_providers"] = {
        "airport-a": {"type": "http", "url": "https://sub.example/x", "proxy": "DIRECT"}
    }
    variables.update(overrides)
    return variables


# ── topology, providers, rules ───────────────────────────────────────────────


def assert_top_level_groups(groups: list[dict[str, Any]]) -> None:
    """Assert the shared top-level selector contract."""
    assert [group["name"] for group in groups[1:7]] == [
        "FINAL",
        "AI",
        "Steam",
        "Telegram",
        "Entertainment",
        "SSH",
    ]
    assert groups[1]["proxies"][:2] == ["PROXY", "DIRECT"]
    # FINAL and the four application groups list the same members.
    assert all(groups[index]["proxies"] == groups[1]["proxies"] for index in range(2, 6))
    assert groups[6]["name"] == "SSH"
    assert groups[6]["proxies"][:2] == ["DIRECT", "PROXY"]
    assert "TELEGRAM" not in [group["name"] for group in groups]


def assert_common_sections(profile: dict[str, Any]) -> None:
    """Assert the provider, rule-provider, DNS and rule contract."""
    proxy_providers = profile["proxy-providers"]
    assert list(proxy_providers) == ["airport-a", "selfhost"]
    assert proxy_providers["airport-a"]["path"] == "./providers/airport-a.yaml"
    assert proxy_providers["selfhost"]["type"] == "file"
    assert proxy_providers["selfhost"]["path"] == "./providers/selfhost.yaml"
    for provider in proxy_providers.values():
        assert provider["health-check"] == {
            "enable": True,
            "url": "https://www.gstatic.com/generate_204",
            "interval": 60,
            "timeout": 3000,
            "lazy": False,
        }

    automatic_groups = [group for group in profile["proxy-groups"] if group["type"] == "url-test"]
    assert len(automatic_groups) == 6
    for group in automatic_groups:
        assert group["url"] == "https://www.gstatic.com/generate_204"
        assert group["interval"] == 60
        assert group["timeout"] == 3000
        assert group["max-failed-times"] == 3
        assert group["lazy"] is False
        assert group["tolerance"] == 50

    providers = profile["rule-providers"]
    assert len(providers) == 13
    assert not [name for name in providers if name.startswith("custom-")]
    assert providers["geosite-steam@cn"]["path-in-bundle"] == "geo/geosite/steam@cn.mrs"

    assert list(profile["dns"]["nameserver-policy"]) == [
        "rule-set:geosite-private",
        "rule-set:geosite-cn",
        "rule-set:geosite-steam@cn",
    ]
    rules = profile["rules"]
    assert profile["tun"]["strict-route"] is True
    assert rules[-1] == "MATCH,FINAL"
    assert "DST-PORT,22,SSH" in rules
    assert rules.index("DST-PORT,22,SSH") < rules.index("RULE-SET,geosite-cn,DIRECT")
    assert "RULE-SET,geosite-steam@cn,DIRECT" in rules
    assert "RULE-SET,geosite-telegram,Telegram" in rules
    assert not [rule for rule in rules if rule.startswith("RULE-SET,custom-")]


def test_plain_profile_structure(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(profile_vars(mihomo_client_defaults), template="plain")

    groups = profile["proxy-groups"]
    assert len(groups) == 19
    assert groups[0]["name"] == "PROXY"
    assert groups[0]["default-selected"] == "🚀 所有节点"
    assert groups[0]["proxies"][0] == "🇸🇬 新加坡节点 - AUTO"
    assert groups[0]["proxies"][-1] == "DIRECT"
    assert_top_level_groups(groups)
    # The plain profile has no separate self-hosted tier and does not filter
    # self-hosted nodes out of the normal region groups.
    assert not [group for group in groups if group["name"].endswith(" - 自建")]
    assert all("exclude-filter" not in group for group in groups)
    assert_common_sections(profile)


def test_selfhost_profile_structure(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(profile_vars(mihomo_client_defaults), template="selfhost")

    groups = profile["proxy-groups"]
    assert len(groups) == 23
    assert groups[0]["name"] == "PROXY"
    assert groups[0]["default-selected"] == "🚀 所有节点"
    assert groups[0]["proxies"][0] == "🇸🇬 新加坡节点 - 自建"
    assert groups[0]["proxies"][-1] == "DIRECT"
    assert_top_level_groups(groups)
    # The selfhost tier is limited to US/SG/JP plus the catch-all; HK/TW
    # self-hosted nodes are intentionally left to the catch-all.
    assert {group["name"] for group in groups if group["name"].endswith(" - 自建")} == {
        "🇸🇬 新加坡节点 - 自建",
        "🇯🇵 日本节点 - 自建",
        "🇺🇸 美国节点 - 自建",
        "🚀 所有节点 - 自建",
    }
    assert sum("exclude-filter" in group for group in groups) == 11
    assert_common_sections(profile)


@pytest.mark.parametrize("template", ["plain", "selfhost"])
def test_provider_health_check_settings_override_defaults(
    mihomo_client_defaults: dict[str, Any], template: str
) -> None:
    variables = profile_vars(mihomo_client_defaults)
    airport = variables["mihomo_client_proxy_providers"]["airport-a"]
    airport["interval"] = 3600
    airport["health-check"] = {"enable": False, "interval": 120, "lazy": True}

    provider = render_profile(variables, template)["proxy-providers"]["airport-a"]

    assert provider["interval"] == 3600
    assert provider["health-check"] == {
        "enable": False,
        "url": "https://www.gstatic.com/generate_204",
        "interval": 120,
        "timeout": 3000,
        "lazy": True,
    }


def test_profiles_share_static_sections(mihomo_client_defaults: dict[str, Any]) -> None:
    variables = profile_vars(mihomo_client_defaults)
    plain = render_profile(variables, template="plain")
    selfhost = render_profile(variables, template="selfhost")
    for key in (
        "mode",
        "log-level",
        "mixed-port",
        "allow-lan",
        "bind-address",
        "tun",
        "ipv6",
        "external-controller",
        "profile",
        "dns",
        "sniffer",
        "proxy-providers",
        "rule-providers",
        "rules",
    ):
        assert plain[key] == selfhost[key]


def test_default_template_selection(mihomo_client_defaults: dict[str, Any]) -> None:
    expression = mihomo_client_defaults["mihomo_client_config_template"]
    environment = jinja2.Environment(undefined=jinja2.StrictUndefined)
    environment.filters["ansible.builtin.bool"] = _bool
    template = environment.from_string(expression)

    assert template.render(mihomo_client_selfhost_tier=False).strip() == "etc/mihomo/config.yaml.j2"
    assert template.render(mihomo_client_selfhost_tier=True).strip() == "etc/mihomo/config.selfhost.yaml.j2"


def test_default_chain_protocols_are_chain_only_listeners(
    mihomo_client_defaults: dict[str, Any],
) -> None:
    # No protocol is cloned by default.  The default list only protects the
    # generic HTTP/SOCKS5 listener; users opt in to ss or any other landing.
    assert mihomo_client_defaults["mihomo_client_selfhost_chain_protocols"] == ["http", "socks5"]


def test_rendered_profile_values(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(
        profile_vars(mihomo_client_defaults, mihomo_client_mixed_port=7892, mihomo_client_api_secret="s3cret")
    )
    assert profile["mixed-port"] == 7892
    assert profile["secret"] == "s3cret"


@pytest.mark.parametrize("template", ["plain", "selfhost"])
def test_rule_providers_use_urls_when_base_url_is_set(mihomo_client_defaults: dict[str, Any], template: str) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_rule_provider_base_url="https://rules.example/base/",
        ),
        template=template,
    )

    providers = profile["rule-providers"]
    assert len(providers) == 13
    assert all(provider["type"] == "http" for provider in providers.values())
    private = providers["geosite-private"]
    assert private["url"] == "https://rules.example/base/geo/geosite/private.mrs"
    assert private["path"] == "./rules/geo/geosite/private.mrs"
    assert private["proxy"] == "DIRECT"
    assert "path-in-bundle" not in private


@pytest.mark.parametrize("template", ["plain", "selfhost"])
def test_subscription_render_inlines_selfhost_and_omits_api(
    mihomo_client_defaults: dict[str, Any], template: str
) -> None:
    nodes = [
        {
            "name": "selfhost-US-test-ss",
            "type": "ss",
            "server": "192.0.2.10",
            "port": 8388,
            "cipher": "aes-128-gcm",
            "password": "test",
        }
    ]
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_rule_provider_base_url="https://rules.example",
            _mihomo_client_subscription_render=True,
            _mihomo_client_selfhost_nodes=nodes,
        ),
        template=template,
    )

    assert "selfhost" not in profile["proxy-providers"]
    assert profile["proxies"] == nodes
    assert "external-controller" not in profile
    assert "external-ui" not in profile
    assert "secret" not in profile
    assert profile["rule-providers"]["geosite-private"]["type"] == "http"


# ── conditional custom rule sets ─────────────────────────────────────────────


def test_subscription_render_keeps_chain_variants(
    mihomo_client_defaults: dict[str, Any],
) -> None:
    nodes = [
        {
            "name": "selfhost-US-test-ss",
            "type": "ss",
            "server": "192.0.2.10",
            "port": 8388,
            "cipher": "aes-128-gcm",
            "password": "test",
            "udp": True,
        },
        {
            "name": "selfhost-US-test-ss-chain",
            "type": "ss",
            "server": "192.0.2.10",
            "port": 8388,
            "cipher": "aes-128-gcm",
            "password": "test",
            "udp": False,
            "dialer-proxy": "🇺🇸 美国节点 - AUTO",
        },
    ]
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_rule_provider_base_url="https://rules.example",
            _mihomo_client_subscription_render=True,
            _mihomo_client_selfhost_nodes=nodes,
        ),
        template="selfhost",
    )

    assert profile["proxies"] == nodes
    chain = next(node for node in profile["proxies"] if node["name"].endswith("-chain"))
    assert chain["dialer-proxy"] == "🇺🇸 美国节点 - AUTO"
    assert chain["udp"] is False


def test_selfhost_provider_template_forces_chain_only_listings() -> None:
    template_path = TEMPLATE_DIR / "providers" / "selfhost.yaml.j2"
    environment = jinja2.Environment(
        undefined=jinja2.StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters.update(
        {
            "ak1ra_lab.network.mihomo_selfhost_proxies": mihomo_selfhost_proxies,
            "ak1ra_lab.network.to_pretty_yaml": to_pretty_yaml,
        }
    )
    nodes = [
        {
            "name": "selfhost-US-test-ss",
            "type": "ss",
            "server": "192.0.2.10",
            "port": 8388,
            "cipher": "aes-128-gcm",
            "password": "test",
            "udp": True,
        },
        {
            "name": "selfhost-US-test-http",
            "type": "http",
            "server": "192.0.2.10",
            "port": 9448,
            "username": "alice",
            "password": "http-test",
        },
    ]
    rendered = yaml.safe_load(
        environment.from_string(template_path.read_text(encoding="utf-8")).render(
            _mihomo_client_selfhost_nodes=nodes,
            _mihomo_client_selfhost_pattern="selfhost|自建",
            mihomo_client_selfhost_chain_protocols=["http", "socks5"],
            mihomo_client_selfhost_chain_suffix="-chain",
            mihomo_client_selfhost_chain_dialers={"US": "🇺🇸 美国节点 - AUTO"},
            mihomo_client_selfhost_chain_default_dialer="🚀 所有节点 - AUTO",
            mihomo_client_selfhost_chain_udp=False,
        )
    )

    assert [node["name"] for node in rendered["proxies"]] == [
        "selfhost-US-test-ss",
        "selfhost-US-test-http",
    ]
    assert "dialer-proxy" not in rendered["proxies"][0]
    assert rendered["proxies"][1]["dialer-proxy"] == "🇺🇸 美国节点 - AUTO"


def test_custom_rule_sets_render_when_payloads_are_set(
    mihomo_client_defaults: dict[str, Any],
) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_custom_rejected_rule_set_payload=["ads.example"],
            mihomo_client_custom_direct_rule_set_payload=["direct.example"],
            mihomo_client_custom_proxied_rule_set_ip_payload=["1.2.3.0/24"],
        )
    )

    providers = profile["rule-providers"]
    assert providers["custom-rejected-rule-set"]["payload"] == ["ads.example"]
    assert providers["custom-rejected-rule-set"]["behavior"] == "domain"
    assert providers["custom-proxied-rule-set-ip"]["payload"] == ["1.2.3.0/24"]
    assert providers["custom-proxied-rule-set-ip"]["behavior"] == "ipcidr"
    # Sets without a payload stay out of the profile entirely.
    assert "custom-rejected-rule-set-ip" not in providers
    assert "custom-direct-rule-set-ip" not in providers
    assert "custom-internal-rule-set" not in providers
    assert len(providers) == 16

    rules = profile["rules"]
    assert rules[:3] == [
        "RULE-SET,custom-rejected-rule-set,REJECT",
        "RULE-SET,custom-direct-rule-set,DIRECT",
        "RULE-SET,custom-proxied-rule-set-ip,PROXY",
    ]
    # Force-direct domains resolve through the domestic DoH pair as well.
    assert "rule-set:custom-direct-rule-set" in profile["dns"]["nameserver-policy"]


def test_internal_rule_set_pairs_with_its_nameservers(
    mihomo_client_defaults: dict[str, Any],
) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_custom_internal_rule_set_payload=["corp.internal"],
            mihomo_client_custom_internal_nameservers=["192.168.1.1"],
        )
    )

    assert profile["rule-providers"]["custom-internal-rule-set"]["payload"] == ["corp.internal"]
    assert "RULE-SET,custom-internal-rule-set,DIRECT" in profile["rules"]
    policy = profile["dns"]["nameserver-policy"]
    assert next(iter(policy)) == "rule-set:custom-internal-rule-set"
    assert policy["rule-set:custom-internal-rule-set"] == ["192.168.1.1"]


def test_internal_rule_set_without_nameservers_gets_no_policy_entry(
    mihomo_client_defaults: dict[str, Any],
) -> None:
    # The role validation fails this combination; the template itself must at
    # least not render an empty (invalid) nameserver-policy entry.
    profile = render_profile(
        profile_vars(mihomo_client_defaults, mihomo_client_custom_internal_rule_set_payload=["corp.internal"])
    )
    assert "RULE-SET,custom-internal-rule-set,DIRECT" in profile["rules"]
    assert "rule-set:custom-internal-rule-set" not in profile["dns"]["nameserver-policy"]
