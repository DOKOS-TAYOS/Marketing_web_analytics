"""Fail-closed DNS and connection policy; no HTTP requests are made here."""

import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit

from .graph import normalize_url


class NetworkPolicyError(ValueError):
    """The target is not permitted by the native public-site policy."""


IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Address = tuple[str, int] | tuple[str, int, int, int]

# Conservative special-use blocks supplement the version-specific ipaddress tables.
# Public-site crawling does not need transition mechanisms or protocol assignments.
_BLOCKED_V4 = tuple(
    ipaddress.IPv4Network(prefix)
    for prefix in ("192.0.0.0/24", "192.88.99.0/24")
)
_GLOBAL_V6 = ipaddress.IPv6Network("2000::/3")
_BLOCKED_V6 = tuple(
    ipaddress.IPv6Network(prefix)
    for prefix in ("2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20")
)


def _public_address(value: str) -> IPAddress:
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise NetworkPolicyError("Invalid DNS address") from exc
    if (
        not address.is_global
        or address.is_private
        or address.is_multicast
        or address.is_reserved
        or address.is_loopback
        or address.is_link_local
        or address.is_unspecified
    ):
        raise NetworkPolicyError("DNS returned a non-public address")
    if isinstance(address, ipaddress.IPv4Address):
        if any(address in network for network in _BLOCKED_V4):
            raise NetworkPolicyError("Special-use IPv4 address is not supported")
    elif (
        address.scope_id is not None
        or address not in _GLOBAL_V6
        or any(address in network for network in _BLOCKED_V6)
    ):
        raise NetworkPolicyError("Special-use or scoped IPv6 address is not supported")
    return address


def _network_url(url: str) -> str:
    if len(url) > 8192:
        raise NetworkPolicyError("URL is too long")
    try:
        url = normalize_url(url)
    except ValueError as exc:
        raise NetworkPolicyError("Invalid HTTP(S) URL") from exc
    parts = urlsplit(url)
    host = parts.hostname or ""
    # Only DNS names are supported, not literal or alternative numeric addresses.
    if "." not in host or not re.fullmatch(r"[a-z][a-z0-9-]*", host.rsplit(".", 1)[-1]):
        raise NetworkPolicyError("A fully qualified DNS hostname is required")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise NetworkPolicyError("Literal IP addresses are not supported")
    for component in (parts.path, parts.query):
        if not re.fullmatch(r"[A-Za-z0-9._~!$&'()*+,;=:@/%?-]*", component):
            raise NetworkPolicyError("Unsupported URL characters")
        if re.search(r"%(?![0-9a-fA-F]{2})", component):
            raise NetworkPolicyError("Invalid percent escape")
    return url


@dataclass(frozen=True)
class ResolvedAddress:
    family: socket.AddressFamily
    sockaddr: Address


@dataclass(frozen=True)
class NetworkPolicy:
    """Explicit exact hostnames; HTTPS seeds cannot downgrade to HTTP."""

    start_url: str
    additional_hosts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "start_url", _network_url(self.start_url))
        if not isinstance(self.additional_hosts, tuple) or len(self.additional_hosts) > 32:
            raise NetworkPolicyError("Expected at most 32 explicit additional hostnames")
        hosts = []
        for host in self.additional_hosts:
            if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.-]+", host):
                raise NetworkPolicyError("Expected an exact DNS hostname")
            value = urlsplit(_network_url("https://" + host + "/")).hostname
            if value not in hosts:
                hosts.append(value)
        object.__setattr__(self, "additional_hosts", tuple(hosts))

    @property
    def allowed_hosts(self) -> frozenset[str]:
        return frozenset((urlsplit(self.start_url).hostname, *self.additional_hosts))

    def validate_url(self, url: str) -> str:
        target = _network_url(url)
        seed = urlsplit(self.start_url)
        parts = urlsplit(target)
        if parts.hostname not in self.allowed_hosts:
            raise NetworkPolicyError("URL is outside the authorized hostname")
        if seed.scheme == "https" and parts.scheme != "https":
            raise NetworkPolicyError("HTTPS downgrade is not allowed")
        return target

    def resolve(self, url: str) -> tuple[ResolvedAddress, ...]:
        """Resolve once and reject the entire answer if any address is unsafe."""
        target = urlsplit(self.validate_url(url))
        port = 443 if target.scheme == "https" else 80
        # A terminal dot disables DNS search suffixes; retain the original TLS name.
        records = socket.getaddrinfo(
            (target.hostname or "") + ".", port, family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP,
        )
        if not records or len(records) > 64:
            raise NetworkPolicyError("Empty or excessive DNS response")
        results: list[ResolvedAddress] = []
        for family, kind, protocol, _, sockaddr in records:
            if kind != socket.SOCK_STREAM or protocol != socket.IPPROTO_TCP:
                raise NetworkPolicyError("Unexpected DNS socket type")
            if family not in (socket.AF_INET, socket.AF_INET6):
                raise NetworkPolicyError("Unexpected DNS address family")
            expected_length = 2 if family == socket.AF_INET else 4
            if len(sockaddr) != expected_length or sockaddr[1] != port:
                raise NetworkPolicyError("Unexpected DNS socket address")
            address = _public_address(sockaddr[0])
            if family == socket.AF_INET:
                if not isinstance(address, ipaddress.IPv4Address):
                    raise NetworkPolicyError("DNS address family mismatch")
                clean: Address = (str(address), port)
            else:
                if not isinstance(address, ipaddress.IPv6Address) or sockaddr[2:] != (0, 0):
                    raise NetworkPolicyError("Unsupported IPv6 address")
                clean = (str(address), port, 0, 0)
            item = ResolvedAddress(family, clean)
            if item not in results:
                results.append(item)
        return tuple(results)

    def connect(self, url: str, timeout: float) -> socket.socket:
        """Open a pinned TCP/TLS socket. The caller owns and must close it."""
        if type(timeout) not in (int, float) or not 1 <= timeout <= 120:
            raise ValueError("timeout must be between 1 and 120 seconds")
        target = self.validate_url(url)
        parts = urlsplit(target)
        # No hostname is passed to connect: the vetted numeric endpoint is pinned.
        endpoint = self.resolve(target)[0]
        stream = socket.socket(endpoint.family, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        try:
            stream.settimeout(timeout)
            stream.connect(endpoint.sockaddr)
            peer = stream.getpeername()
            if (
                _public_address(peer[0]) != _public_address(endpoint.sockaddr[0])
                or peer[1] != endpoint.sockaddr[1]
            ):
                raise NetworkPolicyError("Connected peer does not match the vetted endpoint")
            if parts.scheme == "https":
                context = ssl.create_default_context()
                stream = context.wrap_socket(stream, server_hostname=parts.hostname)
            return stream
        except BaseException:
            stream.close()
            raise
