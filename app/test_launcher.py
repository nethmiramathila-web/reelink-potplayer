"""Exercise the interpreter handoff without opening the Windows UI."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import launch


class LauncherTest(TestCase):
    @patch('launch.subprocess.Popen')
    def test_portable_windowless(self, spawn):
        with TemporaryDirectory(prefix="Reelink launch ") as folder:
            exe = Path(folder) / "python.exe"
            gui = exe.with_name("pythonw.exe")
            gui.touch()
            self.assertEqual(launch.run(exe, ["--quiet"]), 0)
            args = spawn.call_args.args[0]
            self.assertEqual(args[0], str(gui))
            self.assertEqual(args[1], "-I")
            self.assertEqual(Path(args[2]), Path(launch.__file__).with_name('app.py'))
            self.assertEqual(args[3:], ["--quiet"])

    @patch('launch.subprocess.Popen')
    def test_no_pythonw(self, spawn):
        with TemporaryDirectory() as folder:
            exe = Path(folder)/'python.exe'
            self.assertEqual(launch.run(exe, []), 0)
            args = spawn.call_args.args[0]
            self.assertEqual(args[0], str(exe))
            self.assertEqual(len(args), 3)

    @patch('launch.subprocess.Popen')
    @patch('launch.sys.version_info',(3,9,1))
    def test_obsolete(self, spawn):
        self.assertEqual(launch.run("python.exe",[]), 1)
        spawn.assert_not_called()

    @patch('launch.subprocess.Popen',side_effect=OSError("unavailable"))
    @patch('builtins.print')
    def test_fallback(self, output, spawn):
        self.assertEqual(launch.run('python.exe', []), 1)
        output.assert_called_once()
