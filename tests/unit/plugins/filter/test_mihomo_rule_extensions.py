# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

from typing import Any

import pytest
from ansible.errors import AnsibleFilterError
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_rule_extensions import (
    mihomo_rule_extensions,
)

BUILTIN_PROVIDERS = [
    {"name": "geosite-private", "behavior": "domain", "path": "geo/geosite/private.mrs"},
    {"name": "geosite-cn", "behavior": "domain", "path": "geo/geosite/cn.mrs"},
    {"name": "geoip-cn", "behavior": "ipcidr", "path": "geo/geoip/cn.mrs"},
]
PROXY_GROUPS = ["PROXY", "FINAL", "AI", "SSH", "Work", "TikTok"]


def test_empty_extensions_return_empty_sections() -> None:
    result = mihomo_rule_extensions({}, [], {}, BUILTIN_PROVIDERS, {}, PROXY_GROUPS)
    assert result == {"rule-providers": {}, "rules": [], "nameserver-policy": {}}


def test_bundled_shorthand_renders_bundle_and_url_modes() -> None:
    providers = {
        "geosite-tiktok": {"behavior": "domain", "path": "geo/geosite/tiktok.mrs"},
        "geoip-custom": {"type": "bundle", "behavior": "ipcidr", "path": "geo/geoip/custom.mrs", "interval": 86400},
    }
    bundle_result = mihomo_rule_extensions(
        providers,
        ["RULE-SET,geosite-tiktok,TikTok", "RULE-SET,geoip-custom,PROXY,no-resolve"],
        {"rule-set:geosite-tiktok": ["https://1.1.1.1/dns-query"]},
        BUILTIN_PROVIDERS,
        {},
        PROXY_GROUPS,
        "",
    )
    assert bundle_result["rule-providers"]["geosite-tiktok"] == {
        "type": "file",
        "path-in-bundle": "geo/geosite/tiktok.mrs",
        "behavior": "domain",
        "format": "mrs",
        "path": "./rules/geo/geosite/tiktok.mrs",
        "interval": 2592000,
    }
    assert bundle_result["rule-providers"]["geoip-custom"]["interval"] == 86400

    url_result = mihomo_rule_extensions(
        providers,
        ["RULE-SET,geosite-tiktok,TikTok"],
        {},
        BUILTIN_PROVIDERS,
        {},
        PROXY_GROUPS,
        "https://rules.example/meta/",
    )
    assert url_result["rule-providers"]["geosite-tiktok"] == {
        "type": "http",
        "url": "https://rules.example/meta/geo/geosite/tiktok.mrs",
        "proxy": "DIRECT",
        "behavior": "domain",
        "format": "mrs",
        "path": "./rules/geo/geosite/tiktok.mrs",
        "interval": 2592000,
    }


def test_native_providers_rules_and_dns_policy_overrides() -> None:
    providers = {
        "work-domains": {"type": "inline", "behavior": "domain", "payload": ["+.corp.example"]},
        "remote-classical": {"type": "http", "behavior": "classical", "url": "https://rules.example/work.yaml"},
        "remote-mrs": {"type": "http", "behavior": "domain", "format": "mrs", "url": "https://rules.example/a.mrs"},
        "local-file": {"type": "file", "behavior": "ipcidr", "path": "./rules/local.yaml"},
    }
    rules = [
        "RULE-SET,work-domains,Work",
        "RULE-SET,remote-classical,PROXY",
        "DST-PORT,2222,SSH",
        "IP-CIDR,203.0.113.10/32,SSH,no-resolve",
        "AND,((DST-PORT,443),(NETWORK,udp)),REJECT",
    ]
    dns_policy = {
        "rule-set:work-domains": ["10.0.0.53"],
        "rule-set:geosite-private": ["192.168.1.1", "100.100.100.100"],
        "*.corp.local": "192.168.1.1",
    }
    result = mihomo_rule_extensions(providers, rules, dns_policy, BUILTIN_PROVIDERS, {}, PROXY_GROUPS)
    assert result["rule-providers"]["work-domains"]["format"] == "yaml"
    assert result["rule-providers"]["remote-classical"]["path"] == "./rules/remote-classical.yaml"
    assert result["rule-providers"]["remote-mrs"]["path"] == "./rules/remote-mrs.mrs"
    assert result["rules"] == rules
    assert result["nameserver-policy"] == dns_policy


@pytest.mark.parametrize(
    ("providers", "error"),
    [
        ({"geosite-cn": {"behavior": "domain", "path": "geo/geosite/cn.mrs"}}, "conflicts"),
        ({"custom-direct-rule-set": {"type": "inline", "behavior": "domain", "payload": ["a.test"]}}, "conflicts"),
        ({"bad,name": {"type": "inline", "behavior": "domain", "payload": ["a.test"]}}, "invalid extra rule provider"),
        ({"bad-bundle": {"behavior": "classical", "path": "geo/geosite/x.mrs"}}, "requires behavior"),
        ({"abs-path": {"behavior": "domain", "path": "/etc/passwd"}}, "must be relative"),
        ({"dotdot": {"behavior": "domain", "path": "../escape.mrs"}}, "must be relative"),
        ({"bad-interval": {"behavior": "domain", "path": "geo/geosite/x.mrs", "interval": True}}, "positive integer"),
        ({"unknown-key": {"behavior": "domain", "path": "geo/geosite/x.mrs", "foo": 1}}, "unsupported keys"),
        ({"bad-type": {"type": "ftp", "behavior": "domain"}}, "unsupported rule provider type"),
        ({"bad-http": {"type": "http", "behavior": "domain", "url": "ftp://x"}}, "http\\(s\\)"),
        ({"bad-file": {"type": "file", "behavior": "domain"}}, "requires path"),
        ({"bad-inline": {"type": "inline", "behavior": "domain", "payload": []}}, "non-empty list"),
    ],
)
def test_invalid_extra_providers(providers: dict[str, Any], error: str) -> None:
    with pytest.raises(AnsibleFilterError, match=error):
        mihomo_rule_extensions(providers, [], {}, BUILTIN_PROVIDERS, {}, PROXY_GROUPS)


@pytest.mark.parametrize(
    ("rules", "error"),
    [
        (["MATCH,PROXY"], "cannot contain MATCH"),
        (["RULE-SET,missing-set,PROXY"], "unknown rule provider"),
        (["RULE-SET,geosite-cn,MissingGroup"], "unknown target"),
        (["RULE-SET,geosite-cn,PROXY,bogus-flag"], "unsupported RULE-SET flag"),
        (["DST-PORT,2222,MissingGroup"], "unknown target"),
        (["not-a-valid-rule"], "invalid extra rule syntax"),
    ],
)
def test_invalid_extra_rules(rules: list[str], error: str) -> None:
    with pytest.raises(AnsibleFilterError, match=error):
        mihomo_rule_extensions({}, rules, {}, BUILTIN_PROVIDERS, {}, PROXY_GROUPS)


@pytest.mark.parametrize(
    ("dns_policy", "error"),
    [
        ({"rule-set:missing": ["1.1.1.1"]}, "unknown rule provider"),
        ({"rule-set:geoip-cn": ["1.1.1.1"]}, "requires domain behavior"),
        ({"rule-set:geosite-cn": []}, "non-empty string or list"),
        ({"": ["1.1.1.1"]}, "non-empty single-line string"),
    ],
)
def test_invalid_dns_nameserver_policy(dns_policy: dict[str, Any], error: str) -> None:
    with pytest.raises(AnsibleFilterError, match=error):
        mihomo_rule_extensions({}, [], dns_policy, BUILTIN_PROVIDERS, {}, PROXY_GROUPS)
