"""The extraction's disk check (scripts/build_ipa_from_nsp.py extract, and the Android script's --no-keep-extracted).

A version is extracted as an image the size of the game (RomFS.img: Sonic Frontiers' update, 26 GB), written into extract/<version>.partial, and an extraction that stops half
way leaves that behind in full: a drive with less room than the game fails minutes into writing, and .NET's IOException names no drive ("There is not enough space on the
disk. : 'C:\\...\\RomFS.img.part'", a build of Sonic Frontiers that ended after 426 s). So the room is checked before the first byte is written, from the last extraction's own
size or the NSPs' sizes, and a copy cut short is deleted so the next try needs no more room than the first.
"""
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'scripts'))
import build_ipa_from_nsp as bi   # noqa: E401

spec = importlib.util.spec_from_file_location('build_android_from_nsp', REPO / 'scripts/build_android_from_nsp.py')
android = importlib.util.module_from_spec(spec)
spec.loader.exec_module(android)


class Prog:   # the console's progress, silenced: extract() moves stages on and says what it does
    def __getattr__(self, name): return lambda *a, **k: None


class ExtractSpace(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='extract_space.'))
        self.build = self.root / '01004AD014BF0000_build'
        self.ex, self.logs = self.build / 'extract', self.build / 'logs'
        self.ex.mkdir(parents=True); self.logs.mkdir()
        self.base = self.root / 'base.nsp'; self.base.write_bytes(b'PFS0' + bytes(4092))
        self.g = SimpleNamespace(get=lambda k, d=None: None)
        self.prog, bi.PROG = bi.PROG, Prog()
        # the script's floor is Python 3.12: its rmtree passes onexc=, which this sandbox's 3.11 shutil does not take. The hook only smooths an entry vanishing mid-walk, which
        # these fixtures never make, so the deletion under test is the same either way
        self.rmtree = bi.rmtree
        if sys.version_info < (3, 12): bi.rmtree = lambda p: shutil.rmtree(p, ignore_errors=True) if p.is_dir() else (p.unlink() if p.exists() or p.is_symlink() else None)

    def tearDown(self):
        bi.PROG, bi.rmtree = self.prog, self.rmtree
        shutil.rmtree(self.root, ignore_errors=True)

    def extract(self, free, run=None, name='v458752'):
        with mock.patch.object(bi, 'free_space', return_value=free), mock.patch.object(bi, 'run', run or mock.Mock()):
            return bi.extract('nx', 'keys', self.ex, name, self.base, None, None, self.logs, self.g, 0x01004AD014BF0000)

    def test_the_last_extractions_size_decides_before_anything_is_written(self):
        # the log of an earlier extraction of this version has its exact size: its RomFS alone was 26 GB, and the drive has 5
        (self.logs / 'extract_v458752.log').write_text('ExeFS: 4 files 31.1 MB, 0 identical to the compare dir (cloned)\nRomFS: 3 files 26000.0 MB, 0 identical\n')
        run = mock.Mock()
        with self.assertRaisesRegex(bi.BuildError, r'not enough space on the disk to extract v458752: .*25\.4 GB.*5\.0 GB free'):
            self.extract(5 << 30, run)
        run.assert_not_called()
        self.assertFalse((self.ex / 'v458752.partial').exists())

    def test_a_full_disk_deletes_the_copy_cut_short_and_names_the_drive(self):
        def full(cmd, log, *a, **k):
            (Path(cmd[4]) / 'ExeFS').mkdir(parents=True)
            (Path(cmd[4]) / 'RomFS.img.part').write_bytes(bytes(1024))
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("ExeFS: 4 files 31.1 MB\nUnhandled exception. System.IO.IOException: There is not enough space on the disk. : "
                           "'C:\\Users\\me\\Desktop\\sf\\01004AD014BF0000_build\\extract\\v458752.partial\\RomFS.img.part'\n")
            raise bi.BuildError(f'nx_extract exit code 3762504530 (full output: {log})')
        with self.assertRaisesRegex(bi.BuildError, r'ran out of space while extracting v458752 \(\d\.\d GB free now\), which takes about \d+\.\d KB'):
            self.extract(2 << 30, full)
        self.assertFalse((self.ex / 'v458752.partial').exists(), 'the copy cut short is deleted: it is the size of the game')

    def test_another_failure_keeps_its_own_message_and_still_cleans_up(self):
        def broken(cmd, log, *a, **k):
            (Path(cmd[4]) / 'ExeFS').mkdir(parents=True)
            log.write_text('Unhandled exception. System.IndexOutOfRangeException: bad NCA\n')
            raise bi.BuildError(f'nx_extract exit code 134 (full output: {log})')
        with self.assertRaisesRegex(bi.BuildError, 'exit code 134'):
            self.extract(50 << 30, broken)
        self.assertFalse((self.ex / 'v458752.partial').exists())

    def test_room_enough_extracts_and_returns_the_folder(self):
        def ok(cmd, log, *a, **k):
            (Path(cmd[4]) / 'ExeFS').mkdir(parents=True); (Path(cmd[4]) / 'ExeFS' / 'main').write_bytes(b'NSO0')
            (Path(cmd[4]) / 'RomFS.img').write_bytes(bytes(16))
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text('ExeFS: 1 files 0.1 MB\nRomFS: 1 files 0.1 MB\n')
        self.assertEqual(self.extract(50 << 30, ok), self.ex / 'v458752')

    def test_an_unknown_free_space_never_stops_a_build(self):
        self.assertIsNone(bi.extract_too_big(26 << 30, None, self.ex, 'v1'))
        self.assertIsNone(bi.extract_too_big(0, 1, self.ex, 'v1'))
        self.assertIsNone(bi.extract_too_big(1 << 30, 2 << 30, self.ex, 'v1'))
        self.assertIn('not enough space', bi.extract_too_big(2 << 30, 1 << 30, self.ex, 'v1'))

    def test_free_space_reads_the_drive_a_folder_will_be_on(self):
        self.assertGreater(bi.free_space(self.root / 'not-made-yet' / 'deeper'), 0)


class DropExtracted(unittest.TestCase):   # --no-keep-extracted: the version's files go once the phone has them (as big as the game)
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='drop_extracted.'))
        self.ex = self.root / 'extract'; (self.ex / 'v458752' / 'ExeFS').mkdir(parents=True)
        (self.ex / 'v458752' / 'RomFS.img').write_bytes(bytes(4096))
        (self.ex / 'v0').mkdir()
        self.say, android.say = android.say, lambda msg: None   # the line it prints
        self.rmtree = bi.rmtree
        if sys.version_info < (3, 12): bi.rmtree = lambda p: shutil.rmtree(p, ignore_errors=True) if p.is_dir() else (p.unlink() if p.exists() or p.is_symlink() else None)

    def tearDown(self):
        android.say, bi.rmtree = self.say, self.rmtree
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_packed_version_goes_and_the_others_stay(self):
        self.assertEqual(android.drop_extracted(self.ex, 'v458752'), 4096 + 0 * 0)
        self.assertFalse((self.ex / 'v458752').exists())
        self.assertTrue((self.ex / 'v0').is_dir(), 'another version a profile still needs is left alone')

    def test_nothing_to_delete_is_no_error(self):
        self.assertEqual(android.drop_extracted(self.ex, 'v999'), 0)


if __name__ == '__main__':
    unittest.main()
