# Copyright: (c) 2026, ak1ra
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Build provider-scoped Mihomo selectors and validate their upstream dependencies."""

from __future__ import annotations

import json
import re
from graphlib import CycleError, TopologicalSorter
from typing import Any

from ansible.errors import AnsibleFilterError
from ansible_collections.ak1ra_lab.network.plugins.filter.mihomo_providers import (
    UDP_SWITCH_PROTOCOLS,
    mihomo_proxy_providers,
)

DOCUMENTATION = r"""
name: mihomo_proxy_profile
short_description: Build provider-scoped Mihomo groups and proxy providers
description:
  - Normalizes inline artifacts and dialers, creates tier groups, and checks provider dependencies.
  - File and HTTP regional dialers reject native proxy-name, additional-prefix and
    additional-suffix renames because Mihomo applies the rename before the generated runtime expressions.
options:
  _input:
    description:
      - Mapping of provider names to native provider options and optional role extensions.
      - An empty mapping renders the top-level selectors with their DIRECT and REJECT members.
    type: dict
    required: true
  tiers:
    description: Ordered extra tiers with a name, label and optional providers, regions, types and catch_all.
    type: list
    elements: dict
    required: true
  regions:
    description: Ordered region catalog keyed by ID, with label and regex entries.
    type: dict
    required: true
  artifacts:
    description: Parsed controller files keyed by the path in payload_files.
    type: dict
author:
  - ak1ra
"""

EXAMPLES = r"""
- name: Generate provider and group configuration
  ansible.builtin.set_fact:
    profile: "{{ providers | ak1ra_lab.network.mihomo_proxy_profile(tiers, regions) }}"
"""

RETURN = r"""
_raw:
  description: A mapping with native proxy-providers and proxy-groups sections.
  type: dict
  returned: always
"""

PROBE = "https://www.gstatic.com/generate_204"
HEALTH = {"enable": True, "url": PROBE, "interval": 60, "timeout": 3000, "lazy": False}
AUTO = {"url": PROBE, "interval": 60, "timeout": 3000, "lazy": False, "max-failed-times": 3, "tolerance": 50}
CATCH_ALL = "🚀 所有节点"
GROUP_TYPES = ["select", "url-test"]
TOP_LEVEL_GROUPS = ("PROXY", "FINAL", "AI", "Steam", "Telegram", "Entertainment", "SSH")
RESERVED_NAMES = (*TOP_LEVEL_GROUPS, "GLOBAL", "DIRECT", "REJECT", "REJECT-DROP", "COMPATIBLE", "PASS", "PASS-RULE")


def _strings(values: Any, field: str) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise AnsibleFilterError(f"{field} must be a list of non-empty strings")
    if len(set(values)) != len(values):
        raise AnsibleFilterError(f"duplicate entries in {field}")
    return values


def _static_nodes(provider: dict, artifacts: dict) -> list[dict]:
    payload = provider.get("payload", [])
    if not isinstance(payload, list):
        raise AnsibleFilterError("inline payload must be a list")
    nodes = list(payload)
    for path in _strings(provider.pop("payload_files", []), "payload_files"):
        artifact = artifacts.get(path)
        if not isinstance(artifact, dict) or not isinstance(artifact.get("proxies"), list):
            raise AnsibleFilterError(f"{path} must contain a proxies list")
        nodes.extend(artifact["proxies"])
    if not nodes or any(not isinstance(node, dict) for node in nodes):
        raise AnsibleFilterError("inline provider needs a non-empty list of proxy mappings")
    return nodes


def _inline_region_name(name: str, override: dict) -> str:
    """Resolve simple native renames when matching regions on the controller."""
    if override.get("proxy-name") or override.get("override-expr"):
        raise AnsibleFilterError(
            "inline proxy-name and override-expr require explicit tier regions and explicit dialer targets"
        )
    return f"{override.get('additional-prefix', '')}{name}{override.get('additional-suffix', '')}"


def _inline_payload(provider: dict, artifacts: dict, dialers: dict, regions: dict, override: dict) -> list[dict]:
    nodes = _static_nodes(provider, artifacts)
    variants = provider.pop("chain_variants", {})
    if not isinstance(variants, dict) or set(variants) - {"protocols", "suffix", "udp", "default_dialer"}:
        raise AnsibleFilterError("invalid chain_variants settings")
    protocols = _strings(variants.get("protocols", []), "chain_variants.protocols")
    suffix = variants.get("suffix", "-chain")
    if not isinstance(suffix, str) or not re.fullmatch(r"-\S+", suffix):
        raise AnsibleFilterError("chain_variants.suffix must start with '-' and contain no whitespace")
    udp = variants.get("udp", False)
    if not isinstance(udp, bool):
        raise AnsibleFilterError("chain_variants.udp must be boolean")
    if variants and "dialer-proxy" in override:
        raise AnsibleFilterError("provider-wide dialer-proxy would override direct and chained variants")
    result = []
    for node in nodes:
        name, kind = node.get("name"), node.get("type")
        if not isinstance(name, str) or not name.strip() or not isinstance(kind, str) or not kind:
            raise AnsibleFilterError("each inline node requires a name and type")
        clone = kind in protocols and kind not in ("http", "socks5")
        if "dialer-proxy" in override and "dialer-proxy" in node and node["dialer-proxy"] != override["dialer-proxy"]:
            raise AnsibleFilterError(f"provider-wide dialer-proxy conflicts with the dialer for {name}")
        explicit = node.get("dialer-proxy", override.get("dialer-proxy"))
        if explicit is not None:
            if not isinstance(explicit, str) or not explicit or explicit == "DIRECT":
                raise AnsibleFilterError(f"invalid dialer-proxy for {name}")
            result.append(node)
            continue
        needs_dialer = clone or kind in ("http", "socks5") or (dialers and not variants)
        if not needs_dialer:
            result.append(node)
            continue
        chained_name = name + suffix if clone else name
        matches = []
        if dialers:
            effective_name = _inline_region_name(chained_name, override)
            matches = [dialers[key] for key in dialers if re.search(regions[key]["regex"], effective_name)]
        if len(matches) > 1:
            raise AnsibleFilterError(f"ambiguous dialer region for {name}")
        target = matches[0] if matches else variants.get("default_dialer")
        if not isinstance(target, str) or not target:
            raise AnsibleFilterError(f"{name} requires a dialer-proxy or a matching dialer_by_region")
        chained = {**node, "dialer-proxy": target}
        if kind in UDP_SWITCH_PROTOCOLS:
            chained["udp"] = udp
        if clone:
            result.append(node)
            chained["name"] = chained_name
        result.append(chained)
    _strings([node["name"] for node in result], "inline node names")
    return result


def _providers(raw: dict, regions: dict, artifacts: dict) -> tuple[dict, dict]:
    providers = mihomo_proxy_providers({"providers": raw, "include_selfhost": False})
    targets: dict[str, set[str]] = {}
    for name, provider in providers.items():
        kind = provider.setdefault("type", "http")
        dialers = provider.pop("dialer_by_region", {})
        if not isinstance(dialers, dict) or set(dialers) - regions.keys():
            raise AnsibleFilterError(f"invalid dialer_by_region for {name}")
        if any(not isinstance(v, str) or not v or v == "DIRECT" for v in dialers.values()):
            raise AnsibleFilterError(f"invalid dialer_by_region target for {name}")
        override = provider.get("override", {})
        if not isinstance(override, dict) or not isinstance(provider.get("health-check", {}), dict):
            raise AnsibleFilterError(f"override and health-check must be mappings for {name}")
        override = dict(override)
        # Mihomo accepts both spellings. Use one effective provider-wide
        # dialer for payload expansion, conflict checks and cycle detection.
        if "dialer-proxy" in provider:
            dialer = provider.pop("dialer-proxy")
            if "dialer-proxy" in override and override["dialer-proxy"] != dialer:
                raise AnsibleFilterError(f"conflicting provider-wide dialer-proxy settings for {name}")
            override["dialer-proxy"] = dialer
            provider["override"] = override
        if dialers and ("dialer-proxy" in override or "override-expr" in override):
            raise AnsibleFilterError(f"conflicting provider overrides and dialer_by_region for {name}")
        dependencies = set(dialers.values())
        if "dialer-proxy" in override:
            if not isinstance(override["dialer-proxy"], str) or not override["dialer-proxy"]:
                raise AnsibleFilterError(f"invalid override.dialer-proxy for {name}")
            dependencies.add(override["dialer-proxy"])
        if kind == "inline":
            nodes = _inline_payload(provider, artifacts, dialers, regions, override)
            provider["payload"] = nodes
            dependencies.update(node["dialer-proxy"] for node in nodes if "dialer-proxy" in node)
        elif kind in ("file", "http"):
            if "payload_files" in provider or "chain_variants" in provider:
                raise AnsibleFilterError("payload_files and chain_variants require an inline provider")
            renames = [key for key in ("proxy-name", "additional-prefix", "additional-suffix") if override.get(key)]
            if dialers and renames:
                # Mihomo applies these renames before override-expr, so the
                # controller cannot infer which runtime name belongs to a
                # region for a dynamic subscription.
                raise AnsibleFilterError(
                    f"{name}: dialer_by_region cannot be combined with override.{renames[0]}; "
                    "use override.dialer-proxy instead, or remove the rename"
                )
            if dialers:
                # Unmatched nodes remain blocked even after subscription refresh.
                override["dialer-proxy"] = "REJECT"
                exprs = []
                for region, target in dialers.items():
                    checks = []
                    for key in dialers:
                        regex = json.dumps(regions[key]["regex"], ensure_ascii=False)
                        match = f"(.name | test({regex}))"
                        checks.append(match if key == region else f"({match} | not)")
                    predicate = " and ".join(checks)
                    target_value = json.dumps(target, ensure_ascii=False)
                    exprs.append(f'(select({predicate}) | ."dialer-proxy") = {target_value}')
                override["override-expr"] = exprs
                provider["override"] = override
        else:
            raise AnsibleFilterError(f"unsupported provider type for {name}")
        provider["health-check"] = {**HEALTH, **provider.get("health-check", {})}
        targets[name] = dependencies
    return providers, targets


def _tiers(providers: dict, extra: list, regions: dict) -> list[tuple]:
    claimed: set[str] = set()
    result = []
    ids = []
    for tier in extra:
        if not isinstance(tier, dict) or set(tier) - {"name", "label", "providers", "regions", "types", "catch_all"}:
            raise AnsibleFilterError("invalid extra tier options")
        name = tier.get("name")
        ids.append(name)
        sources = _strings(tier.get("providers", [name]), "tier providers")
        label = tier.get("label", name)
        types = _strings(tier.get("types", GROUP_TYPES), "tier types")
        catch_all = tier.get("catch_all", False)
        if not isinstance(catch_all, bool):
            raise AnsibleFilterError(f"tier {name} catch_all must be boolean")
        if not isinstance(label, str) or not label.strip() or not types or set(types) - set(GROUP_TYPES):
            raise AnsibleFilterError(f"invalid label or types for tier {name}")
        if not sources or set(sources) - providers.keys() or claimed.intersection(sources):
            raise AnsibleFilterError(f"tier {name} needs existing, exclusively assigned providers")
        claimed.update(sources)
        if "regions" in tier:
            keys = _strings(tier["regions"], "tier regions")
            if set(keys) - regions.keys():
                raise AnsibleFilterError(f"unknown region for tier {name}")
        else:
            if any(providers[src]["type"] != "inline" for src in sources):
                raise AnsibleFilterError(f"tier {name} requires explicit regions for external sources")
            names = [
                _inline_region_name(node["name"], providers[src].get("override", {}))
                for src in sources
                for node in providers[src]["payload"]
            ]
            keys = [key for key, region in regions.items() if any(re.search(region["regex"], node) for node in names)]
        if not keys and not catch_all:
            raise AnsibleFilterError(f"tier {name} has no regions; set regions or catch_all: true")
        result.append((label, sources, keys, types, catch_all))
    _strings(ids, "tier names")
    base = [name for name in providers if name not in claimed]
    if base:
        result.insert(0, ("", base, list(regions), GROUP_TYPES, True))
    return result


def mihomo_proxy_profile(raw: dict, tiers: list, regions: dict, artifacts: dict | None = None) -> dict:
    """Build both native sections and check all managed dialer references."""
    if not isinstance(raw, dict) or not isinstance(tiers, list):
        raise AnsibleFilterError("expected a provider mapping and a tier list")
    if not isinstance(regions, dict):
        raise AnsibleFilterError("regions must be a mapping")
    if artifacts is not None and not isinstance(artifacts, dict):
        raise AnsibleFilterError("artifacts must be a mapping")
    _strings(list(raw), "provider names")
    if "default" in raw:
        raise AnsibleFilterError("provider name 'default' is reserved by Mihomo")
    _strings(list(regions), "region IDs")
    for key, region in regions.items():
        if not isinstance(region, dict) or not all(
            isinstance(region.get(k), str) and region[k] for k in ("regex", "label")
        ):
            raise AnsibleFilterError(f"region {key} requires a label and regex")
        try:
            re.compile(region["regex"])
        except re.error as exc:
            raise AnsibleFilterError(f"invalid regex for region {key}: {exc}") from exc
    providers, targets = _providers(raw, regions, artifacts or {})
    conflicts = set(providers) & set(RESERVED_NAMES)
    if conflicts:
        raise AnsibleFilterError(f"provider names {sorted(conflicts)} are reserved group names")
    leaves: list[dict[str, Any]] = []
    sources_by_group: dict[str, list[str]] = {}
    default = ""
    for label, sources, keys, types, catch_all in _tiers(providers, tiers, regions):
        tier_leaves: list[dict[str, Any]] = []
        for kind in ("url-test", "select"):
            if kind not in types:
                continue
            for key in [*keys, *([None] if catch_all else [])]:
                parts = [regions[key]["label"] if key else CATCH_ALL]
                if label:
                    parts.append(label)
                if kind == "url-test":
                    parts.append("AUTO")
                name = " - ".join(parts)
                if name in sources_by_group:
                    raise AnsibleFilterError(f"duplicate generated group {name}")
                sources_by_group[name] = sources
                group = {
                    "name": name,
                    "type": kind,
                    "use": sources,
                    "empty-fallback": "REJECT",
                    "exclude-type": "Direct|Compatible|Pass|PassRule|Rematch|Dns|Relay",
                }
                if key:
                    group["filter"] = regions[key]["regex"]
                if kind == "url-test":
                    group.update(AUTO)
                leaves.append(group)
                tier_leaves.append(group)
                if not key and not default and (kind == "select" or "select" not in types):
                    default = name
        if not default and tier_leaves:
            # Extra tiers skip their catch-all by default; start on the first
            # manual region group in the first tier, or its first AUTO group
            # when the tier only generates url-test groups.
            default = next(
                (group["name"] for group in tier_leaves if group["type"] == "select"), tier_leaves[0]["name"]
            )
    conflicts = set(sources_by_group) & (set(providers) | set(RESERVED_NAMES))
    if conflicts:
        raise AnsibleFilterError(f"generated group names {sorted(conflicts)} are reserved provider or group names")
    # Every supported dialer is a leaf group; provider dependencies must form a DAG.
    graph: TopologicalSorter[str] = TopologicalSorter()
    for provider, dialers in targets.items():
        for target in dialers:
            if target not in sources_by_group:
                raise AnsibleFilterError(f"unknown or unsafe dialer {target!r} for provider {provider}")
            graph.add(provider, *sources_by_group[target])
    try:
        graph.prepare()
    except CycleError as exc:
        raise AnsibleFilterError(f"recursive provider dialer: {exc.args[1]}") from exc
    names = list(sources_by_group)
    members = {
        "PROXY": [*names, "DIRECT"],
        "FINAL": ["PROXY", "DIRECT", *names],
        "AI": [*names, "REJECT"],
        "Steam": ["PROXY", "DIRECT", *names],
        "Telegram": ["PROXY", *names],
        "Entertainment": ["PROXY", *names],
        "SSH": ["DIRECT", "PROXY", *names],
    }
    groups = [
        {"name": name, "type": "select", "proxies": choices, "empty-fallback": "REJECT"}
        for name, choices in members.items()
    ]
    for group in groups:
        if default and group["name"] in ("PROXY", "AI"):
            group["default-selected"] = default
    return {"proxy-providers": providers, "proxy-groups": [*groups, *leaves]}


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"mihomo_proxy_profile": mihomo_proxy_profile}
