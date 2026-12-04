# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Normalize and validate template-free Mihomo rule extensions."""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleFilterError

DOCUMENTATION = r"""
---
name: mihomo_rule_extensions
short_description: Normalize extra Mihomo rule providers, rules, and DNS policies
description:
  - Normalizes user-supplied extra rule providers (bundled MetaCubeX C(.mrs)
    shorthand or native C(http), C(file), and C(inline) definitions).
  - Validates extra routing rules against the effective rule providers and
    proxy groups, rejecting C(MATCH) and unknown references.
  - Validates extra C(dns.nameserver-policy) entries, ensuring referenced
    C(rule-set:) providers exist and use C(domain) behavior.
options:
  _input:
    description: Mapping of extra rule-provider names to bundled or native Mihomo definitions.
    type: dict
    required: true
  extra_rules:
    description: Ordered list of Mihomo rule strings to inject into the profile.
    type: list
    elements: str
    required: true
  extra_dns_policy:
    description: Mapping of extra or overriding C(dns.nameserver-policy) entries.
    type: dict
    required: true
  builtin_providers:
    description: Built-in bundled rule-provider entries with C(name), C(behavior), and C(path).
    type: list
    elements: dict
    required: true
  custom_providers:
    description: Active custom inline rule-provider names mapped to their behavior.
    type: dict
    required: true
  proxy_groups:
    description: Effective proxy-group names that rules may target.
    type: list
    elements: str
    required: true
  rule_provider_base_url:
    description: Optional HTTP base URL for bundled C(.mrs) rule providers.
    type: str
    default: ''
author:
  - ak1ra
"""

EXAMPLES = r"""
- name: Normalize template-free rule extensions
  ansible.builtin.set_fact:
    rule_extensions: >-
      {{ extra_rule_providers | ak1ra_lab.network.mihomo_rule_extensions(
           extra_rules, extra_dns_policy, builtin_providers,
           custom_providers, group_names, rule_provider_base_url) }}
"""

RETURN = r"""
_raw:
  description: Mapping with normalized C(rule-providers), C(rules), and C(nameserver-policy).
  type: dict
  returned: always
"""

BUNDLE_BEHAVIORS = ("domain", "ipcidr")
NATIVE_BEHAVIORS = ("domain", "ipcidr", "classical")
RULE_FLAGS = ("no-resolve", "src")
BUILTIN_TARGETS = ("DIRECT", "REJECT", "REJECT-DROP", "PASS")
RESERVED_CUSTOM_PROVIDERS = (
    "custom-internal-rule-set",
    "custom-rejected-rule-set",
    "custom-rejected-rule-set-ip",
    "custom-direct-rule-set",
    "custom-direct-rule-set-ip",
    "custom-proxied-rule-set",
    "custom-proxied-rule-set-ip",
)
DEFAULT_BUNDLE_INTERVAL = 2592000


def _non_empty_str(value: Any, label: str) -> str:
    """Validate that a value is a non-empty string without newlines."""
    if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
        raise AnsibleFilterError(f"{label} must be a non-empty single-line string")
    return value


def _normalize_providers(
    extra_providers: dict[str, Any],
    reserved_names: set[str],
    base_url: str,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Validate and expand extra rule-provider definitions."""
    normalized: dict[str, dict[str, Any]] = {}
    behaviors: dict[str, str] = {}
    for name, spec in extra_providers.items():
        if not isinstance(name, str) or not name.strip() or any(ch.isspace() or ch == "," for ch in name):
            raise AnsibleFilterError(f"invalid extra rule provider name {name!r}")
        if name in reserved_names:
            raise AnsibleFilterError(f"extra rule provider {name!r} conflicts with a built-in or custom provider")
        if not isinstance(spec, dict):
            raise AnsibleFilterError(f"extra rule provider {name!r} must be a mapping")

        kind = spec.get("type", "bundle")
        if kind == "bundle":
            unknown = set(spec) - {"type", "behavior", "path", "interval", "proxy"}
            if unknown:
                raise AnsibleFilterError(f"unsupported keys {sorted(unknown)} for bundled rule provider {name!r}")
            behavior = spec.get("behavior")
            if behavior not in BUNDLE_BEHAVIORS:
                raise AnsibleFilterError(
                    f"bundled rule provider {name!r} requires behavior in {BUNDLE_BEHAVIORS}, got {behavior!r}"
                )
            rel_path = _non_empty_str(spec.get("path"), f"rule provider {name!r} path").lstrip("/")
            if not rel_path or spec.get("path", "").startswith("/") or ".." in rel_path.split("/"):
                raise AnsibleFilterError(f"bundled rule provider {name!r} path must be relative: {spec.get('path')!r}")
            interval = spec.get("interval", DEFAULT_BUNDLE_INTERVAL)
            if isinstance(interval, bool) or not isinstance(interval, int) or interval <= 0:
                raise AnsibleFilterError(f"rule provider {name!r} interval must be a positive integer")
            proxy = _non_empty_str(spec.get("proxy", "DIRECT"), f"rule provider {name!r} proxy")
            entry: dict[str, Any]
            if base_url:
                entry = {
                    "type": "http",
                    "url": f"{base_url}/{rel_path}",
                    "proxy": proxy,
                    "behavior": behavior,
                    "format": "mrs",
                    "path": f"./rules/{rel_path}",
                    "interval": interval,
                }
            else:
                entry = {
                    "type": "file",
                    "path-in-bundle": rel_path,
                    "behavior": behavior,
                    "format": "mrs",
                    "path": f"./rules/{rel_path}",
                    "interval": interval,
                }
            normalized[name] = entry
            behaviors[name] = behavior
            continue

        if kind not in ("http", "file", "inline"):
            raise AnsibleFilterError(f"unsupported rule provider type {kind!r} for {name!r}")

        behavior = spec.get("behavior")
        if behavior not in NATIVE_BEHAVIORS:
            raise AnsibleFilterError(
                f"rule provider {name!r} requires behavior in {NATIVE_BEHAVIORS}, got {behavior!r}"
            )
        entry = dict(spec)
        if kind == "http":
            url = _non_empty_str(entry.get("url"), f"http rule provider {name!r} url")
            if not url.startswith(("http://", "https://")):
                raise AnsibleFilterError(f"http rule provider {name!r} url must use http(s): {url!r}")
            if "path" not in entry:
                fmt = entry.get("format", "yaml")
                ext = ".mrs" if fmt == "mrs" else ".txt" if fmt == "text" else ".yaml"
                entry["path"] = f"./rules/{name}{ext}"
        elif kind == "file":
            has_path = isinstance(entry.get("path"), str) and bool(entry["path"].strip())
            has_bundle_path = isinstance(entry.get("path-in-bundle"), str) and bool(entry["path-in-bundle"].strip())
            if not (has_path or has_bundle_path):
                raise AnsibleFilterError(f"file rule provider {name!r} requires path or path-in-bundle")
        elif kind == "inline":
            payload = entry.get("payload")
            if (
                not isinstance(payload, list)
                or not payload
                or any(not isinstance(v, str) or not v.strip() for v in payload)
            ):
                raise AnsibleFilterError(f"inline rule provider {name!r} requires a non-empty list of strings")
            entry.setdefault("format", "yaml")

        normalized[name] = entry
        behaviors[name] = behavior

    return normalized, behaviors


def _validate_rules(
    extra_rules: list[Any],
    provider_behaviors: dict[str, str],
    valid_targets: set[str],
) -> list[str]:
    """Validate Mihomo routing rule strings against known providers and targets."""
    validated: list[str] = []
    for raw_rule in extra_rules:
        rule = _non_empty_str(raw_rule, "extra rule").strip()
        parts = [part.strip() for part in rule.split(",")]
        if len(parts) < 2 or any(not part for part in parts):
            raise AnsibleFilterError(f"invalid extra rule syntax: {rule!r}")
        rule_type = parts[0].upper()
        if rule_type == "MATCH":
            raise AnsibleFilterError("extra rules cannot contain MATCH; the profile appends MATCH,FINAL")
        if rule_type == "RULE-SET":
            if len(parts) not in (3, 4):
                raise AnsibleFilterError(f"RULE-SET rule must have 3 or 4 fields: {rule!r}")
            if len(parts) == 4 and parts[3] not in RULE_FLAGS:
                raise AnsibleFilterError(f"unsupported RULE-SET flag {parts[3]!r} in {rule!r}")
            provider_name, target = parts[1], parts[2]
            if provider_name not in provider_behaviors:
                raise AnsibleFilterError(f"extra rule references unknown rule provider {provider_name!r}: {rule!r}")
            if target not in valid_targets:
                raise AnsibleFilterError(f"extra rule references unknown target {target!r}: {rule!r}")
        elif rule_type != "SUB-RULE":
            target = parts[-2] if len(parts) >= 3 and parts[-1] in RULE_FLAGS else parts[-1]
            if target not in valid_targets:
                raise AnsibleFilterError(f"extra rule references unknown target {target!r}: {rule!r}")
        validated.append(rule)
    return validated


def _validate_dns_policy(
    extra_dns_policy: dict[str, Any],
    provider_behaviors: dict[str, str],
) -> dict[str, str | list[str]]:
    """Validate extra dns.nameserver-policy entries and rule-set behavior constraints."""
    validated: dict[str, str | list[str]] = {}
    for key, value in extra_dns_policy.items():
        clean_key = _non_empty_str(key, "dns nameserver-policy key").strip()
        if isinstance(value, str):
            clean_value: str | list[str] = _non_empty_str(value, f"dns nameserver-policy value for {clean_key!r}")
        elif isinstance(value, list) and value:
            clean_value = [_non_empty_str(item, f"dns nameserver-policy entry for {clean_key!r}") for item in value]
        else:
            raise AnsibleFilterError(
                f"dns nameserver-policy value for {clean_key!r} must be a non-empty string or list of strings"
            )
        for token in (item.strip() for item in clean_key.split(",")):
            if token.startswith("rule-set:"):
                rs_name = token.removeprefix("rule-set:").strip()
                if rs_name not in provider_behaviors:
                    raise AnsibleFilterError(f"dns nameserver-policy references unknown rule provider {rs_name!r}")
                if provider_behaviors[rs_name] != "domain":
                    raise AnsibleFilterError(
                        f"dns nameserver-policy rule-set {rs_name!r} requires domain behavior, "
                        f"got {provider_behaviors[rs_name]!r}"
                    )
        validated[clean_key] = clean_value
    return validated


def mihomo_rule_extensions(
    extra_providers: dict[str, Any],
    extra_rules: list[Any],
    extra_dns_policy: dict[str, Any],
    builtin_providers: list[dict[str, Any]],
    custom_providers: dict[str, str],
    proxy_groups: list[str],
    rule_provider_base_url: str = "",
) -> dict[str, Any]:
    """Normalize extra rule providers and validate extra rules and DNS policies."""
    if not isinstance(extra_providers, dict):
        raise AnsibleFilterError("extra_rule_providers must be a mapping")
    if not isinstance(extra_rules, list):
        raise AnsibleFilterError("extra_rules must be a list")
    if not isinstance(extra_dns_policy, dict):
        raise AnsibleFilterError("extra_dns_nameserver_policy must be a mapping")
    if not isinstance(builtin_providers, list):
        raise AnsibleFilterError("builtin_providers must be a list")
    if not isinstance(custom_providers, dict):
        raise AnsibleFilterError("custom_providers must be a mapping")
    if not isinstance(proxy_groups, list):
        raise AnsibleFilterError("proxy_groups must be a list")
    if not isinstance(rule_provider_base_url, str):
        raise AnsibleFilterError("rule_provider_base_url must be a string")

    provider_behaviors: dict[str, str] = {}
    for entry in builtin_providers:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("name"), str)
            or not isinstance(entry.get("behavior"), str)
        ):
            raise AnsibleFilterError(f"invalid builtin rule provider entry: {entry!r}")
        provider_behaviors[entry["name"]] = entry["behavior"]
    for name, behavior in custom_providers.items():
        if not isinstance(name, str) or not isinstance(behavior, str):
            raise AnsibleFilterError(f"invalid custom rule provider behavior entry: {name!r}")
        provider_behaviors[name] = behavior

    reserved_names = set(provider_behaviors) | set(RESERVED_CUSTOM_PROVIDERS)
    base_url = rule_provider_base_url.strip().rstrip("/")
    normalized_providers, extra_behaviors = _normalize_providers(extra_providers, reserved_names, base_url)
    provider_behaviors.update(extra_behaviors)

    valid_targets = set(proxy_groups) | set(BUILTIN_TARGETS)
    validated_rules = _validate_rules(extra_rules, provider_behaviors, valid_targets)
    validated_dns_policy = _validate_dns_policy(extra_dns_policy, provider_behaviors)

    return {
        "rule-providers": normalized_providers,
        "rules": validated_rules,
        "nameserver-policy": validated_dns_policy,
    }


class FilterModule:
    """Ansible filter plugin registration for Mihomo rule extensions."""

    def filters(self) -> dict[str, Any]:
        return {"mihomo_rule_extensions": mihomo_rule_extensions}
