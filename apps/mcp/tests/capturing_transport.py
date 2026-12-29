import sentry_sdk
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport


class CapturingTransport(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[tuple[str, str]] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        for item in envelope.items:
            self.items.append((item.type, item.payload.get_bytes().decode()))

    def of_type(self, *types: str) -> str:
        sentry_sdk.flush()
        return "\n".join(payload for item_type, payload in self.items if item_type in types)

    def sent(self) -> str:
        sentry_sdk.flush()
        return "\n".join(payload for _, payload in self.items)
