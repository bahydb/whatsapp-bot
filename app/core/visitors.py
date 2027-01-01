"""Where does a request come from: from this computer and its private network, or from the internet?"""

import ipaddress

from fastapi import Request

# Tunnels and web servers in front of the bot write the address of the visitor into one of these.
PROXY_HEADERS = ("cf-connecting-ip", "x-real-ip", "x-forwarded-for", "forwarded")

PRIVATE_NETWORKS = [
    ipaddress.ip_network(network)
    for network in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7")
]


def _is_private(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip  # "::ffff:10.0.0.1" is 10.0.0.1
    return any(ip in network for network in PRIVATE_NETWORKS)


def is_neighbour(request: Request) -> bool:
    """Is it a program on this computer, or in the same private (Docker) network?"""
    came_through_proxy = any(name in request.headers for name in PROXY_HEADERS)
    return not came_through_proxy and _is_private(request.client.host)


def address_of(request: Request) -> str:
    """
    The address of the visitor. The headers only count when our own tunnel or web server wrote them.

    Each of them adds the address it sees at the end of "x-forwarded-for". What is before that, and the other
    headers, may be an invention of the visitor, so they only count when there is nothing better.
    """
    if not _is_private(request.client.host):
        return request.client.host
    passed = request.headers.get("x-forwarded-for", "").split(",")[::-1]
    found = [name.strip() for name in (*passed, *(request.headers.get(n, "") for n in ("x-real-ip", "cf-connecting-ip")))]
    from_outside = (address for address in found if address and not _is_private(address))
    return next(from_outside, None) or next(filter(None, found), request.client.host)
