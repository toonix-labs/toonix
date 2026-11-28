"""Publish permissions for the plugin store.

Today the policy is LOCAL: the catalog shipped with Toonix says which publishers are official and
which plugin ids each publisher owns; packages are checked against the SHA-256 in the catalog.
The interface is the seam for the future ONLINE validation: a RemotePublishPolicy will ask the
Toonix server whether a publisher may release a plugin and verify a signature, and the store code
will not change (it only talks to `PublishPolicy`).
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Protocol

OFFICIAL_PUBLISHER = "toonix-official"


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""


class PublishPolicy(Protocol):
    name: str

    def publisher_allowed(self, publisher_id: str) -> Decision: ...
    def can_publish(self, publisher_id: str, plugin_id: str) -> Decision: ...
    def verify_package(self, entry: dict, data: bytes) -> Decision: ...


@dataclass
class LocalPublishPolicy:
    """Official publishers and their plugin ids come from the bundled catalog."""
    publishers: dict = field(default_factory=dict)      # id -> {"name", "official", "plugins": [...]}
    name: str = "local-catalog"

    def publisher_allowed(self, publisher_id: str) -> Decision:
        publisher = self.publishers.get(publisher_id)
        if not publisher or not publisher.get("official"):
            return Decision(False, "Only official publishers are listed in the store.")
        return Decision(True)

    def can_publish(self, publisher_id: str, plugin_id: str) -> Decision:
        decision = self.publisher_allowed(publisher_id)
        if not decision.allowed:
            return decision
        owned = self.publishers[publisher_id].get("plugins", [])
        if plugin_id not in owned:
            return Decision(False, f"{publisher_id} is not allowed to publish {plugin_id}.")
        return Decision(True)

    def verify_package(self, entry: dict, data: bytes) -> Decision:
        expected = str(entry.get("sha256", "")).lower()
        if len(expected) != 64:
            return Decision(False, "The catalog entry has no SHA-256 for its package.")
        if hashlib.sha256(data).hexdigest() != expected:
            return Decision(False, "The package does not match the catalog (SHA-256 mismatch).")
        return Decision(True)


class RemotePublishPolicy:
    """Placeholder for the online permission service (not implemented yet).

    Planned contract: GET {base}/publishers/{id} -> {official, plugins}, and a detached signature
    for every package verified with the Toonix public key. Until then Toonix refuses to start the
    store with this policy instead of silently trusting anything."""
    name = "remote"

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    def _unavailable(self) -> Decision:
        return Decision(False, "Online publisher validation is not available yet.")

    def publisher_allowed(self, publisher_id: str) -> Decision:
        return self._unavailable()

    def can_publish(self, publisher_id: str, plugin_id: str) -> Decision:
        return self._unavailable()

    def verify_package(self, entry: dict, data: bytes) -> Decision:
        return self._unavailable()


def policy_from_env(publishers: dict) -> PublishPolicy:
    """TOONIX_STORE_POLICY=local (default) | remote (future, see RemotePublishPolicy)."""
    if os.environ.get("TOONIX_STORE_POLICY", "local").strip().lower() == "remote":
        return RemotePublishPolicy(os.environ.get("TOONIX_STORE_URL", ""))
    return LocalPublishPolicy(publishers)
