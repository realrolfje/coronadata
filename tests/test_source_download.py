import io
from email.message import Message
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from pipeline.download import fetch_json_source
from pipeline.infectieradar_ari import parse
from pipeline import stages


FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "infectieradar-ari.json"


class FakeResponse(io.BytesIO):
    def __init__(self, content, content_type="application/json", status=200):
        super().__init__(content)
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class SourceDownloadTest(unittest.TestCase):
    def test_update_replays_unchanged_cache_when_daily_observation_is_missing(self):
        source_id = "rivm_infectieradar_ari"
        records = json.loads(FIXTURE.read_bytes())
        records.append(dict(records[-1], Date_of_statistics="2026-10-28", Perc_ARI_symptoms=None))
        content = json.dumps(records).encode()
        daily = {"2026-10-27": {"rivm_infectieradar_ari_perc": None}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ari.json"
            target.write_bytes(content)
            baseline = root / "daily-stats.json"
            baseline.write_text(json.dumps(daily))
            os.utime(target, (1, 1))
            with patch("urllib.request.urlopen", return_value=FakeResponse(content)):
                download = self._fetch(target, root / "raw")
            self.assertFalse(download.changed)
            self.assertEqual("2026-10-28", download.parser_result.newest_observation)
            with (
                patch.object(stages, "DAILY_STATS", baseline),
                patch.object(stages, "metenisweten", daily),
                patch.object(stages, "download_stage", return_value=[download]),
                patch.object(stages, "transform_preserved_stage", return_value=[]),
                patch.object(stages, "calculation_stage", return_value=[]),
                patch.object(stages, "storage_stage") as persist,
                patch("modules.metenisweten.metenisweten", daily),
            ):
                first = stages.run_update_pipeline()
                second = stages.run_update_pipeline()
            self.assertEqual({source_id: True}, first.active_transforms)
            self.assertTrue(first.persisted)
            self.assertTrue(first.changed)
            self.assertEqual(7.63, daily["2026-10-27"]["rivm_infectieradar_ari_perc"])
            self.assertEqual({source_id: False}, second.active_transforms)
            self.assertFalse(second.persisted)
            persist.assert_called_once_with()

    def test_valid_download_is_atomic_snapshotted_and_idempotent(self):
        content = FIXTURE.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "cache" / "ari.json"
            snapshots = root / "raw"

            with patch(
                "pipeline.download.urllib.request.urlopen",
                side_effect=lambda *_args, **_kwargs: FakeResponse(content),
            ):
                first = self._fetch(target, snapshots)
                second = self._fetch(target, snapshots)

            self.assertTrue(first.changed)
            self.assertFalse(second.changed)
            self.assertEqual(content, target.read_bytes())
            self.assertEqual(first.snapshot, second.snapshot)
            self.assertEqual(0o444, first.snapshot.stat().st_mode & 0o777)

    def test_wrong_content_type_does_not_replace_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ari.json"
            target.write_text("preserved")
            with patch(
                "pipeline.download.urllib.request.urlopen",
                return_value=FakeResponse(b"<html>error</html>", "text/html"),
            ):
                with self.assertRaisesRegex(ValueError, "expected JSON content type"):
                    self._fetch(target, root / "raw")
            self.assertEqual("preserved", target.read_text())

    @staticmethod
    def _fetch(target, snapshots):
        return fetch_json_source(
            source_id="rivm_infectieradar_ari",
            url="https://example.invalid/ari.json",
            target=target,
            snapshot_root=snapshots,
            parser=parse,
            minimum_bytes=10,
        )


if __name__ == "__main__":
    unittest.main()
