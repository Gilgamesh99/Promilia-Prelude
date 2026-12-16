"""Opt-in Authenticode signing using the Windows SDK and an existing personal certificate."""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


def _signtool() -> Path:
    sdk = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10/bin"
    tools = [file for file in sdk.glob("*/x64/signtool.exe")
             if re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", file.parents[1].name) and file.is_file()]
    if not tools:
        raise FileNotFoundError("未找到 Windows SDK 的 x64 signtool.exe，无法完成签名。")
    return max(tools, key=lambda file: tuple(map(int, file.parents[1].name.split("."))))


@dataclass(frozen=True)
class Signer:
    tool: Path
    thumbprint: str
    timestamp_url: str
    store: str

    def sign(self, path: Path) -> None:
        # /sha1 selects and verifies the certificate. Both digests use SHA-256.
        machine = ["/sm"] if self.store == "LocalMachine" else []
        subprocess.run([str(self.tool), "sign", "/s", "My", *machine, "/sha1", self.thumbprint,
                        "/fd", "SHA256", "/tr", self.timestamp_url, "/td", "SHA256", str(path)], check=True)
        # SignTool returns 2 for warnings, including a missing timestamp (/tw).
        subprocess.run([str(self.tool), "verify", "/pa", "/all", "/tw", "/sha1", self.thumbprint,
                        str(path)], check=True)


def configured_signer() -> Signer | None:
    thumbprint = "".join(os.getenv("PRELUDE_SIGN_THUMBPRINT", "").split()).upper()
    timestamp = os.getenv("PRELUDE_TIMESTAMP_URL", "").strip()
    store = os.getenv("PRELUDE_SIGN_STORE", "").strip()
    if not (thumbprint or timestamp or store):
        # Redirected output on Windows can use a legacy code page, even on CI.
        print("No code signing certificate configured. Windows executables will be unsigned.", flush=True)
        return None
    if not re.fullmatch(r"[A-F0-9]{40}", thumbprint):
        raise ValueError("PRELUDE_SIGN_THUMBPRINT 需指定 40 位十六进制证书指纹。")
    if store and store not in ("CurrentUser", "LocalMachine"):
        raise ValueError("PRELUDE_SIGN_STORE 仅支持 CurrentUser 或 LocalMachine。")
    url = urlsplit(timestamp)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.fragment
            or any(ch.isspace() for ch in timestamp)):
        raise ValueError("PRELUDE_TIMESTAMP_URL 需指定 RFC 3161 时间戳服务的 HTTPS 地址。")
    return Signer(_signtool(), thumbprint, timestamp, store or "CurrentUser")
