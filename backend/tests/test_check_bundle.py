"""The release check finds secrets and local data in a bundle."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("check_bundle", Path(__file__).parents[2] / "packaging" / "check_bundle.py")
cb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cb)


def test_clean_bundle_passes_and_secrets_or_data_fail(tmp_path):
    b = tmp_path / "bundle"
    (b / "config").mkdir(parents=True)
    (b / "config" / "groups.yaml").write_text("groups: []")
    (b / "lib.bin").write_bytes(b"\x00binary -----BEGIN PRIVATE KEY----- parser\x00")
    assert cb.check(b, {}) == []
    env = tmp_path / ".env"
    env.write_text("SAP_HOST=sap.example.org\nSAP_CLIENT=101\n# SAP_USER=old\n")
    (b / "lib.bin").write_bytes(b"\x00sap.example.org\x00")
    (b / "data").mkdir()
    (b / "data" / "studentflow.duckdb").write_bytes(b"")
    (b / ".env").write_text("x")
    got = cb.check(b, cb.env_values(env))
    assert got == [".env: file must not be shipped", "data/studentflow.duckdb: file must not be shipped",
                   "lib.bin: contains the value of SAP_HOST from the env file"]
