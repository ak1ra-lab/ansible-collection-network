# ak1ra_lab.network.nft_tproxy

> The canonical variable reference is generated from
> [`meta/argument_specs.yml`](meta/argument_specs.yml) in the
> [collection documentation](https://ak1ra-lab.github.io/ansible-collection-network/collection_index.html).
> This README keeps purpose, deployed artifacts, teardown
> behavior, and operational notes.

!!! warning "Experimental role"
    `nft_tproxy` is marked **experimental**.  The role name is stable, but its
    variable contract and deployed artifacts may change without a deprecation
    cycle until it is promoted.  Pin a collection version and review the
    changelog before upgrading.

Engine-agnostic TPROXY transparent proxy plumbing for Linux gateways:
nftables marking (fwmark), policy routing (`ip rule` / `ip route`), sysctl
tuning and kernel module loading. Installs and configures **no proxy engine**.
`gateway` mode proxies LAN-forwarded and local traffic (and enables
`ip_forward`); `local` mode proxies local traffic only.

## What it deploys

| Artifact | Purpose |
| --- | --- |
| `/etc/nftables.d/ansible_tproxy.nft` | `table inet ansible_tproxy` — prerouting TPROXY interception + output marking, plus configurable DNS (`tcp/udp dport 53`) interception (`tproxy` delivery to `nft_tproxy_listen_port`, `redirect` in `nat dstnat` to `nft_tproxy_dns_port`, or `none`). |
| `/etc/nftables.conf` | Base config including `/etc/nftables.d/*.nft`. |
| `/etc/systemd/system/ansible-tproxy-routing.service` | Adds/removes `ip rule` + `ip route` policy routing entries. |
| `/etc/iproute2/rt_tables.d/ansible_tproxy.conf` | Route table name entry (`ansible_tproxy`). |
| `/etc/sysctl.d/90-ansible-tproxy-*.conf` | ip_forward / `rp_filter=0` (gateway mode), nf_conntrack, tcp_bbr. |
| `/etc/resolv.conf` | Optional static resolver file (content is advisory only — DNS is intercepted upstream). |

## Engine integration

Any proxy engine that listens on a TPROXY inbound plugs in through the listen
port, DNS delivery mode, and its runtime identity (`nft_tproxy_uid` /
`nft_tproxy_gid`, or named `nft_tproxy_user` / `nft_tproxy_group`); the role
never references engine-specific names. `nft_tproxy_dns_mode: tproxy` delivers
port 53 to `nft_tproxy_listen_port` (e.g. sing-box `hijack-dns`);
`nft_tproxy_dns_mode: redirect` DNATs port 53 in `nat dstnat` chains to
`nft_tproxy_dns_port` (e.g. `ak1ra_lab.network.mihomo_client` with
`mihomo_client_inbound_mode: tproxy`, bypassing the engine's own identity and
`nft_tproxy_bypass_mark`); `none` bypasses port 53 interception. Marks, the
policy-routing table, exit interfaces, bypass/reject CIDRs and the
conntrack/BBR sysctls are host plumbing; the generated role reference lists
their defaults and accepted values.

## Declarative teardown: `nft_tproxy_state: absent`

Setting `nft_tproxy_state: absent` removes, in one atomic pass: the routing unit
(stopped first — its `ExecStop` removes the `ip rule` / `ip route` entries),
`/etc/nftables.d/ansible_tproxy.nft`, the rt_tables entry, the
`90-ansible-tproxy-*.conf` sysctl drop-ins, and the `/etc/modules-load.d/`
entries written by persistent modprobe. nftables is reloaded afterwards.

Deliberately **not** touched: `/etc/nftables.conf`, the `nftables.service`
unit, `/etc/resolv.conf` (the previous content was never backed up), and the
packages. Kernel sysctl values persist until reboot — reverting shared keys
like `net.ipv4.ip_forward` is left to the operator.

## Escape hatch: stop one service for direct connectivity

fwmark and policy routing are deliberately decoupled:

```shell
systemctl stop ansible-tproxy-routing.service    # traffic flows directly
systemctl start ansible-tproxy-routing.service   # transparent proxying restored
```

While stopped, packets keep their fwmark but no longer match the policy
routing rule, so nothing is delivered to the proxy — nftables stays untouched.
In `nft_tproxy_dns_mode: tproxy`, DNS interception follows the same path and
recovers identically. In `nft_tproxy_dns_mode: redirect`, however, port-53
queries are intercepted by `nat dstnat` (`prerouting_dns`/`output_dns`)
independently of policy routing — stopping `ansible-tproxy-routing.service`
does not bypass redirected DNS; stop or drop the `inet ansible_tproxy` table
if the local DNS listener (`:53`) is also down.

## Pairing with `ak1ra_lab.network.mihomo_client`

When composing `nft_tproxy` with `mihomo_client` (`mihomo_client_inbound_mode: tproxy`):

- Set `nft_tproxy_user` and `nft_tproxy_group` **together** (for example, both
  `mihomo`) so the combined `meta skuid ... meta skgid ...` rule matches the
  proxy process.
- Set `nft_tproxy_etc_resolv_conf: false` because `mihomo_client` manages
  `/etc/resolv.conf` and `systemd-resolved`.
- Set `nft_tproxy_enable_ipv6: false` while `mihomo_client` renders an
  IPv4-only profile (`dns.listen: "0.0.0.0:53"`, `ipv6: false`); otherwise
  dual-stack hosts redirect IPv6 DNS to an unbound `[::1]:53`.
- Deploy `mihomo_client` (plus `meta: flush_handlers`) before `nft_tproxy`,
  and tear down `nft_tproxy` (plus `meta: flush_handlers`) before
  `mihomo_client`.

## Companion roles (independent, opt-in)

- `ak1ra_lab.network.nft_flow_offload` — flowtable offloading.
- `ak1ra_lab.network.nft_gateway_guard` — per-client TCP abuse protection.
