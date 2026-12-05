# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Render the shipped client profile and inspect its native Mihomo sections."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jinja2
import yaml
from ansible.plugins.filter.core import combine
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_proxy_profile import mihomo_proxy_profile
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_rule_extensions import mihomo_rule_extensions
from ansible_collections.ak1ra_lab.network.plugins.filter.pretty_yaml import (
    to_pretty_yaml,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_DIR = REPO_ROOT / "roles" / "mihomo_client" / "templates" / "etc" / "mihomo"
ROLE_VARS = yaml.safe_load((REPO_ROOT / "roles/mihomo_client/vars/main.yml").read_text())
REGIONS = ROLE_VARS["_mihomo_client_regions"]
RULE_GROUPS = ROLE_VARS["_mihomo_client_rule_groups"]
BUILTIN_RULE_PROVIDERS = ROLE_VARS["_mihomo_client_builtin_rule_providers"]


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "no", "off", "0")
    return bool(value)


def _to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_profile(variables: dict[str, Any]) -> dict[str, Any]:
    """Render a shipped profile template and parse it as YAML."""
    text = (TEMPLATE_DIR / "config.yaml.j2").read_text(encoding="utf-8")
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
        }
    )
    variables["_mihomo_client_builtin_rule_providers"] = BUILTIN_RULE_PROVIDERS
    variables["_mihomo_client_proxy_profile"] = mihomo_proxy_profile(
        variables["mihomo_client_proxy_providers"],
        variables["mihomo_client_extra_tiers"],
        REGIONS,
        rule_groups=RULE_GROUPS + variables["mihomo_client_extra_rule_groups"],
    )
    custom_behaviors = {
        name: behavior
        for name, behavior, var_name in (
            ("custom-internal-rule-set", "domain", "mihomo_client_custom_internal_rule_set_payload"),
            ("custom-rejected-rule-set", "domain", "mihomo_client_custom_rejected_rule_set_payload"),
            ("custom-rejected-rule-set-ip", "ipcidr", "mihomo_client_custom_rejected_rule_set_ip_payload"),
            ("custom-direct-rule-set", "domain", "mihomo_client_custom_direct_rule_set_payload"),
            ("custom-direct-rule-set-ip", "ipcidr", "mihomo_client_custom_direct_rule_set_ip_payload"),
            ("custom-proxied-rule-set", "domain", "mihomo_client_custom_proxied_rule_set_payload"),
            ("custom-proxied-rule-set-ip", "ipcidr", "mihomo_client_custom_proxied_rule_set_ip_payload"),
        )
        if variables[var_name]
    }
    variables["_mihomo_client_rule_extensions"] = mihomo_rule_extensions(
        variables["mihomo_client_extra_rule_providers"],
        variables["mihomo_client_extra_rules"],
        variables["mihomo_client_extra_dns_nameserver_policy"],
        BUILTIN_RULE_PROVIDERS,
        custom_behaviors,
        [group["name"] for group in variables["_mihomo_client_proxy_profile"]["proxy-groups"]],
        variables["mihomo_client_rule_provider_base_url"],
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
    expected = [
        "FINAL",
        "AI",
        "Google",
        "Apple",
        "Microsoft",
        "Dev",
        "Cloud",
        "Games",
        "Telegram",
        "Social",
        "Entertainment",
        "DomesticMedia",
        "Finance",
        "Scholar",
        "Speedtest",
        "SSH",
    ]
    assert [group["name"] for group in groups[1 : 1 + len(expected)]] == expected
    by_name = {group["name"]: group for group in groups}
    assert by_name["FINAL"]["proxies"][:2] == ["PROXY", "DIRECT"]
    assert "PROXY" not in by_name["AI"]["proxies"]
    assert "DIRECT" not in by_name["AI"]["proxies"]
    assert "REJECT" in by_name["AI"]["proxies"]
    for name in ("Dev", "Cloud", "Games", "Scholar"):
        assert by_name[name]["proxies"] == by_name["FINAL"]["proxies"]
    for name in ("Google", "Telegram", "Social", "Entertainment", "Finance"):
        assert by_name[name]["proxies"][0] == "PROXY"
        assert "DIRECT" not in by_name[name]["proxies"]
    for name in ("Apple", "Microsoft", "DomesticMedia", "Speedtest", "SSH"):
        assert by_name[name]["proxies"][:2] == ["DIRECT", "PROXY"]
    assert all(group["empty-fallback"] == "REJECT" for group in groups)
    assert "Steam" not in by_name
    assert "TELEGRAM" not in by_name


def assert_common_sections(profile: dict[str, Any]) -> None:
    """Assert the provider, rule-provider, DNS and rule contract."""
    proxy_providers = profile["proxy-providers"]
    assert list(proxy_providers) == ["airport-a"]
    assert proxy_providers["airport-a"]["path"] == "./providers/airport-a.yaml"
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
    assert len(providers) == 44
    assert not [name for name in providers if name.startswith("custom-")]
    assert providers["geosite-steam@cn"]["path-in-bundle"] == "geo/geosite/steam@cn.mrs"
    assert providers["geosite-apple@cn"]["path-in-bundle"] == "geo/geosite/apple@cn.mrs"
    assert providers["geosite-aws@cn"]["path-in-bundle"] == "geo/geosite/aws@cn.mrs"
    assert providers["geosite-bilibili"]["path-in-bundle"] == "geo/geosite/bilibili.mrs"
    assert providers["geosite-geolocation-!cn"]["path-in-bundle"] == "geo/geosite/geolocation-!cn.mrs"
    assert providers["geoip-google"]["path-in-bundle"] == "geo/geoip/google.mrs"

    policy = profile["dns"]["nameserver-policy"]
    assert list(policy) == [
        "rule-set:geosite-private",
        "rule-set:geosite-apple@cn",
        "rule-set:geosite-microsoft@cn",
        "rule-set:geosite-google@cn",
        "rule-set:geosite-cloudflare@cn",
        "rule-set:geosite-aws@cn",
        "rule-set:geosite-azure@cn",
        "rule-set:geosite-steam@cn",
        "rule-set:geosite-category-games@cn",
        "rule-set:geosite-cn",
    ]
    for key in policy:
        rule_set_name = key.removeprefix("rule-set:")
        assert providers[rule_set_name]["behavior"] == "domain"

    rules = profile["rules"]
    group_names = {group["name"] for group in profile["proxy-groups"]}
    for rule in rules:
        parts = rule.split(",")
        if parts[0] == "RULE-SET":
            assert parts[1] in providers
            target = parts[2]
        else:
            target = parts[-1]
        assert target in group_names | {"DIRECT", "REJECT"}

    assert rules[0] == "RULE-SET,geosite-category-ai-!cn,AI"
    assert rules[-1] == "MATCH,FINAL"
    assert rules.index("RULE-SET,geosite-private,DIRECT") < rules.index("DST-PORT,22,SSH")
    assert rules.index("RULE-SET,geoip-private,DIRECT,no-resolve") < rules.index("DST-PORT,22,SSH")
    assert rules.index("DST-PORT,22,SSH") < rules.index("RULE-SET,geosite-cn,DIRECT")
    assert rules.index("RULE-SET,geosite-speedtest,Speedtest") < rules.index("RULE-SET,geosite-cn,DIRECT")
    assert rules.index("RULE-SET,geosite-bilibili,DomesticMedia") < rules.index("RULE-SET,geosite-cn,DIRECT")
    assert rules.index("RULE-SET,geosite-category-entertainment-cn,DomesticMedia") < rules.index(
        "RULE-SET,geosite-cn,DIRECT"
    )
    assert rules.index("RULE-SET,geosite-apple@cn,DIRECT") < rules.index("RULE-SET,geosite-apple,Apple")
    assert rules.index("RULE-SET,geosite-microsoft@cn,DIRECT") < rules.index("RULE-SET,geosite-microsoft,Microsoft")
    assert rules.index("RULE-SET,geosite-google@cn,DIRECT") < rules.index("RULE-SET,geosite-google,Google")
    assert rules.index("RULE-SET,geosite-cloudflare@cn,DIRECT") < rules.index("RULE-SET,geosite-cloudflare,Cloud")
    assert rules.index("RULE-SET,geosite-aws@cn,DIRECT") < rules.index("RULE-SET,geosite-aws,Cloud")
    assert rules.index("RULE-SET,geosite-azure@cn,DIRECT") < rules.index("RULE-SET,geosite-azure,Cloud")
    assert rules.index("RULE-SET,geosite-azure,Cloud") < rules.index("RULE-SET,geosite-microsoft,Microsoft")
    assert rules.index("RULE-SET,geosite-vercel,Cloud") < rules.index("RULE-SET,geosite-category-dev,Dev")
    assert rules.index("RULE-SET,geosite-steam@cn,DIRECT") < rules.index("RULE-SET,geosite-steam,Games")
    assert rules.index("RULE-SET,geosite-category-games@cn,DIRECT") < rules.index(
        "RULE-SET,geosite-category-games-!cn,Games"
    )
    assert rules.index("RULE-SET,geosite-category-entertainment,Entertainment") < rules.index(
        "RULE-SET,geosite-google,Google"
    )
    assert rules.index("RULE-SET,geosite-category-scholar-!cn,Scholar") < rules.index("RULE-SET,geosite-google,Google")
    assert rules.index("RULE-SET,geosite-github,Dev") < rules.index("RULE-SET,geosite-microsoft,Microsoft")
    assert rules.index("RULE-SET,geosite-geolocation-!cn,PROXY") < rules.index(
        "RULE-SET,geoip-telegram,Telegram,no-resolve"
    )
    assert rules.index("RULE-SET,geoip-telegram,Telegram,no-resolve") < rules.index("RULE-SET,geoip-cn,DIRECT")
    assert rules.index("RULE-SET,geoip-google,Google,no-resolve") < rules.index("RULE-SET,geoip-cn,DIRECT")
    assert rules.index("RULE-SET,geoip-cn,DIRECT") == len(rules) - 2
    assert not [rule for rule in rules if rule.startswith("RULE-SET,custom-")]


def test_plain_profile_structure(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(profile_vars(mihomo_client_defaults))

    groups = profile["proxy-groups"]
    assert len(groups) == 29
    assert groups[0]["name"] == "PROXY"
    assert groups[0]["default-selected"] == "🚀 所有节点"
    assert groups[0]["proxies"][0] == "🇸🇬 新加坡节点 - AUTO"
    assert groups[0]["proxies"][-1] == "DIRECT"
    assert_top_level_groups(groups)
    # The plain profile has no separate self-hosted tier and does not filter
    # self-hosted nodes out of the normal region groups.
    assert not [group for group in groups if group["name"].endswith(" - 自建")]
    assert all("exclude-filter" not in group for group in groups)
    assert profile["tun"]["strict-route"] is True
    assert "tproxy-port" not in profile
    assert "routing-mark" not in profile
    assert_common_sections(profile)


def test_tproxy_inbound_mode_renders_tproxy_port_and_omits_tun(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_inbound_mode="tproxy",
            mihomo_client_tproxy_port=7896,
            mihomo_client_routing_mark=226,
        )
    )

    assert profile["tproxy-port"] == 7896
    assert profile["routing-mark"] == 226
    assert "tun" not in profile
    assert_common_sections(profile)


def test_tproxy_inbound_mode_omits_routing_mark_when_zero(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_inbound_mode="tproxy",
            mihomo_client_routing_mark=0,
        )
    )

    assert profile["tproxy-port"] == 7895
    assert "routing-mark" not in profile
    assert "tun" not in profile


def test_subscription_keeps_tun_when_host_uses_tproxy(mihomo_client_defaults: dict[str, Any]) -> None:
    variables = profile_vars(mihomo_client_defaults, mihomo_client_inbound_mode="tproxy")
    host = render_profile(variables)
    subscription = render_profile({**variables, "_mihomo_client_subscription_render": True})

    assert host["tproxy-port"] == 7895
    assert "tun" not in host
    assert subscription["tun"]["enable"] is True
    assert subscription["tun"]["strict-route"] is True
    assert {"tproxy-port", "routing-mark", "secret", "external-controller", "external-ui"}.isdisjoint(subscription)


def test_empty_provider_profile_renders_direct_only(mihomo_client_defaults: dict[str, Any]) -> None:
    variables = profile_vars(mihomo_client_defaults)
    variables["mihomo_client_proxy_providers"] = {}

    profile = render_profile(variables)

    assert profile["proxy-providers"] == {}
    groups = {group["name"]: group for group in profile["proxy-groups"]}
    assert groups["PROXY"]["proxies"] == ["DIRECT"]
    assert groups["AI"]["proxies"] == ["REJECT"]


def test_provider_health_check_settings_override_defaults(mihomo_client_defaults: dict[str, Any]) -> None:
    variables = profile_vars(mihomo_client_defaults)
    airport = variables["mihomo_client_proxy_providers"]["airport-a"]
    airport["interval"] = 3600
    airport["health-check"] = {"enable": False, "interval": 120, "lazy": True}

    provider = render_profile(variables)["proxy-providers"]["airport-a"]

    assert provider["interval"] == 3600
    assert provider["health-check"] == {
        "enable": False,
        "url": "https://www.gstatic.com/generate_204",
        "interval": 120,
        "timeout": 3000,
        "lazy": True,
    }


def test_rendered_profile_values(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(
        profile_vars(mihomo_client_defaults, mihomo_client_mixed_port=7892, mihomo_client_api_secret="s3cret")
    )
    assert profile["mixed-port"] == 7892
    assert profile["secret"] == "s3cret"


def test_rule_providers_use_urls_when_base_url_is_set(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_rule_provider_base_url="https://rules.example/base/",
        ),
    )

    providers = profile["rule-providers"]
    assert len(providers) == 44
    assert all(provider["type"] == "http" for provider in providers.values())
    private = providers["geosite-private"]
    assert private["url"] == "https://rules.example/base/geo/geosite/private.mrs"
    assert private["path"] == "./rules/geo/geosite/private.mrs"
    assert private["proxy"] == "DIRECT"
    assert "path-in-bundle" not in private


def test_extra_tier_group_names_and_provider_scope(mihomo_client_defaults: dict[str, Any]) -> None:
    variables = profile_vars(mihomo_client_defaults)
    variables["mihomo_client_proxy_providers"]["selfhost"] = {
        "type": "inline",
        "payload": [{"name": "US-home", "type": "ss"}],
    }
    variables["mihomo_client_extra_tiers"] = [
        {"name": "selfhost", "label": "自建", "regions": ["us"], "types": ["select", "url-test"]}
    ]

    groups = {group["name"]: group for group in render_profile(variables)["proxy-groups"]}

    assert groups["🇺🇸 美国节点"]["use"] == ["airport-a"]
    assert groups["🇺🇸 美国节点 - AUTO"]["use"] == ["airport-a"]
    assert groups["🇺🇸 美国节点 - 自建"]["use"] == ["selfhost"]
    assert groups["🇺🇸 美国节点 - 自建 - AUTO"]["use"] == ["selfhost"]
    assert groups["🚀 所有节点"]["use"] == ["airport-a"]
    assert "🚀 所有节点 - 自建" not in groups
    assert "🇺🇸 美国节点 - 自建" in groups["AI"]["proxies"]
    assert "DIRECT" not in groups["AI"]["proxies"]

    variables["mihomo_client_extra_tiers"][0]["catch_all"] = True
    groups = {group["name"]: group for group in render_profile(variables)["proxy-groups"]}
    assert groups["🚀 所有节点 - 自建"]["use"] == ["selfhost"]


def test_subscription_keeps_provider_scoped_groups(mihomo_client_defaults: dict[str, Any]) -> None:
    variables = profile_vars(mihomo_client_defaults)
    variables["mihomo_client_proxy_providers"]["selfhost"] = {
        "type": "inline",
        "payload": [{"name": "US-home", "type": "ss"}],
    }
    variables["mihomo_client_extra_tiers"] = [{"name": "selfhost", "label": "自建"}]
    host = render_profile(variables)
    subscription = render_profile({**variables, "_mihomo_client_subscription_render": True})
    for key in ("proxy-providers", "proxy-groups", "rules", "dns"):
        assert host[key] == subscription[key]
    assert {"secret", "external-controller", "external-ui"}.isdisjoint(subscription)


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
    assert len(providers) == 47

    rules = profile["rules"]
    assert rules[:4] == [
        "RULE-SET,custom-rejected-rule-set,REJECT",
        "RULE-SET,geosite-category-ai-!cn,AI",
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
    assert profile["rules"][:2] == ["RULE-SET,geosite-category-ai-!cn,AI", "RULE-SET,custom-internal-rule-set,DIRECT"]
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
    assert profile["rules"][:2] == ["RULE-SET,geosite-category-ai-!cn,AI", "RULE-SET,custom-internal-rule-set,DIRECT"]
    assert "rule-set:custom-internal-rule-set" not in profile["dns"]["nameserver-policy"]


def test_extra_rule_groups_append_after_builtin_catalog(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_extra_rule_groups=[
                {"name": "Work", "policy": "direct_proxy"},
                {"name": "AdBlock", "policy": "reject_direct"},
            ],
        )
    )
    groups = {group["name"]: group for group in profile["proxy-groups"]}
    top_level = [group["name"] for group in profile["proxy-groups"] if "proxies" in group]
    assert top_level[-2:] == ["Work", "AdBlock"]
    assert groups["Work"]["proxies"][:2] == ["DIRECT", "PROXY"]
    assert "🇺🇸 美国节点" in groups["Work"]["proxies"]
    assert groups["AdBlock"]["proxies"] == ["REJECT", "DIRECT"]


def test_template_free_rule_providers_rules_and_dns_policy_extensions(mihomo_client_defaults: dict[str, Any]) -> None:
    profile = render_profile(
        profile_vars(
            mihomo_client_defaults,
            mihomo_client_rule_provider_base_url="https://rules.example/meta",
            mihomo_client_extra_rule_groups=[
                {"name": "TikTok", "policy": "proxy"},
                {"name": "Work", "policy": "direct_proxy"},
            ],
            mihomo_client_extra_rule_providers={
                "geosite-tiktok": {"behavior": "domain", "path": "geo/geosite/tiktok.mrs"},
                "work-domains": {"type": "inline", "behavior": "domain", "payload": ["+.corp.example"]},
            },
            mihomo_client_extra_rules=[
                "RULE-SET,geosite-tiktok,TikTok",
                "RULE-SET,work-domains,Work",
                "DST-PORT,2222,SSH",
                "IP-CIDR6,2001:db8::/32,Work,no-resolve",
            ],
            mihomo_client_extra_dns_nameserver_policy={
                "rule-set:work-domains": ["10.0.0.53"],
                "rule-set:geosite-private": ["192.168.1.1", "100.100.100.100"],
                "*.corp.local": ["192.168.1.1"],
            },
        )
    )
    providers = profile["rule-providers"]
    assert providers["geosite-tiktok"]["type"] == "http"
    assert providers["geosite-tiktok"]["url"] == "https://rules.example/meta/geo/geosite/tiktok.mrs"
    assert providers["work-domains"] == {
        "type": "inline",
        "behavior": "domain",
        "format": "yaml",
        "payload": ["+.corp.example"],
    }

    rules = profile["rules"]
    assert rules.index("RULE-SET,geoip-private,DIRECT,no-resolve") < rules.index("RULE-SET,geosite-tiktok,TikTok")
    assert rules.index("RULE-SET,geosite-tiktok,TikTok") < rules.index("DST-PORT,22,SSH")
    assert rules.index("DST-PORT,2222,SSH") < rules.index("RULE-SET,geosite-cn,DIRECT")
    assert "IP-CIDR6,2001:db8::/32,Work,no-resolve" in rules

    policy = profile["dns"]["nameserver-policy"]
    assert policy["rule-set:geosite-private"] == ["192.168.1.1", "100.100.100.100"]
    assert policy["rule-set:work-domains"] == ["10.0.0.53"]
    assert policy["*.corp.local"] == ["192.168.1.1"]
