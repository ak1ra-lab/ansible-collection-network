# Copyright: (c) 2026, ak1ra <ak1ra.komj@gmail.com>
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for plugins/filter/pretty_yaml.py.

The dumper exists because Ansible's to_nice_yaml (libyaml C emitter) escapes
astral-plane emoji, which the generated profiles are full of.
"""

from __future__ import annotations

from ansible_collections.ak1ra_lab.network.plugins.filter.pretty_yaml import (
    FilterModule,
    to_pretty_yaml,
)


def test_registered_filters() -> None:
    assert set(FilterModule().filters()) == {"to_pretty_yaml"}


def test_astral_emoji_are_emitted_literally() -> None:
    out = to_pretty_yaml([{"name": "🇸🇬 新加坡节点"}, {"name": "🚀 所有节点"}])
    assert "🇸🇬 新加坡节点" in out
    assert "🚀 所有节点" in out
    assert "\\U" not in out
    assert "\\u" not in out


def test_nested_sequences_are_indented() -> None:
    out = to_pretty_yaml({"g": [{"name": "a", "p": ["x", "y"], "flag": True}]})
    assert out == "g:\n  - name: a\n    p:\n      - x\n      - y\n    flag: true\n"


def test_long_scalars_are_not_wrapped() -> None:
    regex = "(?i:" + "|".join(f"keyword-{index}" for index in range(30)) + ")"
    assert to_pretty_yaml({"filter": regex}) == f"filter: {regex}\n"


def test_key_order_is_preserved() -> None:
    out = to_pretty_yaml({"name": "PROXY", "type": "select", "proxies": ["DIRECT"]})
    assert out.splitlines()[0] == "name: PROXY"
    assert out.splitlines()[1] == "type: select"


def test_builtin_subclasses_render_like_plain_types() -> None:
    class _TaggedDict(dict):
        pass

    class _TaggedList(list):
        pass

    class _TaggedStr(str):
        pass

    class _TaggedInt(int):
        pass

    class _TaggedFloat(float):
        pass

    payload = _TaggedDict(
        {
            _TaggedStr("name"): _TaggedStr("🚀 所有节点"),
            _TaggedStr("ports"): _TaggedList([_TaggedInt(443), _TaggedFloat(1.5)]),
            _TaggedStr("enabled"): True,
        }
    )
    assert to_pretty_yaml(payload) == "name: 🚀 所有节点\nports:\n  - 443\n  - 1.5\nenabled: true\n"


def test_shared_containers_do_not_emit_yaml_aliases() -> None:
    shared_alpn = ["h2", "http/1.1"]
    out = to_pretty_yaml([{"name": "a", "alpn": shared_alpn}, {"name": "b", "alpn": shared_alpn}])
    assert "&id" not in out
    assert "*id" not in out
    assert out.count("- h2") == 2
