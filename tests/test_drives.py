# SPDX-License-Identifier: GPL-3.0-only
import unittest
from unittest.mock import Mock, patch

from novapsx.drives import Drive, mount_drive, parse_lsblk


class ParseLsblkTests(unittest.TestCase):
    def test_usb_partition_is_selected_and_inherits_transport(self):
        payload = {
            "blockdevices": [
                {
                    "name": "sda",
                    "path": "/dev/sda",
                    "type": "disk",
                    "tran": "usb",
                    "children": [
                        {
                            "name": "sda1",
                            "path": "/dev/sda1",
                            "type": "part",
                            "fstype": "exfat",
                            "label": "PS1_GAMES",
                            "uuid": "A1-B2",
                            "size": "1000000",
                            "mountpoints": ["/media/test-user/PS1_GAMES"],
                            "rm": 0,
                            "ro": 0,
                            "hotplug": 1,
                        }
                    ],
                }
            ]
        }
        drives = parse_lsblk(payload, ["PS1_GAMES"])
        self.assertEqual(len(drives), 1)
        self.assertEqual(drives[0].device, "/dev/sda1")
        self.assertEqual(drives[0].transport, "usb")
        self.assertEqual(drives[0].mountpoint, "/media/test-user/PS1_GAMES")

    def test_root_partition_is_never_selected(self):
        payload = {
            "blockdevices": [
                {
                    "path": "/dev/mmcblk0p2",
                    "type": "part",
                    "fstype": "ext4",
                    "label": "PS1_GAMES",
                    "mountpoints": ["/"],
                    "rm": 0,
                    "ro": 0,
                    "hotplug": 0,
                }
            ]
        }
        self.assertEqual(parse_lsblk(payload, ["PS1_GAMES"]), [])

    def test_automatic_mount_is_read_write_by_default(self):
        drive = Drive(
            device="/dev/sda1",
            label="PS1_GAMES",
            uuid="A1-B2",
            fstype="ext4",
            size="1000",
            mountpoint=None,
            transport="usb",
            removable=False,
            hotplug=True,
            read_only=False,
        )
        completed = Mock(stdout="Mounted /dev/sda1 at /media/novapsx/PS1_GAMES.\n")
        with patch("novapsx.drives.subprocess.run", return_value=completed) as run:
            mountpoint = mount_drive(drive)

        self.assertEqual(mountpoint, "/media/novapsx/PS1_GAMES")
        self.assertNotIn("--options", run.call_args.args[0])

    def test_internal_unlabelled_partition_is_ignored(self):
        payload = {
            "blockdevices": [
                {
                    "path": "/dev/nvme0n1p3",
                    "type": "part",
                    "fstype": "ext4",
                    "label": "DATA",
                    "mountpoints": [None],
                    "tran": "nvme",
                    "rm": 0,
                    "ro": 0,
                    "hotplug": 0,
                }
            ]
        }
        self.assertEqual(parse_lsblk(payload, ["PS1_GAMES"]), [])


if __name__ == "__main__":
    unittest.main()
