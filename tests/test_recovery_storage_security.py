# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for A36 encrypted recovery storage and retention."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model import recovery_crypto
from solidwriting.model.recovery import (
    RECOVERY_MAX_DRAFTS,
    RECOVERY_RETENTION_DAYS,
    RecoveryStore,
)
from solidwriting.model.recovery_crypto import (
    ENVELOPE_MAGIC,
    KEY_FILE_NAME,
    RecoveryBackendUnavailable,
    RecoveryCryptoError,
    RecoveryIntegrityError,
    recovery_platform,
)
from solidwriting.ui.android_entry import AndroidLifecycleBridge
from solidwriting.ui.backstage_recover import RecoverPage

SECRET_MARKER = b"Top secret recovery checkpoint text"


def _sample_doc() -> Any:
    return DocumentBuilder.create().paragraph(SECRET_MARKER.decode("ascii")).build()


def _draft_id(index: int = 1) -> str:
    return f"{index:032x}"


def _install_fake_dpapi(monkeypatch: pytest.MonkeyPatch) -> None:
    prefix = b"FAKE-DPAPI"
    pepper = b"solidwriting-dpapi-test"

    def protect(data: bytes) -> bytes:
        tag = hashlib.sha256(pepper + data).digest()
        return prefix + tag + data

    def unprotect(blob: bytes) -> bytes:
        if not blob.startswith(prefix) or len(blob) < len(prefix) + 32:
            raise RecoveryIntegrityError("fake DPAPI rejected malformed blob")
        tag = blob[len(prefix) : len(prefix) + 32]
        data = blob[len(prefix) + 32 :]
        if not hmac.compare_digest(tag, hashlib.sha256(pepper + data).digest()):
            raise RecoveryIntegrityError("fake DPAPI rejected tampered blob")
        return data

    monkeypatch.setattr(recovery_crypto, "_load_dpapi_api", lambda: (protect, unprotect))


class _FakeJavaByteArray:
    """Mimic PyJNIus ByteArray, which exposes tostring() but not the buffer protocol."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def tostring(self) -> bytes:
        return self._data

    def __bytes__(self) -> bytes:
        raise TypeError("PyJNIus ByteArray has no buffer protocol")


def _install_fake_jnius(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    keys: dict[str, bytes] = {}
    key_specs: list[dict[str, Any]] = []
    gcm_specs: list[tuple[int, bytes]] = []
    operations: list[tuple[str, str]] = []
    casts: list[tuple[str, Any]] = []

    def xor_stream(key: bytes, iv: bytes, data: bytes) -> bytes:
        stream = hashlib.shake_256(key + iv).digest(len(data))
        return bytes(a ^ b for a, b in zip(data, stream, strict=True))

    class _SecretKey:
        def __init__(self, material: bytes) -> None:
            self.material = material

    class _Security:
        @staticmethod
        def getProvider(name: str) -> Any:
            operations.append(("getProvider", name))
            return object() if name == "AndroidKeyStore" else None

    class _KeyStoreInstance:
        def load(self, param: Any) -> None:
            assert param is None
            operations.append(("KeyStore.load", "AndroidKeyStore"))

        def containsAlias(self, alias: str) -> bool:
            return alias in keys

        def getKey(self, alias: str, password: Any) -> Any:
            assert password is None
            return _SecretKey(keys[alias])

    class _KeyStore:
        @staticmethod
        def getInstance(provider: str) -> Any:
            assert provider == "AndroidKeyStore"
            return _KeyStoreInstance()

    class _KeyProperties:
        PURPOSE_ENCRYPT = 1
        PURPOSE_DECRYPT = 2
        BLOCK_MODE_GCM = "GCM"
        ENCRYPTION_PADDING_NONE = "NoPadding"
        KEY_ALGORITHM_AES = "AES"

    class _KeySpecBuilder:
        def __init__(self, alias: str, purposes: int) -> None:
            self._spec: dict[str, Any] = {"alias": alias, "purposes": purposes}

        def setBlockModes(self, *modes: str) -> Any:
            assert modes and all(isinstance(mode, str) for mode in modes)
            self._spec["block_modes"] = list(modes)
            return self

        def setEncryptionPaddings(self, *paddings: str) -> Any:
            assert paddings and all(isinstance(padding, str) for padding in paddings)
            self._spec["paddings"] = list(paddings)
            return self

        def setKeySize(self, size: int) -> Any:
            self._spec["key_size"] = size
            return self

        def build(self) -> dict[str, Any]:
            return dict(self._spec)

    class _KeyGeneratorInstance:
        def __init__(self, algorithm: str, provider: str) -> None:
            self._algorithm = algorithm
            self._provider = provider
            self._spec: dict[str, Any] | None = None

        def init(self, spec: dict[str, Any]) -> None:
            self._spec = spec
            key_specs.append({**spec, "algorithm": self._algorithm, "provider": self._provider})

        def generateKey(self) -> None:
            assert self._spec is not None
            keys[self._spec["alias"]] = secrets.token_bytes(32)

    class _KeyGenerator:
        @staticmethod
        def getInstance(algorithm: str, provider: str) -> Any:
            return _KeyGeneratorInstance(algorithm, provider)

    class _GCMParameterSpec:
        def __init__(self, tag_bits: int, iv: bytes) -> None:
            self.tag_bits = tag_bits
            self.iv = bytes(iv)
            gcm_specs.append((tag_bits, self.iv))

    class _Cipher:
        ENCRYPT_MODE = 1
        DECRYPT_MODE = 2

        def __init__(self) -> None:
            self._mode = 0
            self._key: _SecretKey | None = None
            self._iv = b""

        @staticmethod
        def getInstance(name: str) -> Any:
            assert name == "AES/GCM/NoPadding"
            operations.append(("Cipher.getInstance", name))
            return _Cipher()

        def init(self, mode: int, key: _SecretKey, spec: Any = None) -> None:
            self._mode = mode
            self._key = key
            if mode == self.ENCRYPT_MODE:
                assert spec is None
                self._iv = secrets.token_bytes(12)
            else:
                assert mode == self.DECRYPT_MODE and spec is not None
                assert spec.tag_bits == 128
                self._iv = spec.iv
            operations.append(("Cipher.init", "encrypt" if mode == 1 else "decrypt"))

        def getIV(self) -> Any:
            return _FakeJavaByteArray(self._iv)

        def doFinal(self, data: bytes) -> Any:
            assert self._key is not None
            key = self._key.material
            payload = bytes(data)
            if self._mode == self.ENCRYPT_MODE:
                ciphertext = xor_stream(key, self._iv, payload)
                tag = hmac.new(key, self._iv + ciphertext, hashlib.sha256).digest()[:16]
                return _FakeJavaByteArray(ciphertext + tag)
            if len(payload) < 16:
                raise ValueError("AEADBadTagException")
            ciphertext, tag = payload[:-16], payload[-16:]
            expected = hmac.new(key, self._iv + ciphertext, hashlib.sha256).digest()[:16]
            if not hmac.compare_digest(tag, expected):
                raise ValueError("AEADBadTagException")
            return _FakeJavaByteArray(xor_stream(key, self._iv, ciphertext))

    classes: dict[str, Any] = {
        "java.security.Security": _Security,
        "java.security.KeyStore": _KeyStore,
        "android.security.keystore.KeyProperties": _KeyProperties,
        "android.security.keystore.KeyGenParameterSpec$Builder": _KeySpecBuilder,
        "javax.crypto.KeyGenerator": _KeyGenerator,
        "javax.crypto.Cipher": _Cipher,
        "javax.crypto.spec.GCMParameterSpec": _GCMParameterSpec,
    }

    def autoclass(name: str) -> Any:
        if name not in classes:
            raise AssertionError(f"Unexpected Java class requested: {name}")
        return classes[name]

    def cast(destclass: Any, obj: Any) -> Any:
        casts.append((str(destclass), obj))
        return obj

    fake_module = SimpleNamespace(autoclass=autoclass, cast=cast)
    monkeypatch.setitem(sys.modules, "jnius", fake_module)
    return SimpleNamespace(
        classes=classes,
        keys=keys,
        key_specs=key_specs,
        gcm_specs=gcm_specs,
        operations=operations,
        casts=casts,
    )


def _install_fake_keychain(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, str]:
    stored: dict[str, str] = {}

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del kwargs
        if args[0] == "security" and "find-generic-password" in args:
            if "key" in stored:
                return subprocess.CompletedProcess(args, 0, stored["key"] + "\n", "")
            return subprocess.CompletedProcess(args, 44, "", "not found")
        if args[0] == "security" and "add-generic-password" in args:
            stored["key"] = args[args.index("-w") + 1]
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(f"Unexpected credential command: {args}")

    monkeypatch.setattr(recovery_crypto.subprocess, "run", fake_run)
    return stored


def _install_fake_secret_service(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, str]:
    stored: dict[str, str] = {}

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["secret-tool", "lookup"]:
            if "key" in stored:
                return subprocess.CompletedProcess(args, 0, stored["key"] + "\n", "")
            return subprocess.CompletedProcess(args, 1, "", "")
        if args[:2] == ["secret-tool", "store"]:
            stored["key"] = str(kwargs.get("input", "")).strip()
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(f"Unexpected secret-tool command: {args}")

    monkeypatch.setattr(recovery_crypto.subprocess, "run", fake_run)
    return stored


def _install_missing_secret_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del args, kwargs
        raise FileNotFoundError("secret-tool")

    monkeypatch.setattr(recovery_crypto.subprocess, "run", missing)


def test_recovery_a36_platform_detection_uses_sys_platform_and_android_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANDROID_ARGUMENT", raising=False)
    monkeypatch.delenv("ANDROID_ROOT", raising=False)
    for value, expected in (
        ("win32", "windows"),
        ("darwin", "macos"),
        ("linux", "linux"),
        ("android", "android"),
        ("freebsd14", "linux"),
    ):
        monkeypatch.setattr(sys, "platform", value)
        assert recovery_platform() == expected
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("ANDROID_ARGUMENT", "/data/user/0/app/files")
    assert recovery_platform() == "android"


def test_recovery_a36_dpapi_backend_encrypts_and_roundtrips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_fake_dpapi(monkeypatch)
    store = RecoveryStore(tmp_path, platform="windows")
    status = store.security_status()
    assert status.backend == "dpapi"
    assert status.encrypted is True
    assert status.warning is None
    assert status.degraded is False

    draft_id = _draft_id(1)
    store.save(draft_id, "DPAPI draft", _sample_doc(), {"img": b"image-bytes"})
    raw = (tmp_path / f"{draft_id}.sw-recovery").read_bytes()
    assert raw.startswith(ENVELOPE_MAGIC)
    assert SECRET_MARKER not in raw
    assert b"image-bytes" not in raw
    assert not (tmp_path / KEY_FILE_NAME).exists()

    restored_doc, title, media = store.restore(draft_id)
    assert title == "DPAPI draft"
    assert media == {"img": b"image-bytes"}
    assert restored_doc.blocks


def test_recovery_a36_android_keystore_backend_encrypts_and_roundtrips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = _install_fake_jnius(monkeypatch)
    monkeypatch.setenv("ANDROID_ARGUMENT", "/data/user/0/app/files")
    store = RecoveryStore(tmp_path)
    status = store.security_status()
    assert status.backend == "android_keystore"
    assert status.encrypted is True
    assert status.warning is None
    assert ("KeyStore.load", "AndroidKeyStore") in fake.operations
    assert ("getProvider", "AndroidKeyStore") in fake.operations

    draft_id = _draft_id(2)
    store.save(draft_id, "Android draft", _sample_doc(), {})
    assert fake.keys[recovery_crypto.ANDROID_KEY_ALIAS]
    assert len(fake.keys[recovery_crypto.ANDROID_KEY_ALIAS]) == 32
    assert fake.key_specs == [
        {
            "alias": recovery_crypto.ANDROID_KEY_ALIAS,
            "purposes": 3,
            "block_modes": ["GCM"],
            "paddings": ["NoPadding"],
            "key_size": 256,
            "algorithm": "AES",
            "provider": "AndroidKeyStore",
        }
    ]
    raw = (tmp_path / f"{draft_id}.sw-recovery").read_bytes()
    assert raw.startswith(ENVELOPE_MAGIC)
    assert raw[len(ENVELOPE_MAGIC) + 1] == recovery_crypto.MODE_ANDROID_KEYSTORE
    assert SECRET_MARKER not in raw
    assert not (tmp_path / KEY_FILE_NAME).exists()
    restored, title, _media = store.restore(draft_id)
    assert title == "Android draft"
    assert restored.blocks
    assert any(tag_bits == 128 and len(iv) == 12 for tag_bits, iv in fake.gcm_specs)
    cast_targets = [target for target, _obj in fake.casts]
    assert "java.security.spec.AlgorithmParameterSpec" in cast_targets
    assert "java.security.Key" in cast_targets

    tampered = bytearray(raw)
    tampered[len(tampered) // 2] ^= 0x5A
    (tmp_path / f"{draft_id}.sw-recovery").write_bytes(bytes(tampered))
    with pytest.raises(RecoveryIntegrityError):
        store.restore(draft_id)
    assert store.drafts() == ()


def test_recovery_a36_android_keystore_unavailable_falls_back_encrypted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "jnius", None)
    store = RecoveryStore(tmp_path, platform="android")
    status = store.security_status()
    assert status.backend == "key_file"
    assert status.encrypted is True
    assert status.warning is not None and "0600" in status.warning
    assert "PyJNIus" in status.warning
    draft_id = _draft_id(3)
    store.save(draft_id, "Fallback", _sample_doc(), {})
    raw = (tmp_path / f"{draft_id}.sw-recovery").read_bytes()
    assert SECRET_MARKER not in raw
    assert store.restore(draft_id)[1] == "Fallback"


def test_recovery_a36_android_keystore_jni_probe_failure_falls_back_with_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def unavailable_autoclass(name: str) -> Any:
        raise RuntimeError(f"JNIEnv unavailable while loading {name}")

    monkeypatch.setitem(
        sys.modules,
        "jnius",
        SimpleNamespace(autoclass=unavailable_autoclass, cast=lambda _cls, obj: obj),
    )
    store = RecoveryStore(tmp_path, platform="android")
    status = store.security_status()
    assert status.backend == "key_file"
    assert status.encrypted is True
    assert status.degraded is True
    assert status.warning is not None
    assert "JNIEnv unavailable" in status.warning
    assert "0600" in status.warning
    draft_id = _draft_id(31)
    store.save(draft_id, "Probe fallback", _sample_doc(), {})
    assert SECRET_MARKER not in (tmp_path / f"{draft_id}.sw-recovery").read_bytes()
    assert store.restore(draft_id)[1] == "Probe fallback"


def test_recovery_a36_macos_keychain_backend_encrypts_and_roundtrips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stored = _install_fake_keychain(monkeypatch)
    store = RecoveryStore(tmp_path, platform="macos")
    status = store.security_status()
    assert status.backend == "macos_keychain"
    assert status.encrypted is True
    assert status.warning is None
    assert "key" in stored

    draft_id = _draft_id(4)
    store.save(draft_id, "Keychain draft", _sample_doc(), {})
    raw = (tmp_path / f"{draft_id}.sw-recovery").read_bytes()
    assert SECRET_MARKER not in raw
    assert not (tmp_path / KEY_FILE_NAME).exists()

    # A fresh store (new app process) resolves the same key from the Keychain.
    reopened = RecoveryStore(tmp_path, platform="macos")
    restored, title, _media = reopened.restore(draft_id)
    assert title == "Keychain draft"
    assert restored.blocks


def test_recovery_a36_macos_keychain_unavailable_falls_back_with_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def missing(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del args, kwargs
        raise FileNotFoundError("security")

    monkeypatch.setattr(recovery_crypto.subprocess, "run", missing)
    store = RecoveryStore(tmp_path, platform="macos")
    status = store.security_status()
    assert status.backend == "key_file"
    assert status.encrypted is True
    assert status.warning is not None and "0600" in status.warning
    assert (tmp_path / KEY_FILE_NAME).is_file()


def test_recovery_a36_linux_secret_service_backend_encrypts_and_roundtrips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stored = _install_fake_secret_service(monkeypatch)
    store = RecoveryStore(tmp_path, platform="linux")
    status = store.security_status()
    assert status.backend == "linux_secret_service"
    assert status.encrypted is True
    assert status.warning is None
    assert "key" in stored

    draft_id = _draft_id(5)
    store.save(draft_id, "Secret Service draft", _sample_doc(), {})
    raw = (tmp_path / f"{draft_id}.sw-recovery").read_bytes()
    assert SECRET_MARKER not in raw
    assert not (tmp_path / KEY_FILE_NAME).exists()

    reopened = RecoveryStore(tmp_path, platform="linux")
    restored, title, _media = reopened.restore(draft_id)
    assert title == "Secret Service draft"
    assert restored.blocks


def test_recovery_a36_linux_secret_service_fallback_key_file_is_0600_with_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_missing_secret_tool(monkeypatch)
    modes: list[tuple[Path, int]] = []
    real_chmod = os.chmod

    def recording_chmod(path: str | os.PathLike[str], mode: int, **kwargs: Any) -> None:
        modes.append((Path(path), mode))
        real_chmod(path, mode, **kwargs)

    monkeypatch.setattr(recovery_crypto.os, "chmod", recording_chmod)
    store = RecoveryStore(tmp_path, platform="linux")
    status = store.security_status()
    assert status.backend == "key_file"
    assert status.encrypted is True
    assert status.degraded is True
    assert status.warning is not None
    assert "0600" in status.warning

    draft_id = _draft_id(6)
    store.save(draft_id, "Fallback draft", _sample_doc(), {})
    key_path = tmp_path / KEY_FILE_NAME
    assert key_path.is_file()
    raw = (tmp_path / f"{draft_id}.sw-recovery").read_bytes()
    assert SECRET_MARKER not in raw
    assert bytes.fromhex(key_path.read_text(encoding="ascii")) not in raw
    assert (key_path, 0o600) in modes
    assert (tmp_path / f"{draft_id}.sw-recovery", 0o600) in modes
    if os.name == "posix":
        assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
        assert stat.S_IMODE((tmp_path / f"{draft_id}.sw-recovery").stat().st_mode) == 0o600

    reopened = RecoveryStore(tmp_path, platform="linux")
    restored, title, _media = reopened.restore(draft_id)
    assert title == "Fallback draft"
    assert restored.blocks


def test_recovery_a36_secret_service_store_failure_falls_back_with_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def no_bus(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del kwargs
        return subprocess.CompletedProcess(args, 1, "", "dbus unavailable")

    monkeypatch.setattr(recovery_crypto.subprocess, "run", no_bus)
    store = RecoveryStore(tmp_path, platform="linux")
    status = store.security_status()
    assert status.backend == "key_file"
    assert status.encrypted is True
    assert status.warning is not None
    store.save(_draft_id(7), "Fallback", _sample_doc(), {})
    assert SECRET_MARKER not in (tmp_path / f"{_draft_id(7)}.sw-recovery").read_bytes()


def test_recovery_a36_dpapi_unavailable_falls_back_encrypted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def unavailable() -> Any:
        raise RecoveryBackendUnavailable("crypt32 unavailable")

    monkeypatch.setattr(recovery_crypto, "_load_dpapi_api", unavailable)
    store = RecoveryStore(tmp_path, platform="windows")
    status = store.security_status()
    assert status.backend == "key_file"
    assert status.encrypted is True
    assert status.warning is not None and "0600" in status.warning
    store.save(_draft_id(8), "Windows fallback", _sample_doc(), {})
    raw = (tmp_path / f"{_draft_id(8)}.sw-recovery").read_bytes()
    assert SECRET_MARKER not in raw
    assert store.restore(_draft_id(8))[1] == "Windows fallback"


def test_recovery_a36_tampered_and_truncated_drafts_are_skipped_and_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_missing_secret_tool(monkeypatch)
    store = RecoveryStore(tmp_path, platform="linux")
    draft_id = _draft_id(9)
    store.save(draft_id, "Tamper draft", _sample_doc(), {})
    path = tmp_path / f"{draft_id}.sw-recovery"
    original = path.read_bytes()

    for offset in (0, len(original) // 2, len(original) - 1):
        tampered = bytearray(original)
        tampered[offset] ^= 0x5A
        path.write_bytes(bytes(tampered))
        assert store.drafts() == ()
        with pytest.raises(RecoveryIntegrityError):
            store.restore(draft_id)

    path.write_bytes(original[:10])
    assert store.drafts() == ()
    with pytest.raises(RecoveryIntegrityError):
        store.restore(draft_id)

    path.write_bytes(b"plaintext legacy recovery data")
    assert store.drafts() == ()
    with pytest.raises(RecoveryIntegrityError):
        store.restore(draft_id)

    # A valid draft still survives beside corrupt files.
    path.write_bytes(original)
    assert [draft.id for draft in store.drafts()] == [draft_id]


def test_recovery_a36_corrupt_key_file_fails_closed_with_status_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_missing_secret_tool(monkeypatch)
    store = RecoveryStore(tmp_path, platform="linux")
    draft_id = _draft_id(10)
    store.save(draft_id, "Before corruption", _sample_doc(), {})
    (tmp_path / KEY_FILE_NAME).write_bytes(b"not-a-valid-key")

    broken = RecoveryStore(tmp_path, platform="linux")
    status = broken.security_status()
    assert status.backend == "unavailable"
    assert status.encrypted is False
    assert status.degraded is True
    assert status.warning is not None
    assert broken.drafts() == ()
    with pytest.raises(RecoveryCryptoError):
        broken.save(_draft_id(11), "Should not be plaintext", _sample_doc(), {})
    assert not (tmp_path / f"{_draft_id(11)}.sw-recovery").exists()


def test_recovery_a36_retention_prunes_expired_and_caps_twenty_drafts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_missing_secret_tool(monkeypatch)
    now = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    current = [now]
    store = RecoveryStore(tmp_path, platform="linux", clock=lambda: current[0])
    assert RECOVERY_RETENTION_DAYS == 7
    assert RECOVERY_MAX_DRAFTS == 20

    for index in range(21):
        current[0] = now - timedelta(minutes=21 - index)
        store.save(_draft_id(index), f"Draft {index}", _sample_doc(), {})
    remaining = store.drafts()
    assert len(remaining) == 20
    ids = {draft.id for draft in remaining}
    assert _draft_id(0) not in ids
    assert _draft_id(20) in ids
    assert not (tmp_path / f"{_draft_id(0)}.sw-recovery").exists()
    assert (tmp_path / f"{_draft_id(20)}.sw-recovery").exists()

    expiry_dir = tmp_path / "expiry"
    expiry_current = [now - timedelta(days=8)]
    expiry_store = RecoveryStore(
        expiry_dir, platform="linux", clock=lambda: expiry_current[0]
    )
    old_id = _draft_id(100)
    kept_id = _draft_id(101)
    expiry_store.save(old_id, "Old", _sample_doc(), {})
    expiry_current[0] = now
    expiry_store.save(kept_id, "Fresh", _sample_doc(), {})
    assert [draft.id for draft in expiry_store.drafts()] == [kept_id]
    assert not (expiry_dir / f"{old_id}.sw-recovery").exists()


def test_recovery_a36_retention_keeps_drafts_within_seven_days(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_missing_secret_tool(monkeypatch)
    now = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    current = [now - timedelta(days=7) + timedelta(seconds=1)]
    store = RecoveryStore(tmp_path, platform="linux", clock=lambda: current[0])
    store.save(_draft_id(200), "Boundary", _sample_doc(), {})
    current[0] = now
    assert [draft.id for draft in store.drafts()] == [_draft_id(200)]


def test_recovery_a36_android_on_pause_snapshot_is_encrypted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_fake_jnius(monkeypatch)
    monkeypatch.setenv("ANDROID_ARGUMENT", "/data/user/0/app/files")

    class _Editor:
        def __init__(self) -> None:
            self.runtime = SimpleNamespace(doc=_sample_doc())

        def set_touch_simulation(self, _enabled: bool) -> None:
            return None

        def active_document_title(self) -> str:
            return "Android pause draft"

    bridge = AndroidLifecycleBridge(_Editor(), recovery_dir=tmp_path)
    saved = bridge.on_pause()
    assert saved is not None and saved.is_file()
    assert saved.suffix == ".sw-recovery"
    assert SECRET_MARKER not in saved.read_bytes()
    restored, title, _media = RecoveryStore(tmp_path, platform="android").restore(
        saved.stem
    )
    assert title == "Android pause draft"
    assert restored.blocks


def test_recovery_a36_recover_page_shows_fallback_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: Any
) -> None:
    del qapp
    _install_missing_secret_tool(monkeypatch)
    store = RecoveryStore(tmp_path, platform="linux")
    page = RecoverPage(store, lambda _draft_id: None, theme="light")
    try:
        assert page.security_warning.isHidden() is False
        assert "0600" in page.security_warning.text()
    finally:
        page.deleteLater()
