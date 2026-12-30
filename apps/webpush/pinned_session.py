import logging
import socket

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError
from urllib3.util.connection import allowed_gai_family

from apps.webpush.validators import is_public_address

logger = logging.getLogger(__name__)


class PinnedHTTPSConnection(HTTPSConnection):
    """Resolves once, rejects non-public addresses and connects to exactly the checked ones.

    Only the address handed to the socket is swapped: SNI, certificate verification and the Host header
    keep using the host name.
    """

    def _new_conn(self) -> socket.socket:
        hostname = self._dns_host
        try:
            resolved = socket.getaddrinfo(hostname, self.port, allowed_gai_family(), socket.SOCK_STREAM)
        except (OSError, UnicodeError) as e:
            raise NewConnectionError(self, f"Could not resolve {hostname}: {e}") from e

        addresses = list(dict.fromkeys(entry[4][0] for entry in resolved))
        if not addresses or not all(map(is_public_address, addresses)):
            logger.warning("Blocked webpush connection to %s: resolves to %s", hostname, addresses)
            raise NewConnectionError(self, f"{hostname} does not resolve to public addresses only")

        try:
            error = None
            for address in addresses:
                # urllib3 connects to _dns_host; an IP literal there cannot be resolved to anything else.
                self._dns_host = address
                try:
                    return super()._new_conn()
                except (NewConnectionError, ConnectTimeoutError) as e:
                    error = e
            raise error
        finally:
            self._dns_host = hostname


_PinnedPool = type("_PinnedPool", (HTTPSConnectionPool,), {"ConnectionCls": PinnedHTTPSConnection})


def create_pinned_session() -> requests.Session:
    """A session for requests to user-supplied URLs: https only, public addresses only."""
    session = requests.Session()
    # A proxy from the environment would resolve the host itself and bypass the pinning.
    session.trust_env = False
    # Without an http adapter a redirect cannot downgrade out of the checked transport.
    session.adapters.clear()
    adapter = HTTPAdapter()
    adapter.poolmanager.pool_classes_by_scheme = {"https": _PinnedPool}
    session.mount("https://", adapter)
    return session
