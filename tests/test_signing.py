"""Exercise signing and the portable integrity boundary without a key, SDK or network."""

import hashlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch
from zipfile import ZipFile

import build
from windows_signing import configured_signer


THUMBPRINT = "AB" * 20
TIMESTAMP = "https://tsa.example.invalid/rfc3161"
SIGNING = {"PRELUDE_SIGN_THUMBPRINT": "ab " * 20, "PRELUDE_TIMESTAMP_URL": TIMESTAMP}
TOOL = Path("Windows SDK/x64/signtool.exe")


class SigningTests(unittest.TestCase):
    def test_unsigned_by_default(self):
        sink = io.BytesIO()
        with (io.TextIOWrapper(sink, encoding="cp1252", errors="strict") as log,
              patch.dict(os.environ, {}, clear=True), patch("sys.stdout", log),
              patch("windows_signing._signtool") as find):
            self.assertIsNone(configured_signer())
            find.assert_not_called()
            self.assertIn(b"unsigned", sink.getvalue())

    def test_incomplete_or_malformed_settings_abort_before_build(self):
        for env in ({"PRELUDE_SIGN_THUMBPRINT": THUMBPRINT}, {"PRELUDE_TIMESTAMP_URL": TIMESTAMP},
                    SIGNING | {"PRELUDE_SIGN_THUMBPRINT": "g" * 40},
                    SIGNING | {"PRELUDE_TIMESTAMP_URL": "file:///timestamp"},
                    SIGNING | {"PRELUDE_SIGN_STORE": "Root"}):
            with (self.subTest(env=env), patch.dict(os.environ, env, clear=True),
                  self.assertRaises(ValueError)):
                configured_signer()

    def test_selects_personal_store_and_verifies_timestamp_and_signer(self):
        for settings, option in (({}, []), ({"PRELUDE_SIGN_STORE": "LocalMachine"}, ["/sm"])):
            with (self.subTest(settings=settings), patch.dict(os.environ, SIGNING | settings, clear=True),
                  patch("windows_signing._signtool", return_value=TOOL),
                  patch("windows_signing.subprocess.run") as run):
                target = Path("应用 目录/PromiliaPrelude.exe")
                configured_signer().sign(target)
                self.assertEqual(run.call_args_list, [
                    call([str(TOOL), "sign", "/s", "My", *option, "/sha1", THUMBPRINT,
                          "/fd", "SHA256", "/tr", TIMESTAMP, "/td", "SHA256", str(target)], check=True),
                    call([str(TOOL), "verify", "/pa", "/all", "/tw", "/sha1", THUMBPRINT, str(target)],
                         check=True),
                ])

    def test_requires_sdk_and_uses_newest_x64_tool(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SIGNING | {"ProgramFiles(x86)": tmp}):
            with self.assertRaises(FileNotFoundError):
                configured_signer()
            sdk = Path(tmp) / "Windows Kits/10/bin"
            for folder in ("10.0.100.0/x86", "10.0.9.0/x64", "10.0.12.0/x64"):
                (sdk / folder).mkdir(parents=True)
                (sdk / folder / "signtool.exe").touch()
            self.assertEqual(configured_signer().tool, sdk / "10.0.12.0/x64/signtool.exe")

    def test_signing_error_or_verification_warning_stops_build(self):
        for attempt, code in ((1, 1), (1, 2), (2, 1), (2, 2)):
            error = subprocess.CalledProcessError(code, "signtool")
            with (self.subTest(attempt=attempt, code=code), tempfile.TemporaryDirectory() as tmp,
                  patch.dict(os.environ, SIGNING, clear=True), patch("windows_signing._signtool", return_value=TOOL),
                  patch("windows_signing.subprocess.run", side_effect=[None] * (attempt - 1) + [error]) as run,
                  patch("build.build_core"), patch("build.build_entry")):
                work = Path(tmp)
                with self.assertRaises(subprocess.CalledProcessError):
                    build.package(work, work)
                self.assertEqual(run.call_count, attempt)
                self.assertFalse((work / "runtime.sha256").exists())
                self.assertFalse((work / build.ARCHIVE).exists())

    def test_manifest_payload_zip_and_final_checksums_use_signed_bytes(self):
        core = "runtime/PromiliaCore.exe"
        window = "runtime/_internal/window_runtime/PreludeWindow.exe"
        vendor = "runtime/_internal/game_runtime/node.exe"
        portable_name = "preview/" + build.ENTRY

        def freeze(root, work, output):
            for name in (core, window, vendor):
                path = output / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"original")

        def compile_entry(root, work, target, *, portable=False):
            if portable:
                with ZipFile(work / build.ARCHIVE) as payload:
                    self.assertEqual(set(payload.namelist()), {core, window, vendor})
                    manifest = (work / "runtime.sha256").read_text().splitlines()
                    for name in (core, window, vendor):
                        data = payload.read(name)
                        self.assertEqual(data, b"original" if name == vendor else b"original+signed")
                        self.assertIn(f"{hashlib.sha256(data).hexdigest()}  {name}", manifest)
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(b"portable" if portable else b"entry")

        def sign(path):
            path.write_bytes(path.read_bytes() + b"+signed")

        with (tempfile.TemporaryDirectory() as tmp, patch("build.configured_signer") as configured,
              patch("build.build_core", freeze), patch("build.build_entry", compile_entry)):
            configured.return_value.sign.side_effect = sign
            output = build.package(Path(tmp), Path(tmp))
            with ZipFile(output / build.ARCHIVE) as package:
                self.assertEqual(package.read(build.ENTRY), b"entry+signed")
            self.assertEqual((output / portable_name).read_bytes(), b"portable+signed")
            sums = (output / "SHA256SUMS.txt").read_text().splitlines()
            for name in (build.ARCHIVE, portable_name):
                digest = hashlib.sha256((output / name).read_bytes()).hexdigest()
                self.assertIn(f"{digest}  {name}", sums)
