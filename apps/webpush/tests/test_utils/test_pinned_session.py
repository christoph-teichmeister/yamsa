import socket
import ssl
from unittest import mock

import pytest
import requests

from apps.webpush.pinned_session import create_pinned_session

HOST = "push.example.com"
URL = f"https://{HOST}/send/abc"


def _resolves_to(*addresses: str) -> mock._patch:
    entries = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)) for address in addresses]
    return mock.patch("apps.webpush.pinned_session.socket.getaddrinfo", return_value=entries)


class TestPinnedSession:
    @pytest.mark.parametrize(
        "addresses",
        [
            ["127.0.0.1"],
            ["10.0.0.5"],
            ["169.254.169.254"],
            ["::1"],
            ["::ffff:127.0.0.1"],
            ["fd00::1"],
            ["224.0.0.1"],
            ["8.8.8.8", "192.168.1.1"],
        ],
    )
    def test_non_public_resolution_is_never_connected(self, addresses: list[str]) -> None:
        with (
            _resolves_to(*addresses),
            mock.patch("urllib3.util.connection.create_connection") as create_connection,
            pytest.raises(requests.ConnectionError),
        ):
            create_pinned_session().post(URL, timeout=1)

        create_connection.assert_not_called()

    def test_connects_to_the_checked_address_and_verifies_tls_against_the_host_name(self) -> None:
        with (
            _resolves_to("8.8.8.8") as getaddrinfo,
            mock.patch("urllib3.util.connection.create_connection") as create_connection,
            mock.patch(
                "urllib3.connection._ssl_wrap_socket_and_match_hostname", side_effect=ssl.SSLError("stop")
            ) as wrap_socket,
            pytest.raises(requests.exceptions.SSLError),
        ):
            create_pinned_session().post(URL, timeout=1)

        getaddrinfo.assert_called_once()
        assert create_connection.call_args.args[0] == ("8.8.8.8", 443)
        assert wrap_socket.call_args.kwargs["server_hostname"] == HOST
        assert wrap_socket.call_args.kwargs["cert_reqs"] == "CERT_REQUIRED"
        assert wrap_socket.call_args.kwargs["assert_hostname"] is None

    def test_next_checked_address_is_tried_when_one_is_unreachable(self) -> None:
        with (
            _resolves_to("8.8.8.8", "1.1.1.1"),
            mock.patch("urllib3.util.connection.create_connection", side_effect=OSError("down")) as create_connection,
            pytest.raises(requests.ConnectionError),
        ):
            create_pinned_session().post(URL, timeout=1)

        assert [call.args[0][0] for call in create_connection.call_args_list] == ["8.8.8.8", "1.1.1.1"]

    def test_plain_http_has_no_transport(self) -> None:
        with pytest.raises(requests.exceptions.InvalidSchema):
            create_pinned_session().post(f"http://{HOST}/", timeout=1)
