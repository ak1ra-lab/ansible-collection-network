# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Ansible filter plugins: normalize mihomo/clash providers and nodes.

* ``mihomo_proxy_providers`` - normalizes the airport subscription mapping
  (``proxy-providers``): an ``http`` provider without an explicit ``path``
  gets the conventional ``<provider_root>/<name>.yaml`` cache path, and the
  ``selfhost`` file provider is injected last, matching the profile's
  group contract.  Set ``include_selfhost: false`` for renders that inline
  the self-hosted nodes under ``proxies`` instead (the subscription
  artifact).
* ``mihomo_selfhost_proxies`` - validates the self-hosted node list against
  the naming contract: every node must carry the self-hosted tag
  (``selfhost|自建`` by default) or it silently disappears from the
  ``*-自建`` groups of the selfhost-tier profile (verified the hard way in
  the mihomo-setup deployment); the plain profile merges the nodes into the
  normal region groups by region token.  Names must be unique and non-empty.
  A ``regions`` list may additionally require a region-regex match
  (catch-all entries with ``catch_all: true`` are skipped: their regex
  matches every node by construction and would turn the check into a no-op);
  it is optional because the region regexes live in the profile templates,
  not in role variables.

The spec for ``mihomo_selfhost_proxies`` is ``proxies`` plus the
``selfhost_pattern`` (and optionally ``regions``) of the profile.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, NoReturn

from ansible.errors import AnsibleFilterError

DOCUMENTATION = r"""
---
name: mihomo_providers
short_description: Normalize mihomo providers and self-hosted nodes
description:
  - This file provides two filter plugins used by the mihomo client profile.
  - C(mihomo_proxy_providers) normalizes the C(proxy-providers) mapping. It
    adds the conventional cache path to HTTP providers that do not set one,
    and appends the reserved self-hosted file provider last unless
    C(include_selfhost) is false.
  - C(mihomo_selfhost_proxies) validates the self-hosted node list against
    the naming contract used by the profile's region groups. It rejects
    missing or duplicate names, nodes that do not carry the self-hosted tag,
    and nodes that match no configured region regex. With C(chain), it clones
    nodes whose type is listed in C(protocols) into C(<name><suffix>)
    variants with a C(dialer-proxy). C(http) and C(socks5) entries are
    chain-only; C(dialer-proxy) is written on the original node and no direct
    variant is emitted.
options:
  config:
    description:
      - Filter input mapping.
      - For C(mihomo_proxy_providers), the mapping contains C(providers),
        optional C(provider_root), optional C(selfhost_provider), and
        optional C(include_selfhost) (default true).
      - For C(mihomo_selfhost_proxies), the mapping contains C(proxies),
        C(selfhost_pattern), optional C(regions), and optional C(chain)
        (C(enabled), C(protocols), C(suffix), C(dialers), C(default_dialer),
        and C(udp)).
    type: dict
    required: true
author:
  - ak1ra
"""

EXAMPLES = r"""
- name: Normalize the subscription providers and append the self-hosted file
  ansible.builtin.set_fact:
    proxy_providers: >-
      {{ {'providers': mihomo_client_proxy_providers,
          'provider_root': '/etc/mihomo/providers',
          'selfhost_provider': 'selfhost'}
         | ak1ra_lab.network.mihomo_proxy_providers }}

- name: Validate the self-hosted nodes before rendering the provider file
  ansible.builtin.set_fact:
    selfhost_provider: >-
      {{ {'proxies': mihomo_client_selfhost_proxies,
          'selfhost_pattern': 'selfhost|自建',
          'regions': profile_regions,
          'chain': {'enabled': true,
                    'protocols': ['ss', 'http', 'socks5'],
                    'suffix': '-chain',
                    'dialers': {'US': '🇺🇸 美国节点 - AUTO'},
                    'default_dialer': '🚀 所有节点 - AUTO',
                    'udp': false}}
         | ak1ra_lab.network.mihomo_selfhost_proxies }}
"""

RETURN = r"""
_raw:
  description:
    - The normalized provider mapping for C(mihomo_proxy_providers), or a
      mapping with a C(proxies) list for C(mihomo_selfhost_proxies).
  type: dict
  returned: always
"""


# Plain HTTP/SOCKS5 listeners must never be selectable directly.  They are
# chain-only whenever their type is listed in chain.protocols.
CHAIN_ONLY_PROTOCOLS = ("http", "socks5")
# Protocols whose `udp` flag can follow the unified chain.udp switch.  HTTP has
# no UDP; hysteria2/tuic are UDP transports rather than optional-UDP proxies.
UDP_SWITCH_PROTOCOLS = ("ss", "ssr", "vmess", "vless", "trojan", "socks5")


@dataclass(frozen=True)
class _ChainSettings:
    enabled: bool
    protocols: frozenset[str]
    suffix: str
    dialers: dict[str, str]
    default_dialer: str
    udp: bool


def _fail(message: str) -> NoReturn:
    raise AnsibleFilterError(f"mihomo_providers: {message}")


def _truthy(value: Any) -> bool:
    """Ansible-style truthiness for switches that may arrive as strings."""
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "no", "off", "0")
    return bool(value)


def _string_list(value: Any, key: str) -> list[str]:
    """Validate a list of non-empty protocol names and normalize them."""
    if value is None:
        return []
    if not isinstance(value, list):
        _fail(f"{key} must be a list of protocol names")
    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            _fail(f"{key}[{index}] must be a non-empty protocol name")
        item = item.strip().lower()
        if item not in result:
            result.append(item)
    return result


def _compile_pattern(value: Any, key: str) -> re.Pattern[str] | None:
    """Compile an optional regex, returning None for an empty value."""
    if not isinstance(value, str):
        _fail(f"{key} must be a string")
    value = value.strip()
    if not value:
        return None
    try:
        return re.compile(value)
    except re.error as exc:
        _fail(f"{key} regex failed validation: {exc}")


def _non_empty_option(config: dict[str, Any], key: str, default: str) -> str:
    raw = config.get(key, default)
    if raw is None:
        return default
    if not isinstance(raw, str) or not raw.strip():
        _fail(f"{key} must be a non-empty string")
    return raw.strip()


def _chain_settings(
    raw: Any,
    selfhost_pattern: re.Pattern[str] | None,
) -> _ChainSettings:
    """Validate the optional chain expansion settings.

    The defaults keep the feature off and keep HTTP/SOCKS5 chain-only, so an
    unconfigured plain proxy node fails instead of silently writing a direct
    listener.
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        _fail("chain must be a mapping")

    suffix = raw.get("suffix", "-chain")
    if not isinstance(suffix, str):
        _fail("chain.suffix must be a string")
    suffix = suffix.strip()
    if len(suffix) < 2 or not suffix.startswith("-") or any(char.isspace() for char in suffix):
        _fail(f"chain.suffix must start with '-' and contain no whitespace, got {suffix!r}")

    dialers = raw.get("dialers", {})
    if not isinstance(dialers, dict):
        _fail("chain.dialers must be a mapping of region token to dialer group")
    normalized_dialers: dict[str, str] = {}
    for key, value in dialers.items():
        if not isinstance(key, str) or not key.strip():
            _fail("chain.dialers keys must be non-empty region tokens")
        if not isinstance(value, str) or not value.strip():
            _fail(f"chain.dialers[{key!r}] must be a non-empty dialer group name")
        value = value.strip()
        if selfhost_pattern and selfhost_pattern.search(value):
            _fail(
                f"chain.dialers[{key!r}] points at a self-hosted group ({value!r}); "
                "a dialer must be an airport group, otherwise the chain recurses"
            )
        region = key.strip().upper()
        if region in normalized_dialers:
            _fail(f"chain.dialers defines region {region!r} more than once")
        normalized_dialers[region] = value

    default_dialer = raw.get("default_dialer", "")
    if not isinstance(default_dialer, str):
        _fail("chain.default_dialer must be a string")
    default_dialer = default_dialer.strip()
    if default_dialer and selfhost_pattern and selfhost_pattern.search(default_dialer):
        _fail(
            f"chain.default_dialer points at a self-hosted group ({default_dialer!r}); "
            "a dialer must be an airport group, otherwise the chain recurses"
        )

    return _ChainSettings(
        enabled=_truthy(raw.get("enabled", False)),
        protocols=frozenset(_string_list(raw.get("protocols", ["http", "socks5"]), "chain.protocols")),
        suffix=suffix,
        dialers=normalized_dialers,
        default_dialer=default_dialer,
        udp=_truthy(raw.get("udp", False)),
    )


def _dialer_for(name: str, chain: _ChainSettings) -> str:
    """Pick the region dialer for a node name, with the default as fallback."""
    for part in name.split("-"):
        region = part.strip().upper()
        if region and region in chain.dialers:
            return chain.dialers[region]
    return chain.default_dialer


def _chain_proxy(
    proxy: dict[str, Any],
    chain: _ChainSettings,
    selfhost_pattern: re.Pattern[str] | None,
    used_names: set[str],
) -> list[dict[str, Any]]:
    """Apply the direct/chain policy to one validated self-hosted node."""
    name = str(proxy["name"])
    node_type = str(proxy.get("type", "")).strip().lower()
    listed = node_type in chain.protocols
    chain_only = listed and node_type in CHAIN_ONLY_PROTOCOLS
    existing = proxy.get("dialer-proxy")

    if existing is not None:
        if not isinstance(existing, str) or not existing.strip():
            _fail(f"self-hosted node {name!r} has an empty 'dialer-proxy'")
        existing = existing.strip()
        if selfhost_pattern and selfhost_pattern.search(existing):
            _fail(
                f"self-hosted node {name!r} has dialer-proxy {existing!r}, which matches "
                "the self-hosted tag; a chain target must be an airport group"
            )
        if chain_only and existing.upper() == "DIRECT":
            _fail(
                f"self-hosted node {name!r} is a {node_type} landing and must be chained; "
                "'dialer-proxy: DIRECT' would expose the proxy listener directly"
            )
        return [proxy]

    if not listed:
        return [proxy]

    if chain_only:
        dialer = _dialer_for(name, chain)
        if not dialer:
            _fail(
                f"self-hosted node {name!r} is a {node_type} landing and requires a "
                "dialer-proxy; add it to chain.protocols only with chain.dialers or "
                "chain.default_dialer configured, or set dialer-proxy explicitly"
            )
        result = dict(proxy)
        result["dialer-proxy"] = dialer
        if node_type in UDP_SWITCH_PROTOCOLS:
            result["udp"] = chain.udp
        return [result]

    if not chain.enabled:
        return [proxy]

    if name.endswith(chain.suffix):
        _fail(
            f"self-hosted node {name!r} already ends with chain.suffix {chain.suffix!r} "
            "but has no dialer-proxy; remove the duplicate suffix or set dialer-proxy explicitly"
        )

    dialer = _dialer_for(name, chain)
    if not dialer:
        _fail(
            f"self-hosted node {name!r} needs a chain dialer but matches no "
            "chain.dialers region and chain.default_dialer is empty"
        )

    clone_name = name + chain.suffix
    if clone_name in used_names:
        _fail(
            f"chain clone {clone_name!r} collides with an existing self-hosted node; "
            "change chain.suffix or the node name"
        )
    clone = dict(proxy)
    clone["name"] = clone_name
    clone["dialer-proxy"] = dialer
    if node_type in UDP_SWITCH_PROTOCOLS:
        clone["udp"] = chain.udp
    used_names.add(clone_name)
    return [proxy, clone]


def mihomo_proxy_providers(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize the ``proxy-providers`` mapping for a mihomo profile.

    Args:
        config: ``{providers: {name: {...}}, provider_root: "./providers",
        selfhost_provider: "selfhost", include_selfhost: true}``.

    Returns:
        The ordered mapping to render under ``proxy-providers:``.
    """
    if not isinstance(config, dict):
        _fail(f"expected a mapping of provider options, got {type(config).__name__}")
    providers = config.get("providers", {})
    if not isinstance(providers, dict):
        _fail("providers must be a mapping of provider name to configuration")
    root = _non_empty_option(config, "provider_root", "./providers").rstrip("/")
    selfhost_provider = _non_empty_option(config, "selfhost_provider", "selfhost")
    include_selfhost = _truthy(config.get("include_selfhost", True))

    result: dict[str, Any] = {}
    for name, provider in providers.items():
        if name == selfhost_provider:
            _fail(f"provider name {name!r} is reserved for the self-hosted file provider written by the role")
        if not isinstance(provider, dict):
            _fail(f"providers[{name!r}] must be a mapping")
        merged = dict(provider)
        kind = merged.get("type", "http")
        if kind == "http" and "path" not in merged:
            merged["path"] = f"{root}/{name}.yaml"
        result[name] = merged

    if include_selfhost:
        result[selfhost_provider] = {
            "type": "file",
            "path": f"{root}/{selfhost_provider}.yaml",
        }
    return result


def mihomo_selfhost_proxies(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate the self-hosted node list and expand optional chain variants.

    Args:
        config: ``{proxies: [...], selfhost_pattern: str, regions: [...],
            chain: {...}}``.  ``regions`` is optional (empty skips the
            region-regex check).  ``chain`` is optional; when enabled, every
            node whose ``type`` is in ``chain.protocols`` gets a
            ``<name><suffix>`` clone with ``dialer-proxy`` set from
            ``chain.dialers`` (matched by region token in the name) or
            ``chain.default_dialer``.  HTTP/SOCKS5 entries in
            ``chain.protocols`` never get a direct variant: the role sets
            ``dialer-proxy`` in place and fails when no dialer can be
            resolved.  ``chain.udp`` applies to every generated chain node
            with an optional UDP switch.

    Returns:
        ``{"proxies": [...]}`` - the shape of ``providers/selfhost.yaml``.
    """
    if not isinstance(config, dict):
        _fail(f"expected a mapping of node options, got {type(config).__name__}")
    proxies = config.get("proxies", [])
    if not isinstance(proxies, list):
        _fail("proxies must be a list of clash proxy mappings")

    regions = []
    for index, region in enumerate(config.get("regions") or []):
        if not isinstance(region, dict):
            _fail(f"regions[{index}] must be a mapping with emoji/label/regex")
        if _truthy(region.get("catch_all", False)):
            # A catch-all entry (所有节点) matches every node by construction;
            # it must not satisfy the region-token requirement below.
            continue
        region_pattern = _compile_pattern(region.get("regex", ""), f"regions[{index}].regex")
        if region_pattern is None:
            _fail(f"regions[{index}] requires a non-empty 'regex' string")
        regions.append(region_pattern)

    selfhost_pattern = _compile_pattern(config.get("selfhost_pattern", ""), "selfhost_pattern")
    chain = _chain_settings(config.get("chain"), selfhost_pattern)

    seen: set[str] = set()
    normalized_proxies: list[dict[str, Any]] = []
    for index, proxy in enumerate(proxies):
        if not isinstance(proxy, dict):
            _fail(f"proxies[{index}] must be a mapping")
        raw_name = proxy.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            _fail(f"proxies[{index}] requires a non-empty 'name'")
        name = raw_name.strip()
        if name in seen:
            _fail(f"proxies[{index}] duplicates node name {name!r}")
        seen.add(name)
        if selfhost_pattern and not selfhost_pattern.search(name):
            _fail(
                f"self-hosted node {name!r} does not match the self-hosted tag "
                f"pattern {config.get('selfhost_pattern')!r}; it would be missing from "
                f"the selfhost-tier *-自建 groups"
            )
        if regions and not any(region.search(name) for region in regions):
            _fail(
                f"self-hosted node {name!r} matches no region regex; "
                "it would be missing from the selfhost-tier *-自建 region groups"
            )
        normalized_proxies.append(proxy if name == raw_name else {**proxy, "name": name})

    used_names = set(seen)
    result: list[dict[str, Any]] = []
    for proxy in normalized_proxies:
        result.extend(_chain_proxy(proxy, chain, selfhost_pattern, used_names))
    return {"proxies": result}


class FilterModule:
    """Ansible filter plugin registration for providers and self-hosted nodes."""

    def filters(self) -> dict[str, Any]:
        return {
            "mihomo_proxy_providers": mihomo_proxy_providers,
            "mihomo_selfhost_proxies": mihomo_selfhost_proxies,
        }
