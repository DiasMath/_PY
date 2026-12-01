"""Migration must minimize OAuth data and re-encrypt API keys for production."""

import json
import tempfile
import unittest
from pathlib import Path

from dotenv import dotenv_values

from scripts.migrate_local_live_sources import (
    SOURCE_IDS, credential_cipher, equivalent, local_source, migrate,
    minimal_bling_config, minimal_tokens, planned_artifacts,
)


class MemoryDrive:
    def __init__(self):
        self.data = {}

    def _files(self):
        return [{"name": "datamat-live-" + name} for name in self.data]

    def read(self, name):
        return self.data.get(name)

    def write(self, name, data):
        self.data[name] = data


class LocalSourceMigrationTests(unittest.TestCase):
    def test_bling_config_excludes_unrelated_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / ".env"
            config.write_text(
                'API_BASE_URL="https://api.bling.com.br/Api/v3/"\n'
                'OAUTH_CLIENT_ID="example_id"\nOAUTH_CLIENT_SECRET="example_secret"\n'
                'OAUTH_TOKEN_URL="https://www.bling.com.br/Api/v3/oauth/token"\n'
                'OAUTH_REDIRECT_URI="http://127.0.0.1:8910/callback"\n'
                'DB_PASSWORD="must-not-migrate"\n', encoding="utf-8")
            data, client_id = minimal_bling_config(config, "LOJAJUNTOS", "https://api.bling.com.br/Api/v3")
            migrated = Path(tmp) / "migrated.env"
            migrated.write_bytes(data)
            self.assertEqual(client_id, "example_id")
            self.assertEqual(len(dotenv_values(migrated)), 5)
            self.assertNotIn(b"DB_PASSWORD", data)
            self.assertEqual(dotenv_values(migrated)["API_BASE_URL"], "https://api.bling.com.br/Api/v3/")

    def test_brawl_key_is_reencrypted_and_rerun_is_idempotent(self):
        local_key, prod_key = "local" * 8, "production" * 4
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / ("a" * 64)
            folder.mkdir()
            source = {"id": SOURCE_IDS["brawl"], "spec": {},
                      "auth": {"kind": "api_key", "key_ciphertext":
                               credential_cipher(local_key).encrypt(b"test-key").decode()}}
            (folder / (SOURCE_IDS["brawl"] + ".json")).write_text(json.dumps(source), encoding="utf-8")
            first, _ = planned_artifacts(folder, local_key, prod_key, Path(tmp), Path(tmp), {"brawl"})
            name, data = next(iter(first.items()))
            transformed = json.loads(data)
            self.assertEqual(credential_cipher(prod_key).decrypt(
                transformed["auth"]["key_ciphertext"].encode()), b"test-key")
            self.assertNotEqual(transformed["auth"]["key_ciphertext"], source["auth"]["key_ciphertext"])
            drive = MemoryDrive()
            self.assertEqual(migrate(drive, first, apply=True, production_secret=prod_key), (1, 1))
            second, _ = planned_artifacts(folder, local_key, prod_key, Path(tmp), Path(tmp), {"brawl"})
            self.assertTrue(equivalent(data, second[name], name, prod_key))
            self.assertEqual(migrate(drive, second, apply=True, production_secret=prod_key), (1, 0))

    def test_existing_different_artifact_is_not_overwritten(self):
        drive = MemoryDrive()
        drive.data["tenant-one-config"] = b"original"
        with self.assertRaisesRegex(ValueError, "diferente"):
            migrate(drive, {"tenant-one-config": b"other"}, apply=True,
                    production_secret="production" * 4)
        self.assertEqual(drive.data["tenant-one-config"], b"original")


if __name__ == "__main__":
    unittest.main()
