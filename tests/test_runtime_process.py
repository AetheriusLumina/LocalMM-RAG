"""Owned runtime adapter fails closed when Linux exit cannot be proven."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.cancellation import CancelRegistry, RequestCancelled, cancellation_scope


class RuntimeProcessTests(unittest.TestCase):
    def execute(self, mode):
        from localmm_rag.runtime_process import run_owned_wsl, RuntimeExitUnconfirmed
        registry = CancelRegistry()
        control = {'request_id': '1'*32, 'cancel_token': '2'*64}; token = registry.start(control)
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory); (job/'prompt.txt').write_text('input')
            if mode != 'missing':
                (job/'runtime_exit.json').write_text(json.dumps({'group_exit_confirmed': True,
                    'remaining_live_pids': [], 'reason': 'cancelled' if mode=='cancel' else 'completed', 'returncode': 0}))
            if mode == 'cancel': registry.cancel(control)
            process = Mock(); process.poll.return_value = 0
            if mode=='interrupt':process.poll.side_effect=[KeyboardInterrupt(),0]
            if mode=='pollfailed':process.poll.side_effect=OSError('lost wrapper observation')
            if mode=='waitinterrupt':process.wait.side_effect=KeyboardInterrupt()
            command = ['wsl.exe', '-d', 'archlinux', '--cd', '/mnt/d/job', '--', '/usr/bin/true']
            with patch('localmm_rag.runtime_process.subprocess.Popen', return_value=process), \
                 patch('localmm_rag.runtime_process.linux_path', return_value='/mnt/d/job'), cancellation_scope(token):
                if mode in ('missing','pollfailed','waitinterrupt'):
                    with self.assertRaises(RuntimeExitUnconfirmed): run_owned_wsl(command, job, None, None, 10)
                    self.assertTrue(token.runtime_exit_uncertain)
                elif mode=='cancel':
                    with self.assertRaises(RequestCancelled): run_owned_wsl(command, job, None, None, 10)
                    self.assertTrue((job/'cancel.requested').exists())
                    self.assertTrue(token.audits[-1]['receipt']['group_exit_confirmed'])
                elif mode=='interrupt':
                    with self.assertRaises(KeyboardInterrupt):run_owned_wsl(command, job, None, None, 10)
                    self.assertTrue((job/'cancel.requested').exists())
                    self.assertTrue(token.audits[-1]['receipt']['group_exit_confirmed'])
                else:
                    result = run_owned_wsl(command, job, None, None, 10)
                    self.assertEqual(result.returncode, 0)
                    self.assertNotIn(control['cancel_token'], json.dumps(token.audits))
                process.kill.assert_not_called(); process.terminate.assert_not_called()

    def test_only_an_unclaimed_launch_can_fail_without_quarantine(self):
        from localmm_rag.runtime_process import run_owned_wsl, RuntimeExitUnconfirmed
        for mode in ('never_started','taken','malformed','unexpected_success'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as directory:
                token=CancelRegistry().start(dict(request_id='3'*32,cancel_token='4'*64))
                job=Path(directory)
                def start(args,**kwargs):
                    self.assertIn('--claim-launch',args)
                    self.assertTrue((job/'runtime.pending').is_file())
                    if mode=='taken':(job/'runtime.pending').rename(job/'runtime.claimed')
                    if mode=='malformed':(job/'runtime_exit.json').write_text('{}')
                    code=0 if mode=='unexpected_success' else 1
                    child=Mock(returncode=code)
                    child.poll.return_value=code
                    return child
                with patch('localmm_rag.runtime_process.subprocess.Popen',side_effect=start), \
                     patch('localmm_rag.runtime_process.linux_path',return_value='/mnt/d/job'), cancellation_scope(token):
                    args=(['wsl.exe','-d','archlinux','--','/usr/bin/true'],job,None,None,3)
                    if mode=='never_started':
                        result=run_owned_wsl(*args)
                        self.assertNotEqual(result.returncode,0)
                        self.assertFalse(token.runtime_exit_uncertain)
                        self.assertTrue((job/'runtime.revoked').exists())
                        self.assertFalse((job/'runtime.pending').exists())
                        self.assertEqual(token.audits[-1]['stage'],'wsl_launch_revoked')
                    else:
                        with self.assertRaises(RuntimeExitUnconfirmed):run_owned_wsl(*args)
                        self.assertTrue(token.runtime_exit_uncertain)

    def test_missing_exit_receipt_requires_quarantine(self): self.execute('missing')
    def test_cancel_is_raised_only_after_exit_receipt(self): self.execute('cancel')
    def test_normal_exit_keeps_return_code(self): self.execute('complete')

    def test_parent_interruption_waits_for_linux_cleanup(self): self.execute('interrupt')

    def test_repeated_poll_failure_cannot_release_ownership(self):self.execute('pollfailed')

    def test_interrupted_wait_cannot_release_ownership(self):self.execute('waitinterrupt')


if __name__ == '__main__': unittest.main()
