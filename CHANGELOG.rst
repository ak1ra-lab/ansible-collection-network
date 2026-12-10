===========================================
ak1ra\_lab.network Collection Release Notes
===========================================

.. contents:: Topics

v0.6.0
======

Release Summary
---------------

Replace the selfhost-specific Mihomo client tier with named proxy providers and ordered extra tiers, expand built-in declarative rule groups and inventory rule extensions, add TPROXY inbound mode to ``mihomo_client``, and rename the nftables roles under the ``nft_`` prefix (``nft_flow_offload``, ``nft_gateway_guard``, and ``nft_tproxy``) with user/DNS interception modes and nftables compatibility fixes. The collection still requires ``ansible-core >= 2.19.0`` and ``ak1ra_lab.general >= 0.4.0``.

Minor Changes
-------------

- Renamed the ``just ansible-collection-install`` recipe to ``just collections-install`` to match the playbook project.
- The ``just collections-install`` recipe now installs the released collection from Galaxy for a consumer-style check, while ``just collections-install-local`` installs the working tree and the test-only collections and overlays the sibling ``ak1ra_lab.general`` checkout when it exists.
- The ``just lint`` recipe is now a read-only ruff check; use ``just fmt`` to apply fixes and formatting.
- The ``just typecheck``, ``just docs-lint``, ``just docs-build``, ``just ansible-lint``, and ``just molecule-*`` recipes use the local collection installed by ``just collections-install-local``.
- The ``mihomo_client`` role adds ``mihomo_client_inbound_mode: tproxy`` alongside ``mihomo_client_tproxy_port`` (default ``7895``) and ``mihomo_client_routing_mark`` (default ``225``). In ``tproxy`` mode the managed host profile renders ``tproxy-port`` and ``routing-mark`` without a TUN device and skips the TUN kernel module and gateway sysctl drop-ins so the role can be composed with ``ak1ra_lab.network.nft_tproxy``, while controller-local GUI subscription profiles keep the TUN layout.
- The ``nft_tproxy`` role adds optional named runtime identity matching via ``nft_tproxy_user`` and ``nft_tproxy_group``, configurable DNS interception through ``nft_tproxy_dns_mode`` (``tproxy``, ``redirect``, or ``none``) and ``nft_tproxy_dns_port`` (default ``53``) for standalone DNS listeners such as Mihomo, and sets ``net.ipv4.conf.all.rp_filter=0`` in gateway mode.
- mihomo_client - add ``mihomo_client_extra_rule_groups`` to append custom rule-based select groups with declarative policy presets (``strict_proxy``, ``proxy``, ``proxy_direct``, ``direct_proxy``, ``reject_direct``).
- mihomo_client - add ``mihomo_client_extra_rule_providers``, ``mihomo_client_extra_rules``, and ``mihomo_client_extra_dns_nameserver_policy`` (backed by the ``ak1ra_lab.network.mihomo_rule_extensions`` filter) so consumers can extend bundled or native rule providers, routing rules, and ``dns.nameserver-policy`` entries directly from inventory without copying ``config.yaml.j2``.
- mihomo_client - expand the shipped profile with ``Google``, ``Apple``, ``Microsoft``, ``Dev``, ``Cloud``, ``Games``, ``Social``, ``DomesticMedia``, ``Finance``, ``Scholar``, and ``Speedtest`` selectors, matching MetaCubeX ``.mrs`` rule providers, ``@cn`` domestic DoH entries, and ``geosite-geolocation-!cn`` fallback routing.
- mihomo_client - extra tiers omit their ``所有节点`` catch-all group by default; set ``catch_all`` to true on a tier to create it. The base tier always keeps its catch-all.
- mihomo_client - generate the same provider and group sections for deployed and subscription profiles. Support controller payload files, per-region upstreams and optional static chain variants. HTTP/file providers with per-region dialers use Mihomo ``override-expr`` (tested on v1.19.34).

Breaking Changes / Porting Guide
--------------------------------

- Renamed the nftables roles under a common ``nft_`` prefix: ``ak1ra_lab.network.flow_offload`` to ``ak1ra_lab.network.nft_flow_offload``, ``ak1ra_lab.network.proxy_guard`` to ``ak1ra_lab.network.nft_gateway_guard``, and ``ak1ra_lab.network.tproxy`` to ``ak1ra_lab.network.nft_tproxy``. Update role references and public variable prefixes accordingly (``nft_flow_offload_*``, ``nft_gateway_guard_*``, and ``nft_tproxy_*``).
- The renamed ``nft_gateway_guard`` role now deploys ``/etc/nftables.d/ansible_gateway_guard.nft`` with ``table inet ansible_gateway_guard`` and ``ansible-gateway-guard`` log prefixes instead of ``ansible_proxy_guard``. It does not automatically remove legacy ``/etc/nftables.d/ansible_proxy_guard.nft`` files; tear down ``proxy_guard`` with ``proxy_guard_state: absent`` before upgrading, or remove ``/etc/nftables.d/ansible_proxy_guard.nft`` manually and restart ``nftables.service`` so the old and new tables do not load together. ``nft_flow_offload`` and ``nft_tproxy`` keep their existing target-host file and table names.
- mihomo_client - generate provider-scoped groups with REJECT for empty membership. The AI domain set takes precedence over DIRECT-capable rules, and AI only offers proxy groups and REJECT. Telegram and Entertainment follow PROXY without a separate DIRECT entry. The built-in profile requires a core supporting empty-fallback.
- mihomo_client - replace the ``Steam`` selector with ``Games`` (covering Steam and other non-CN game platforms) and move built-in rule-based selectors out of ``mihomo_proxy_profile`` into ``_mihomo_client_rule_groups``. Callers invoking the filter directly must pass ``rule_groups`` to generate rule selectors beyond ``PROXY`` and ``FINAL``.
- mihomo_client - replace the selfhost-specific tier, node inputs, chain variables and the separate selfhost-tier template with named proxy providers, ordered extra tiers and a single profile. Migrate existing inventories before upgrading.

Bugfixes
--------

- The ``nft_tproxy`` role no longer renders a full-line comment inside the multi-line ``elements = { ... }`` block of the ``reserved_ip4`` set. nftables 1.0.2 (Ubuntu 22.04, which the role metadata declares as supported) rejects it with "syntax error, unexpected newline, expecting comma or '}'", so ``nftables.service`` failed to start there. The note about the deliberately omitted ``198.18.0.0/15`` range now sits above the set.
- The ``nft_tproxy`` role renders the ``output_dns`` nat chain with the numeric ``NF_IP_PRI_NAT_DST`` (``-100``) priority instead of the named ``dstnat`` priority. nftables before 1.0.7 (for example Debian 12 with nftables 1.0.6) only accepts the named ``filter`` priority in the output hook and rejected ``dstnat`` there with "invalid priority expression value in this context", so ``nftables.service`` failed to start when ``nft_tproxy_dns_mode`` was ``redirect``.
- mihomo_client - keep an empty ``mihomo_client_proxy_providers`` mapping valid; it renders the top-level selectors with their DIRECT and REJECT members instead of failing during profile generation.
- mihomo_client - move ``DST-PORT,22,SSH`` below private-network rules and move ``geoip-*`` rules after all domain rules (with ``no-resolve`` on ``geoip-private``, ``geoip-telegram``, and ``geoip-google``) so domain routing is not preempted by ``geoip-cn`` or premature DNS lookups.
- mihomo_client - reject HTTP/file ``dialer_by_region`` combined with native ``proxy-name``, ``additional-prefix`` or ``additional-suffix`` renames; Mihomo applies the rename before the generated expressions and could leave nodes on ``REJECT``.
- mihomo_client - tighten node failover health-check settings so broken upstreams fail over faster.
- mihomo_client - validate the staged Mihomo profile as the service user before replacing the live configuration, probe ``override-expr`` when used, preserve case-sensitive artifact paths, and allow check mode before the service exists.
- mihomo_providers - reject the Mihomo-reserved ``default`` provider name in the public provider normalizer as well as the tiered profile filter.

v0.5.0
======

Release Summary
---------------

Add Mihomo chain proxying, a generic HTTP/SOCKS5 listener, HTTP rule providers and GUI subscription profiles, Hysteria2 port hopping, and VLESS REALITY hybrid key exchange support. Improve check mode, validation, and teardown across the networking roles. Update consumers of generated Mihomo artifacts for the new ``.yml`` filenames. The collection still requires ``ansible-core >= 2.19.0`` and ``ak1ra_lab.general >= 0.4.0``.

Minor Changes
-------------

- Controller-generated artifacts now use the ``.yml`` extension. The affected paths are ``host_vars/<host>/mihomo_client.yml``, ``host_vars/<host>/mihomo_server.yml``, ``config/client_outbounds/<host>.proxies.yml`` and ``<host>.config.yml``. Target-host files (``/etc/mihomo/config.yaml`` and ``/etc/mihomo/providers/selfhost.yaml``) keep their names. An existing ``host_vars/<host>/mihomo_{client,server}.yaml`` file remains a fallback, so its credentials are reused instead of regenerated; the legacy file is not renamed or deleted automatically, and ``.yml`` wins when both exist.
- Document per-bridge and per-namespace-link options in the role argument specs
- Make ``systemd_netns_verify_url`` a role default so inventory can select its own exit-IP verification endpoint
- The CI, docs, release and Dependabot workflows, the ``just`` recipes, pre-commit hooks, and the editor/YAML formatter scaffolding are aligned with the sibling ``general`` and ``certificate`` collections.
- The ``mihomo_client_local_artifacts_dir`` render also writes a ``<host>.subscription.yml`` GUI subscription profile when ``mihomo_client_rule_provider_base_url`` is set, with inline self-hosted nodes and no external-controller/secret.
- The ``mihomo_client`` README documents the SSH routing contract. ``DST-PORT,22,SSH`` only covers the standard port because mihomo does not sniff SSH, and non-standard endpoints need explicit destination rules in a copied template.
- The ``mihomo_client`` role can chain self-hosted nodes selected by ``mihomo_client_selfhost_chain_protocols``; each non-HTTP/SOCKS5 protocol keeps its direct node and gets a ``<name>-chain`` clone with ``dialer-proxy`` pointed at the matching region ``- AUTO`` group. No protocol is cloned by default; add ``ss`` (or another landing) explicitly. ``mihomo_client_selfhost_chain_udp`` is the single UDP switch for generated chain nodes and defaults to false; direct nodes keep their own UDP setting.
- The ``mihomo_client`` role can render the bundled .mrs rule providers as HTTP providers from ``mihomo_client_rule_provider_base_url`` and skip the ``BundleMRS.7z`` download, so a generated profile can be used by mihomo GUI clients that cannot read the local bundle.
- The ``mihomo_client`` shipped profiles enable ``tun.strict-route`` so traffic that would bypass the IPv4-only TUN, notably IPv6 while the profile keeps IPv6 disabled, cannot leak direct; ``route-exclude-address`` keeps the private IPv4 ranges on the normal path.
- The ``mihomo_server`` role adds opt-in Hysteria2 port hopping.  The listener stays on ``mihomo_server_hysteria2_port`` while a dedicated nftables table DNATs ``mihomo_server_hysteria2_port_hopping_range`` to it, and the generated client nodes use mihomo's ``ports`` plus ``hop-interval`` fields.  The hop interval defaults to a randomized 15-45 second range instead of a fixed period.  This helps when an ISP blocks or throttles UDP on a specific destination port.
- The ``mihomo_server`` role adds the ``mihomo_server_vless_reality_support_x25519mlkem768`` option (default ``false``) that emits ``reality-opts.support-x25519mlkem768`` on the generated VLESS REALITY client nodes. Enable it when the REALITY server requires the X25519MLKEM768 hybrid key exchange.
- The ``mihomo_server`` role can deploy an opt-in generic proxy listener. ``mihomo_server_proxy_type`` selects HTTP, SOCKS5 or mixed; the default SOCKS5 exposes the smallest surface. It uses per-user credentials and optional TLS, and emits the matching client node(s) for chain landings. SOCKS5/mixed support UDP but stay TCP-only unless ``mihomo_server_proxy_udp`` is enabled.
- The ``mihomo_server`` role now defaults ``mihomo_server_vless_reality_dest`` and ``mihomo_server_anytls_jls_dest`` to ``www.debian.org:443``. Set these values explicitly to retain a deployment's existing targets, or redistribute the regenerated client nodes after changing them.
- The ``mihomo_server`` target-selection documentation now warns against running full ``/24`` or ASN scans from the production VPS. Scan locally or from a disposable host, then verify a shortlisted target from the VPS with a single TLS handshake.
- The ``mihomo_server``, ``mihomo_install``, and ``mihomo_client`` roles split their monolithic contract assertion into semantically grouped tasks, so a validation failure names the variable family that violates the contract.
- The weekly ansible-core devel/milestone sanity jobs now recognize the intentional nftables template shebang on ansible-core 2.22 and 2.23, matching the existing 2.19-2.21 sanity ignore entries.

Breaking Changes / Porting Guide
--------------------------------

- Consumers that reference the generated client nodes must update ``mihomo_client_selfhost_files`` from ``<host>.proxies.yaml`` to ``<host>.proxies.yml``. Existing generated client-node ``.yaml`` artifacts are left in place.
- Hysteria2 salamander obfuscation and HTTP/3 masquerade are mutually exclusive. If you enable ``mihomo_server_hysteria2_obfs_enabled``, set ``mihomo_server_hysteria2_masquerade_enabled`` to ``false`` before deploying.
- The default ``mihomo_client_selfhost_chain_protocols`` treats self-hosted HTTP and SOCKS5 nodes as chain-only, even when automatic chain expansion is disabled. For existing deployments that intentionally use a direct HTTP or SOCKS5 node, remove its protocol from the list. To use the nodes as chain landings, configure at least one proxy provider and use the selfhost-tier profile or a custom template with separate dialer groups.
- The experimental ``tproxy`` role now validates ``tproxy_route_table`` against the range 1-252 and requires distinct interception and bypass marks. Update custom routing settings that fall outside this contract.
- Use a single unit in ``proxy_guard_throttle_timeout`` and ``proxy_guard_auto_ban_timeout``. Express compound timeouts such as ``1m30s`` as ``90s`` before upgrading.

Security Fixes
--------------

- Exclude workspace-local ``.aws`` and ``.codex`` directories from collection tarballs
- Suppress self-hosted Mihomo credentials in client role validation and artifact-loading task output

Bugfixes
--------

- A supplied non-empty ``mihomo_client_api_secret`` is no longer written to the generated host_vars file; only a generated secret is persisted, so a value in group_vars or host_vars stays in its original file.
- Bind ``tproxy`` local policy routing to ``lo`` and load ``nf_conntrack`` before applying its sysctl settings
- Clean up ``mihomo_install`` staging files after failures, create custom binary parent directories, and gather architecture facts as needed
- Documentation linting now passes ``docs/docsite/antsibull-docs.cfg`` to antsibull-docs, which disables the default ``~/antsibull.log`` file emitter while keeping warnings on stderr.
- Exclude generated role and plugin reference pages from collection tarballs after a local docs build
- Gather missing ``netplan_static`` network facts, recalculate the default gateway on each invocation, and reject CIDR masks in fields that take a bare IPv4 address
- Honor ``tproxy_interface`` and ``tproxy_interface6`` in nftables rules, bypass IPv6 when interception is disabled, and limit local-mode prerouting to loopback
- Make ``systemd_bridge`` teardown idempotent when handing a physical interface back to DHCP or static addressing, and reload active NetworkManager before restarting networkd
- Match netplan MAC addresses per definition and account for ``/run/netplan`` shadowing persistent YAML files
- Read cloud-init networking settings as YAML in ``netplan_static``, keep cloud-init netplan files in the conflict scan when takeover is disabled, and skip backing up files in check mode
- Reject CIDR masks and whitespace in ``systemd_resolved`` nameserver entries, and continue to allow the optional ``#server-name`` suffix
- Remove the stale certificate renewal hook when disabled and clean up optional port-hopping state only where it exists
- Render ``cloud_init`` drop-ins without extraneous whitespace and create the drop-in directory only when managing a file
- Run read-only ``systemd_netns`` probes in check mode, match hook ownership exactly during teardown, and handle both cgroup layouts
- Serialize repeated values without YAML anchors in ``ak1ra_lab.network.to_pretty_yaml`` for Mihomo and other consumers
- Skip REALITY key generation in check mode and validate command output before using generated keys
- Start ``systemd-resolved`` before pointing the resolver at it and restore the resolver path without deleting it first or starting an inactive service during teardown
- Teach the ``networkd_conflicts`` filter to honor negated ``Name=`` matches, handle empty ownership markers, and reject malformed inputs
- The ``mihomo_client`` profiles now route the standard SSH port to the ``SSH`` selector with ``DST-PORT,22,SSH``; the selfhost-tier profile was missing the rule entirely, leaving its ``SSH`` group unreachable.
- The ``mihomo_client`` role now restarts ``mihomo.service`` when ``providers/selfhost.yaml`` changes instead of relying on the provider hot reload, which can leave stale nodes in memory (for example after a REALITY or JLS target change).
- The ``mihomo_server`` TLS renewal hook now restarts ``mihomo.service`` instead of asking systemd to reload it, so renewed certificate material is loaded reliably.
- Use bounded dynamic sets with idle expiry for ``proxy_guard`` rate tracking and match IPv6 TCP through extension headers
- Use established connections for ``flow_offload``, gather missing interface facts, validate interface names, and ensure nftables is running when applying offload rules
- Validate imported client artifact structure and reject recursive dialers on chain-only nodes
- Validate namespace link and bridge inputs, disable IPv6 before bringing up veth links, and apply pending handlers before verifying connectivity
- Validate rendered Mihomo configs as the service user before startup and before the client takes over DNS

v0.4.0
======

Release Summary
---------------

First Galaxy release of the reorganized network collection. The collection
now depends on ``ak1ra_lab.general >= 0.4.0`` and no longer contains the
``random_*`` lookups. ``flow_offload`` and ``proxy_guard`` remain part of the
active collection, including their Molecule scenarios and documentation.
``tproxy`` remains experimental.

The hand-maintained history for 0.1.0 through 0.3.0 is preserved in
``CHANGELOG-LEGACY.md``; the generated changelog starts with this release.

Minor Changes
-------------

- A local-only ``just collections-install-local`` overlay installs the unpublished sibling ``ak1ra_lab.general`` checkout for lint, mypy, docs and Molecule. tox-ansible and CI continue to resolve the published general from Galaxy.
- Added a protected release workflow that builds, imports and publishes the collection from the ``vX.Y.Z`` GitHub release tag matching ``galaxy.yml``.
- Added the tox-ansible matrix for ansible-core 2.19/2.20/2.21 and the weekly devel/milestone environments, plus mypy alongside ruff and ansible-lint.
- CI and the release workflow now run ``galaxy-importer`` against the tarball produced by the build step instead of rebuilding the collection, so the artifact that is tested is the artifact that is published.
- CI installs ansible-lint, antsibull-changelog and Molecule from the uv dependency groups and runs every Python tool through ``uv run``, matching the local just recipes. The Docs workflow grants Pages write access only to the deploy job.
- Flattened the Molecule scenarios, limited each role to its supported Debian/Ubuntu images, and gave each scenario its own containers instead of a shared lifecycle or ``MOLECULE_GLOB``.
- Migrated release notes to antsibull-changelog. ``CHANGELOG.rst`` is now the canonical changelog, generated from ``changelogs/fragments/``; the pre-Galaxy 0.1.0-0.3.0 history is kept in ``CHANGELOG-LEGACY.md``.
- Migrated the documentation site to Sphinx and antsibull-docs. Role reference pages are generated from ``meta/argument_specs.yml`` and filter reference pages from the plugin documentation, replacing MkDocs.
- Moved the shared test-only collection requirements from ``tests/molecule/requirements.yml`` to ``tests/requirements.yml`` so ansible-lint and every tox-ansible test environment use the same file.
- Prepared the collection for Galaxy with GPL-3.0-or-later licensing, an ansible-core 2.19.0 minimum, the ``ak1ra_lab.general >= 0.4.0``, ``ansible.posix``, ``community.general`` and ``ansible.utils`` dependencies, ``build_ignore`` instead of ``manifest``, controller-side ``requirements.txt`` (``netaddr``) and ``meta/execution-environment.yml``.
- Removed the hard-coded collection version, license and dependency assertions from CI. The release workflow already checks the release tag against ``galaxy.yml``, and ``galaxy-importer`` validates the metadata.
- The ``just ansible-collection-install`` recipe now also installs the shared test-only collections, and the lint and Molecule recipes keep Ansible data under the repository's ``.ansible/`` directory.
- The ``tproxy`` role is marked **experimental**. The role name is unchanged, but its variable contract and deployed artifacts may still change without a deprecation cycle until the role is promoted.
- The build step now asserts that exactly one collection artifact exists and exposes its path to the importer, smoke test and publish steps.
- The new ``netplan_static_default_interface`` option selects the physical interface that carries the static default route. The new ``netplan_static_default_routes`` filter reads the kernel main table (``/proc/net/route``), and ``netplan_static_gateway`` defaults to ``auto`` so the gateway is captured from that interface.
- The operational playbooks moved to the separate ``ansible-playbooks-services`` repository; the collection is now the network role and plugin library only. The mihomo certbot composition (``mihomo_server_certbot.yaml``) lives in that repository, not in the collection.

Breaking Changes / Porting Guide
--------------------------------

- The ``random_password``, ``random_base64_key`` and ``random_uuid`` lookup plugins moved to ``ak1ra_lab.general`` 0.4.0. Use the ``ak1ra_lab.general.random_*`` FQCNs; the network-namespaced plugins are removed in this release.

Bugfixes
--------

- CI action pins were refreshed to ``actions/setup-python`` 7.1.0, ``astral-sh/setup-uv`` 10.3.1 and ``actions/upload-pages-artifact`` 5.0.0.
- Excluded ``AGENTS.md`` and the generated ``dist`` directory from the Galaxy artifact.
- Molecule filters the container's loopback resolver stub and reads the systemd-resolved uplink view before configuring the test resolver, so the resolver scenarios no longer break package downloads in later scenarios. The ``tproxy`` prepare also retries a transient package-download failure.
- Removed the unused ``distlib`` development dependency. It is only required by the legacy ``manifest`` key in ``galaxy.yml``, which this collection does not use.
- The Molecule job authenticates its GitHub release lookups with the workflow ``GITHUB_TOKEN``, so the ``mihomo_install`` and ``mihomo_client`` scenarios no longer fail when the shared runner IP reaches the unauthenticated ``api.github.com`` rate limit.
- The ``flow_offload`` role now asserts a non-empty interface list before rendering the flowtable when the master switch is on, instead of writing a drop-in with an empty ``devices`` set.
- The ``flow_offload`` role resolves an empty ``flow_offload_interfaces`` default when facts are not gathered, so the ``absent`` state (and the Molecule cleanup play) works on hosts that disable fact gathering.
- The ``mihomo_client`` Molecule verify play checks the controller-local profile mirrors only for the scenario's own images, so it no longer expects a mirror for an image the limited converge never touched.
- The ``netplan_static`` role no longer fails when a TUN client such as ``mihomo_client`` owns ``ansible_facts.default_ipv4`` through policy routing. The TUN (``mihomo0``) is never rendered; the role selects the captured ethernet interface and gateway from the kernel main table instead.
- The ``netplan_static`` role treats an empty ``ansible_facts.default_ipv6`` mapping as "no IPv6 default route" instead of failing the IPv6-loss gate on hosts with IPv6 disabled.
