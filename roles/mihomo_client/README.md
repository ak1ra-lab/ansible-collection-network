# ak1ra_lab.network.mihomo_client

> The canonical variable reference is generated from
> [`meta/argument_specs.yml`](meta/argument_specs.yml) in the
> [collection documentation](https://ak1ra-lab.github.io/ansible-collection-network/collection_index.html).
> This README keeps purpose, requirements, deployed artifacts,
> profile behavior, examples, and operational notes.

Deploys [mihomo](https://github.com/MetaCubeX/mihomo) as a transparent-proxy
client in either TUN mode (default, based on the hand-written
[mihomo-setup](https://github.com/ak1ra-lab/mihomo-setup) deployment) or TPROXY
mode (composed with `ak1ra_lab.network.nft_tproxy`):

- **TUN mode** (`mihomo_client_inbound_mode: tun`, default): the TUN inbound
  (`auto-route` + `strict-route` + `auto-redirect` + `auto-detect-interface` +
  `dns-hijack`) captures both local and LAN-forwarded traffic, so a LAN client
  only needs this host as its gateway/DNS — no external nftables marking,
  policy-routing service or `ak1ra_lab.network.nft_tproxy` dependency;
- **TPROXY mode** (`mihomo_client_inbound_mode: tproxy`): omits the `tun` stack
  and renders `tproxy-port` (`mihomo_client_tproxy_port`, default `7895`) plus
  `routing-mark` (`mihomo_client_routing_mark`, default `225`) so the consumer
  playbook can compose it with `ak1ra_lab.network.nft_tproxy`
  (`nft_tproxy_dns_mode: redirect`, `nft_tproxy_user: mihomo`,
  `nft_tproxy_group: mihomo`) and optional `nft_flow_offload` /
  `nft_gateway_guard` tables; GUI subscription renders keep the TUN shape;
- provider tiers generate regional selectors and latency-test groups for the host and subscription profiles;
- DNS stays `redir-host` (real answers) with a static rule-set split:
  `nameserver-policy` sends the direct-routed domain sets to domestic DoH,
  the custom internal set to its own resolvers, and everything else leaves
  through the foreign DoH `#RULES` pair - no `fallback`/`fallback-filter`,
  no GeoIP/GeoSite data file;
- profile changes, including inline provider payload edits, restart the
  service.  mihomo's provider hot reload is not reliable for every change
  (REALITY/JLS target updates can leave stale nodes in memory), so the role
  does not depend on it.

The role owns the service identity (`mihomo` user/group), the profile, the
systemd unit and the service.  It does **not** install the binary: the
consumer composition in `ansible-playbooks-services` applies
`ak1ra_lab.network.mihomo_install` before this role, and the role only
asserts that the binary exists.  It also provisions the data file the profile
depends on (`BundleMRS.7z`, resolved from the MetaCubeX/meta-rules-dat
release and verified with the GitHub asset digest).

It does **not** manage a firewall, the host's default route outside mihomo's
own policy routing, or subscription credentials (keep those in uncommitted
group_vars).

## Requirements

- A systemd-based Linux host. In `tun` mode, `/dev/net/tun` and the `tun`
  kernel module (loaded at boot through the role's `modules-load.d` entry) are
  required, and the default TUN `auto-redirect` needs kernel nftables support
  (Debian/Ubuntu stock kernels have it; kernels without it need
  `DISABLE_NFTABLES=true` plus `iptables`, set through a unit drop-in). In
  `tproxy` mode, no TUN device is opened; pair the role with
  `ak1ra_lab.network.nft_tproxy` in the consumer playbook. The mihomo binary is
  deployed by `ak1ra_lab.network.mihomo_install` (systemd Linux, static `.gz`
  archive).
- A host resolver that can be freed for `dns.listen`: on Debian/Ubuntu
  cloud images the role stops/disables systemd-resolved and takes over
  `/etc/resolv.conf` (see [DNS](#dns)). When composed with `nft_tproxy`, set
  `nft_tproxy_etc_resolv_conf: false` so this role stays the sole owner of
  `/etc/resolv.conf`.
- For gateway mode the host must be the LAN's gateway (or be advertised as
  one). In `tun` mode the role sets `net.ipv4.ip_forward=1` and
  `net.ipv4.conf.all.rp_filter=0`; switching back to `local` or `tproxy` mode
  removes the drop-in (`nft_tproxy` owns forwarding sysctls in TPROXY
  deployments), though runtime sysctl values persist until reboot.
- Control node: `ak1ra_lab.general` (>= 0.4.0) for `github_releases_info`;
  Galaxy resolves it from the collection dependencies.

## What it deploys

| Artifact | Purpose |
| --- | --- |
| `/usr/local/bin/mihomo` | mihomo binary, deployed by `mihomo_install` (consumer playbook) |
| `/etc/mihomo/config.yaml` | the rendered profile (`mihomo_client_config_template`) |
| `/etc/mihomo/providers/` | airport subscription caches (role-created directory, contents user-managed) |
| `/etc/mihomo/BundleMRS.7z` | rule-set bundle, deployed only in bundle mode (release download or explicit `*_src` file/URL) |
| `/etc/systemd/system/mihomo.service` | service unit (`ExecStartPre` config test, capabilities for TUN/TPROXY + :53) |
| `/etc/resolv.conf` | static `nameserver 127.0.0.1` while deployed (`mihomo_client_dns_manage_resolv_conf`); teardown restores the distro stub symlink |
| `/etc/modules-load.d/ansible-mihomo-client.conf` | `tun` module at boot (`tun` inbound mode only; removed in `tproxy` mode) |
| `/etc/sysctl.d/90-ansible-mihomo-client-gateway.conf` | `ip_forward` / `rp_filter` (`tun` gateway mode only; removed in `local` or `tproxy` mode) |
| `<local artifacts dir>/<host>.config.yml` | optional controller-local profile mirror (`mihomo_client_local_artifacts_dir`) |
| `<local artifacts dir>/<host>.subscription.yml` | optional GUI subscription render, written to the same directory when a rule-provider base URL is set |
| `inventory/host_vars/<host>/mihomo_client.yml` (or the configured `mihomo_client_host_vars_file`) | generated Clash API secret (0600, auto-loaded on later runs; only written when the secret was generated) |

The generated host_vars file was renamed from `.yaml` to `.yml`. An existing
`mihomo_client.yaml` remains a valid fallback; the `.yml` file wins when both
exist. The legacy file is not renamed or deleted automatically, and `.yml` is
written when the role generates the secret.

## How it works

`tasks/present.yml` ensures the service identity, asserts the binary
deployed by `mihomo_install`, fetches the data file in bundle mode, generates
the Clash API secret (persisted to host_vars only when generated) when it was
not provided, renders the provider and group configuration, optionally
renders the GUI subscription profile on the controller, frees the resolver
port (`systemd-resolved`) and takes over `/etc/resolv.conf` before the service
starts, persists the `tun` module and gateway sysctl drop-in in `tun` mode (or
removes them when switching to `tproxy` or `local`), then validates the config
with `mihomo -t -d /etc/mihomo` before
enabling and starting the service.  The service unit runs the same config
test as `ExecStartPre`, and `Restart=on-failure` recovers from a crashed
engine.

## Proxy groups

Every provider belongs to one tier. Unassigned providers form the base tier.
The base tier always creates a catch-all and region groups. Extra tiers create
region groups and skip their `🚀 所有节点 - <label>` catch-all unless
`catch_all: true` is set. A US manual group in the residential tier might be
named `🇺🇸 美国节点 - 住宅`; its latency-tested counterpart is
`🇺🇸 美国节点 - 住宅 - AUTO`. The initial selection is the base catch-all, or
the first extra tier catch-all when one is enabled; otherwise it falls back to
the first extra-tier manual region group, or the first generated group for an
AUTO-only tier. Manual selection takes precedence over AUTO when both exist.

All generated groups use `empty-fallback: REJECT`. Use Mihomo v1.19.27+
for this setting on the host and in GUI clients. `AI` uses the `strict_proxy`
policy: it lists generated proxy groups and explicit `REJECT`, so a manual
switch of `PROXY` to `DIRECT` cannot affect `AI`. Provider leaf groups exclude
direct and routing-control adapters. Use trusted providers. Explicit rejects
run first, followed by the AI domain set before any `DIRECT`-capable rule. This
covers recognized AI domains while Mihomo manages routing. A host-wide policy
after the service stops requires a firewall.

Rule-based top-level selectors are declarative rather than hardcoded in the
filter plugin: the built-in catalog lives in `vars/main.yml`
(`_mihomo_client_rule_groups`), and `mihomo_client_extra_rule_groups` appends
extra selectors (`strict_proxy`, `proxy`, `proxy_direct`, `direct_proxy`, or
`reject_direct`) for custom templates. In the shipped profile:

- `Apple`, `Microsoft`, `DomesticMedia`, `Speedtest` and `SSH` default to `DIRECT` (`direct_proxy`);
- `Dev`, `Cloud`, `Games`, `Scholar`, `FINAL` and `PROXY` follow `PROXY` and offer manual `DIRECT` (`proxy_direct`);
- `Google`, `Telegram`, `Social`, `Entertainment` and `Finance` follow `PROXY` and can pin a specific tier group (`proxy`).

All domain rules run before the trailing IP rules (`geoip-telegram` and
`geoip-google` with `no-resolve`, then `geoip-cn` right before `MATCH,FINAL`)
so domain-based requests are matched without premature DNS lookups or `geoip-cn`
interception. `geosite-geolocation-!cn` catches general overseas domains into
`PROXY` before `MATCH,FINAL`.

### Rule provider sources

By default the bundled rule providers are `type: file` entries backed by
`BundleMRS.7z` (`path-in-bundle`): the role downloads the bundle and mihomo
extracts each `.mrs` member on first use.  Set
`mihomo_client_rule_provider_base_url` to the raw base URL of the
`meta-rules-dat` `meta` branch instead:

```yaml
mihomo_client_rule_provider_base_url: >-
  https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta
```

Every bundled provider then renders as `type: http`, for example
`url: <base>/geo/geosite/private.mrs` and
`url: <base>/geo/geoip/cn.mrs`, with the local cache under `./rules/...`, a
30-day refresh interval and `proxy: DIRECT` so the fetch does not depend on
the rules it is loading.  The role skips the `BundleMRS.7z` download entirely
in this mode, so `mihomo_client_bundle_*` becomes unused.  A jsDelivr mirror
works as well: `https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@meta`;
remove `proxy: DIRECT` in a copied template only when the endpoint is
reachable solely through the proxy.

The URL source applies to the host profile, the controller-local mirror and
the subscription render.  The host fetches the `.mrs` files at startup, so
bundle mode remains the better choice for a gateway that should not depend on
a remote CDN.

### SSH routing

The `SSH` selector is matched by `DST-PORT,22,SSH` after the private-network
direct rules (`geosite-private` / `geoip-private`) and before `geosite-cn`, so
LAN SSH stays direct while internet SSH sessions follow the `SSH` group
(defaulting to `DIRECT` and switching with the dashboard selector). The rule
covers only the standard port: mihomo sniffs HTTP, TLS and QUIC only, so it
cannot recognize SSH on another port (sing-box has an SSH sniffer; mihomo does
not). Add explicit destination rules via `mihomo_client_extra_rules` (no
template copy required) for non-standard endpoints, for example:

```yaml
mihomo_client_extra_rules:
  - DST-PORT,2222,SSH
  - IP-CIDR,203.0.113.10/32,SSH,no-resolve
```

`DST-PORT` accepts a port or range list (`22`, `2200-2299`, `22/2222`), and
the rules must stay above the `geosite-cn` / `geoip-cn` direct rules to take
effect for domestic destinations.  A `SRC-IP-CIDR` rule would route all
traffic from a client through `SSH`, not just its SSH sessions; prefer
destination rules.  For sessions originated on this host,
`PROCESS-NAME,ssh,SSH` catches the `ssh` client on any port, but process
matching cannot see LAN clients, so it is not a gateway-side substitute for
destination rules.

### Custom rule sets

The profile pre-fills seven inline rule providers; each one (and its rule)
only exists when the matching `mihomo_client_custom_*_payload` list is
non-empty:

- `custom-internal-rule-set` -> `DIRECT` and the internal resolvers
  (`mihomo_client_custom_internal_nameservers`; set both together, the play
  fails otherwise);
- `custom-rejected-rule-set` and `custom-rejected-rule-set-ip` -> `REJECT`;
- `custom-direct-rule-set` and `custom-direct-rule-set-ip` -> `DIRECT` (the
  domain set resolves through the domestic DoH pair);
- `custom-proxied-rule-set` and `custom-proxied-rule-set-ip` -> `PROXY`.

Domain sets take clash wildcard domains (`ads.example` matches exactly,
`.ads.example` the subdomains, `+.ads.example` both), the `*_ip` sets take
CIDRs (`10.20.0.0/16`).  The two lists are separate because mihomo's
rule-set `behavior` is the payload type, not a hint: `dns.nameserver-policy`
rejects an `ipcidr` rule-set at config load ("rule provider type error,
expect domain") and accepts a `classical` set only with a warning that just
its domain rules are matched, so the internal/direct domain sets stay
`domain` behavior.  Custom rules take precedence over the remaining geo rules after the AI policy;
the internal set routes its domains `DIRECT` and resolves them through the
internal nameservers, while the direct set resolves through the domestic DoH
pair, mirroring its route.

### Extending rule groups, providers, rules, and DNS policies

To add extra routing policies without copying `config.yaml.j2`, combine
`mihomo_client_extra_rule_groups`, `mihomo_client_extra_rule_providers`,
`mihomo_client_extra_rules`, and `mihomo_client_extra_dns_nameserver_policy`:

```yaml
mihomo_client_extra_rule_groups:
  - name: TikTok
    policy: proxy
  - name: Work
    policy: direct_proxy

mihomo_client_extra_rule_providers:
  # Omitting `type` (or setting `type: bundle`) follows BundleMRS.7z or
  # `mihomo_client_rule_provider_base_url` automatically.
  geosite-tiktok:
    behavior: domain
    path: geo/geosite/tiktok.mrs
  # Native `http`, `file`, and `inline` Mihomo providers also pass through.
  work-domains:
    type: inline
    behavior: domain
    payload:
      - "+.corp.example"

mihomo_client_extra_rules:
  - RULE-SET,geosite-tiktok,TikTok
  - RULE-SET,work-domains,Work
  - DST-PORT,2222,SSH

mihomo_client_extra_dns_nameserver_policy:
  "rule-set:work-domains": ["10.0.0.53"]
  "rule-set:geosite-private": ["192.168.1.1", "100.100.100.100"]
```

Extra rules are inserted after `geosite-private` / `geoip-private` (below the
strict `AI` rule and custom inline rule sets) and before `DST-PORT,22,SSH` and
`geosite-cn`. Referenced `RULE-SET` providers, target groups, and `rule-set:`
DNS policy domain behaviors are validated on the controller before deploying.

### Providers and tiers

An inline provider can combine a Vault-backed payload with controller-local
artifacts produced by `mihomo_server`. HTTP providers update independently.
A native file provider needs its file on every client consuming the profile.

```yaml
mihomo_client_proxy_providers:
  airport:
    type: http
    url: "{{ vault_airport_url }}"
  selfhost:
    type: inline
    payload_files:
      - "{{ playbook_dir }}/client_outbounds/node01.proxies.yml"
    dialer_by_region:
      us: "🇺🇸 美国节点 - AUTO"
    chain_variants:
      protocols: [ss]
  residential:
    type: inline
    payload: "{{ vault_residential_nodes }}"
    dialer_by_region:
      us: "🇺🇸 美国节点 - AUTO"
      jp: "🇯🇵 日本节点 - AUTO"

mihomo_client_extra_tiers:
  - name: selfhost
    label: 自建
  - name: residential
    label: 住宅
    types: [select]
```

Inline tiers infer regions from node names including native prefixes and suffixes.
When an inline provider uses `override.proxy-name` or `override.override-expr`,
specify its tier regions and any required dialers explicitly, since Mihomo
evaluates those transformations at load time. Specify
`regions: [us, jp]` for an HTTP/file tier or to pin the displayed regions.
Extra tiers omit their catch-all by default; set `catch_all: true` to create
`🚀 所有节点 - <label>`. An empty region list is therefore valid only with
`catch_all: true`. Set `providers` on a tier when it consumes several named
providers. Each source can be assigned once. The region labels and regexes
live in `vars/main.yml` (`_mihomo_client_regions`) and are passed to the
filter, so a custom region catalog is a role-var override rather than a
template edit.

For one shared upstream, use native `override.dialer-proxy` or provider-level
`dialer-proxy`. For regional
upstreams use `dialer_by_region`. Inline HTTP/SOCKS5 landings require an
upstream. A static provider with `chain_variants` keeps an original and
a suffixed copy for listed protocols such as SS; HTTP/SOCKS5 receive their
dialer in place. Managed dialers target generated provider groups and the
provider dependency graph must be acyclic. HTTP/file sources with regional
dialers require runtime `override-expr` support (tested on Mihomo v1.19.34).
The role probes the installed host core for this capability when the profile uses it.
Custom templates skip both capability probes; confirm the installed core
supports `empty-fallback` and, when used, `override-expr` yourself.
HTTP/file providers cannot combine `dialer_by_region` with native
`override.proxy-name`, `override.additional-prefix` or
`override.additional-suffix`: Mihomo applies those renames before the generated
expressions, so the controller cannot map the final names to regions. Use a
shared upstream or remove the rename. An empty provider mapping is valid and
renders the top-level selectors with their `DIRECT` and `REJECT` members.

### Migration from the paired templates

Move `mihomo_client_selfhost_proxies` to an inline provider's `payload` and
`mihomo_client_selfhost_files` to its `payload_files`. Replace the old tier
switch with an entry in `mihomo_client_extra_tiers`. To reproduce the old
selfhost group set, specify label 自建, regions [sg, jp, us], types [select]
and `catch_all: true` for the old `🚀 所有节点 - 自建` group.
Move the regional chain mapping to `dialer_by_region` using lowercase IDs.
Move clone protocols, suffix, fallback dialer and UDP settings into
`chain_variants`. Remove explicit references to `config.selfhost.yaml.j2`.
The role validates the candidate profile as the service user before replacing
`config.yaml`, then retires the old `providers/selfhost.yaml` by its ownership header.
With custom templates or file providers, review that file manually.

### Subscription artifact

Setting both `mihomo_client_local_artifacts_dir` and
`mihomo_client_rule_provider_base_url` writes the host mirror and a GUI
subscription. Both contain identical proxy providers and groups. The
subscription omits the controller API, dashboard and secret. Both files
contain provider credentials and use mode 0600.

## DNS

The DNS split is static in the profile templates and rule-set based.
`nameserver-policy` (evaluated first) routes the direct-routed domain sets
to the domestic DoH pair:

- `geosite-private` - router portals (`tplogin.cn`, ...), special-use
  domains (`.lan`, `.home.arpa`, ...), private PTR zones and local-service
  names (`.ts.net`, ...).  Public DoH neither resolves nor should see
  those, so override `rule-set:geosite-private` via
  `mihomo_client_extra_dns_nameserver_policy` where an internal resolver
  exists (e.g. `["192.168.1.1", "100.100.100.100"]`);
- `geosite-apple@cn`, `geosite-microsoft@cn`, `geosite-google@cn`,
  `geosite-cloudflare@cn`, `geosite-aws@cn`, `geosite-azure@cn`,
  `geosite-steam@cn`, and `geosite-category-games@cn` - China-accessible CDN,
  cloud and download subsets of Apple, Microsoft, Google, Cloudflare, AWS,
  Azure, Steam and other game platforms.  They route `DIRECT` and resolve
  nearby via domestic DoH while their overseas counterparts leave through
  `Apple`, `Microsoft`, `Google`, `Cloud` and `Games`;
- `geosite-cn`;
- `custom-direct-rule-set` (only when its payload is set);
- `custom-internal-rule-set` (only when its payload and the internal
  nameservers are set) - intranet domains resolved by their own resolvers,
  e.g. `["192.168.1.1"]`.

Everything else falls through to `nameserver`, the `1.1.1.1`/`8.8.8.8` DoH
pair with `#RULES`: the queries follow the routing rules and leave through
the proxy (the DNS server address itself matches `MATCH,FINAL`), so proxied
domains cannot be poisoned.  Node hostnames resolve through
`proxy-server-nameserver` (domestic DoH, direct - routing it through the
proxy would loop).

On Debian/Ubuntu cloud images systemd-resolved owns `127.0.0.53:53` (the
kernel refuses to bind mihomo's wildcard `0.0.0.0:53` next to it - mihomo
logs `Start DNS server error` and keeps running) and manages
`/etc/resolv.conf` through a symlink into `/run`.  The role stops/disables
the service and replaces the symlink with a static `nameserver 127.0.0.1`
(the two switches stay separate for environments where the file is not
writable, e.g. a bind mount), so local resolution goes through the mihomo
DNS module.  Hosts without systemd-resolved are left untouched.

## Data files

`BundleMRS.7z` is only used in bundle mode (empty
`mihomo_client_rule_provider_base_url`).  It is resolved with
`ak1ra_lab.general.github_releases_info` only when the destination is missing
(or forced), and downloaded with the asset digest as the checksum; an
explicit `mihomo_client_bundle_src` (controller-local file or URL) skips the
release lookup entirely.  mihomo extracts each `path-in-bundle` member from
the bundle on first use (e.g. `geo/geosite/steam@cn.mrs`), so no GeoIP/GeoSite
data file is involved.  When a rule-provider base URL is set, the role skips
this download and the `type: http` providers populate `./rules/` instead.
The release lookups authenticate with the controller's `GITHUB_TOKEN`
environment variable when present (rate limits); export it for the playbook
run.

## Customizing the profile

Use inventory providers, tiers, and the `mihomo_client_extra_rule_*` /
`mihomo_client_extra_dns_nameserver_policy` variables to extend groups, rule
providers, routing rules, and DNS policies. Only copy
`templates/etc/mihomo/config.yaml.j2` (via `mihomo_client_config_template`)
when changing lower-level TUN, sniffer, or core DNS architecture.

## Example playbook

The operational compositions live in `ansible-playbooks-services`
(`playbooks/mihomo_client.yml` for TUN and `playbooks/mihomo_client_tproxy.yml`
for TPROXY + `nft_tproxy`), which install the binary first and then apply this
role:
`https://github.com/ak1ra-lab/ansible-playbooks-services`.

Applying the roles directly (install first, as that composition does):

```yaml
- name: mihomo TUN transparent gateway
  hosts: tproxy-gateway-01
  become: true
  gather_facts: true
  roles:
    - role: ak1ra_lab.network.mihomo_install
      vars:
        mihomo_install_restart_handler: systemctl restart mihomo.service
    - role: ak1ra_lab.network.mihomo_client
      vars:
        mihomo_client_mode: gateway
        # The Clash API secret is generated and persisted to host_vars when
        # omitted; set it explicitly (vault / uncommitted group_vars) to pin
        # a value. A supplied value is not copied into host_vars. Secrets
        # stay out of the repository.
        mihomo_client_proxy_providers:
          airport-a:
            type: http
            url: "https://sub.example/api/v1/client/subscribe?token=..."
            proxy: DIRECT
            interval: 86400
          selfhost:
            type: inline
            payload_files:
              - "{{ playbook_dir }}/../config/client_outbounds/node01.proxies.yml"
        mihomo_client_custom_proxied_rule_set_payload:
          - force-via-proxy.example
```

For TPROXY mode paired with `ak1ra_lab.network.nft_tproxy`, apply
`mihomo_client` and flush handlers before activating `nft_tproxy` (so
`mihomo.service` is listening on `:7895` and `:53` before policy routing and
NAT DNS redirection load), and explicitly set `nft_tproxy_etc_resolv_conf: false`
and `nft_tproxy_enable_ipv6: false` (because `mihomo_client` manages
`/etc/resolv.conf` and currently renders an IPv4-only profile):

```yaml
- name: mihomo TPROXY transparent gateway
  hosts: tproxy-gateway-01
  become: true
  gather_facts: true
  tasks:
    - name: install mihomo binary
      ansible.builtin.import_role:
        name: ak1ra_lab.network.mihomo_install
      vars:
        mihomo_install_restart_handler: systemctl restart mihomo.service

    - name: deploy mihomo_client in TPROXY mode
      ansible.builtin.import_role:
        name: ak1ra_lab.network.mihomo_client
      vars:
        mihomo_client_inbound_mode: tproxy
        mihomo_client_mode: gateway

    - name: start mihomo before activating TPROXY routing
      ansible.builtin.meta: flush_handlers

    - name: apply nft_tproxy plumbing
      ansible.builtin.import_role:
        name: ak1ra_lab.network.nft_tproxy
      vars:
        nft_tproxy_mode: gateway
        nft_tproxy_listen_port: 7895
        nft_tproxy_bypass_mark: 225
        nft_tproxy_user: mihomo
        nft_tproxy_group: mihomo
        nft_tproxy_dns_mode: redirect
        nft_tproxy_dns_port: 53
        nft_tproxy_etc_resolv_conf: false
        nft_tproxy_enable_ipv6: false
```

## Declarative teardown: `mihomo_client_state: absent`

When tearing down a TPROXY composition, always remove `nft_tproxy` (with a
handler flush so policy routing and `nat dstnat` DNS redirection are cleared)
**before** running `mihomo_client` with `mihomo_client_state: absent`;
stopping `mihomo.service` first leaves redirected traffic and `:53` DNS
blackholed until nftables reloads.

Removed: the profile, the unit, the
`tun` modules-load entry and the gateway sysctl drop-in (the runtime sysctl
values stay until reboot).

Restored: systemd-resolved is re-enabled and started, and `/etc/resolv.conf`
goes back to the distro stub symlink.  The takeover is only reversible where
systemd-resolved exists - a custom `/etc/resolv.conf` content that predates
the deploy is not restored.

Deliberately left in place: the binary, the subscription/provider data under
`/etc/mihomo/providers/` (except the retired role-managed `selfhost.yaml`),
`cache.db`, the downloaded `BundleMRS.7z` /
`rules/` extraction cache, the runtime ip rules/routes (mihomo removes
those when it stops) and the controller-local credentials artifact
(`host_vars/<host>/mihomo_client.yml`), profile mirror and subscription
render - remove them manually when no longer needed.

## Companion roles

- `ak1ra_lab.network.mihomo_install` deploys the binary (applied first by the
  consumer composition in `ansible-playbooks-services`);
- `ak1ra_lab.network.mihomo_server` generates the VPS-side listeners and the
  clash-format client nodes consumed through inline provider `payload_files`;
- `ak1ra_lab.network.nft_tproxy` provides the nftables TPROXY marking,
  policy routing, and `redirect` DNS interception when running with
  `mihomo_client_inbound_mode: tproxy` (applied after `mihomo_client` and a
  handler flush in the consumer playbook, e.g.
  `playbooks/mihomo_client_tproxy.yml`).
