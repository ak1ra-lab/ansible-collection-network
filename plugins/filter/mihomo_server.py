# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Ansible filter plugins: generate the mihomo server configuration.

The role ``ak1ra_lab.network.mihomo_server`` deploys mihomo on a VPS as a
proxy server (``listeners``) and writes the matching client artifact for the
``mihomo_client`` role.  This module owns the two structures that are painful
to keep consistent in YAML:

* ``mihomo_server_config`` - the full server configuration: per-protocol
  ``listeners`` entries where the user shape differs (shadowsocks is
  single-user, proxy/trojan/vless take a list, hysteria2/tuic/anytls take a
  username/uuid -> password mapping) and TLS fields are flat.
* ``mihomo_server_client_proxies`` - the clash-format client nodes, named
  ``<client_node_prefix>-<REGION>-<host>[-<user>]-<proto>`` (the default
  ``selfhost`` prefix is what the client's ``selfhost|自建`` tag and region
  regex groups pick up).  Hysteria2 port hopping switches the node from
  ``port`` to mihomo's ``ports`` plus ``hop-interval``.

TLS is manual certificate/key paths (mihomo has no built-in ACME), except
VLESS REALITY, which uses a borrowed ``dest`` handshake and an X25519
keypair instead of a certificate, and AnyTLS with ``security_mode: jls``,
which uses the JLS outer TLS layer and falls back to a real destination.
``mihomo_server_config`` validates that every certificate-using listener has
both paths set and that JLS has a complete, mutually consistent configuration.

The generic proxy listener is a chain landing candidate.  It is opt-in,
takes a users list, and can be wrapped in TLS with the same certificate/key
pair as the other listeners.  ``proxy_type`` selects HTTP, SOCKS5 or mixed on
one port; SOCKS5/mixed support UDP but the role keeps them TCP-only unless
``proxy_udp`` is enabled.  The generated client nodes are chain-only by
convention, so ``mihomo_client`` requires a ``dialer-proxy`` for them and a
plain proxy listener is never exposed directly through the airport.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Any, NoReturn

from ansible.errors import AnsibleFilterError

DOCUMENTATION = r"""
---
name: mihomo_server
short_description: Build mihomo server listeners and client nodes
description:
  - This file provides two filter plugins used by the mihomo server role.
  - C(mihomo_server_config) validates the role's server contract and returns
    the complete mihomo configuration with the per-protocol C(listeners)
    entries.
  - C(mihomo_server_client_proxies) returns the clash-format client nodes for
    the same server contract, named C(<prefix>-<REGION>-<host>[-<user>]-<proto>)
    so the mihomo client region groups pick them up.  With Hysteria2 port
    hopping enabled, the node uses C(ports) and C(hop-interval) instead of
    C(port).
  - The canonical input contract, including listener, TLS, REALITY, JLS, and
    padding options, is defined by the role's argument specs in
    C(roles/mihomo_server/meta/argument_specs.yml) and rendered in the
    generated role reference.
options:
  config:
    description:
      - Server mapping assembled by the role (and, for the client filter,
        extended with C(hostname), C(region), and C(client_node_prefix)).
    type: dict
    required: true
author:
  - ak1ra
"""

EXAMPLES = r"""
- name: Render the server configuration
  ansible.builtin.set_fact:
    mihomo_server_config_rendered: >-
      {{ mihomo_server_spec | ak1ra_lab.network.mihomo_server_config }}

- name: Render the clash-format client nodes
  ansible.builtin.set_fact:
    mihomo_server_client_nodes: >-
      {{ mihomo_server_spec
         | ansible.builtin.combine({'hostname': mihomo_server_hostname,
                    'region': mihomo_server_client_node_region,
                    'client_node_prefix': mihomo_server_client_node_prefix})
         | ak1ra_lab.network.mihomo_server_client_proxies }}
"""

RETURN = r"""
_raw:
  description:
    - The server configuration mapping for C(mihomo_server_config), or a
      mapping with a C(proxies) list for C(mihomo_server_client_proxies).
  type: dict
  returned: always
"""

# Fixed listener order and the per-protocol facts the generation branches on.
# The fallback defaults below mirror roles/mihomo_server/defaults/main.yml;
# the role passes its full spec, so they only cover direct filter calls.
PROTOCOLS = ("shadowsocks", "trojan", "hysteria2", "vless", "tuic", "anytls", "proxy")
TLS_PROTOCOLS = ("trojan", "hysteria2", "vless", "tuic", "anytls", "proxy")
PASSWORD_PROTOCOLS = ("trojan", "hysteria2", "tuic", "anytls", "proxy")
UUID_PROTOCOLS = ("vless", "tuic")
PROXY_TYPES = ("http", "socks", "mixed")
LISTENER_TAGS = {
    "shadowsocks": "ss-in",
    "trojan": "trojan-in",
    "hysteria2": "hysteria2-in",
    "vless": "vless-in",
    "tuic": "tuic-in",
    "anytls": "anytls-in",
    "proxy": "proxy-in",
}
ANYTLS_SECURITY_MODES = ("certificate", "jls")
# mihomo clamps a Hysteria2 hop interval below 5 seconds to 5; reject such a
# value up front instead of silently changing the client behaviour.
HYSTERIA2_MIN_HOP_INTERVAL = 5
HYSTERIA2_MAX_HOP_INTERVAL = 65535

_BASE_DEFAULTS: dict[str, Any] = {
    "log_level": "warning",
    "listen": "0.0.0.0",
    "enable_shadowsocks": True,
    "shadowsocks_port": 9442,
    "shadowsocks_method": "2022-blake3-aes-128-gcm",
    "shadowsocks_password": "",
    "enable_trojan": False,
    "trojan_port": 9443,
    "trojan_users": [],
    "enable_hysteria2": True,
    "hysteria2_port": 9444,
    "hysteria2_users": [],
    "hysteria2_up_mbps": 0,
    "hysteria2_down_mbps": 0,
    "hysteria2_obfs_enabled": False,
    "hysteria2_obfs_password": "",
    "hysteria2_masquerade_enabled": True,
    "hysteria2_masquerade_url": "https://www.bing.com",
    "hysteria2_port_hopping_enabled": False,
    "hysteria2_port_hopping_range": "20000-20100",
    "hysteria2_port_hopping_interval": "15-45",
    "enable_vless": True,
    "vless_port": 9445,
    "vless_users": [],
    "vless_flow": "xtls-rprx-vision",
    "vless_reality_enabled": True,
    "vless_reality_dest": "www.debian.org:443",
    "vless_reality_private_key": "",
    "vless_reality_public_key": "",
    "vless_reality_short_id": "",
    "vless_reality_server_names": [],
    "vless_reality_client_fingerprint": "chrome",
    "vless_reality_support_x25519mlkem768": False,
    "enable_tuic": False,
    "tuic_port": 9446,
    "tuic_users": [],
    "tuic_congestion_control": "bbr",
    "enable_anytls": True,
    "anytls_port": 9447,
    "anytls_users": [],
    "anytls_security_mode": "certificate",
    "anytls_jls_dest": "www.debian.org:443",
    "anytls_jls_sni": "",
    "anytls_jls_alpn": ["h2", "http/1.1"],
    "anytls_jls_users": [],
    "anytls_jls_rate_limit": 0,
    "anytls_padding_scheme": "",
    "anytls_client_fingerprint": "chrome",
    "anytls_idle_session_check_interval": 30,
    "anytls_idle_session_timeout": 30,
    "anytls_min_idle_session": 0,
    "enable_proxy": False,
    "proxy_type": "socks",
    "proxy_port": 9448,
    "proxy_udp": False,
    "proxy_users": [],
    "proxy_tls": True,
    "tls_certificate_path": "",
    "tls_key_path": "",
    "external_controller": "",
    "external_controller_secret": "",
    "alpn": ["h3"],
    "extra_listeners": [],
}


@dataclass(frozen=True)
class _JlsSettings:
    dest: str
    sni: str
    alpn: list[str]
    users: list[dict[str, Any]]
    rate_limit: int


def _fail(message: str) -> NoReturn:
    raise AnsibleFilterError(f"mihomo_server: {message}")


def _populate(config: Any, **overrides: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        _fail(f"expected a mapping of server options, got {type(config).__name__}")
    merged = {key: list(value) if isinstance(value, list) else value for key, value in _BASE_DEFAULTS.items()}
    merged.update(overrides)
    merged.update(config)
    return merged


def _truthy(value: Any) -> bool:
    """Ansible-style truthiness for switches that may arrive as 'false'."""
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "no", "off", "0")
    return bool(value)


def _enabled(config: dict[str, Any]) -> list[str]:
    enabled = [name for name in PROTOCOLS if _truthy(config[f"enable_{name}"])]
    if not enabled:
        _fail("at least one protocol must be enabled")
    return enabled


def _alpn(config: dict[str, Any]) -> list[str]:
    alpn = config["alpn"]
    if not isinstance(alpn, list) or not alpn:
        _fail("alpn must be a non-empty list of protocol names")
    return list(alpn)


def _validate_port(config: dict[str, Any], protocol: str) -> None:
    port = config[f"{protocol}_port"]
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        _fail(f"{protocol}_port must be an integer between 1 and 65535, got {port!r}")


def _int_at_least(config: dict[str, Any], key: str, minimum: int) -> int:
    value = config[key]
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        _fail(f"{key} must be an integer >= {minimum}, got {value!r}")
    return value


def _validate_hysteria2_obfs_masquerade(config: dict[str, Any]) -> None:
    if _truthy(config["hysteria2_obfs_enabled"]) and _truthy(config["hysteria2_masquerade_enabled"]):
        _fail(
            "hysteria2_obfs_enabled and hysteria2_masquerade_enabled cannot both be enabled: "
            "salamander obfuscation breaks standard QUIC, so HTTP/3 masquerade is unreachable"
        )


def _parse_int_range(
    value: Any,
    key: str,
    *,
    minimum: int,
    maximum: int,
    noun: str,
    example: str,
    unit: str = "",
) -> tuple[int, int, str]:
    """Parse an integer or inclusive ``N-M`` range and canonicalize it."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        _fail(f"{key} must be a {noun} string, got {type(value).__name__}")
    value = value.strip()
    match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", value)
    if not match:
        _fail(f"{key} must be a single {noun} (e.g. {example}), got {value!r}")
    low = int(match.group(1))
    high = int(match.group(2) or low)
    if low < minimum:
        _fail(f"{key} must be at least {minimum}{unit}, got {value!r}")
    if low > high or high > maximum:
        _fail(f"{key} must satisfy {minimum} <= start <= end <= {maximum}{unit}, got {value!r}")
    return low, high, f"{low}-{high}" if low != high else str(low)


def _parse_port_range(value: Any, key: str) -> tuple[int, int, str]:
    return _parse_int_range(
        value,
        key,
        minimum=1,
        maximum=65535,
        noun="port or contiguous port range",
        example="20000-20100",
    )


def _hysteria2_hop_interval(config: dict[str, Any]) -> str:
    value = config["hysteria2_port_hopping_interval"]
    if value is None or (isinstance(value, str) and not value.strip()):
        value = "30"
    return _parse_int_range(
        value,
        "hysteria2_port_hopping_interval",
        minimum=HYSTERIA2_MIN_HOP_INTERVAL,
        maximum=HYSTERIA2_MAX_HOP_INTERVAL,
        noun="hop interval in seconds or range",
        example="15-45",
        unit=" seconds",
    )[2]


def _validate_hysteria2_port_hopping(
    config: dict[str, Any],
    enabled: list[str],
    ports: dict[int, str],
) -> tuple[str, str] | None:
    if not _truthy(config["hysteria2_port_hopping_enabled"]):
        return None
    if "hysteria2" not in enabled:
        _fail("hysteria2_port_hopping_enabled requires enable_hysteria2")
    low, high, canonical_range = _parse_port_range(
        config["hysteria2_port_hopping_range"], "hysteria2_port_hopping_range"
    )
    hop_interval = _hysteria2_hop_interval(config)
    for port, owner in ports.items():
        if owner == "hysteria2":
            continue
        if low <= port <= high:
            _fail(
                f"hysteria2_port_hopping_range {low}-{high} overlaps {owner} port {port}; "
                "the DNAT rule is UDP-only but the range must stay clear of every other listener"
            )
    return canonical_range, hop_interval


def _split_host_port(value: str, key: str) -> tuple[str, int]:
    host, separator, port_text = value.rpartition(":")
    if not separator or not port_text.isdigit():
        _fail(f"{key} must be host:port, got {value!r}")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    elif ":" in host:
        _fail(f"{key} must bracket IPv6 addresses as [addr]:port, got {value!r}")
    port = int(port_text)
    if not host or not 1 <= port <= 65535:
        _fail(f"{key} must be host:port with a port in 1..65535, got {value!r}")
    return host, port


def _reality_dest(config: dict[str, Any]) -> tuple[str, str]:
    raw = config["vless_reality_dest"]
    if not isinstance(raw, str):
        _fail(f"vless_reality_dest must be a string, got {type(raw).__name__}")
    dest = raw.strip()
    host, _port = _split_host_port(dest, "vless_reality_dest")
    return dest, host


def _reality_short_id(config: dict[str, Any]) -> str:
    short_id = str(config["vless_reality_short_id"]).strip()
    if not short_id or len(short_id) % 2 or not re.fullmatch(r"[0-9a-fA-F]{2,16}", short_id):
        _fail(f"vless_reality_short_id must be even-length hex (2-16 chars), got {short_id!r}")
    return short_id


def _reality_server_names(config: dict[str, Any], dest_host: str) -> list[str]:
    names = config["vless_reality_server_names"]
    if not isinstance(names, list):
        _fail("vless_reality_server_names must be a list")
    cleaned: list[str] = []
    for index, name in enumerate(names):
        if not isinstance(name, str) or not name.strip():
            _fail(f"vless_reality_server_names[{index}] must be a non-empty string")
        value = name.strip()
        if any(char.isspace() for char in value):
            _fail(f"vless_reality_server_names[{index}] must not contain whitespace, got {value!r}")
        cleaned.append(value)
    return cleaned or [dest_host]


def _anytls_security_mode(config: dict[str, Any], enabled: list[str]) -> str:
    mode = str(config["anytls_security_mode"]).strip().lower()
    if mode not in ANYTLS_SECURITY_MODES:
        _fail(f"anytls_security_mode must be one of {', '.join(ANYTLS_SECURITY_MODES)}, got {mode!r}")
    if "anytls" not in enabled and mode != "certificate":
        _fail("anytls_security_mode is jls but enable_anytls is false")
    return mode


def _proxy_type(config: dict[str, Any]) -> str:
    proxy_type = str(config["proxy_type"]).strip().lower()
    if proxy_type not in PROXY_TYPES:
        _fail(f"proxy_type must be one of {', '.join(PROXY_TYPES)}, got {proxy_type!r}")
    return proxy_type


def _validate_tls(config: dict[str, Any], enabled: list[str], anytls_mode: str) -> None:
    reality = _truthy(config["vless_reality_enabled"])
    needs_tls = [
        name
        for name in enabled
        if name in TLS_PROTOCOLS
        and not (name == "vless" and reality)
        and not (name == "anytls" and anytls_mode == "jls")
        and not (name == "proxy" and not _truthy(config["proxy_tls"]))
    ]
    if not needs_tls:
        return
    certificate = config["tls_certificate_path"]
    private_key = config["tls_key_path"]
    if not isinstance(certificate, str) or not certificate.strip():
        certificate = ""
    if not isinstance(private_key, str) or not private_key.strip():
        private_key = ""
    if not certificate or not private_key:
        _fail(
            f"{', '.join(needs_tls)} enabled but tls_certificate_path / "
            f"tls_key_path are not both set (mihomo has no built-in ACME; "
            f"provide PEM paths)"
        )


def _validate_user_list(
    users: Any,
    key: str,
    *,
    empty_context: str,
    require_password: bool = False,
    require_uuid: bool = False,
) -> list[dict[str, Any]]:
    if not isinstance(users, list) or not users:
        _fail(f"{key} must be a non-empty list {empty_context}")
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for index, user in enumerate(users):
        if not isinstance(user, dict):
            _fail(f"{key}[{index}] must be a mapping")
        raw_name = user.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            _fail(f"{key}[{index}] requires a non-empty 'name'")
        name = raw_name.strip()
        if name in seen:
            _fail(f"{key}[{index}] duplicates user name {name!r}")
        seen.add(name)
        entry: dict[str, Any] = {"name": name}
        if require_password:
            password = user.get("password")
            if not isinstance(password, str) or not password.strip():
                _fail(f"{key}[{index}] requires a non-empty 'password'")
            entry["password"] = password
        if require_uuid:
            uuid = user.get("uuid")
            if not isinstance(uuid, str) or not uuid.strip():
                _fail(f"{key}[{index}] requires a non-empty 'uuid'")
            entry["uuid"] = uuid.strip()
        normalized.append(entry)
    return normalized


def _users(config: dict[str, Any], protocol: str) -> list[dict[str, Any]]:
    return _validate_user_list(
        config[f"{protocol}_users"],
        f"{protocol}_users",
        empty_context=f"when {protocol} is enabled",
        require_password=protocol in PASSWORD_PROTOCOLS,
        require_uuid=protocol in UUID_PROTOCOLS,
    )


def _tls_fields(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "certificate": config["tls_certificate_path"],
        "private-key": config["tls_key_path"],
    }


def _jls_settings(config: dict[str, Any], anytls_users: list[dict[str, Any]]) -> _JlsSettings:
    raw_dest = config["anytls_jls_dest"]
    if not isinstance(raw_dest, str):
        _fail(f"anytls_jls_dest must be a string, got {type(raw_dest).__name__}")
    dest = raw_dest.strip()
    dest_host, _port = _split_host_port(dest, "anytls_jls_dest")

    raw_sni = config["anytls_jls_sni"]
    if not isinstance(raw_sni, str):
        _fail(f"anytls_jls_sni must be a string, got {type(raw_sni).__name__}")
    sni = raw_sni.strip() or dest_host
    if any(char.isspace() for char in sni) or ":" in sni:
        _fail(f"anytls_jls_sni must be a DNS name without whitespace or port, got {sni!r}")
    try:
        ipaddress.ip_address(sni)
    except ValueError:
        pass
    else:
        _fail(
            "anytls_jls_sni must be a DNS name, not an IP address; set "
            "anytls_jls_sni explicitly when anytls_jls_dest uses an IP host"
        )

    raw_alpn = config["anytls_jls_alpn"]
    if not isinstance(raw_alpn, list) or not raw_alpn:
        _fail("anytls_jls_alpn must be a non-empty list of protocol names")
    alpn: list[str] = []
    for index, value in enumerate(raw_alpn):
        if not isinstance(value, str) or not value.strip():
            _fail(f"anytls_jls_alpn[{index}] must be a non-empty string")
        cleaned = value.strip()
        if any(char.isspace() for char in cleaned):
            _fail(f"anytls_jls_alpn[{index}] must not contain whitespace, got {cleaned!r}")
        alpn.append(cleaned)

    jls_users = _validate_user_list(
        config["anytls_jls_users"],
        "anytls_jls_users",
        empty_context="when anytls_security_mode is jls",
        require_password=True,
    )
    jls_names = {user["name"] for user in jls_users}
    missing = [user["name"] for user in anytls_users if user["name"] not in jls_names]
    if missing:
        _fail(
            "anytls_security_mode is jls but anytls_jls_users has no credential for "
            f"AnyTLS user(s): {', '.join(missing)}"
        )
    rate_limit = _int_at_least(config, "anytls_jls_rate_limit", 0)
    return _JlsSettings(dest=dest, sni=sni, alpn=alpn, users=jls_users, rate_limit=rate_limit)


def _padding_scheme(config: dict[str, Any]) -> str:
    scheme = config["anytls_padding_scheme"]
    if scheme is None:
        return ""
    if not isinstance(scheme, str):
        _fail(f"anytls_padding_scheme must be a string, got {type(scheme).__name__}")
    lines = [line.strip() for line in scheme.splitlines() if line.strip()]
    if not lines:
        return ""

    stop: int | None = None
    packets: set[int] = set()
    canonical: list[str] = []
    for line in lines:
        stop_match = re.fullmatch(r"stop\s*=\s*([0-9]+)", line)
        if stop_match:
            if stop is not None:
                _fail("anytls_padding_scheme must define stop= exactly once")
            stop = int(stop_match.group(1))
            canonical.append(f"stop={stop}")
            continue

        packet_match = re.fullmatch(r"([0-9]+)\s*=\s*(.+)", line)
        if not packet_match:
            _fail(f"anytls_padding_scheme has an invalid line: {line!r}")
        index = int(packet_match.group(1))
        if index in packets:
            _fail(f"anytls_padding_scheme defines packet {index} more than once")
        packets.add(index)

        rules = [rule.strip() for rule in packet_match.group(2).split(",")]
        if not rules or any(not rule for rule in rules):
            _fail(f"anytls_padding_scheme packet {index} has an empty rule")
        normalized: list[str] = []
        for rule in rules:
            if rule == "c":
                normalized.append("c")
                continue
            rule_match = re.fullmatch(r"([0-9]+)-([0-9]+)", rule)
            if not rule_match:
                _fail(f"anytls_padding_scheme packet {index} has an invalid rule {rule!r}; expected N-M or c")
            low, high = int(rule_match.group(1)), int(rule_match.group(2))
            if low <= 0 or high <= 0 or low > high:
                _fail(f"anytls_padding_scheme packet {index} has an invalid range {rule!r}; expected 1 <= min <= max")
            normalized.append(f"{low}-{high}")
        canonical.append(f"{index}={','.join(normalized)}")

    if stop is None:
        _fail("anytls_padding_scheme must define stop=N")
    for index in sorted(packets):
        if index >= stop:
            _fail(f"anytls_padding_scheme packet {index} is outside stop={stop}; packets at or above stop are ignored")
    return "\n".join(canonical)


def _shadowsocks_credentials(config: dict[str, Any]) -> tuple[str, str]:
    method = str(config["shadowsocks_method"]).strip()
    password = str(config["shadowsocks_password"]).strip()
    if not method:
        _fail("shadowsocks_method must not be empty")
    if not password:
        _fail("shadowsocks_password must not be empty (auto-generated by the role)")
    return method, password


def _hysteria2_obfs_password(config: dict[str, Any]) -> str:
    password = str(config["hysteria2_obfs_password"]).strip()
    if not password:
        _fail("hysteria2_obfs_enabled requires a non-empty hysteria2_obfs_password (auto-generated by the role)")
    return password


def _validate_ports_unique(config: dict[str, Any], enabled: list[str]) -> dict[int, str]:
    ports: dict[int, str] = {}
    for protocol in enabled:
        port = config[f"{protocol}_port"]
        if port in ports:
            _fail(
                f"{protocol}_port {port} is already used by {ports[port]}; enabled listeners must bind distinct ports"
            )
        ports[port] = protocol

    extra = config["extra_listeners"]
    if not isinstance(extra, list):
        _fail("extra_listeners must be a list of listener mappings")
    for index, listener in enumerate(extra):
        port = listener.get("port") if isinstance(listener, dict) else None
        if isinstance(port, bool) or not isinstance(port, int):
            continue
        if port in ports:
            _fail(
                f"extra_listeners[{index}] port {port} is already used by "
                f"{ports[port]}; enabled listeners must bind distinct ports"
            )
        ports[port] = f"extra_listeners[{index}]"
    return ports


def _shadowsocks_listener(config: dict[str, Any]) -> dict[str, Any]:
    method, password = _shadowsocks_credentials(config)
    return {
        "name": LISTENER_TAGS["shadowsocks"],
        "type": "shadowsocks",
        "listen": config["listen"],
        "port": config["shadowsocks_port"],
        "cipher": method,
        "password": password,
        "udp": True,
    }


def _trojan_listener(config: dict[str, Any]) -> dict[str, Any]:
    users = [{"username": user["name"], "password": user["password"]} for user in _users(config, "trojan")]
    return {
        "name": LISTENER_TAGS["trojan"],
        "type": "trojan",
        "listen": config["listen"],
        "port": config["trojan_port"],
        "users": users,
        **_tls_fields(config),
    }


def _hysteria2_listener(config: dict[str, Any], alpn: list[str]) -> dict[str, Any]:
    _validate_hysteria2_obfs_masquerade(config)
    listener: dict[str, Any] = {
        "name": LISTENER_TAGS["hysteria2"],
        "type": "hysteria2",
        "listen": config["listen"],
        "port": config["hysteria2_port"],
        "users": {user["name"]: user["password"] for user in _users(config, "hysteria2")},
    }
    up = config["hysteria2_up_mbps"]
    down = config["hysteria2_down_mbps"]
    if up or down:
        listener["up"] = up
        listener["down"] = down
        listener["ignore-client-bandwidth"] = False
    if _truthy(config["hysteria2_obfs_enabled"]):
        listener["obfs"] = "salamander"
        listener["obfs-password"] = _hysteria2_obfs_password(config)
    if _truthy(config["hysteria2_masquerade_enabled"]):
        listener["masquerade"] = config["hysteria2_masquerade_url"]
    listener["alpn"] = list(alpn)
    listener.update(_tls_fields(config))
    return listener


def _vless_listener(config: dict[str, Any]) -> dict[str, Any]:
    flow = str(config["vless_flow"]).strip()
    users: list[dict[str, Any]] = []
    for user in _users(config, "vless"):
        entry = {"username": user["name"], "uuid": user["uuid"]}
        if flow:
            entry["flow"] = flow
        users.append(entry)
    listener: dict[str, Any] = {
        "name": LISTENER_TAGS["vless"],
        "type": "vless",
        "listen": config["listen"],
        "port": config["vless_port"],
        "users": users,
    }
    if _truthy(config["vless_reality_enabled"]):
        dest, dest_host = _reality_dest(config)
        short_id = _reality_short_id(config)
        server_names = _reality_server_names(config, dest_host)
        private_key = str(config["vless_reality_private_key"]).strip()
        if not private_key:
            _fail("vless_reality_private_key must not be empty (generated by the role)")
        listener["reality-config"] = {
            "dest": dest,
            "private-key": private_key,
            "short-id": [short_id],
            "server-names": server_names,
        }
    else:
        listener.update(_tls_fields(config))
    return listener


def _tuic_listener(config: dict[str, Any], alpn: list[str]) -> dict[str, Any]:
    return {
        "name": LISTENER_TAGS["tuic"],
        "type": "tuic",
        "listen": config["listen"],
        "port": config["tuic_port"],
        "users": {user["uuid"]: user["password"] for user in _users(config, "tuic")},
        "congestion-controller": config["tuic_congestion_control"],
        "alpn": list(alpn),
        **_tls_fields(config),
    }


def _anytls_listener(config: dict[str, Any], mode: str) -> dict[str, Any]:
    users = _users(config, "anytls")
    listener: dict[str, Any] = {
        "name": LISTENER_TAGS["anytls"],
        "type": "anytls",
        "listen": config["listen"],
        "port": config["anytls_port"],
        "users": {user["name"]: user["password"] for user in users},
    }
    if mode == "jls":
        jls = _jls_settings(config, users)
        jls_config: dict[str, Any] = {
            "enable": True,
            "users": [{"username": user["name"], "password": user["password"]} for user in jls.users],
            "dest": jls.dest,
            "sni": jls.sni,
            "alpn": list(jls.alpn),
        }
        if jls.rate_limit:
            jls_config["rate-limit"] = jls.rate_limit
        listener["jls-config"] = jls_config
    else:
        listener.update(_tls_fields(config))
    padding_scheme = _padding_scheme(config)
    if padding_scheme:
        listener["padding-scheme"] = padding_scheme
    return listener


def _proxy_listener(config: dict[str, Any]) -> dict[str, Any]:
    proxy_type = _proxy_type(config)
    listener: dict[str, Any] = {
        "name": LISTENER_TAGS["proxy"],
        "type": proxy_type,
        "listen": config["listen"],
        "port": config["proxy_port"],
        "users": [{"username": user["name"], "password": user["password"]} for user in _users(config, "proxy")],
    }
    if proxy_type in ("socks", "mixed"):
        listener["udp"] = _truthy(config["proxy_udp"])
    if _truthy(config["proxy_tls"]):
        listener.update(_tls_fields(config))
    return listener


def _build_listeners(
    config: dict[str, Any], enabled: list[str], anytls_mode: str, alpn: list[str]
) -> list[dict[str, Any]]:
    ports = _validate_ports_unique(config, enabled)
    _validate_hysteria2_port_hopping(config, enabled, ports)

    builders = {
        "shadowsocks": lambda: _shadowsocks_listener(config),
        "trojan": lambda: _trojan_listener(config),
        "hysteria2": lambda: _hysteria2_listener(config, alpn),
        "vless": lambda: _vless_listener(config),
        "tuic": lambda: _tuic_listener(config, alpn),
        "anytls": lambda: _anytls_listener(config, anytls_mode),
        "proxy": lambda: _proxy_listener(config),
    }
    listeners = [builders[protocol]() for protocol in enabled]

    generated_names = {listener["name"] for listener in listeners}
    for index, listener in enumerate(config["extra_listeners"]):
        if not isinstance(listener, dict) or "name" not in listener or "type" not in listener:
            _fail(f"extra_listeners[{index}] requires 'name' and 'type'")
        if listener["name"] in generated_names:
            _fail(f"extra_listeners[{index}] name {listener['name']!r} is already used")
        generated_names.add(listener["name"])
        listeners.append(listener)
    return listeners


def mihomo_server_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the mihomo server configuration (``listeners`` schema).

    Args:
        config: mapping with ``enable_<protocol>`` / ``<protocol>_port`` /
            ``<protocol>_users`` / protocol options, plus ``log_level``,
            ``listen``, ``tls_certificate_path``, ``tls_key_path``,
            ``alpn``, ``external_controller`` and ``extra_listeners``.
            With ``vless_reality_enabled``, the vless listener uses
            ``vless_reality_dest``/``_private_key``/``_short_id``/
            ``_server_names`` instead of the certificate paths.  With
            ``anytls_security_mode: jls``, the anytls listener uses
            ``anytls_jls_dest``/``_sni``/``_alpn``/``_users`` and an optional
            ``_rate_limit`` instead of the certificate paths.

            ``anytls_padding_scheme`` is validated even though mihomo also
            validates it at listener startup; ``mihomo -t`` does not.

            ``hysteria2_obfs_enabled`` and ``hysteria2_masquerade_enabled``
            are mutually exclusive: salamander obfuscation breaks standard
            QUIC, so the HTTP/3 masquerade cannot be reached.

            With ``hysteria2_port_hopping_enabled``, the hysteria2 listener
            stays on ``hysteria2_port``; the role's nftables DNAT forwards
            ``hysteria2_port_hopping_range`` to it.  The range must be one
            contiguous range, must not overlap another listener port, and
            ``hysteria2_port_hopping_interval`` must be at least 5 seconds.

            Users use one uniform input shape for every protocol:
            ``[{name, password, uuid?}]`` - ``password`` is required for
            trojan/hysteria2/tuic/anytls/proxy, ``uuid`` for vless/tuic.  The
            output maps them to the per-protocol listener shape (shadowsocks
            itself is single-user and uses ``shadowsocks_password``).

            The generic proxy listener is opt-in.  ``proxy_type`` selects
            ``http``, ``socks`` or ``mixed``; ``proxy_tls`` adds the flat
            certificate/private-key fields.  SOCKS/mixed follow
            ``proxy_udp`` (default false, TCP-only) because a chain landing
            should not depend on the airport carrying UDP; HTTP has no UDP
            option.

    Returns:
        The server configuration mapping (``log-level``, ``listeners``,
        ``rules``, optional ``external-controller``).
    """
    c = _populate(config)
    alpn = _alpn(c)
    enabled = _enabled(c)
    for protocol in enabled:
        _validate_port(c, protocol)
    anytls_mode = _anytls_security_mode(c, enabled)
    _validate_tls(c, enabled, anytls_mode)
    listeners = _build_listeners(c, enabled, anytls_mode, alpn)

    result: dict[str, Any] = {
        "log-level": c["log_level"],
        "listeners": listeners,
        "rules": ["MATCH,DIRECT"],
    }
    if c["external_controller"]:
        result["external-controller"] = c["external_controller"]
    if c["external_controller_secret"]:
        result["secret"] = c["external_controller_secret"]
    return result


def _shadowsocks_client_proxies(config: dict[str, Any], prefix: str, hostname: str) -> list[dict[str, Any]]:
    method, password = _shadowsocks_credentials(config)
    return [
        {
            "name": f"{prefix}-ss",
            "type": "ss",
            "server": hostname,
            "port": config["shadowsocks_port"],
            "cipher": method,
            "password": password,
            "udp": True,
        }
    ]


def _trojan_client_proxies(config: dict[str, Any], prefix: str, hostname: str) -> list[dict[str, Any]]:
    return [
        {
            "name": f"{prefix}-{user['name']}-trojan",
            "type": "trojan",
            "server": hostname,
            "port": config["trojan_port"],
            "password": user["password"],
            "udp": True,
            "sni": hostname,
            "skip-cert-verify": False,
        }
        for user in _users(config, "trojan")
    ]


def _hysteria2_client_proxies(
    config: dict[str, Any],
    prefix: str,
    hostname: str,
    alpn: list[str],
    port_hopping: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    _validate_hysteria2_obfs_masquerade(config)
    obfs_enabled = _truthy(config["hysteria2_obfs_enabled"])
    obfs_password = _hysteria2_obfs_password(config) if obfs_enabled else ""
    proxies: list[dict[str, Any]] = []
    for user in _users(config, "hysteria2"):
        proxy: dict[str, Any] = {
            "name": f"{prefix}-{user['name']}-hy2",
            "type": "hysteria2",
            "server": hostname,
            "password": user["password"],
            "sni": hostname,
            "skip-cert-verify": False,
        }
        if port_hopping is not None:
            # mihomo ignores `port` when `ports` is present; emit only the
            # hop range so the generated node cannot silently fall back to
            # the fixed listener port.
            proxy["ports"], proxy["hop-interval"] = port_hopping
        else:
            proxy["port"] = config["hysteria2_port"]
        if obfs_enabled:
            proxy["obfs"] = "salamander"
            proxy["obfs-password"] = obfs_password
        proxy["alpn"] = list(alpn)
        proxies.append(proxy)
    return proxies


def _vless_client_proxies(config: dict[str, Any], prefix: str, hostname: str) -> list[dict[str, Any]]:
    flow = str(config["vless_flow"]).strip()
    reality = _truthy(config["vless_reality_enabled"])
    server_name = ""
    short_id = ""
    public_key = ""
    fingerprint = ""
    if reality:
        _dest, dest_host = _reality_dest(config)
        server_name = _reality_server_names(config, dest_host)[0]
        short_id = _reality_short_id(config)
        public_key = str(config["vless_reality_public_key"]).strip()
        if not public_key:
            _fail("vless_reality_public_key must not be empty (generated by the role)")
        fingerprint = str(config["vless_reality_client_fingerprint"]).strip()
        if not fingerprint:
            _fail("vless_reality_client_fingerprint must not be empty")

    proxies: list[dict[str, Any]] = []
    for user in _users(config, "vless"):
        proxy: dict[str, Any] = {
            "name": f"{prefix}-{user['name']}-vless",
            "type": "vless",
            "server": hostname,
            "port": config["vless_port"],
            "uuid": user["uuid"],
            "tls": True,
            "udp": True,
        }
        if reality:
            proxy["servername"] = server_name
            proxy["client-fingerprint"] = fingerprint
            reality_opts: dict[str, Any] = {
                "public-key": public_key,
                "short-id": short_id,
            }
            if _truthy(config["vless_reality_support_x25519mlkem768"]):
                reality_opts["support-x25519mlkem768"] = True
            proxy["reality-opts"] = reality_opts
        else:
            proxy["servername"] = hostname
            proxy["skip-cert-verify"] = False
        if flow:
            proxy["flow"] = flow
        proxies.append(proxy)
    return proxies


def _tuic_client_proxies(config: dict[str, Any], prefix: str, hostname: str, alpn: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "name": f"{prefix}-{user['name']}-tuic",
            "type": "tuic",
            "server": hostname,
            "port": config["tuic_port"],
            "uuid": user["uuid"],
            "password": user["password"],
            "congestion-controller": config["tuic_congestion_control"],
            "udp": True,
            "sni": hostname,
            "skip-cert-verify": False,
            "alpn": list(alpn),
        }
        for user in _users(config, "tuic")
    ]


def _anytls_client_proxies(config: dict[str, Any], prefix: str, hostname: str, mode: str) -> list[dict[str, Any]]:
    fingerprint = str(config["anytls_client_fingerprint"]).strip()
    if not fingerprint:
        _fail("anytls_client_fingerprint must not be empty")
    check_interval = _int_at_least(config, "anytls_idle_session_check_interval", 1)
    timeout = _int_at_least(config, "anytls_idle_session_timeout", 1)
    min_idle = _int_at_least(config, "anytls_min_idle_session", 0)
    users = _users(config, "anytls")
    jls = _jls_settings(config, users) if mode == "jls" else None
    jls_credentials = {user["name"]: user["password"] for user in jls.users} if jls is not None else {}

    proxies: list[dict[str, Any]] = []
    for user in users:
        proxy: dict[str, Any] = {
            "name": f"{prefix}-{user['name']}-anytls",
            "type": "anytls",
            "server": hostname,
            "port": config["anytls_port"],
            "password": user["password"],
            "udp": True,
            "sni": hostname,
            "skip-cert-verify": False,
            "client-fingerprint": fingerprint,
            "idle-session-check-interval": check_interval,
            "idle-session-timeout": timeout,
            "min-idle-session": min_idle,
        }
        if jls is not None:
            proxy["sni"] = jls.sni
            proxy["alpn"] = list(jls.alpn)
            proxy["jls-opts"] = {
                "username": user["name"],
                "password": jls_credentials[user["name"]],
            }
        proxies.append(proxy)
    return proxies


def _proxy_client_proxies(config: dict[str, Any], prefix: str, hostname: str) -> list[dict[str, Any]]:
    proxy_type = _proxy_type(config)
    proxy_tls = _truthy(config["proxy_tls"])
    proxy_udp = _truthy(config["proxy_udp"])
    client_types = ("http", "socks5") if proxy_type == "mixed" else (("http",) if proxy_type == "http" else ("socks5",))

    proxies: list[dict[str, Any]] = []
    for user in _users(config, "proxy"):
        for node_type in client_types:
            proxy: dict[str, Any] = {
                "name": f"{prefix}-{user['name']}-{node_type}",
                "type": node_type,
                "server": hostname,
                "port": config["proxy_port"],
                "username": user["name"],
                "password": user["password"],
            }
            if node_type == "socks5":
                proxy["udp"] = proxy_udp
            if proxy_tls:
                proxy["tls"] = True
                proxy["sni"] = hostname
                proxy["skip-cert-verify"] = False
            proxies.append(proxy)
    return proxies


def mihomo_server_client_proxies(
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the clash-format client nodes for a mihomo server.

    Node names follow the naming contract consumed by the client profile:
    ``<client_node_prefix>-<REGION>-<host>[-<user>]-<proto>`` - the
    ``selfhost`` prefix (default) and the region token (e.g. ``US``) are what
    make the node appear in the client's region groups; the optional
    selfhost-tier profile also uses the prefix for its ``*-自建`` groups.

    shadowsocks is single-user, so it emits exactly one ``-ss`` node using
    the server password; every other protocol emits one node per user.

    Hysteria2 bandwidth is deliberately **not** emitted on the client nodes:
    the ``up``/``down`` values on the server listener are per-client Brutal
    caps (server upload/download direction, not the client's), and copying
    them into the client made asymmetric links impossible to express and
    forced every client into Brutal at an arbitrary rate.  A client node
    without bandwidth lets mihomo fall back to BBR; clients that want Brutal
    set their own ``up``/``down`` in the client profile.

    With ``hysteria2_port_hopping_enabled``, the Hysteria2 node emits
    ``ports`` (the hop range) and ``hop-interval`` instead of ``port``:
    mihomo ignores ``port`` when ``ports`` is set, and the server-side DNAT
    rule forwards the range to the fixed ``hysteria2_port``.

    AnyTLS nodes carry ``client-fingerprint`` and the idle-session knobs from
    the ``anytls_*`` keys; an empty fingerprint keeps mihomo's fallback to
    Go's standard-library TLS, which is rarely what a browser looks like.
    With ``anytls_security_mode: jls`` the node's ``sni`` is the JLS SNI (not
    the server hostname), ``alpn`` mirrors the JLS ALPN list, and the
    ``jls-opts`` credentials are the separate JLS user, matched to the AnyTLS
    user by name.

    The generic proxy listener emits the client node for its
    ``proxy_type``: one HTTP node for ``http``, one SOCKS5 node for ``socks``,
    and both for ``mixed``.  The HTTP node has no UDP; the SOCKS5 node carries
    ``udp`` from ``proxy_udp`` (default false).  With ``proxy_tls`` they carry
    ``tls: true``, the server hostname as ``sni`` and
    ``skip-cert-verify: false``; the client role then forces a
    ``dialer-proxy`` on them so they are never selected directly.

    Args:
        config: the server mapping (as for ``mihomo_server_config``) plus
            ``hostname``, ``region`` and ``client_node_prefix``.  With
            ``vless_reality_enabled``, the vless node carries
            ``reality-opts`` and uses the first
            ``vless_reality_server_names`` entry as its ``servername``.
            ``vless_reality_support_x25519mlkem768`` adds
            ``reality-opts.support-x25519mlkem768: true`` so the client
            advertises the post-quantum hybrid key exchange.

    Returns:
        ``{"proxies": [...]}`` - the ``providers/selfhost.yaml`` artifact.
    """
    c = _populate(config, hostname="", region="", client_node_prefix="selfhost")
    alpn = _alpn(c)

    hostname = str(c["hostname"]).strip()
    if not hostname:
        _fail("hostname is required to name the generated client nodes")
    region = str(c["region"]).strip()
    if not region or any(char.isspace() for char in region):
        _fail(
            f"region must be a non-empty token without whitespace that the "
            f"client region regex can match (e.g. 'US', 'HK'), got {region!r}"
        )
    client_node_prefix = str(c["client_node_prefix"]).strip()
    if not client_node_prefix:
        _fail("client_node_prefix must not be empty")
    server_short = hostname.split(".", maxsplit=1)[0]
    prefix = f"{client_node_prefix}-{region}-{server_short}"

    enabled = _enabled(c)
    for protocol in enabled:
        _validate_port(c, protocol)
    anytls_mode = _anytls_security_mode(c, enabled)
    ports = _validate_ports_unique(c, enabled)
    port_hopping = _validate_hysteria2_port_hopping(c, enabled, ports)

    builders = {
        "shadowsocks": lambda: _shadowsocks_client_proxies(c, prefix, hostname),
        "trojan": lambda: _trojan_client_proxies(c, prefix, hostname),
        "hysteria2": lambda: _hysteria2_client_proxies(c, prefix, hostname, alpn, port_hopping),
        "vless": lambda: _vless_client_proxies(c, prefix, hostname),
        "tuic": lambda: _tuic_client_proxies(c, prefix, hostname, alpn),
        "anytls": lambda: _anytls_client_proxies(c, prefix, hostname, anytls_mode),
        "proxy": lambda: _proxy_client_proxies(c, prefix, hostname),
    }
    proxies: list[dict[str, Any]] = []
    for protocol in enabled:
        proxies.extend(builders[protocol]())
    return {"proxies": proxies}


class FilterModule:
    """Ansible filter plugin registration for the mihomo server."""

    def filters(self) -> dict[str, Any]:
        return {
            "mihomo_server_config": mihomo_server_config,
            "mihomo_server_client_proxies": mihomo_server_client_proxies,
        }
