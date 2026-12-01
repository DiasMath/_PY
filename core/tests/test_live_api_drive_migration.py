"""A project switch must preserve encrypted Drive bytes without overwriting data."""

import unittest
from unittest.mock import patch

from scripts.migrate_drive_appdata import migrate


class FakeDrive:
    def __init__(self, files=None):
        self.files = dict(files or {})

    def _files(self):
        return [{"name": name, "id": name} for name in self.files]

    def _request(self, _method, url, **_kwargs):
        class Response:
            def __init__(self, content):
                self.content = content

        return Response(self.files[url.rsplit("/", 1)[-1]])


class DriveMigrationTests(unittest.TestCase):
    def test_dry_run_and_verified_copy_leave_source_intact(self):
        source = FakeDrive({"datamat-live-source-a": b"encrypted-source",
                            "datamat-live-snapshot-b": b"encrypted-snapshot",
                            "unrelated-file": b"leave-alone"})
        target = FakeDrive()
        self.assertEqual((2, 2), migrate(source, target, apply=False))
        self.assertEqual({}, target.files)

        def copy(destination, name, data):
            destination.files[name] = data

        with patch("scripts.migrate_drive_appdata.upload_ciphertext", side_effect=copy):
            self.assertEqual((2, 2), migrate(source, target, apply=True))
        self.assertEqual(b"encrypted-source", target.files["datamat-live-source-a"])
        self.assertEqual(b"encrypted-snapshot", target.files["datamat-live-snapshot-b"])
        self.assertNotIn("unrelated-file", target.files)
        self.assertEqual(b"encrypted-source", source.files["datamat-live-source-a"])
        self.assertEqual((2, 0), migrate(source, target, apply=False))

    def test_different_existing_artifact_is_not_overwritten(self):
        source = FakeDrive({"datamat-live-source-a": b"source"})
        target = FakeDrive({"datamat-live-source-a": b"other"})
        with self.assertRaisesRegex(ValueError, "arquivo diferente"):
            migrate(source, target, apply=True)
        self.assertEqual(b"other", target.files["datamat-live-source-a"])


if __name__ == "__main__":
    unittest.main()
