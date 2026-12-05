import argparse
import io
import json
import sys
import tarfile
import tempfile
import unittest
from datetime import datetime, time
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import advent_doors


class AdventDisplayTests(unittest.TestCase):
    def test_dashboard_addresses_are_reserved_and_have_separate_receipts(self):
        extra, door = "0000000000000001", "0000000000000002"
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            archive = folder / "pictures.tar.gz"
            encoded = io.BytesIO()
            Image.new("RGB", (296, 128), "white").save(encoded, "PNG")
            png = encoded.getvalue()
            with tarfile.open(archive, "w:gz") as images:
                for day in range(1, 25):
                    for phase in ("open", "closed"):
                        member = tarfile.TarInfo(f"12-{day:02d}_{phase}.png")
                        member.size = len(png)
                        images.addfile(member, io.BytesIO(png))
            args = argparse.Namespace(
                archive=archive, port="test-port", timezone="Europe/Copenhagen",
                map=folder / "door-map.json", state=folder / "door-deliveries.json",
                extras=folder / "extra-displays.json", extra_state=folder / "extra-deliveries.json",
                max_in_flight=6, rf_log=None, open_at=time(8),
            )
            args.extras.write_text(json.dumps({extra: {"kind": "acme-skates"}}))
            stream = Mock(outcomes={})
            client = Mock()
            client.hello.return_value = {"radioOnline": True, "subGhzChannel": 104}
            client.list_tags.side_effect = lambda: [
                {"mac": mac, "channel": 104, "width": 296, "height": 128, "pending": 0}
                for mac in (extra, door)
            ]
            client.upload_jpeg.side_effect = lambda mac, *args, **kwargs: stream.outcomes.update({mac: "XFC"})
            with patch.object(advent_doors, "open_serial"), patch.object(advent_doors, "CalendarSerial", return_value=stream), \
                 patch.object(advent_doors, "Client", return_value=client), patch.object(advent_doors, "datetime") as clock, \
                 patch.object(advent_doors, "wait_for_rf_queue", return_value=True), \
                 patch.object(advent_doors.time, "sleep", side_effect=[None, StopIteration]):
                clock.now.return_value = datetime(2026, 12, 5, 12)
                with self.assertRaises(StopIteration):
                    advent_doors.run(args)

            self.assertEqual(advent_doors.load_json(args.map), {"1": door})
            self.assertEqual(advent_doors.load_json(args.state), {door: "2026-12-01_open"})
            self.assertEqual(set(advent_doors.load_json(args.extra_state)), {extra})
            self.assertEqual(client.upload_jpeg.call_count, 2)

    def test_outage_counter_frame_changes_at_the_next_local_date(self):
        config = ("internet", datetime(2026, 12, 4).date())
        first = advent_doors.extra_frame(datetime(2026, 12, 5, 8), config)
        later = advent_doors.extra_frame(datetime(2026, 12, 5, 20), config)
        tomorrow = advent_doors.extra_frame(datetime(2026, 12, 6, 8), config)
        self.assertEqual(first, later)
        self.assertNotEqual(first[0], tomorrow[0])
        with Image.open(io.BytesIO(tomorrow[1])) as image:
            self.assertEqual(image.size, (296, 128))
