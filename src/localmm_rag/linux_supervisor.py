"""Standalone Linux stdlib supervisor for exactly one private Codex job.

The Windows parent must wait for runtime_exit.json, not infer Linux exit from
wsl.exe disappearing. Never imports the model environment or changes WSL setup.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time


def live_session(session):
    """Include child-created process groups, ignore already-dead zombies."""
    result = {}
    for path in Path('/proc').glob('[0-9]*/stat'):
        try:
            fields = path.read_text().rsplit(')', 1)[1].split()
            if int(fields[3]) == session and fields[0] not in ('Z', 'X'):
                result[int(path.parent.name)] = int(fields[2])
        except (OSError, ValueError, IndexError): continue  # Process exited during the scan.
    return result


def stop_session(session, sig):
    groups = set(live_session(session).values())
    if os.getpgrp() in groups: raise RuntimeError('Refusing supervisor process group')
    for group in groups:
        try: os.killpg(group, sig)
        except ProcessLookupError: pass


def supervise(job, timeout):
    command = json.loads((job/'runtime_command.json').read_text(encoding='utf-8'))
    if not isinstance(command, list) or not command or any(not isinstance(v, str) for v in command):
        raise ValueError('Expected an explicit argument vector')
    receipt = {'reason': 'failed', 'group_exit_confirmed': False, 'remaining_live_pids': [],
               'term_sent': False, 'kill_sent': False, 'returncode': None}
    child = None; interrupted = []
    signal.signal(signal.SIGTERM, lambda *_: interrupted.append(True))
    signal.signal(signal.SIGINT, lambda *_: interrupted.append(True))
    started = time.monotonic()
    try:
        if (job/'cancel.requested').exists():
            receipt.update(reason='cancelled', returncode=0)
            return receipt
        with (job/'prompt.txt').open('rb') as prompt:
            child = subprocess.Popen(command, stdin=prompt, start_new_session=True)
        receipt.update(pgid=child.pid, session=child.pid)
        while child.poll() is None:
            if (job/'cancel.requested').exists() or interrupted:
                receipt['reason'] = 'cancelled'; break
            if time.monotonic() - started >= timeout:
                receipt['reason'] = 'timeout'; break
            time.sleep(.025)
        else: receipt['reason'] = 'completed'
    finally:
        if child is not None:
            # Even a normally-exited leader may have left a child alive. Keep
            # ownership until all non-zombie members of this session have gone.
            if live_session(child.pid):
                stop_session(child.pid, signal.SIGTERM); receipt['term_sent'] = True
                grace = time.monotonic() + .6
                while live_session(child.pid) and time.monotonic() < grace: time.sleep(.025)
                while live_session(child.pid):
                    stop_session(child.pid, signal.SIGKILL); receipt['kill_sent'] = True
                    time.sleep(.025)
            receipt['returncode'] = child.wait()
            receipt['remaining_live_pids'] = list(live_session(child.pid))
        receipt['group_exit_confirmed'] = not receipt['remaining_live_pids']
        receipt['seconds'] = time.monotonic() - started
        with (job/'runtime_exit.json').open('x', encoding='utf-8') as stream:
            json.dump(receipt, stream, indent=2)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--timeout', type=float, required=True)
    parser.add_argument('--claim-launch',action='store_true')
    args = parser.parse_args()
    if not .1 <= args.timeout <= 540: parser.error('Timeout outside bounded project range')
    if args.claim_launch:
        # Move on the same volume before opening a prompt or launching a child.
        # A late or duplicated invocation cannot reuse a revoked launch token.
        (args.job/'runtime.pending').rename(args.job/'runtime.claimed')
    supervise(args.job, args.timeout)


if __name__ == '__main__': main()
