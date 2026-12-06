from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from gog_import import InstallerBusy, InstallerImport, InstallerStore, installer_parts


def parts(*names):
    return [{'name': name, 'size': 4} for name in names]


class GogImportTests(unittest.TestCase):
    @patch('gog_import.shutil.which', return_value='innoextract')
    def test_ready_installer_can_reopen_in_another_tab(self, _helper):
        with TemporaryDirectory() as root:
            store = InstallerStore(root)
            try:
                selection = parts('setup_game.exe', 'setup_game-1.bin')
                first = store.start(selection)['id']
                with store.access(first) as session:
                    model = session.output / 'fixture.obj'
                    model.write_text('o shape', encoding='utf-8')
                    session.inventory = [(model, model.stat().st_size)]
                    session.phase = 'ready'
                reopened = store.start(list(reversed(selection)))
                self.assertEqual(reopened, {'id': first, 'reused': True,
                                            'files': [{'path': 'fixture.obj', 'size': 7}]})
            finally:
                store.close_all()

    @patch('gog_import.shutil.which', return_value='innoextract')
    def test_conflict_can_replace_only_the_named_session(self, _helper):
        with TemporaryDirectory() as root:
            store = InstallerStore(root)
            try:
                selection = parts('setup_game.exe')
                first = store.start(selection)['id']
                with self.assertRaises(InstallerBusy) as caught:
                    store.start(selection, replace='0'*32)
                self.assertEqual(caught.exception.active['id'], first)
                second = store.start(selection, replace=first)['id']
                self.assertNotEqual(first, second)
                self.assertEqual(list(store.sessions), [second])
            finally:
                store.close_all()

    def test_matching_parts_are_kept_in_original_order(self):
        package = parts('setup_game-2.bin', 'setup_game.exe', 'setup_game-1.bin')
        executable, files = installer_parts(package)
        self.assertEqual(executable, 'setup_game.exe')
        self.assertEqual([name for name, _ in files], [item['name'] for item in package])

    def test_invalid_sets_fail_before_upload(self):
        cases = [
            (parts('setup_game-1.bin'), 'exactly one'),
            (parts('setup_game.exe', 'setup_other-1.bin'), 'does not match'),
            (parts('setup_game.exe', 'setup_game-1.bin', 'setup_game-3.bin'), 'missing part 2'),
            (parts('setup_game.exe', 'setup_game-1a.bin', 'setup_game-1c.bin'), 'missing slice'),
            (parts('setup_game.exe', '../setup_game-1.bin'), 'Invalid installer filename'),
        ]
        for package, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                installer_parts(package)

    def test_upload_can_recover_from_incomplete_part(self):
        with TemporaryDirectory() as root:
            session = InstallerImport(Path(root), 'innoextract', *installer_parts(parts('setup_game.exe')))
            try:
                with self.assertRaisesRegex(ValueError, 'Upload stopped'):
                    session.upload(0, 4, BytesIO(b'123'))
                self.assertFalse((session.source / session.executable).exists())
                session.upload(0, 4, BytesIO(b'1234'))
                self.assertEqual((session.source / session.executable).read_bytes(), b'1234')
            finally:
                session.temp.cleanup()
