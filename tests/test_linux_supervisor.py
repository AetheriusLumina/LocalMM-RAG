"""POSIX runtime contract; run these tests explicitly in the existing Arch WSL."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'src/localmm_rag/linux_supervisor.py'


@unittest.skipUnless(sys.platform == 'linux', 'Linux process groups require the separate WSL test command')
class LinuxSupervisorTests(unittest.TestCase):
    def test_claim_must_precede_execution_and_cannot_be_reused(self):
        for revoked in (True,False):
            with self.subTest(revoked=revoked),tempfile.TemporaryDirectory() as directory:
                job=Path(directory)
                (job/'prompt.txt').write_text('synthetic')
                args=[sys.executable,'-B','-c','import pathlib,sys; pathlib.Path(sys.argv[1]).touch()',str(job/'ran')]
                (job/'runtime_command.json').write_text(json.dumps(args))
                (job/('runtime.revoked' if revoked else 'runtime.pending')).touch()
                argv=[sys.executable,'-B',str(SCRIPT),'--job',str(job),'--timeout','3','--claim-launch']
                run=subprocess.run(argv,capture_output=True)
                if revoked:
                    self.assertNotEqual(run.returncode,0)
                    self.assertFalse((job/'ran').exists())
                else:
                    self.assertEqual(run.returncode,0,run.stderr)
                    self.assertTrue((job/'runtime.claimed').exists())
                    self.assertTrue((job/'ran').exists())
                    receipt=(job/'runtime_exit.json').read_bytes()
                    self.assertNotEqual(subprocess.run(argv,capture_output=True).returncode,0)
                    self.assertEqual((job/'runtime_exit.json').read_bytes(),receipt)

    def test_pre_cancel_never_starts_child(self):
        root = Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS', Path(__file__).resolve().parents[1]/'.test-artifacts'))
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            job=Path(directory); (job/'prompt.txt').write_text('synthetic')
            (job/'runtime_command.json').write_text(json.dumps([sys.executable, '-c',
                "import pathlib,sys; pathlib.Path(sys.argv[1],'should-not-exist').touch()", str(job)]))
            (job/'cancel.requested').touch()
            subprocess.run([sys.executable, '-B', str(SCRIPT), '--job', str(job), '--timeout', '2'], check=True)
            self.assertFalse((job/'should-not-exist').exists())
            receipt=json.loads((job/'runtime_exit.json').read_text())
            self.assertEqual(receipt['reason'], 'cancelled')
            self.assertNotIn('pgid',receipt,'pre-cancel must not even spawn a process')

    def run_job(self, script, cancel=False, timeout=3):
        # All fixtures are local to this checkout's ignored artifact directory.
        root = Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS', Path(__file__).resolve().parents[1]/'.test-artifacts'))
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            job = Path(directory); (job/'prompt.txt').write_text('synthetic prompt')
            (job/'runtime_command.json').write_text(json.dumps([sys.executable, '-c', script, str(job)]))
            with (job/'events.jsonl').open('wb') as events, (job/'stderr.log').open('wb') as errors:
                process = subprocess.Popen([sys.executable, '-B', str(SCRIPT), '--job', str(job), '--timeout', str(timeout)],
                                           stdin=subprocess.DEVNULL, stdout=events, stderr=errors)
                try:
                    if cancel:
                        until = time.monotonic()+3
                        while not (job/'child.pid').exists() and process.poll() is None and time.monotonic()<until: time.sleep(.02)
                        self.assertTrue((job/'child.pid').exists(), (job/'stderr.log').read_text())
                        (job/'cancel.requested').touch(exist_ok=False)
                    process.wait(timeout=6)
                finally:
                    if process.poll() is None:
                        (job/'cancel.requested').touch(exist_ok=True); process.wait(timeout=6)
            receipt = json.loads((job/'runtime_exit.json').read_text())
            self.assertTrue(receipt['group_exit_confirmed'])
            self.assertEqual(receipt['remaining_live_pids'], [])
            self.assertIn('already emitted', (job/'events.jsonl').read_text())
            return receipt

    def test_cancel_kills_owned_child_and_grandchild_ignoring_term(self):
        script = '''import os,signal,subprocess,sys,pathlib,time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
child=subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(30)'])
pathlib.Path(sys.argv[1],'child.pid').write_text(str(child.pid))
print('already emitted',flush=True)
time.sleep(30)
'''
        receipt = self.run_job(script, cancel=True)
        self.assertEqual(receipt['reason'], 'cancelled')
        self.assertTrue(receipt['kill_sent'])

    def test_deadline_stops_owned_session_and_preserves_events(self):
        receipt = self.run_job("import time; print('already emitted',flush=True); time.sleep(30)", timeout=.3)
        self.assertEqual(receipt['reason'], 'timeout')

    def test_normal_completion_retains_return_code_and_stdin(self):
        receipt = self.run_job("import sys; assert sys.stdin.read()=='synthetic prompt'; print('already emitted',flush=True); sys.exit(7)")
        self.assertEqual(receipt['reason'], 'completed'); self.assertEqual(receipt['returncode'], 7)

    def test_cleanup_does_not_touch_unrelated_session(self):
        unrelated = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)
        try:
            receipt = self.run_job("import time; print('already emitted',flush=True); time.sleep(30)", timeout=.2)
            self.assertNotEqual(receipt['pgid'], unrelated.pid)
            self.assertIsNone(unrelated.poll())
        finally: os.killpg(unrelated.pid, signal.SIGKILL); unrelated.wait()


if __name__ == '__main__': unittest.main()
