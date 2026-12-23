"""Windows-side ownership handshake for the project's Linux subprocess session."""
import json
from pathlib import Path
import re
import subprocess
import time

from .cancellation import checkpoint, current_cancellation, retain_completed


class RuntimeExitUnconfirmed(BaseException):
    """Do not retry inference or release a shared GPU lock after uncertain exit."""


def linux_path(path):
    text = str(Path(path).resolve()).replace('\\', '/')
    if not re.match(r'^[a-zA-Z]:/', text): raise ValueError('Expected a local Windows drive path')
    return '/mnt/' + text[0].lower() + text[2:]


def run_owned_wsl(command, job, events, errors, timeout, *, distro='archlinux'):
    """Wait for Linux's durable session-exit receipt, not merely wsl.exe exit.

    No shell interpolation, PID guessing, global kill or daemon termination.
    Cancellation/deadline markers are private to an exclusive new job directory.
    """
    token = current_cancellation()
    if token is None: raise ValueError('Owned WSL requires a controlled request')
    if command[:3] != ['wsl.exe', '-d', distro] or '--' not in command:
        raise ValueError('Expected the existing project WSL argument vector')
    split = command.index('--')
    with (job/'runtime_command.json').open('x', encoding='utf-8') as stream:
        json.dump(command[split+1:], stream, ensure_ascii=False)
    supervised = command[:split+1] + ['/usr/bin/python3', '-B', linux_path(Path(__file__).with_name('linux_supervisor.py')),
                  '--job', linux_path(job), '--timeout', str(max(.1, timeout-1)), '--claim-launch']
    # An exclusive job has a single, revocable right to start. Either the
    # supervisor moves this token before spawning, or Windows revokes it.
    pending=job/'runtime.pending'
    pending.touch(exist_ok=False)
    started = time.monotonic()

    def request_stop():
        marker = job/'cancel.requested'
        if not marker.exists(): marker.touch(exist_ok=False)

    if token.event.is_set(): request_stop()
    # The Linux watchdog expires before the Windows budget. If it stalls, keep
    # waiting with the busy lock held rather than abandoning a hidden process.
    process = subprocess.Popen(supervised, stdin=subprocess.DEVNULL, stdout=events, stderr=errors)
    token.runtime_exit_uncertain = True  # Clear only after a validated Linux receipt.
    interrupted = None
    try:
        while process.poll() is None:
            if token.event.is_set() or time.monotonic()-started >= timeout: request_stop()
            time.sleep(.025)
    except BaseException as error:
        interrupted = error
        try: request_stop()
        except OSError: pass  # Linux's own deadline remains armed.
        while True:
            try:
                if process.poll() is not None: break
                time.sleep(.025)
            except KeyboardInterrupt: continue  # Cleanup still owns the busy lock.
            except BaseException as error:
                raise RuntimeExitUnconfirmed('Lost Linux wrapper observation; backend quarantined') from error
    try:process.wait()
    except BaseException as error:
        raise RuntimeExitUnconfirmed('Linux wrapper wait interrupted; backend quarantined') from error
    try:
        receipt = json.loads((job/'runtime_exit.json').read_text(encoding='utf-8'))
        if (not isinstance(receipt, dict) or receipt.get('group_exit_confirmed') is not True
                or receipt.get('remaining_live_pids') != [] or type(receipt.get('returncode')) is not int
                or receipt.get('reason') not in ('completed', 'cancelled', 'timeout')):
            raise ValueError('Invalid session exit receipt')
    except (OSError, UnicodeError, ValueError):
        if type(process.returncode) is int and process.returncode!=0 and not (job/'runtime_exit.json').exists():
            try:
                pending.rename(job/'runtime.revoked')
            except OSError:
                pass  # A possible child still requires a positive exit receipt.
            else:
                token.runtime_exit_uncertain=False
                retain_completed({'stage':'wsl_launch_revoked','wrapper_returncode':process.returncode,
                                  'job':job.name})
                if interrupted is not None:raise interrupted
                checkpoint()
                return subprocess.CompletedProcess(command,process.returncode)
        token.runtime_exit_uncertain = True
        retain_completed({'stage': 'wsl_exit_unconfirmed', 'wrapper_returncode': process.returncode,
                          'job': job.name})
        raise RuntimeExitUnconfirmed('Linux runtime exit is unconfirmed; backend quarantined')
    token.runtime_exit_uncertain = False
    retain_completed({'stage': 'wsl_session_exit', 'receipt': receipt, 'job': job.name})
    if interrupted is not None: raise interrupted
    checkpoint()
    if receipt['reason'] == 'timeout': raise subprocess.TimeoutExpired(command, timeout)
    return subprocess.CompletedProcess(command, receipt['returncode'])
