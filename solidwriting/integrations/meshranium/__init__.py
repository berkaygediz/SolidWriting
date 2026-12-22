# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Meshranium Connect Protocol v1 integration for SolidWriting."""

from __future__ import annotations

from solidwriting.integrations.meshranium.client import (
    build_outgoing_envelope,
    default_connect_endpoint,
    send_envelope_sync,
    send_to_relay_http,
)
from solidwriting.integrations.meshranium.handlers import (
    CAPABILITIES,
    EditorBridge,
    apply_staged_preview,
    approve_staged_preview,
    build_documentize_doc,
    clear_staged_previews,
    commit_staged_preview,
    dispatch_envelope,
)
from solidwriting.integrations.meshranium.policy import (
    DEFAULT_APP_PERMISSIONS,
    AuditEntry,
    ConsentGrant,
    MeshraniumAuditLog,
    MeshraniumConsentStore,
    MeshraniumPolicy,
    canonical_app_key,
    extract_source_app,
)
from solidwriting.integrations.meshranium.protocol import (
    PIPE_NAME_UNIX,
    PIPE_NAME_WINDOWS,
    PROTOCOL_VERSION,
    MeshraniumEnvelope,
    MeshraniumResponse,
    build_meshranium_url,
    decode_frame,
    encode_frame,
    parse_meshranium_url,
)
from solidwriting.integrations.meshranium.server import MeshraniumIpcServer
from solidwriting.integrations.meshranium.transport import TransportIdentity

__all__ = [
    "CAPABILITIES",
    "DEFAULT_APP_PERMISSIONS",
    "PIPE_NAME_UNIX",
    "PIPE_NAME_WINDOWS",
    "PROTOCOL_VERSION",
    "AuditEntry",
    "ConsentGrant",
    "EditorBridge",
    "MeshraniumAuditLog",
    "MeshraniumConsentStore",
    "MeshraniumEnvelope",
    "MeshraniumIpcServer",
    "MeshraniumPolicy",
    "MeshraniumResponse",
    "TransportIdentity",
    "apply_staged_preview",
    "approve_staged_preview",
    "build_documentize_doc",
    "build_meshranium_url",
    "build_outgoing_envelope",
    "canonical_app_key",
    "clear_staged_previews",
    "commit_staged_preview",
    "decode_frame",
    "default_connect_endpoint",
    "dispatch_envelope",
    "encode_frame",
    "extract_source_app",
    "parse_meshranium_url",
    "send_envelope_sync",
    "send_to_relay_http",
]
