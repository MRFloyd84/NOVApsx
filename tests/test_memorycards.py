# SPDX-License-Identifier: GPL-3.0-only
import hashlib
import tempfile
import unittest
from pathlib import Path

from novapsx.memorycards import CARD_SIZE, MemoryCardError, parse_memory_card, read_memory_card


def checked(frame):
    frame[-1] = 0
    for value in frame[:-1]:
        frame[-1] ^= value
    return frame


def blank_card():
    data = bytearray(CARD_SIZE)
    data[:2] = b'MC'
    data[:128] = checked(data[:128])
    for number in range(1, 16):
        frame = bytearray(128)
        frame[0] = 0xA0
        frame[8:10] = b'\xff\xff'
        data[number*128:(number+1)*128] = checked(frame)
    return data


def add_save(data, chain=(1,), title='NOVA TEST', frames=1):
    for index, number in enumerate(chain):
        frame = bytearray(128)
        frame[0] = 0x51 if index == 0 else 0x53 if index == len(chain)-1 else 0x52
        if index == 0:
            frame[4:8] = (8192 * len(chain)).to_bytes(4, 'little')
            frame[10:27] = b'BESLES-00000TEST\0'
        link = chain[index+1]-1 if index+1 < len(chain) else 0xFFFF
        frame[8:10] = link.to_bytes(2, 'little')
        data[number*128:(number+1)*128] = checked(frame)
    start = chain[0]*8192
    data[start:start+2] = b'SC'
    data[start+2] = 0x10+frames
    encoded = title.encode('shift_jis')
    data[start+4:start+4+len(encoded)] = encoded
    data[start+98:start+100] = (0x1F).to_bytes(2, 'little')  # red
    data[start+100:start+102] = (0x3E0).to_bytes(2, 'little')  # green
    data[start+102:start+104] = (0x8000).to_bytes(2, 'little')  # opaque black
    for index in range(frames):
        data[start+128*(index+1):start+128*(index+2)] = bytes([0x21+index])*128
    return data


class MemoryCardTests(unittest.TestCase):
    def test_empty_card_has_fifteen_free_blocks(self):
        card = parse_memory_card(blank_card())
        self.assertEqual((card.used, card.free, len(card.blocks)), (0, 15, 15))
        self.assertEqual(card.issues, ())

    def test_real_directory_title_and_icon_are_decoded(self):
        card = parse_memory_card(add_save(blank_card()))
        block = card.blocks[0]
        self.assertEqual((block.title, block.owner, block.chain), ('NOVA TEST', 1, (1,)))
        self.assertEqual(len(block.icons[0]), 16*16*4)
        self.assertEqual(block.icons[0][:8], bytes((255, 0, 0, 255, 0, 255, 0, 255)))
        self.assertEqual((card.used, card.free), (1, 14))
        self.assertEqual(card.issues, ())

    def test_non_contiguous_three_block_save_shares_one_icon(self):
        card = parse_memory_card(add_save(blank_card(), (1, 7, 15)))
        self.assertEqual(card.used, 3)
        self.assertEqual(card.blocks[6].owner, 1)
        self.assertEqual(card.blocks[14].chain, (1, 7, 15))
        self.assertEqual(card.blocks[0].icons, card.blocks[14].icons)
        self.assertEqual(card.issues, ())

    def test_japanese_and_fullwidth_titles(self):
        card = parse_memory_card(add_save(blank_card(), title='テスト ＡＢＣ１２'))
        self.assertEqual(card.blocks[0].title, 'テスト ABC12')

    def test_two_and_three_animated_frames(self):
        for count in (2, 3):
            with self.subTest(count=count):
                block = parse_memory_card(add_save(blank_card(), frames=count)).blocks[0]
                self.assertEqual(len(block.icons), count)
                self.assertNotEqual(block.icons[0], block.icons[1])

    def test_transparent_and_opaque_black_palette_entries(self):
        data = add_save(blank_card())
        data[8192+128] = 0x30
        icon = parse_memory_card(data).blocks[0].icons[0]
        self.assertEqual(icon[:8], bytes((0, 0, 0, 0, 0, 0, 0, 255)))

    def test_truncated_overlong_and_non_card_are_rejected(self):
        for data in (b'MC', blank_card()+b'\0', b'\0'*CARD_SIZE):
            with self.subTest(size=len(data)), self.assertRaises(MemoryCardError):
                parse_memory_card(data)

    def test_header_checksum_is_reported(self):
        data = blank_card(); data[3] = 1
        self.assertTrue(parse_memory_card(data).issues)

    def test_bad_directory_checksum_is_never_counted_as_free(self):
        data = blank_card(); data[128+20] ^= 1
        card = parse_memory_card(data)
        self.assertEqual(card.blocks[0].state, 'unknown')
        self.assertEqual(card.free, 14)

    def test_cycles_out_of_range_and_wrong_size_do_not_hang(self):
        for link, size in ((0, 8192), (15, 8192), (0xFFFF, 16384)):
            data = add_save(blank_card())
            frame = data[128:256]
            frame[8:10] = link.to_bytes(2, 'little')
            frame[4:8] = size.to_bytes(4, 'little')
            data[128:256] = checked(frame)
            card = parse_memory_card(data)
            self.assertTrue(card.issues)
            self.assertIsNone(card.blocks[0].owner)
            self.assertEqual(card.used, 1)

    def test_deleted_blocks_are_free_without_showing_old_icon(self):
        data = add_save(blank_card())
        frame = data[128:256]; frame[0] = 0xA1
        data[128:256] = checked(frame)
        card = parse_memory_card(data)
        self.assertEqual(card.free, 15)
        self.assertEqual(card.blocks[0].icons, ())

    def test_missing_icon_header_keeps_allocated_block_visible(self):
        data = add_save(blank_card()); data[8192:8194] = b'XX'
        card = parse_memory_card(data)
        self.assertEqual(card.used, 1)
        self.assertEqual(card.blocks[0].icons, ())
        self.assertTrue(card.issues)

    def test_read_only_inspection_preserves_card_bytes(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw)/'Test.srm'
            path.write_bytes(add_save(blank_card()))
            before = hashlib.sha256(path.read_bytes()).digest()
            path.chmod(0o444)
            read_memory_card(path)
            self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), before)
            self.assertEqual(list(Path(raw).iterdir()), [path])

    def test_missing_card_reports_error(self):
        with self.assertRaises(MemoryCardError):
            read_memory_card(Path('/missing/novapsx/card.mcd'))
