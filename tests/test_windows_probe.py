import contextlib
import io
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import fte4800_windows_probe as probe


ROOT = Path(__file__).resolve().parents[1]


class WindowsProbeTests(unittest.TestCase):
    def test_raw_ioctl_layout_and_split_read(self):
        response = bytes(range(32))

        def fake_ioctl(fd, command, buf, mutate):
            self.assertEqual((fd, command, mutate), (7, 0x80A0, True))
            self.assertEqual(len(buf), 32912)
            self.assertEqual(struct.unpack_from("=IIII", buf), (2, 0xFFFFFFFF, 0, 0))
            self.assertEqual(struct.unpack_from("=IHBB", buf, 16), (7, 0, 0, 2))
            self.assertEqual(struct.unpack_from("=IHBB", buf, 24), (32, 0, 0, 1))
            self.assertEqual(buf[144:151], bytes.fromhex("91 80 00 20 00 00 00"))
            self.assertEqual(buf[151:183], bytes(32))
            buf[16528 + 7:16528 + 39] = response
            return 0

        with patch.object(probe.fcntl, "ioctl", side_effect=fake_ioctl):
            self.assertEqual(probe.read_info(7, False, 0), response)

    def test_full_duplex_read_skips_header_response(self):
        response = bytes(range(32))

        def fake_ioctl(fd, command, buf, mutate):
            self.assertEqual(struct.unpack_from("=IIII", buf), (1, 0xFFFFFFFF, 500000, 0))
            self.assertEqual(struct.unpack_from("=IHBB", buf, 16), (39, 0, 0, 0))
            self.assertEqual(buf[144:183],
                             bytes.fromhex("91 80 00 20 00 00 00") + bytes(32))
            buf[16528:16528 + 39] = b"\xff" * 7 + response
            return 0

        with patch.object(probe.fcntl, "ioctl", side_effect=fake_ioctl):
            self.assertEqual(probe.read_info(7, True, 500000), response)

    def test_wake_precedes_info_after_reset(self):
        events = []
        info = bytearray(32)
        info[19:21] = b"\x93\x68"
        with (
            patch.object(probe, "reset_sensor", side_effect=lambda fd: events.append(("reset", fd))),
            patch.object(probe, "raw_transfer",
                         side_effect=lambda fd, steps, speed: events.append(("raw", steps)) or bytes(4)),
            patch.object(probe.time, "sleep", side_effect=lambda delay: events.append(("sleep", delay))),
            patch.object(probe, "read_info", side_effect=lambda *args: events.append(("read", args)) or bytes(info)),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(probe.probe_profile(7, True, True, 0))
        self.assertEqual(events, [
            ("reset", 7),
            ("raw", [(bytes.fromhex("ff 00 00 00"), 0)]),
            ("sleep", 0.005),
            ("read", (7, True, 0)),
        ])

    def test_zero_and_ff_responses_are_not_identities(self):
        for data in (bytes(32), b"\xff" * 32):
            with (
                patch.object(probe, "reset_sensor"),
                patch.object(probe, "read_info", return_value=data) as read,
                patch.object(probe.time, "sleep"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertFalse(probe.probe_profile(7, False, False, 0))
                self.assertEqual(read.call_count, 6)

    def test_invalid_raw_messages_are_rejected_before_ioctl(self):
        for steps in ([], [(b"", 0)], [(b"x", 3)], [(b"x" * 16385, 0)]):
            with self.subTest(steps=steps[:1]), patch.object(probe.fcntl, "ioctl") as ioctl:
                with self.assertRaises(ValueError):
                    probe.raw_transfer(7, steps)
                ioctl.assert_not_called()

    def test_kernel_options_are_opt_in_and_keep_existing_path(self):
        source = (ROOT / "focal_spi.c").read_text()
        for option in ("windows_wake", "full_duplex"):
            self.assertIn(f"static bool {option};", source)
            self.assertIn(f"module_param({option}, bool, 0644)", source)
            self.assertIn(f"if (READ_ONCE({option}))", source)
        self.assertIn("spi_write_then_read", source)
        self.assertIn("spi_sync_transfer(data->spi, &xfer, 1)", source)
        self.assertIn("memmove(data->rd_buf, data->rd_buf + tx_len, rx_len)", source)


if __name__ == "__main__":
    unittest.main()
