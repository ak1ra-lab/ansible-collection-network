.. _ansible_collections.ak1ra_lab.network.docsite.getting-started:

Getting started
===============

Install the collection
----------------------

Install the released collection from Ansible Galaxy:

.. code-block:: shell

   ansible-galaxy collection install ak1ra_lab.network

Or set the minimum version in a consumer ``requirements.yml``:

.. code-block:: yaml

   ---
   collections:
     - name: ak1ra_lab.network
       version: ">=0.5.0"

.. code-block:: shell

   ansible-galaxy collection install -r requirements.yml

Galaxy resolves ``ak1ra_lab.general >= 0.4.0``, ``ansible.posix``,
``community.general``, and ``ansible.utils`` from ``galaxy.yml``
automatically.

This collection ships roles and filter plugins only. Operational playbooks
that compose the roles live in
`ansible-playbooks-services <https://github.com/ak1ra-lab/ansible-playbooks-services>`_;
install that repository separately when you need ready-made deployment entry
points.

For development in this repository, ``just collections-install-local``
installs the working tree, its Galaxy dependencies, and the shared test-only
collections into ``.ansible/collections`` for lint, mypy, and docs. It overlays
the sibling ``ak1ra_lab.general`` checkout when it exists; set
``GENERAL_COLLECTION`` to use another path. ``just collections-install``
installs the released collection from Galaxy for a consumer-style check.
tox-ansible and CI resolve the published general from Galaxy.

Control-node requirements
-------------------------

- ``ansible-core >= 2.19.0`` (``meta/runtime.yml``); tested with 2.19, 2.20,
  and 2.21 plus the weekly ``devel``/``milestone`` builds.
- Controller Python ``>= 3.11``; tested with 3.11, 3.12, and 3.13.
  ansible-core 2.20 and 2.21 additionally support Python 3.12-3.14.
- ``ansible.utils >= 6.0.0`` (a ``galaxy.yml`` dependency) for the ``ipaddr``
  and ``in_network`` filters used by the ``systemd_bridge`` and
  ``systemd_netns`` roles.
- ``netaddr`` for the ``ansible.utils.ipaddr`` filter; the repository ships it
  in ``requirements.txt``:

  .. code-block:: shell

     uv pip install -r requirements.txt

- ``ak1ra_lab.general >= 0.4.0`` for the ``mihomo_install``,
  ``mihomo_client``, and ``mihomo_server`` roles (``github_releases_info``,
  ``cpu_info``, and the ``random_*`` lookups). Certificate issuance is not
  part of this collection; the consumer supplies the TLS material.

The development environment uses ``uv``; ``just collections-install-local``
installs the working tree, its Galaxy dependencies, and the shared test-only
collections for lint/mypy/docs. Molecule installs the collection under test and
the test collections from ``tests/requirements.yml`` itself.

Managed-node requirements
-------------------------

The roles target systemd-based Linux. The Molecule images used by this
repository are Debian 12 (target Python 3.11), Debian 13 (target Python
3.13), and Ubuntu 24.04 (target Python 3.12). The roles use the managed
node's ``/usr/bin/python3``.

The ``systemd_bridge`` and ``systemd_netns`` roles require
``systemd-networkd``, which is not available on the RHEL family. Fedora would
additionally need the separate ``systemd-networkd`` package and the
``iproute`` package name.

Upgrading from 0.5.0
--------------------

The next release replaces the selfhost-specific client variables with named
proxy providers and ordered extra tiers. Move
``mihomo_client_selfhost_proxies`` to an inline provider's ``payload``,
``mihomo_client_selfhost_files`` to its ``payload_files``, and the old tier
switch to ``mihomo_client_extra_tiers``. The regional chain variables become
the provider's ``dialer_by_region`` and ``chain_variants`` settings. Extra
tiers no longer create their ``所有节点`` catch-all group by default; set
``catch_all: true`` on a tier that needs it. The role no longer ships
``config.selfhost.yaml.j2``. See the
:doc:`mihomo_client role guide <mihomo_client_role>` migration section for the
variable-by-variable mapping and the AI/SSH routing changes.

The nftables roles are also renamed under a common ``nft_`` prefix:
``flow_offload`` becomes ``nft_flow_offload``, ``proxy_guard`` becomes
``nft_gateway_guard``, and ``tproxy`` becomes ``nft_tproxy``, with matching
``nft_*`` public variable prefixes. ``nft_gateway_guard`` now deploys
``/etc/nftables.d/ansible_gateway_guard.nft`` (``table inet ansible_gateway_guard``)
and does not automatically delete the old ``ansible_proxy_guard.nft`` file; run
the old ``proxy_guard`` role with ``proxy_guard_state: absent`` before
upgrading, or remove ``/etc/nftables.d/ansible_proxy_guard.nft`` manually and
restart ``nftables.service``. ``nft_flow_offload`` and ``nft_tproxy`` keep
their existing target-host file and table names.

Upgrading from 0.4.0
--------------------

Update any ``mihomo_client_selfhost_files`` entries that reference generated
``<host>.proxies.yaml`` files to use ``<host>.proxies.yml`` after redeploying the
server role. If upgrading directly from 0.4.0 to the release that introduces
provider tiers, also apply the 0.5.0 migration above and move those entries to
an inline provider's ``payload_files``. Review the :doc:`changelog` for the new
HTTP/SOCKS5 chaining defaults and Hysteria2 obfuscation settings before
upgrading.

Next steps
----------

- :doc:`architecture` for how the role families fit together.
- :doc:`playbooks` for where the operational playbooks live.
- :doc:`filters` for the generated filter reference.
- :doc:`collection_index` for the generated role reference.
