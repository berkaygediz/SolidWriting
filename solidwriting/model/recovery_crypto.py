# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Encrypted recovery envelopes with platform key backends.

Recovery drafts are always stored as authenticated ciphertext; there is no plaintext fallback
on any platform. Windows uses DPAPI, Android uses Android Keystore through the PyJNIus JNI
bridge bundled into the APK, macOS uses Keychain, and Linux uses libsecret/Secret Service. If
a platform key backend is unavailable, the cipher falls back to an encrypted envelope whose
key is held in a user-only 0600 key file and reports a user-visible warning.
"""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import os
import secrets
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkstemp
from typing import Any, Final, Protocol

__all__ = [
    "ANDROID_KEY_ALIAS",
    "ENVELOPE_MAGIC",
    "KEY_FILE_NAME",
    "KEY_SIZE",
    "RecoveryBackendUnavailable",
    "RecoveryCipher",
    "RecoveryCryptoError",
    "RecoveryIntegrityError",
    "RecoverySecurityStatus",
    "create_recovery_cipher",
    "ensure_private_directory",
    "ensure_private_file",
    "recovery_platform",
    "write_private_bytes",
]

ENVELOPE_MAGIC: Final[bytes] = b"SWRECOV2"
ENVELOPE_VERSION: Final[int] = 1
MODE_AEAD: Final[int] = 0
MODE_DPAPI: Final[int] = 1
MODE_ANDROID_KEYSTORE: Final[int] = 2
NONCE_SIZE: Final[int] = 16
TAG_SIZE: Final[int] = 32
KEY_SIZE: Final[int] = 32
KEY_FILE_NAME: Final[str] = "recovery.key"
KEYCHAIN_SERVICE: Final[str] = "solidwriting.recovery"
KEYCHAIN_ACCOUNT: Final[str] = "recovery-key"
ANDROID_KEY_ALIAS: Final[str] = "solidwriting.recovery.v2"
DPAPI_ENTROPY: Final[bytes] = b"SolidWriting.Recovery.v2"
_KEY_FILE_WARNING: Final[str] = (
    "System key storage is unavailable ({reason}). Recovery drafts remain encrypted, "
    "but the encryption key is stored in a user-only file with 0600 permissions "
    "({path}). Protect your user account and keep a safe backup of that key file."
)
_UNAVAILABLE_WARNING: Final[str] = (
    "Recovery encryption is unavailable ({reason}); recovery drafts are not saved."
)


class RecoveryCryptoError(ValueError):
    """Base error for recovery encryption and key handling failures."""


class RecoveryIntegrityError(RecoveryCryptoError):
    """Recovery ciphertext failed authentication or was corrupted/tampered with."""


class RecoveryBackendUnavailable(RecoveryCryptoError):
    """The preferred platform key backend is not usable in this environment."""


@dataclass(frozen=True, slots=True)
class RecoverySecurityStatus:
    """Describe the active recovery encryption backend for UI and diagnostics."""

    backend: str
    encrypted: bool
    warning: str | None = None

    @property
    def degraded(self) -> bool:
        """True when a platform fallback or encryption failure needs attention."""
        return self.warning is not None


class RecoveryCipher(Protocol):
    """Encrypt and decrypt one recovery draft payload."""

    @property
    def backend(self) -> str: ...

    @property
    def warning(self) -> str | None: ...

    def encrypt(self, plaintext: bytes) -> bytes: ...

    def decrypt(self, blob: bytes) -> bytes: ...


def recovery_platform() -> str:
    """Return ``windows``, ``android``, ``macos`` or ``linux`` at call time."""
    if (
        sys.platform == "android"
        or os.environ.get("ANDROID_ARGUMENT")
        or os.environ.get("ANDROID_ROOT")
    ):
        return "android"
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _is_windows_platform(platform: str) -> bool:
    return platform == "windows"


def ensure_private_directory(directory: Path, platform: str) -> None:
    """Create *directory* and restrict it to the current user on POSIX."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RecoveryCryptoError(f"Could not create recovery directory: {exc}") from exc
    if _is_windows_platform(platform):
        return
    try:
        os.chmod(directory, 0o700)
    except OSError as exc:
        raise RecoveryCryptoError(
            f"Could not restrict recovery directory permissions: {exc}"
        ) from exc


def ensure_private_file(path: Path, platform: str) -> None:
    """Restrict *path* to owner read/write (``0600``) on POSIX and verify it."""
    if _is_windows_platform(platform):
        return
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        raise RecoveryCryptoError(
            f"Could not restrict recovery file permissions: {exc}"
        ) from exc
    if os.name == "posix":
        try:
            info = os.stat(path)
        except OSError as exc:
            raise RecoveryCryptoError(
                f"Could not verify recovery file permissions: {exc}"
            ) from exc
        mode = stat.S_IMODE(info.st_mode)
        if mode != 0o600:
            raise RecoveryCryptoError(
                f"Recovery file permissions are too broad ({mode:o}); expected 0600."
            )
        getuid = getattr(os, "getuid", None)
        if callable(getuid) and info.st_uid != getuid():
            raise RecoveryCryptoError(
                "Recovery key file is not owned by the current user."
            )


def write_private_bytes(path: Path, data: bytes, platform: str) -> None:
    """Atomically replace *path* with *data*, restricted to the current user."""
    ensure_private_directory(path.parent, platform)
    fd = -1
    temporary: Path | None = None
    try:
        fd, name = mkstemp(prefix=".sw-recovery-", suffix=".part", dir=path.parent)
        temporary = Path(name)
        if not _is_windows_platform(platform):
            try:
                os.chmod(temporary, 0o600)
            except OSError as exc:
                raise RecoveryCryptoError(
                    f"Could not restrict temporary recovery file permissions: {exc}"
                ) from exc
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
        temporary = None
        ensure_private_file(path, platform)
    except OSError as exc:
        raise RecoveryCryptoError(f"Could not write recovery file: {exc}") from exc
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _parse_key_material(raw: bytes, source: str) -> bytes:
    text = raw.strip()
    if len(text) == KEY_SIZE * 2:
        try:
            key = bytes.fromhex(text.decode("ascii"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise RecoveryCryptoError(f"{source} contains an invalid key.") from exc
    elif len(text) == KEY_SIZE:
        key = text
    else:
        raise RecoveryCryptoError(f"{source} contains an invalid key.")
    if len(key) != KEY_SIZE:
        raise RecoveryCryptoError(f"{source} contains an invalid key.")
    return key


def _load_or_create_key_file(directory: Path, platform: str) -> bytes:
    path = directory / KEY_FILE_NAME
    ensure_private_directory(directory, platform)
    if path.is_symlink():
        raise RecoveryCryptoError("Refusing to use a symlinked recovery key file.")
    if path.exists():
        ensure_private_file(path, platform)
        try:
            return _parse_key_material(path.read_bytes(), f"Recovery key file {path}")
        except OSError as exc:
            raise RecoveryCryptoError(f"Could not read recovery key file: {exc}") from exc
    key = secrets.token_bytes(KEY_SIZE)
    encoded = key.hex().encode("ascii")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        ensure_private_file(path, platform)
        try:
            return _parse_key_material(path.read_bytes(), f"Recovery key file {path}")
        except OSError as exc:
            raise RecoveryCryptoError(f"Could not read recovery key file: {exc}") from exc
    except OSError as exc:
        raise RecoveryCryptoError(f"Could not create recovery key file: {exc}") from exc
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        ensure_private_file(path, platform)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return key


def _envelope_header(mode: int) -> bytes:
    return ENVELOPE_MAGIC + bytes((ENVELOPE_VERSION, mode))


def _split_envelope(blob: bytes, *, expected_mode: int) -> tuple[bytes, bytes]:
    header_size = len(ENVELOPE_MAGIC) + 2
    if len(blob) < header_size or not blob.startswith(ENVELOPE_MAGIC):
        raise RecoveryIntegrityError(
            "Recovery draft is corrupted, truncated or not an encrypted recovery file."
        )
    version = blob[len(ENVELOPE_MAGIC)]
    if version != ENVELOPE_VERSION:
        raise RecoveryIntegrityError(
            f"Unsupported recovery encryption version {version}."
        )
    mode = blob[len(ENVELOPE_MAGIC) + 1]
    if mode != expected_mode:
        raise RecoveryIntegrityError(
            "Recovery draft was encrypted with a different protection backend."
        )
    return blob[:header_size], blob[header_size:]


def _xor_bytes(left: bytes, right: bytes) -> bytes:
    if not left:
        return b""
    size = len(left)
    return (int.from_bytes(left, "big") ^ int.from_bytes(right, "big")).to_bytes(
        size, "big"
    )


class _AeadCipher:
    """Encrypt-then-MAC envelope built from stdlib HMAC-SHA256 and SHAKE-256."""

    def __init__(self, key: bytes, *, backend: str, warning: str | None = None) -> None:
        if len(key) != KEY_SIZE:
            raise RecoveryCryptoError("Recovery encryption key has an invalid length.")
        self.backend = backend
        self.warning = warning
        self._enc_key = hmac.new(
            key, b"SolidWriting.Recovery.enc.v2", hashlib.sha256
        ).digest()
        self._mac_key = hmac.new(
            key, b"SolidWriting.Recovery.mac.v2", hashlib.sha256
        ).digest()

    def encrypt(self, plaintext: bytes) -> bytes:
        nonce = secrets.token_bytes(NONCE_SIZE)
        stream = hashlib.shake_256(self._enc_key + nonce).digest(len(plaintext))
        ciphertext = _xor_bytes(plaintext, stream)
        header = _envelope_header(MODE_AEAD) + nonce
        tag = hmac.new(self._mac_key, header + ciphertext, hashlib.sha256).digest()
        return header + ciphertext + tag

    def decrypt(self, blob: bytes) -> bytes:
        _header, payload = _split_envelope(blob, expected_mode=MODE_AEAD)
        header = _envelope_header(MODE_AEAD)
        if len(payload) < NONCE_SIZE + TAG_SIZE:
            raise RecoveryIntegrityError("Recovery draft is truncated.")
        nonce = payload[:NONCE_SIZE]
        tag = payload[-TAG_SIZE:]
        ciphertext = payload[NONCE_SIZE:-TAG_SIZE]
        expected = hmac.new(
            self._mac_key, header + nonce + ciphertext, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(tag, expected):
            raise RecoveryIntegrityError(
                "Recovery draft failed integrity verification."
            )
        stream = hashlib.shake_256(self._enc_key + nonce).digest(len(ciphertext))
        return _xor_bytes(ciphertext, stream)


def _load_dpapi_api() -> tuple[Callable[[bytes], bytes], Callable[[bytes], bytes]]:
    if not hasattr(ctypes, "WinDLL"):
        raise RecoveryBackendUnavailable("Windows DPAPI is only available on Windows.")
    import ctypes.wintypes as wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    entropy_buffer = ctypes.create_string_buffer(DPAPI_ENTROPY, len(DPAPI_ENTROPY))
    entropy = _DataBlob(
        len(DPAPI_ENTROPY),
        ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char)),
    )
    ui_forbidden = 0x1  # CRYPTPROTECT_UI_FORBIDDEN

    def _to_blob(data: bytes) -> tuple[Any, _DataBlob]:
        buffer = ctypes.create_string_buffer(data, max(1, len(data)))
        blob = _DataBlob(
            len(data),
            ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)),
        )
        return buffer, blob

    def protect(data: bytes) -> bytes:
        input_buffer, input_blob = _to_blob(data)
        output_blob = _DataBlob()
        ok = crypt32.CryptProtectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy),
            None,
            None,
            ui_forbidden,
            ctypes.byref(output_blob),
        )
        if not ok:
            error = _windows_last_error()
            raise RecoveryCryptoError(
                f"Windows DPAPI encryption failed: {_windows_error_text(error)}"
            )
        try:
            assert output_blob.cbData == 0 or output_blob.pbData
            result = ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            if output_blob.pbData:
                kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))
        _ = input_buffer
        return result

    def unprotect(data: bytes) -> bytes:
        input_buffer, input_blob = _to_blob(data)
        output_blob = _DataBlob()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy),
            None,
            None,
            ui_forbidden,
            ctypes.byref(output_blob),
        )
        if not ok:
            error = _windows_last_error()
            raise RecoveryIntegrityError(
                "Windows DPAPI could not decrypt the recovery draft: "
                f"{_windows_error_text(error)}"
            )
        try:
            assert output_blob.cbData == 0 or output_blob.pbData
            result = ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            if output_blob.pbData:
                kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))
        _ = input_buffer
        return result

    return protect, unprotect


class _DpapiCipher:
    backend: Final[str] = "dpapi"
    warning: Final[str | None] = None

    def __init__(self) -> None:
        self._protect, self._unprotect = _load_dpapi_api()

    def encrypt(self, plaintext: bytes) -> bytes:
        return _envelope_header(MODE_DPAPI) + self._protect(plaintext)

    def decrypt(self, blob: bytes) -> bytes:
        _header, payload = _split_envelope(blob, expected_mode=MODE_DPAPI)
        if not payload:
            raise RecoveryIntegrityError("Recovery draft is truncated.")
        try:
            return self._unprotect(payload)
        except RecoveryCryptoError:
            raise
        except Exception as exc:
            raise RecoveryIntegrityError(
                "Windows DPAPI could not decrypt the recovery draft."
            ) from exc


class _AndroidKeystoreCodec(Protocol):
    def encrypt(self, plaintext: bytes) -> bytes: ...

    def decrypt(self, ciphertext: bytes) -> bytes: ...


def _android_java_bytes(value: Any) -> bytes:
    """Convert a PyJNIus Java ``byte[]`` result into Python ``bytes``.

    PyJNIus returns Java ``byte[]`` values as its ``ByteArray`` wrapper rather than built-in
    ``bytes``; that wrapper exposes ``tostring()`` and sequence indexing but not the buffer
    protocol.
    """
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    tostring = getattr(value, "tostring", None)
    if callable(tostring):
        converted = tostring()
        if isinstance(converted, (bytes, bytearray, memoryview)):
            return bytes(converted)
    try:
        return bytes(int(item) & 0xFF for item in value)
    except (TypeError, ValueError) as exc:
        raise RecoveryCryptoError(
            "Android Keystore returned malformed byte data."
        ) from exc


class _JniusAndroidKeystore:
    """AES-256-GCM codec using AndroidKeyStore through PyJNIus."""

    def __init__(
        self, autoclass: Callable[[str], Any], cast: Callable[..., Any]
    ) -> None:
        self._autoclass = autoclass
        self._cast = cast

    def _load_key(self) -> Any:
        keystore_class = self._autoclass("java.security.KeyStore")
        keystore = keystore_class.getInstance("AndroidKeyStore")
        keystore.load(None)
        if keystore.containsAlias(ANDROID_KEY_ALIAS):
            return keystore.getKey(ANDROID_KEY_ALIAS, None)
        key_properties = self._autoclass(
            "android.security.keystore.KeyProperties"
        )
        builder_class = self._autoclass(
            "android.security.keystore.KeyGenParameterSpec$Builder"
        )
        builder = builder_class(
            ANDROID_KEY_ALIAS,
            key_properties.PURPOSE_ENCRYPT | key_properties.PURPOSE_DECRYPT,
        )
        builder.setBlockModes(key_properties.BLOCK_MODE_GCM)
        builder.setEncryptionPaddings(key_properties.ENCRYPTION_PADDING_NONE)
        builder.setKeySize(256)
        key_generator_class = self._autoclass("javax.crypto.KeyGenerator")
        key_generator = key_generator_class.getInstance(
            key_properties.KEY_ALGORITHM_AES, "AndroidKeyStore"
        )
        key_spec = self._cast(
            "java.security.spec.AlgorithmParameterSpec", builder.build()
        )
        key_generator.init(key_spec)
        key_generator.generateKey()
        return keystore.getKey(ANDROID_KEY_ALIAS, None)

    def _cipher_key(self) -> Any:
        return self._cast("java.security.Key", self._load_key())

    def encrypt(self, plaintext: bytes) -> bytes:
        cipher_class = self._autoclass("javax.crypto.Cipher")
        cipher = cipher_class.getInstance("AES/GCM/NoPadding")
        cipher.init(cipher_class.ENCRYPT_MODE, self._cipher_key())
        iv = _android_java_bytes(cipher.getIV())
        encrypted = _android_java_bytes(cipher.doFinal(plaintext))
        if not 12 <= len(iv) <= 255:
            raise RecoveryCryptoError("Android Keystore returned an invalid IV.")
        if len(encrypted) < 16:
            raise RecoveryCryptoError("Android Keystore returned invalid ciphertext.")
        return bytes((len(iv),)) + iv + encrypted

    def decrypt(self, ciphertext: bytes) -> bytes:
        if len(ciphertext) < 3:
            raise RecoveryIntegrityError("Recovery draft is truncated.")
        iv_length = ciphertext[0]
        if iv_length < 12 or len(ciphertext) < 1 + iv_length + 16:
            raise RecoveryIntegrityError("Recovery draft has an invalid IV.")
        iv = ciphertext[1 : 1 + iv_length]
        encrypted = ciphertext[1 + iv_length :]
        cipher_class = self._autoclass("javax.crypto.Cipher")
        cipher = cipher_class.getInstance("AES/GCM/NoPadding")
        spec_class = self._autoclass("javax.crypto.spec.GCMParameterSpec")
        spec = self._cast(
            "java.security.spec.AlgorithmParameterSpec",
            spec_class(128, iv),
        )
        cipher.init(cipher_class.DECRYPT_MODE, self._cipher_key(), spec)
        return _android_java_bytes(cipher.doFinal(encrypted))


def _load_android_keystore_api() -> _AndroidKeystoreCodec:
    # PyJNIus 1.9.0 resolves a JNIEnv through SDL getters or libnativehelper (API 31+);
    # older Android releases raise here and fall back to the encrypted key-file backend with
    # an explicit warning instead of claiming Android Keystore is active.
    try:
        from jnius import autoclass, cast  # type: ignore[import-not-found]
    except Exception as exc:
        raise RecoveryBackendUnavailable(
            f"Android Keystore Java bridge (PyJNIus) is not available: {exc}"
        ) from exc
    try:
        security = autoclass("java.security.Security")
        provider = security.getProvider("AndroidKeyStore")
        if provider is None:
            raise RecoveryBackendUnavailable(
                "AndroidKeyStore security provider is unavailable."
            )
        keystore_class = autoclass("java.security.KeyStore")
        keystore = keystore_class.getInstance("AndroidKeyStore")
        keystore.load(None)
    except RecoveryBackendUnavailable:
        raise
    except Exception as exc:
        raise RecoveryBackendUnavailable(
            f"Android Keystore Java bridge is unavailable: {exc}"
        ) from exc
    return _JniusAndroidKeystore(autoclass, cast)


class _AndroidKeystoreCipher:
    backend: Final[str] = "android_keystore"
    warning: Final[str | None] = None

    def __init__(self) -> None:
        self._codec = _load_android_keystore_api()

    def encrypt(self, plaintext: bytes) -> bytes:
        try:
            payload = self._codec.encrypt(plaintext)
        except RecoveryCryptoError:
            raise
        except Exception as exc:
            raise RecoveryCryptoError(
                f"Android Keystore encryption failed: {exc}"
            ) from exc
        if not payload:
            raise RecoveryCryptoError("Android Keystore returned empty ciphertext.")
        return _envelope_header(MODE_ANDROID_KEYSTORE) + payload

    def decrypt(self, blob: bytes) -> bytes:
        _header, payload = _split_envelope(blob, expected_mode=MODE_ANDROID_KEYSTORE)
        if not payload:
            raise RecoveryIntegrityError("Recovery draft is truncated.")
        try:
            return self._codec.decrypt(payload)
        except RecoveryCryptoError:
            raise
        except Exception as exc:
            raise RecoveryIntegrityError(
                "Android Keystore could not decrypt the recovery draft."
            ) from exc


def _run_credential_command(
    args: list[str], *, input_text: str | None = None
) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            args,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _macos_keychain_key() -> bytes:
    lookup = _run_credential_command(
        [
            "security",
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
        ]
    )
    if lookup is not None and lookup.returncode == 0 and lookup.stdout.strip():
        try:
            return _parse_key_material(
                lookup.stdout.strip().encode("ascii"), "macOS Keychain"
            )
        except RecoveryCryptoError as exc:
            raise RecoveryBackendUnavailable(str(exc)) from exc
    key = secrets.token_bytes(KEY_SIZE)
    stored = _run_credential_command(
        [
            "security",
            "add-generic-password",
            "-U",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
            key.hex(),
        ]
    )
    if stored is None or stored.returncode != 0:
        raise RecoveryBackendUnavailable("macOS Keychain is unavailable.")
    return key


def _linux_secret_service_key() -> bytes:
    lookup = _run_credential_command(
        [
            "secret-tool",
            "lookup",
            "service",
            KEYCHAIN_SERVICE,
            "account",
            KEYCHAIN_ACCOUNT,
        ]
    )
    if lookup is None:
        raise RecoveryBackendUnavailable("secret-tool (libsecret) is not installed.")
    if lookup.returncode == 0 and lookup.stdout.strip():
        try:
            return _parse_key_material(
                lookup.stdout.strip().encode("ascii"), "Secret Service"
            )
        except RecoveryCryptoError as exc:
            raise RecoveryBackendUnavailable(str(exc)) from exc
    key = secrets.token_bytes(KEY_SIZE)
    stored = _run_credential_command(
        [
            "secret-tool",
            "store",
            "--label=SolidWriting Recovery Key",
            "service",
            KEYCHAIN_SERVICE,
            "account",
            KEYCHAIN_ACCOUNT,
        ],
        input_text=key.hex(),
    )
    if stored is None or stored.returncode != 0:
        raise RecoveryBackendUnavailable("Secret Service (libsecret) is unavailable.")
    return key


class _UnavailableCipher:
    """Fail-closed placeholder when no encrypted-backed key source can start."""

    backend: Final[str] = "unavailable"

    def __init__(self, status: RecoverySecurityStatus) -> None:
        self.warning = status.warning
        self._message = status.warning or "Recovery encryption is unavailable."

    def encrypt(self, plaintext: bytes) -> bytes:
        del plaintext
        raise RecoveryCryptoError(self._message)

    def decrypt(self, blob: bytes) -> bytes:
        del blob
        raise RecoveryCryptoError(self._message)


def _key_file_fallback(
    directory: Path, platform: str, reason: str
) -> tuple[RecoveryCipher, RecoverySecurityStatus]:
    try:
        key = _load_or_create_key_file(directory, platform)
    except RecoveryCryptoError as exc:
        status = RecoverySecurityStatus(
            "unavailable", False, _UNAVAILABLE_WARNING.format(reason=str(exc))
        )
        return _UnavailableCipher(status), status
    warning = _KEY_FILE_WARNING.format(
        reason=reason, path=directory / KEY_FILE_NAME
    )
    return (
        _AeadCipher(key, backend="key_file", warning=warning),
        RecoverySecurityStatus("key_file", True, warning),
    )


def create_recovery_cipher(
    directory: Path, *, platform: str | None = None
) -> tuple[RecoveryCipher, RecoverySecurityStatus]:
    """Resolve the platform cipher and its user-visible security status."""
    chosen = platform or recovery_platform()
    if chosen == "windows":
        try:
            return _DpapiCipher(), RecoverySecurityStatus("dpapi", True)
        except RecoveryBackendUnavailable as exc:
            return _key_file_fallback(directory, chosen, str(exc))
    if chosen == "android":
        try:
            return (
                _AndroidKeystoreCipher(),
                RecoverySecurityStatus("android_keystore", True),
            )
        except RecoveryBackendUnavailable as exc:
            return _key_file_fallback(directory, chosen, str(exc))
    if chosen == "macos":
        try:
            key = _macos_keychain_key()
            return (
                _AeadCipher(key, backend="macos_keychain"),
                RecoverySecurityStatus("macos_keychain", True),
            )
        except RecoveryBackendUnavailable as exc:
            return _key_file_fallback(directory, chosen, str(exc))
    try:
        key = _linux_secret_service_key()
        return (
            _AeadCipher(key, backend="linux_secret_service"),
            RecoverySecurityStatus("linux_secret_service", True),
        )
    except RecoveryBackendUnavailable as exc:
        return _key_file_fallback(directory, chosen, str(exc))

def _windows_last_error() -> int:
    return int(getattr(ctypes, "get_last_error", lambda: 0)())


def _windows_error_text(code: int) -> str:
    formatter = getattr(ctypes, "FormatError", None)
    return str(formatter(code)) if formatter is not None else f"Windows error {code}"
