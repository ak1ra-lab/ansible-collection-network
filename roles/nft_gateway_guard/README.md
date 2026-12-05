# ak1ra_lab.network.nft_gateway_guard

> The canonical variable reference is generated from
> [`meta/argument_specs.yml`](meta/argument_specs.yml) in the
> [collection documentation](https://ak1ra-lab.github.io/ansible-collection-network/collection_index.html).
> This README keeps purpose, deployed artifacts, and
> operational notes.

Per-client TCP abuse protection for Linux gateways, implemented as
a standalone nftables table. Independent opt-in role: does not depend on
`ak1ra_lab.network.nft_tproxy`.

## How it works

Two chains are used:

- `chain prerouting` (priority filter 0) — rate-limiting and auto-ban
  enforcement. Fires **AFTER** the TPROXY redirect at prerouting mangle (-150)
  and BEFORE socket delivery. Scoped to LAN subnet sets so WAN return traffic
  is never rate-limited.
- `chain input` (priority filter 0) — `ct state invalid drop`. Fires AFTER the
  routing decision; only packets destined for this machine reach this hook.
  Placed here (not in prerouting) so that forwarded LAN-to-LAN traffic is not
  affected: in bypass-router deployments intra-LAN reply packets arrive via the
  default route but their SYN bypassed the gateway entirely, leaving no
  conntrack entry — prerouting would classify them as invalid and drop them.
  TPROXY-redirected and explicit-proxy connections are delivered to local
  sockets and therefore pass through the input hook — they remain fully
  protected.

Protection layers (evaluation order):

1. `[prerouting]` `fib saddr type local accept` — skip rate-limiting for the
   gateway's own traffic (otherwise the gateway could throttle/ban itself and
   break proxy operation entirely).
2. `[prerouting]` auto-ban enforcement — drop ALL TCP (new + established) from
   banned IPs.
3. `[prerouting]` auto-ban detection — rate meter; ban IPs exceeding the hard
   threshold.
4. `[prerouting]` throttle enforcement — drop NEW TCP only from throttled IPs
   (softer).
5. `[prerouting]` throttle detection — rate meter; throttle IPs exceeding the
   soft threshold.
6. `[input]` `ct state invalid drop` — only for locally-destined traffic.

A throttled client that keeps aggressively retrying new connections still
accumulates counts in the auto-ban rate meter (step 3 fires before step 4
drops), so persistent abuse can escalate from throttle to full auto-ban
automatically. Ban/throttle set entries use add-once timeout semantics — the
timer is written exactly once and cannot be extended by further packets.

## Enabling

The role is disabled until explicitly enabled. Review the LAN prefixes and the
throttle/auto-ban thresholds for the deployment before switching it on: the
defaults target a typical RFC 1918 LAN, and IPv6 protection stays off until
IPv6 prefixes are supplied. The base nftables configuration must include
`/etc/nftables.d/*.nft`; the role itself only owns its table file.

## Deployed artifact

`/etc/nftables.d/ansible_gateway_guard.nft` — `table inet ansible_gateway_guard`,
picked up by the `include "/etc/nftables.d/*.nft"` glob in the base
`nftables.conf` deployed by `ak1ra_lab.network.nft_tproxy` (or any equivalent base
config).
