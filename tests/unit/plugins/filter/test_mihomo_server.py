# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for plugins/filter/mihomo_server.py.

Coverage follows the mihomo listener schema (verified against
wiki.metacubex.one) and the client-facing naming contract:

* shadowsocks is single-user; trojan/vless and the generic proxy listener take
  user lists; hysteria2, tuic and anytls take name/uuid -> password mappings,
* TLS fields are flat on every TLS-using listener and both paths are
  mandatory (mihomo has no built-in ACME),
* enabled listeners must not share ports,
* generated client nodes are named <prefix>-<REGION>-<host>[-<user>]-<proto>
  (prefix `selfhost` by default) and pass the client-side naming validation.
"""

from __future__ import annotations

from typing import Any

import pytest
from ansible.errors import AnsibleFilterError
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_providers import (
    mihomo_selfhost_proxies,
)
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_server import (
    FilterModule,
    mihomo_server_client_proxies,
    mihomo_server_config,
)
from ansible_collections.ak1ra_lab.network.plugins.filter.pretty_yaml import to_pretty_yaml

CERT = "/etc/mihomo/tls/fullchain.pem"
KEY = "/etc/mihomo/tls/privkey.pem"
UUID_A = "11111111-1111-1111-1111-111111111111"


def test_registered_filters() -> None:
    assert set(FilterModule().filters()) == {
        "mihomo_server_config",
        "mihomo_server_client_proxies",
    }


def server_spec(**overrides: Any) -> dict[str, Any]:
    """A disabled-by-default spec; tests enable what they exercise."""
    spec: dict[str, Any] = {
        "enable_shadowsocks": False,
        "enable_trojan": False,
        "enable_hysteria2": False,
        "enable_vless": False,
        "vless_reality_enabled": False,
        "enable_tuic": False,
        "enable_anytls": False,
        "enable_proxy": False,
        "proxy_type": "socks",
        "tls_certificate_path": CERT,
        "tls_key_path": KEY,
    }
    spec.update(overrides)
    return spec


def all_protocols(**overrides: Any) -> dict[str, Any]:
    spec = server_spec(
        enable_shadowsocks=True,
        shadowsocks_password="c2VydmVyLXBhc3M=",
        enable_trojan=True,
        trojan_users=[{"name": "alice", "password": "trojan-pw"}],
        enable_hysteria2=True,
        hysteria2_users=[{"name": "alice", "password": "hy2-pw"}],
        hysteria2_up_mbps=100,
        hysteria2_down_mbps=200,
        enable_vless=True,
        vless_users=[{"name": "alice", "uuid": UUID_A}],
        vless_flow="xtls-rprx-vision",
        vless_reality_enabled=False,
        enable_tuic=True,
        tuic_users=[{"name": "alice", "uuid": UUID_A, "password": "tuic-pw"}],
        enable_anytls=True,
        anytls_users=[{"name": "alice", "password": "anytls-pw"}],
    )
    spec.update(overrides)
    return spec


def reality_protocols(**overrides: Any) -> dict[str, Any]:
    spec = all_protocols(
        vless_reality_enabled=True,
        vless_reality_dest="www.microsoft.com:443",
        vless_reality_private_key="private-key",
        vless_reality_public_key="public-key",
        vless_reality_short_id="0123456789abcdef",
        vless_reality_server_names=["www.microsoft.com"],
    )
    spec.update(overrides)
    return spec


def jls_protocols(**overrides: Any) -> dict[str, Any]:
    spec = server_spec(
        enable_anytls=True,
        anytls_users=[{"name": "alice", "password": "anytls-pw"}],
        anytls_security_mode="jls",
        anytls_jls_dest="www.microsoft.com:443",
        anytls_jls_sni="",
        anytls_jls_alpn=["h2", "http/1.1"],
        anytls_jls_users=[{"name": "alice", "password": "jls-pw"}],
        tls_certificate_path="",
        tls_key_path="",
    )
    spec.update(overrides)
    return spec


# ── server config ────────────────────────────────────────────────────────────


def test_listener_order_and_schema() -> None:
    config = mihomo_server_config(all_protocols())
    listeners = {listener["name"]: listener for listener in config["listeners"]}
    assert [listener["name"] for listener in config["listeners"]] == [
        "ss-in",
        "trojan-in",
        "hysteria2-in",
        "vless-in",
        "tuic-in",
        "anytls-in",
    ]
    assert config["rules"] == ["MATCH,DIRECT"]
    assert config["log-level"] == "warning"

    ss = listeners["ss-in"]
    assert ss["type"] == "shadowsocks"
    assert ss["password"] == "c2VydmVyLXBhc3M="
    assert ss["udp"] is True
    assert "users" not in ss
    assert "certificate" not in ss

    trojan = listeners["trojan-in"]
    assert trojan["users"] == [{"username": "alice", "password": "trojan-pw"}]
    assert trojan["certificate"] == CERT
    assert trojan["private-key"] == KEY

    hy2 = listeners["hysteria2-in"]
    assert hy2["users"] == {"alice": "hy2-pw"}
    assert hy2["up"] == 100
    assert hy2["down"] == 200
    assert hy2["alpn"] == ["h3"]
    assert hy2["certificate"] == CERT

    vless = listeners["vless-in"]
    assert vless["users"] == [{"username": "alice", "uuid": UUID_A, "flow": "xtls-rprx-vision"}]

    tuic = listeners["tuic-in"]
    assert tuic["users"] == {UUID_A: "tuic-pw"}
    assert tuic["congestion-controller"] == "bbr"
    assert tuic["alpn"] == ["h3"]

    anytls = listeners["anytls-in"]
    assert anytls["users"] == {"alice": "anytls-pw"}
    assert "padding-scheme" not in anytls
    assert anytls["certificate"] == CERT


def test_proxy_listener_socks_schema() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_proxy=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )
    listeners = {listener["name"]: listener for listener in config["listeners"]}
    assert [listener["name"] for listener in config["listeners"]] == ["proxy-in"]

    proxy = listeners["proxy-in"]
    assert proxy["type"] == "socks"
    assert proxy["port"] == 9448
    assert proxy["users"] == [{"username": "alice", "password": "proxy-pw"}]
    assert proxy["udp"] is False
    assert proxy["certificate"] == CERT
    assert proxy["private-key"] == KEY


def test_proxy_listener_socks_can_enable_udp() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_proxy=True,
            proxy_udp=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )
    assert config["listeners"][0]["udp"] is True


def test_proxy_listener_http_schema() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_proxy=True,
            proxy_type="http",
            proxy_udp=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )
    proxy = config["listeners"][0]
    assert proxy["type"] == "http"
    assert "udp" not in proxy


def test_proxy_listener_mixed_schema() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_proxy=True,
            proxy_type="mixed",
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )
    proxy = config["listeners"][0]
    assert proxy["type"] == "mixed"
    assert proxy["udp"] is False


def test_proxy_listener_mixed_can_enable_udp() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_proxy=True,
            proxy_type="mixed",
            proxy_udp=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )
    assert config["listeners"][0]["udp"] is True


def test_proxy_listener_can_be_plain() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_proxy=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
            proxy_tls=False,
        )
    )
    proxy = config["listeners"][0]
    assert "certificate" not in proxy
    assert "private-key" not in proxy


def test_proxy_tls_requires_the_shared_certificate_pair() -> None:
    with pytest.raises(AnsibleFilterError, match="proxy enabled but tls_certificate_path"):
        mihomo_server_config(
            server_spec(
                enable_proxy=True,
                proxy_users=[{"name": "alice", "password": "proxy-pw"}],
                tls_certificate_path="",
                tls_key_path="",
            )
        )


def test_proxy_type_validation() -> None:
    with pytest.raises(AnsibleFilterError, match="proxy_type must be one of"):
        mihomo_server_config(
            server_spec(
                enable_proxy=True,
                proxy_type="socks5",
                proxy_users=[{"name": "alice", "password": "proxy-pw"}],
            )
        )


def test_default_protocol_profile() -> None:
    config = mihomo_server_config(
        {
            "shadowsocks_password": "c2VydmVyLXBhc3M=",
            "tls_certificate_path": CERT,
            "tls_key_path": KEY,
            "hysteria2_users": [{"name": "alice", "password": "hy2-pw"}],
            "vless_users": [{"name": "alice", "uuid": UUID_A}],
            "vless_reality_private_key": "private-key",
            "vless_reality_public_key": "public-key",
            "vless_reality_short_id": "0123456789abcdef",
            "anytls_users": [{"name": "alice", "password": "anytls-pw"}],
        }
    )
    listeners = config["listeners"]
    assert [listener["name"] for listener in listeners] == [
        "ss-in",
        "hysteria2-in",
        "vless-in",
        "anytls-in",
    ]
    assert [listener["port"] for listener in listeners] == [9442, 9444, 9445, 9447]
    vless = next(listener for listener in listeners if listener["name"] == "vless-in")
    assert vless["reality-config"]["dest"] == "www.debian.org:443"
    assert vless["reality-config"]["server-names"] == ["www.debian.org"]


def test_vless_reality_listener_uses_reality_config() -> None:
    config = mihomo_server_config(reality_protocols())
    vless = next(listener for listener in config["listeners"] if listener["name"] == "vless-in")
    assert vless["reality-config"] == {
        "dest": "www.microsoft.com:443",
        "private-key": "private-key",
        "short-id": ["0123456789abcdef"],
        "server-names": ["www.microsoft.com"],
    }
    assert "certificate" not in vless
    assert "private-key" not in vless


def test_vless_reality_does_not_require_tls_paths() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_vless=True,
            vless_users=[{"name": "alice", "uuid": UUID_A}],
            vless_reality_enabled=True,
            vless_reality_dest="www.microsoft.com:443",
            vless_reality_private_key="private-key",
            vless_reality_short_id="0123456789abcdef",
            tls_certificate_path="",
            tls_key_path="",
        )
    )
    assert [listener["name"] for listener in config["listeners"]] == ["vless-in"]


def test_vless_reality_server_names_default_to_the_dest_host() -> None:
    config = mihomo_server_config(reality_protocols(vless_reality_server_names=[]))
    vless = next(listener for listener in config["listeners"] if listener["name"] == "vless-in")
    assert vless["reality-config"]["server-names"] == ["www.microsoft.com"]


def test_vless_reality_is_ignored_when_vless_is_disabled() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_shadowsocks=True,
            shadowsocks_password="c2VydmVyLXBhc3M=",
            vless_reality_enabled=True,
            vless_reality_private_key="private-key",
            vless_reality_short_id="0123456789abcdef",
        )
    )
    assert [listener["name"] for listener in config["listeners"]] == ["ss-in"]


def test_vless_reality_requires_a_private_key() -> None:
    with pytest.raises(AnsibleFilterError, match="private_key"):
        mihomo_server_config(reality_protocols(vless_reality_private_key=""))


@pytest.mark.parametrize("short_id", ["", "xyz", "012", "0123456789abcdef00"])
def test_vless_reality_validates_the_short_id(short_id: str) -> None:
    with pytest.raises(AnsibleFilterError, match="short_id"):
        mihomo_server_config(reality_protocols(vless_reality_short_id=short_id))


def test_hysteria2_obfs_without_masquerade() -> None:
    config = mihomo_server_config(
        all_protocols(
            hysteria2_obfs_enabled=True,
            hysteria2_obfs_password="obfs-pw",
            hysteria2_masquerade_enabled=False,
        )
    )
    hy2 = next(listener for listener in config["listeners"] if listener["name"] == "hysteria2-in")
    assert hy2["obfs"] == "salamander"
    assert hy2["obfs-password"] == "obfs-pw"
    assert "masquerade" not in hy2


def test_hysteria2_masquerade_default() -> None:
    config = mihomo_server_config(all_protocols())
    hy2 = next(listener for listener in config["listeners"] if listener["name"] == "hysteria2-in")
    assert hy2["masquerade"] == "https://www.bing.com"


def test_hysteria2_obfs_and_masquerade_are_mutually_exclusive() -> None:
    with pytest.raises(AnsibleFilterError, match="masquerade"):
        mihomo_server_config(
            all_protocols(
                hysteria2_obfs_enabled=True,
                hysteria2_obfs_password="obfs-pw",
                hysteria2_masquerade_enabled=True,
            )
        )


def test_hysteria2_server_bandwidth_is_optional() -> None:
    config = mihomo_server_config(all_protocols(hysteria2_up_mbps=0, hysteria2_down_mbps=0))
    hy2 = next(listener for listener in config["listeners"] if listener["name"] == "hysteria2-in")
    assert "up" not in hy2
    assert "down" not in hy2
    assert "ignore-client-bandwidth" not in hy2


def test_hysteria2_port_hopping_keeps_the_listener_on_the_fixed_port() -> None:
    config = mihomo_server_config(
        all_protocols(
            hysteria2_port_hopping_enabled=True,
            hysteria2_port_hopping_range="20000-20010",
            hysteria2_port_hopping_interval="5-10",
        )
    )
    hy2 = next(listener for listener in config["listeners"] if listener["name"] == "hysteria2-in")
    assert hy2["port"] == 9444
    assert "ports" not in hy2


def test_hysteria2_port_hopping_range_may_include_the_listener_port() -> None:
    config = mihomo_server_config(
        all_protocols(
            hysteria2_port_hopping_enabled=True,
            hysteria2_port_hopping_range="9444-9444",
        )
    )
    hy2 = next(listener for listener in config["listeners"] if listener["name"] == "hysteria2-in")
    assert hy2["port"] == 9444


def test_hysteria2_port_hopping_requires_the_hysteria2_listener() -> None:
    with pytest.raises(AnsibleFilterError, match="requires enable_hysteria2"):
        mihomo_server_config(
            server_spec(
                enable_shadowsocks=True,
                shadowsocks_password="c2VydmVyLXBhc3M=",
                hysteria2_port_hopping_enabled=True,
            )
        )


def test_hysteria2_port_hopping_rejects_another_listener_port() -> None:
    with pytest.raises(AnsibleFilterError, match="overlaps shadowsocks port 9442"):
        mihomo_server_config(
            all_protocols(
                hysteria2_port_hopping_enabled=True,
                hysteria2_port_hopping_range="9000-9500",
            )
        )


def test_hysteria2_port_hopping_rejects_an_extra_listener_port() -> None:
    with pytest.raises(AnsibleFilterError, match=r"overlaps extra_listeners\[0\] port 20005"):
        mihomo_server_config(
            server_spec(
                enable_shadowsocks=True,
                shadowsocks_password="c2VydmVyLXBhc3M=",
                enable_hysteria2=True,
                hysteria2_users=[{"name": "alice", "password": "hy2-pw"}],
                hysteria2_port_hopping_enabled=True,
                hysteria2_port_hopping_range="20000-20010",
                extra_listeners=[{"name": "socks-in", "type": "socks", "port": 20005}],
            )
        )


@pytest.mark.parametrize(
    "value",
    ["", "abc", "0-10", "10-5", "70000", "20000,30000", "20000/30000"],
)
def test_hysteria2_port_hopping_range_validation(value: str) -> None:
    with pytest.raises(AnsibleFilterError, match="hysteria2_port_hopping_range"):
        mihomo_server_config(
            all_protocols(
                hysteria2_port_hopping_enabled=True,
                hysteria2_port_hopping_range=value,
            )
        )


@pytest.mark.parametrize("value", ["4", "10-5", "70000", "abc", "5,10"])
def test_hysteria2_port_hopping_interval_validation(value: str) -> None:
    with pytest.raises(AnsibleFilterError, match="hysteria2_port_hopping_interval") as exc_info:
        mihomo_server_config(
            all_protocols(
                hysteria2_port_hopping_enabled=True,
                hysteria2_port_hopping_interval=value,
            )
        )
    assert "port range" not in str(exc_info.value)


def test_anytls_padding_scheme() -> None:
    config = mihomo_server_config(all_protocols(anytls_padding_scheme="stop=8"))
    anytls = next(listener for listener in config["listeners"] if listener["name"] == "anytls-in")
    assert anytls["padding-scheme"] == "stop=8"


def test_anytls_padding_scheme_is_validated_and_normalized() -> None:
    config = mihomo_server_config(
        all_protocols(anytls_padding_scheme="stop = 4\n0 = 30-30\n1 = 100-400\n2 = 400-500, c, 500-1000\n")
    )
    anytls = next(listener for listener in config["listeners"] if listener["name"] == "anytls-in")
    assert anytls["padding-scheme"] == "stop=4\n0=30-30\n1=100-400\n2=400-500,c,500-1000"


@pytest.mark.parametrize(
    "scheme",
    [
        "0=30-30",
        "stop=x\n0=30-30",
        "stop=2\n2=30-30",
        "stop=2\n0=30",
        "stop=2\n0=30-20",
        "stop=2\n0=30-30,,1-1",
    ],
)
def test_anytls_padding_scheme_rejects_invalid_values(scheme: str) -> None:
    with pytest.raises(AnsibleFilterError, match="padding_scheme"):
        mihomo_server_config(all_protocols(anytls_padding_scheme=scheme))


def test_anytls_jls_listener_schema() -> None:
    config = mihomo_server_config(jls_protocols())
    assert [listener["name"] for listener in config["listeners"]] == ["anytls-in"]
    anytls = config["listeners"][0]
    assert anytls["users"] == {"alice": "anytls-pw"}
    assert "certificate" not in anytls
    assert "private-key" not in anytls
    assert anytls["jls-config"] == {
        "enable": True,
        "users": [{"username": "alice", "password": "jls-pw"}],
        "dest": "www.microsoft.com:443",
        "sni": "www.microsoft.com",
        "alpn": ["h2", "http/1.1"],
    }


def test_anytls_jls_sni_and_rate_limit_override() -> None:
    config = mihomo_server_config(
        jls_protocols(
            anytls_jls_sni="cover.example.com",
            anytls_jls_alpn=["h2"],
            anytls_jls_rate_limit=1000,
        )
    )
    jls = config["listeners"][0]["jls-config"]
    assert jls["sni"] == "cover.example.com"
    assert jls["alpn"] == ["h2"]
    assert jls["rate-limit"] == 1000


def test_anytls_jls_requires_a_credential_per_anytls_user() -> None:
    with pytest.raises(AnsibleFilterError, match="no credential"):
        mihomo_server_config(
            jls_protocols(
                anytls_users=[
                    {"name": "alice", "password": "anytls-pw"},
                    {"name": "bob", "password": "anytls-pw-2"},
                ],
                anytls_jls_users=[{"name": "alice", "password": "jls-pw"}],
            )
        )


def test_anytls_jls_requires_a_dns_sni() -> None:
    with pytest.raises(AnsibleFilterError, match="DNS name"):
        mihomo_server_config(jls_protocols(anytls_jls_dest="127.0.0.1:443", anytls_jls_sni=""))


@pytest.mark.parametrize("dest", ["www.microsoft.com", "www.microsoft.com:", "www.microsoft.com:0"])
def test_anytls_jls_dest_validation(dest: str) -> None:
    with pytest.raises(AnsibleFilterError, match="anytls_jls_dest"):
        mihomo_server_config(jls_protocols(anytls_jls_dest=dest))


def test_anytls_jls_requires_enable_anytls() -> None:
    with pytest.raises(AnsibleFilterError, match="enable_anytls"):
        mihomo_server_config(
            server_spec(
                enable_shadowsocks=True,
                shadowsocks_password="c2VydmVyLXBhc3M=",
                enable_anytls=False,
                anytls_security_mode="jls",
            )
        )


def test_anytls_security_mode_validation() -> None:
    with pytest.raises(AnsibleFilterError, match="anytls_security_mode"):
        mihomo_server_config(server_spec(enable_anytls=True, anytls_security_mode="shadow-tls"))


def test_extra_listeners_are_appended() -> None:
    config = mihomo_server_config(all_protocols(extra_listeners=[{"name": "vmess-in", "type": "vmess", "port": 9000}]))
    assert config["listeners"][-1] == {
        "name": "vmess-in",
        "type": "vmess",
        "port": 9000,
    }


def test_extra_listener_name_collision_fails() -> None:
    with pytest.raises(AnsibleFilterError, match="already used"):
        mihomo_server_config(all_protocols(extra_listeners=[{"name": "ss-in", "type": "socks"}]))


def test_no_protocol_enabled_fails() -> None:
    with pytest.raises(AnsibleFilterError, match="at least one protocol"):
        mihomo_server_config(server_spec())


def test_tls_paths_required_for_tls_protocols() -> None:
    with pytest.raises(AnsibleFilterError, match="no built-in ACME"):
        mihomo_server_config(
            server_spec(
                enable_trojan=True,
                trojan_users=[{"name": "alice", "password": "pw"}],
                tls_certificate_path="",
                tls_key_path="",
            )
        )


def test_duplicate_ports_fail() -> None:
    with pytest.raises(AnsibleFilterError, match="already used by shadowsocks"):
        mihomo_server_config(all_protocols(trojan_port=9442))


def test_users_are_required_for_enabled_protocols() -> None:
    with pytest.raises(AnsibleFilterError, match="trojan_users must be a non-empty list"):
        mihomo_server_config(server_spec(enable_trojan=True))


def test_uuid_is_required_for_vless_users() -> None:
    with pytest.raises(AnsibleFilterError, match="requires a non-empty 'uuid'"):
        mihomo_server_config(server_spec(enable_vless=True, vless_users=[{"name": "alice"}]))


def test_shadowsocks_password_is_required() -> None:
    with pytest.raises(AnsibleFilterError, match="shadowsocks_password"):
        mihomo_server_config(server_spec(enable_shadowsocks=True))


def test_string_switches_are_coerced() -> None:
    config = mihomo_server_config(all_protocols(enable_trojan="false", enable_vless="0", enable_tuic="off"))
    names = [listener["name"] for listener in config["listeners"]]
    assert "trojan-in" not in names
    assert "vless-in" not in names
    assert "tuic-in" not in names
    assert "ss-in" in names


def test_duplicate_user_names_fail() -> None:
    with pytest.raises(AnsibleFilterError, match="duplicates user name"):
        mihomo_server_config(
            server_spec(
                enable_trojan=True,
                trojan_users=[
                    {"name": "alice", "password": "a"},
                    {"name": "alice", "password": "b"},
                ],
            )
        )


def test_null_tls_paths_fail() -> None:
    with pytest.raises(AnsibleFilterError, match="no built-in ACME"):
        mihomo_server_config(
            server_spec(
                enable_trojan=True,
                trojan_users=[{"name": "alice", "password": "pw"}],
                tls_certificate_path=None,
                tls_key_path=None,
            )
        )


def test_extra_listener_port_collision_fails() -> None:
    with pytest.raises(AnsibleFilterError, match="already used by shadowsocks"):
        mihomo_server_config(
            server_spec(
                enable_shadowsocks=True,
                shadowsocks_password="c2VydmVyLXBhc3M=",
                extra_listeners=[{"name": "socks-in", "type": "socks", "port": 9442}],
            )
        )


# ── client proxies ───────────────────────────────────────────────────────────


def client_config(**overrides: Any) -> dict[str, Any]:
    spec = all_protocols(
        hostname="node01.example.com",
        region="US",
    )
    spec.update(overrides)
    return mihomo_server_client_proxies(spec)


def test_client_proxy_names_follow_the_contract() -> None:
    proxies = client_config()["proxies"]
    names = [proxy["name"] for proxy in proxies]
    assert names == [
        "selfhost-US-node01-ss",
        "selfhost-US-node01-alice-trojan",
        "selfhost-US-node01-alice-hy2",
        "selfhost-US-node01-alice-vless",
        "selfhost-US-node01-alice-tuic",
        "selfhost-US-node01-alice-anytls",
    ]


def test_default_client_protocol_profile() -> None:
    proxies = mihomo_server_client_proxies(
        {
            "hostname": "node01.example.com",
            "region": "US",
            "shadowsocks_password": "c2VydmVyLXBhc3M=",
            "hysteria2_users": [{"name": "alice", "password": "hy2-pw"}],
            "vless_users": [{"name": "alice", "uuid": UUID_A}],
            "vless_reality_public_key": "public-key",
            "vless_reality_short_id": "0123456789abcdef",
            "anytls_users": [{"name": "alice", "password": "anytls-pw"}],
        }
    )["proxies"]
    assert [proxy["name"] for proxy in proxies] == [
        "selfhost-US-node01-ss",
        "selfhost-US-node01-alice-hy2",
        "selfhost-US-node01-alice-vless",
        "selfhost-US-node01-alice-anytls",
    ]
    assert [proxy["port"] for proxy in proxies] == [9442, 9444, 9445, 9447]


def test_client_proxy_shapes() -> None:
    proxies = {proxy["name"]: proxy for proxy in client_config()["proxies"]}
    ss = proxies["selfhost-US-node01-ss"]
    assert ss["type"] == "ss"
    assert ss["password"] == "c2VydmVyLXBhc3M="
    assert ss["udp"] is True

    trojan = proxies["selfhost-US-node01-alice-trojan"]
    assert trojan["sni"] == "node01.example.com"
    assert trojan["skip-cert-verify"] is False

    hy2 = proxies["selfhost-US-node01-alice-hy2"]
    assert "up" not in hy2
    assert "down" not in hy2

    vless = proxies["selfhost-US-node01-alice-vless"]
    assert vless["servername"] == "node01.example.com"
    assert vless["flow"] == "xtls-rprx-vision"

    tuic = proxies["selfhost-US-node01-alice-tuic"]
    assert tuic["alpn"] == ["h3"]
    assert tuic["congestion-controller"] == "bbr"

    anytls = proxies["selfhost-US-node01-alice-anytls"]
    assert anytls["client-fingerprint"] == "chrome"
    assert anytls["idle-session-check-interval"] == 30
    assert anytls["idle-session-timeout"] == 30
    assert anytls["min-idle-session"] == 0


def test_anytls_client_tuning() -> None:
    proxies = client_config(
        anytls_client_fingerprint="firefox",
        anytls_idle_session_check_interval=15,
        anytls_idle_session_timeout=60,
        anytls_min_idle_session=2,
    )["proxies"]
    anytls = next(proxy for proxy in proxies if proxy["name"].endswith("-anytls"))
    assert anytls["client-fingerprint"] == "firefox"
    assert anytls["idle-session-check-interval"] == 15
    assert anytls["idle-session-timeout"] == 60
    assert anytls["min-idle-session"] == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("anytls_client_fingerprint", ""),
        ("anytls_idle_session_check_interval", 0),
        ("anytls_idle_session_timeout", -1),
        ("anytls_min_idle_session", -1),
    ],
)
def test_anytls_client_tuning_validation(key: str, value: object) -> None:
    with pytest.raises(AnsibleFilterError, match="anytls_"):
        client_config(**{key: value})


def test_anytls_jls_client_node() -> None:
    proxies = client_config(
        anytls_security_mode="jls",
        anytls_jls_dest="www.microsoft.com:443",
        anytls_jls_sni="",
        anytls_jls_users=[{"name": "alice", "password": "jls-pw"}],
        anytls_jls_alpn=["h2", "http/1.1"],
    )["proxies"]
    anytls = next(proxy for proxy in proxies if proxy["name"].endswith("-anytls"))
    assert anytls["server"] == "node01.example.com"
    assert anytls["password"] == "anytls-pw"
    assert anytls["sni"] == "www.microsoft.com"
    assert anytls["alpn"] == ["h2", "http/1.1"]
    assert anytls["jls-opts"] == {"username": "alice", "password": "jls-pw"}
    assert "tls" not in anytls
    assert anytls["client-fingerprint"] == "chrome"
    assert anytls["idle-session-check-interval"] == 30


def test_anytls_jls_client_node_uses_an_explicit_sni() -> None:
    proxies = client_config(
        anytls_security_mode="jls",
        anytls_jls_dest="127.0.0.1:443",
        anytls_jls_sni="cover.example.com",
        anytls_jls_users=[{"name": "alice", "password": "jls-pw"}],
    )["proxies"]
    anytls = next(proxy for proxy in proxies if proxy["name"].endswith("-anytls"))
    assert anytls["sni"] == "cover.example.com"


def test_anytls_jls_client_requires_matching_users() -> None:
    with pytest.raises(AnsibleFilterError, match="no credential"):
        client_config(
            anytls_security_mode="jls",
            anytls_jls_dest="www.microsoft.com:443",
            anytls_jls_users=[{"name": "bob", "password": "jls-pw"}],
        )


def test_anytls_jls_client_requires_enable_anytls() -> None:
    with pytest.raises(AnsibleFilterError, match="enable_anytls"):
        mihomo_server_client_proxies(
            all_protocols(
                hostname="node01.example.com",
                region="US",
                enable_anytls=False,
                anytls_security_mode="jls",
            )
        )


def test_anytls_jls_nodes_pass_the_client_validation() -> None:
    proxies = client_config(
        anytls_security_mode="jls",
        anytls_jls_users=[{"name": "alice", "password": "jls-pw"}],
    )["proxies"]
    validated = mihomo_selfhost_proxies({"proxies": proxies, "selfhost_pattern": "selfhost|自建"})
    assert validated["proxies"] == proxies


def test_vless_reality_client_node() -> None:
    proxies = mihomo_server_client_proxies(reality_protocols(hostname="node01.example.com", region="US"))["proxies"]
    vless = next(proxy for proxy in proxies if proxy["name"].endswith("-vless"))
    assert vless["servername"] == "www.microsoft.com"
    assert vless["client-fingerprint"] == "chrome"
    assert vless["reality-opts"] == {
        "public-key": "public-key",
        "short-id": "0123456789abcdef",
    }
    assert "support-x25519mlkem768" not in vless["reality-opts"]
    assert "skip-cert-verify" not in vless


def test_vless_reality_client_can_advertise_x25519mlkem768() -> None:
    proxies = mihomo_server_client_proxies(
        reality_protocols(
            hostname="node01.example.com",
            region="US",
            vless_reality_support_x25519mlkem768=True,
        )
    )["proxies"]
    vless = next(proxy for proxy in proxies if proxy["name"].endswith("-vless"))
    assert vless["reality-opts"]["support-x25519mlkem768"] is True


def test_vless_reality_client_derives_the_server_name_from_dest() -> None:
    proxies = mihomo_server_client_proxies(
        reality_protocols(
            hostname="node01.example.com",
            region="US",
            vless_reality_server_names=[],
        )
    )["proxies"]
    vless = next(proxy for proxy in proxies if proxy["name"].endswith("-vless"))
    assert vless["servername"] == "www.microsoft.com"


def test_vless_reality_client_requires_a_public_key() -> None:
    with pytest.raises(AnsibleFilterError, match="public_key"):
        mihomo_server_client_proxies(
            reality_protocols(
                hostname="node01.example.com",
                region="US",
                vless_reality_public_key="",
            )
        )


def test_client_proxy_prefix_can_be_overridden() -> None:
    proxies = client_config(client_node_prefix="relay")["proxies"]
    assert proxies[0]["name"] == "relay-US-node01-ss"
    with pytest.raises(AnsibleFilterError, match="client_node_prefix"):
        client_config(client_node_prefix="  ")


def test_tuic_alpn_follows_the_server_spec() -> None:
    proxies = client_config(alpn=["h3", "h2"])["proxies"]
    tuic = next(proxy for proxy in proxies if proxy["name"].endswith("-tuic"))
    assert tuic["alpn"] == ["h3", "h2"]


def test_hysteria2_client_bandwidth_is_never_emitted() -> None:
    proxies = client_config(hysteria2_up_mbps=100, hysteria2_down_mbps=200)["proxies"]
    hy2 = next(proxy for proxy in proxies if proxy["name"].endswith("-hy2"))
    assert "up" not in hy2
    assert "down" not in hy2
    assert hy2["alpn"] == ["h3"]


def test_hysteria2_port_hopping_client_node() -> None:
    proxies = client_config(
        hysteria2_port_hopping_enabled=True,
        hysteria2_port_hopping_range="20000-20010",
        hysteria2_port_hopping_interval="5-10",
    )["proxies"]
    hy2 = next(proxy for proxy in proxies if proxy["name"].endswith("-hy2"))
    assert hy2["ports"] == "20000-20010"
    assert hy2["hop-interval"] == "5-10"
    assert "port" not in hy2


def test_hysteria2_port_hopping_interval_defaults_to_a_random_range() -> None:
    proxies = client_config(
        hysteria2_port_hopping_enabled=True,
        hysteria2_port_hopping_range="20000-20010",
    )["proxies"]
    hy2 = next(proxy for proxy in proxies if proxy["name"].endswith("-hy2"))
    assert hy2["hop-interval"] == "15-45"


def test_hysteria2_port_hopping_client_canonicalizes_values() -> None:
    proxies = client_config(
        hysteria2_port_hopping_enabled=True,
        hysteria2_port_hopping_range="20000-20000",
        hysteria2_port_hopping_interval=30,
    )["proxies"]
    hy2 = next(proxy for proxy in proxies if proxy["name"].endswith("-hy2"))
    assert hy2["ports"] == "20000"
    assert hy2["hop-interval"] == "30"


def test_hysteria2_port_hopping_client_requires_the_hysteria2_listener() -> None:
    with pytest.raises(AnsibleFilterError, match="requires enable_hysteria2"):
        client_config(
            enable_hysteria2=False,
            hysteria2_port_hopping_enabled=True,
        )


def test_hysteria2_port_hopping_client_rejects_another_listener_port() -> None:
    with pytest.raises(AnsibleFilterError, match="overlaps shadowsocks port 9442"):
        client_config(
            hysteria2_port_hopping_enabled=True,
            hysteria2_port_hopping_range="9000-9500",
        )


def test_client_proxies_validate_ports() -> None:
    with pytest.raises(AnsibleFilterError, match="trojan_port must be an integer"):
        client_config(trojan_port="9443")


def test_client_proxies_require_hostname_and_region() -> None:
    with pytest.raises(AnsibleFilterError, match="hostname is required"):
        mihomo_server_client_proxies(all_protocols(region="US"))
    with pytest.raises(AnsibleFilterError, match="region must be"):
        mihomo_server_client_proxies(all_protocols(hostname="node01.example.com"))
    with pytest.raises(AnsibleFilterError, match="region must be"):
        mihomo_server_client_proxies(all_protocols(hostname="node01.example.com", region="two words"))


def test_proxy_client_nodes_default_to_socks5() -> None:
    proxies = mihomo_server_client_proxies(
        server_spec(
            hostname="node01.example.com",
            region="US",
            enable_proxy=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )["proxies"]
    assert [proxy["name"] for proxy in proxies] == ["selfhost-US-node01-alice-socks5"]
    socks = proxies[0]
    assert socks["type"] == "socks5"
    assert socks["server"] == "node01.example.com"
    assert socks["port"] == 9448
    assert socks["username"] == "alice"
    assert socks["password"] == "proxy-pw"
    assert socks["udp"] is False
    assert socks["tls"] is True
    assert socks["sni"] == "node01.example.com"
    assert socks["skip-cert-verify"] is False


def test_proxy_client_socks_node_can_enable_udp() -> None:
    proxies = mihomo_server_client_proxies(
        server_spec(
            hostname="node01.example.com",
            region="US",
            enable_proxy=True,
            proxy_udp=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )["proxies"]
    assert proxies[0]["type"] == "socks5"
    assert proxies[0]["udp"] is True


def test_proxy_client_nodes_http_only() -> None:
    proxies = mihomo_server_client_proxies(
        server_spec(
            hostname="node01.example.com",
            region="US",
            enable_proxy=True,
            proxy_type="http",
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )["proxies"]
    assert [proxy["name"] for proxy in proxies] == ["selfhost-US-node01-alice-http"]
    assert proxies[0]["type"] == "http"
    assert "udp" not in proxies[0]


def test_proxy_client_nodes_mixed_emit_both_types() -> None:
    proxies = mihomo_server_client_proxies(
        server_spec(
            hostname="node01.example.com",
            region="US",
            enable_proxy=True,
            proxy_type="mixed",
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )["proxies"]
    assert [proxy["name"] for proxy in proxies] == [
        "selfhost-US-node01-alice-http",
        "selfhost-US-node01-alice-socks5",
    ]
    assert proxies[0]["type"] == "http"
    assert proxies[1]["type"] == "socks5"
    assert proxies[1]["udp"] is False


def test_proxy_client_nodes_can_be_plain() -> None:
    proxies = mihomo_server_client_proxies(
        server_spec(
            hostname="node01.example.com",
            region="US",
            enable_proxy=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
            proxy_tls=False,
        )
    )["proxies"]
    for proxy in proxies:
        assert "tls" not in proxy
        assert "sni" not in proxy
        assert "skip-cert-verify" not in proxy


def test_proxy_client_nodes_are_chain_only() -> None:
    proxies = mihomo_server_client_proxies(
        server_spec(
            hostname="node01.example.com",
            region="US",
            enable_proxy=True,
            proxy_users=[{"name": "alice", "password": "proxy-pw"}],
        )
    )["proxies"]
    with pytest.raises(AnsibleFilterError, match="requires a dialer-proxy"):
        mihomo_selfhost_proxies({"proxies": proxies, "selfhost_pattern": "selfhost|自建"})

    chained = mihomo_selfhost_proxies(
        {
            "proxies": proxies,
            "selfhost_pattern": "selfhost|自建",
            "chain": {
                "enabled": True,
                "protocols": ["http", "socks5"],
                "dialers": {"US": "🇺🇸 美国节点 - AUTO"},
            },
        }
    )["proxies"]
    assert [proxy["dialer-proxy"] for proxy in chained] == ["🇺🇸 美国节点 - AUTO"]


# ── cross-role contract ──────────────────────────────────────────────────────


def test_generated_nodes_carry_the_client_naming_tokens() -> None:
    # The client profiles match nodes by the `selfhost|自建` tag and a region
    # token; the region regexes live in the client profile templates, so the
    # mechanical region check runs there.  Here: both tokens must survive the
    # generation, and the names must pass the client-side tag validation.
    proxies = client_config()["proxies"]
    for proxy in proxies:
        assert "selfhost" in proxy["name"]
        assert "-US-" in proxy["name"]
    validated = mihomo_selfhost_proxies({"proxies": proxies, "selfhost_pattern": "selfhost|自建"})
    assert validated["proxies"] == proxies


def test_anytls_jls_multi_user_alpn_lists_are_independent() -> None:
    result = client_config(
        anytls_security_mode="jls",
        anytls_users=[
            {"name": "alice", "password": "pw1"},
            {"name": "bob", "password": "pw2"},
        ],
        anytls_jls_users=[
            {"name": "alice", "password": "jls1"},
            {"name": "bob", "password": "jls2"},
        ],
    )
    anytls_nodes = [proxy for proxy in result["proxies"] if proxy["type"] == "anytls"]
    assert len(anytls_nodes) == 2
    assert anytls_nodes[0]["alpn"] is not anytls_nodes[1]["alpn"]
    dumped = to_pretty_yaml(result)
    assert "&id" not in dumped
    assert "*id" not in dumped


@pytest.mark.parametrize("dest", ["www.microsoft.com:0", "www.microsoft.com:70000", "::1:443", "www.microsoft.com"])
def test_vless_reality_dest_validates_host_and_port(dest: str) -> None:
    with pytest.raises(AnsibleFilterError, match="vless_reality_dest"):
        mihomo_server_config(reality_protocols(vless_reality_dest=dest))


def test_client_proxies_validate_alpn_method_and_obfs_password() -> None:
    with pytest.raises(AnsibleFilterError, match="alpn must be a non-empty list"):
        client_config(alpn=[])
    with pytest.raises(AnsibleFilterError, match="shadowsocks_method"):
        client_config(shadowsocks_method="   ")
    with pytest.raises(AnsibleFilterError, match="hysteria2_obfs_password"):
        client_config(hysteria2_obfs_enabled=True, hysteria2_obfs_password="", hysteria2_masquerade_enabled=False)


def test_hysteria2_client_obfs_and_masquerade_are_mutually_exclusive() -> None:
    with pytest.raises(AnsibleFilterError, match="masquerade"):
        client_config(
            hysteria2_obfs_enabled=True,
            hysteria2_obfs_password="obfs-pw",
            hysteria2_masquerade_enabled=True,
        )


def test_user_names_strip_surrounding_whitespace() -> None:
    config = mihomo_server_config(
        server_spec(
            enable_trojan=True,
            trojan_users=[{"name": " alice ", "password": "pw"}],
        )
    )
    assert config["listeners"][0]["users"] == [{"username": "alice", "password": "pw"}]
    with pytest.raises(AnsibleFilterError, match="duplicates user name"):
        mihomo_server_config(
            server_spec(
                enable_trojan=True,
                trojan_users=[
                    {"name": "alice", "password": "pw1"},
                    {"name": " alice ", "password": "pw2"},
                ],
            )
        )
