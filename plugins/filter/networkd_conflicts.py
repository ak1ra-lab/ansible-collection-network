# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Filter plugin: networkd files that actually claim a managed device.

systemd-networkd .network/.netdev files match devices through [Match]
Name= patterns (shell-style globs, with '!' negation) or create them via
[NetDev] Name=.  A device is configured by a single .network file, so any
foreign file whose patterns overlap with a device this role manages is a
conflict; files whose wildcards cannot match any managed device (e.g. the
distro-packaged 80-container-*.network defaults) are not.
"""

from __future__ import annotations

import base64
import fnmatch
from typing import Any, NoReturn

from ansible.errors import AnsibleFilterError

DOCUMENTATION = r"""
---
name: networkd_conflicts
short_description: Find systemd-networkd files that claim a managed device
description:
  - Reads C([Match]) C(Name=) patterns (shell-style globs with C(!) negation)
    and C([NetDev]) C(Name=) declarations from candidate systemd-networkd
    files and reports the paths that can match one of the managed devices.
  - Files carrying the caller's marker comment are ignored, so the role never
    reports its own files.
  - The filter is used by the C(systemd_bridge) preflight check.
options:
  pairs:
    description:
      - List of C([path, base64_encoded_content]) pairs, usually the
        C(ansible.builtin.slurp) results zipped with the file list.
    type: list
    elements: list
    required: true
  marker:
    description: Marker comment identifying files owned by the role.
    type: str
    required: true
  devices:
    description: Device names the role manages.
    type: list
    elements: str
    required: true
author:
  - ak1ra
"""

EXAMPLES = r"""
- name: Find foreign networkd files that claim a managed interface
  ansible.builtin.set_fact:
    networkd_conflicts_found: >-
      {{ (candidate_paths | ansible.builtin.zip(
            slurp_results | map(attribute='content') | list))
         | map('list') | list
         | ak1ra_lab.network.networkd_conflicts(
             systemd_bridge_file_marker, systemd_bridge_devices) }}
"""

RETURN = r"""
_raw:
  description: Paths of conflicting systemd-networkd files.
  type: list
  elements: str
  returned: always
"""


def _fail(message: str) -> NoReturn:
    raise AnsibleFilterError(f"networkd_conflicts: {message}")


def _claims_device(text: str, devices: list[str]) -> bool:
    """Return True when [Match] Name= or [NetDev] Name= claims any managed device."""
    section: str | None = None
    positive: list[str] = []
    negative: list[str] = []
    netdev_names: set[str] = set()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        key, separator, value = line.partition("=")
        if not separator or key.strip() != "Name":
            continue
        value = value.strip()
        if section == "NetDev":
            if value:
                netdev_names.add(value)
            continue
        if section not in (None, "Match"):
            continue
        # Per systemd.network(5), an empty Name= clears previously accumulated patterns.
        if not value:
            positive.clear()
            negative.clear()
            continue
        for token in value.split():
            if token.startswith("!"):
                pattern = token[1:]
                if pattern:
                    negative.append(pattern)
            else:
                positive.append(token)

    if any(device in netdev_names for device in devices):
        return True
    if not positive and not negative:
        return False
    for device in devices:
        if any(fnmatch.fnmatchcase(device, pattern) for pattern in negative):
            continue
        if not positive or any(fnmatch.fnmatchcase(device, pattern) for pattern in positive):
            return True
    return False


def _decode(content: Any) -> str:
    try:
        return base64.b64decode((content or "").strip(), validate=False).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""


def networkd_conflicts(pairs: Any, marker: Any, devices: Any) -> list[str]:
    """Return the file paths whose Name= patterns match a managed device.

    pairs: [path, base64-encoded content] per candidate file (slurp output
    zipped with the file list).  Files carrying the role's own marker
    comment are this role's and never reported.
    """
    if not isinstance(pairs, list):
        _fail("pairs must be a list of [path, base64 content] entries")
    if not isinstance(marker, str):
        _fail(f"marker must be a string, got {type(marker).__name__}")
    if not isinstance(devices, list):
        _fail("devices must be a list of device names")

    device_names: list[str] = []
    for index, device in enumerate(devices):
        if not isinstance(device, str) or not device:
            _fail(f"devices[{index}] must be a non-empty device name")
        device_names.append(device)

    conflicts: list[str] = []
    for index, pair in enumerate(pairs):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            _fail(f"pairs[{index}] must be a [path, base64 content] pair")
        path, content = pair
        text = _decode(content)
        if marker and marker in text:
            continue
        if _claims_device(text, device_names):
            conflicts.append(str(path))
    return conflicts


class FilterModule:
    """networkd_conflicts filter."""

    def filters(self) -> dict[str, Any]:
        return {"networkd_conflicts": networkd_conflicts}
