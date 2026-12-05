.. _ansible_collections.ak1ra_lab.network.docsite.architecture:

Architecture
============

The collection is a set of independent roles with explicit, narrow contracts.
Roles do not call each other; consumer playbooks compose them. Those
operational playbooks live in the external
`ansible-playbooks-services <https://github.com/ak1ra-lab/ansible-playbooks-services>`_
repository, not in this collection.

The roles fall into four groups:

- Transparent proxy and nftables helpers: ``nft_tproxy`` (experimental),
  ``nft_flow_offload``, ``nft_gateway_guard``.
- mihomo: ``mihomo_install``, ``mihomo_client``, ``mihomo_server``.
- Host networking: ``systemd_bridge``, ``systemd_netns``.
- Cloud-image network takeover: ``cloud_init``, ``netplan_static``,
  ``systemd_resolved``.

Transparent proxy: TPROXY versus TUN
------------------------------------

``nft_tproxy`` is the engine-agnostic plumbing for engines that expose a TPROXY
inbound. It owns nftables marking, policy routing (``ip rule`` / ``ip route``),
sysctl tuning, and kernel module loading. The contract is its variable set:
``nft_tproxy_listen_port`` (TPROXY inbound), ``nft_tproxy_dns_mode`` /
``nft_tproxy_dns_port`` (``tproxy`` delivery for engines like sing-box
``hijack-dns``, ``redirect`` in ``nat dstnat`` for standalone DNS listeners
like mihomo, or ``none``), ``nft_tproxy_user`` / ``nft_tproxy_group`` (or
numeric ``nft_tproxy_uid`` / ``nft_tproxy_gid`` for loop-prevention bypass
marking), marks and route table numbers, interfaces, and kernel-level
bypass/reject CIDRs.

``mihomo_client`` supports both transparent-proxy transports without calling
``nft_tproxy`` directly:

- ``mihomo_client_inbound_mode: tun`` (default) reproduces the mihomo-setup TUN
  design (``auto-route``, ``auto-redirect``, ``auto-detect-interface``, and
  ``dns-hijack``), needing no external nftables marking or policy-routing
  service.
- ``mihomo_client_inbound_mode: tproxy`` renders ``tproxy-port`` and
  ``routing-mark`` without a TUN device, letting a consumer playbook compose
  ``mihomo_install``, ``mihomo_client``, ``nft_tproxy`` (with
  ``nft_tproxy_dns_mode: redirect``), and optional ``nft_flow_offload`` /
  ``nft_gateway_guard`` tables while keeping GUI subscription profiles on the
  TUN shape.

mihomo client and server
------------------------

``mihomo_install`` owns only the static binary. It has no service identity, no
configuration, and no unit. The service roles own their own ``mihomo`` user,
unit, and configuration; the consumer composition applies the installer first
and wires its restart hook to the service role's handler.

``mihomo_server`` generates the VPS-side listeners and two controller-local
artifacts:

- ``inventory/host_vars/<host>/mihomo_server.yml`` (or the configured
  ``mihomo_server_host_vars_file``) - generated credentials, mode ``0600``,
  auto-loaded by Ansible on later runs when it lives in an inventory or
  playbook-adjacent ``host_vars`` location. An existing ``.yaml`` file from
  an earlier release remains a fallback; the ``.yml`` file wins when both
  exist.
- ``config/client_outbounds/<host>.proxies.yml`` - clash-format client nodes
  consumed by inline proxy providers through ``payload_files``.

``mihomo_client`` combines those nodes with subscriptions and uses provider
tiers to generate regional groups for the host and GUI subscription profiles.

Bridges and namespaces
----------------------

``systemd_bridge`` owns shared host-level bridges. They are stable
infrastructure with one owner: bridges are declared once, and other roles or
consumer playbooks attach ports (namespace veth legs, VM taps, further
physical ports) at run time. A bridge may have no uplink at all; it is then a
pure L2 segment island.

``systemd_netns`` consumes those bridges for per-service egress isolation. It
creates a network namespace with veth legs on one or more bridges, configures
the namespace addresses and default route, and joins selected systemd units
through drop-ins. It never creates or deletes bridges.

Cloud-image network takeover
----------------------------

``cloud_init``, ``netplan_static``, and ``systemd_resolved`` move a cloud image
from cloud-init-managed networking to a static netplan configuration and a
systemd-resolved host resolver:

- ``cloud_init`` writes the drop-in that disables cloud-init network
  configuration.
- ``netplan_static`` captures the live IPv4 state, renders the role-owned
  netplan file, and optionally removes cloud-init's netplan file after taking a
  backup.
- ``systemd_resolved`` manages the global resolver drop-in, DoT, domains, and
  the ``/etc/resolv.conf`` symlink mode.

Documentation contract
----------------------

Role argument specs in ``roles/<role>/meta/argument_specs.yml`` are the
canonical variable reference and are rendered as the generated role pages.
Role READMEs are not a variable reference; they keep purpose, requirements,
deployed artifacts, examples, and operational notes. Filter pages are
generated from the plugins' ``DOCUMENTATION`` blocks.
