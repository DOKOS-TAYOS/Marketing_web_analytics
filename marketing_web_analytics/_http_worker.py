"""Private single-hop HTTP worker; the parent owns authorization and deadlines."""

import base64
import json
import sys
from time import monotonic

from .config import CrawlLimits
from .network import NetworkPolicy, NetworkPolicyError
from .transport import (
    AcquisitionFailure, AttemptDeadlineExceeded, HttpTransport, ResponseTooLarge, TransportError,
)


def main() -> None:
    data = json.load(sys.stdin)
    try:
        policy = NetworkPolicy(data["seed"], tuple(data.get("additional_hosts", ())))
        url = policy.validate_url(data["url"])
        limits = CrawlLimits(max_response_bytes=data["max_response_bytes"],
                             timeout_seconds=data["timeout_seconds"])
        transport = HttpTransport(policy, limits)
        capture = data.get("capture_etag", False)
        if type(capture) is not bool:
            raise TransportError("Invalid worker conditional mode")
        hop = transport._fetch_once(
            url, frozenset(data["media_types"]), monotonic() + limits.timeout_seconds,
            capture_etag=capture, etag=data.get("etag"),
        )
        status, media_type, charset, body, location = hop[:5]
        message = {"result": [
            status, media_type, charset,
            base64.b64encode(body).decode("ascii") if body is not None else None,
            location, *hop[5:],
        ]}
    except NetworkPolicyError:
        message = {"error": "policy"}
    except ResponseTooLarge:
        message = {"error": "response_too_large"}
    except AttemptDeadlineExceeded:
        message = {"error": "timeout"}
    except AcquisitionFailure as exc:
        message = {"error": exc.code}
    except (TransportError, OSError):
        message = {"error": "transport"}
    json.dump(message, sys.stdout)


if __name__ == "__main__":
    main()
