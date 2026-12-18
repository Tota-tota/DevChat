"""Keep DevChat provider keys in the current user's Windows Credential Manager."""

import ctypes
import json
from ctypes import wintypes


CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


class WindowsCredentials:
    def __init__(self, target="DevChat/ProviderKeys"):
        self.target = target
        credential_pointer = ctypes.POINTER(Credential)
        self.api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        self.api.CredReadW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(credential_pointer),
        ]
        self.api.CredWriteW.argtypes = [credential_pointer, wintypes.DWORD]
        self.api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        for name in ("CredReadW", "CredWriteW", "CredDeleteW"):
            getattr(self.api, name).restype = wintypes.BOOL
        self.api.CredFree.argtypes = [ctypes.c_void_p]
        self.api.CredFree.restype = None

    def load(self):
        pointer = ctypes.POINTER(Credential)()
        if not self.api.CredReadW(self.target, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            error = ctypes.get_last_error()
            if error == ERROR_NOT_FOUND:
                return {}
            raise ctypes.WinError(error)
        try:
            entry = pointer.contents
            keys = json.loads(ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize))
        finally:
            self.api.CredFree(pointer)
        if not isinstance(keys, dict) or any(
            provider not in {"groq", "openrouter", "gemini"} or not isinstance(key, str) or not key
            for provider, key in keys.items()
        ):
            raise ValueError("Invalid DevChat credential")
        return keys

    def save(self, keys):
        if not keys:
            if not self.api.CredDeleteW(self.target, CRED_TYPE_GENERIC, 0):
                error = ctypes.get_last_error()
                if error != ERROR_NOT_FOUND:
                    raise ctypes.WinError(error)
            return
        blob = json.dumps(keys, separators=(",", ":")).encode("utf-8")
        buffer = ctypes.create_string_buffer(blob)
        entry = Credential(
            Type=CRED_TYPE_GENERIC, TargetName=self.target,
            CredentialBlobSize=len(blob), CredentialBlob=ctypes.addressof(buffer),
            Persist=CRED_PERSIST_LOCAL_MACHINE,
        )
        if not self.api.CredWriteW(ctypes.byref(entry), 0):
            raise ctypes.WinError(ctypes.get_last_error())
