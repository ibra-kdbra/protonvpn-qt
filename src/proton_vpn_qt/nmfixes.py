"""Fixes for Proton's NetworkManager backend, applied once at start-up.

OpenVPN parent device (python-proton-vpn-network-manager, seen with NM 1.58):
with the kill switch on, Proton's kill-switch dummy interface holds the default route
while a connection starts, so NetworkManager makes it the VPN's parent device. Right after
OpenVPN connects, Proton removes that dummy connection and NetworkManager tears down every
VPN parented to it: OpenVPN reaches "Connected" and dies within a second (DeviceDisconnected).
Proton already fixed this for its own ProTun plugin (WireGuard/Stealth) by passing the
physical connection as parent (`infer_parent_connection=True`); this applies the same to
OpenVPN. If Proton's OpenVPN class defines its own start_connection_async, nothing is changed.
"""
from __future__ import annotations

import inspect

from proton.vpn import logging

logger = logging.getLogger(__name__)
_applied = False


def apply() -> bool:
    """Patch Proton's OpenVPN to start with the physical parent connection. True if patched."""
    global _applied
    if _applied:
        return True
    try:
        from proton.vpn.backend.networkmanager.core.nmclient import NMClient
        from proton.vpn.backend.networkmanager.protocol.openvpn.openvpn import OpenVPN
    except ImportError as exc:
        logger.warning(f"nmfixes: Proton's NetworkManager modules moved ({exc}); OpenVPN fix not applied")
        return False
    if "start_connection_async" in OpenVPN.__dict__:
        return False                                   # Proton handles it in OpenVPN itself now
    if "infer_parent_connection" not in inspect.signature(NMClient.start_connection_async).parameters:
        return False                                   # library too old/new for this fix

    def start_connection_async(self, connection):
        return self.nm_client.start_connection_async(connection, infer_parent_connection=True)

    start_connection_async.__doc__ = "Start OpenVPN parented to the physical connection (nmfixes)."
    OpenVPN.start_connection_async = start_connection_async
    _applied = True
    logger.info("nmfixes: OpenVPN starts with the physical connection as parent")
    return True
