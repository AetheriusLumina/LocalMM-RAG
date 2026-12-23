"""An explicit Windows-to-WSL Codex profile, shared by catalog and inference."""
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

from .runtime_process import linux_path


def _absolute_linux_path(value):
    if (not isinstance(value, str) or not value.startswith('/') or len(value) > 1024
            or '\\' in value or any(ord(char) < 32 or ord(char) == 127 for char in value)
            or any(part in ('', '.', '..') for part in value[1:].split('/'))):
        raise ValueError('Codex CLI and home must be explicit absolute WSL paths (no ~ or ..)')


@dataclass(frozen=True)
class WslCodexRuntime:
    distro: str
    cli: str
    home: str

    def __post_init__(self):
        if not isinstance(self.distro, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', self.distro):
            raise ValueError('Provide an explicit WSL distribution name')
        _absolute_linux_path(self.cli)
        _absolute_linux_path(self.home)

    def prefix(self, directory):
        # Do not let the parent shell's exported credentials silently override
        # the login in the explicitly chosen project Codex home.
        return ['wsl.exe', '-d', self.distro, '--cd', directory, '--', '/usr/bin/env',
                '-u', 'OPENAI_API_KEY', '-u', 'CODEX_API_KEY', '-u', 'CODEX_ACCESS_TOKEN',
                '-u', 'OPENAI_IDENTITY_TOKEN_FILE', 'CODEX_HOME=' + self.home]

    def command(self, directory, timeout, *args):
        return [*self.prefix(directory), '/usr/bin/timeout', '--signal=TERM', '--kill-after=1s',
                str(timeout) + 's', self.cli, *args]

    def preflight(self, work_root):
        directory = linux_path(work_root)
        supervisor = linux_path(Path(__file__).with_name('linux_supervisor.py'))
        # Verify Windows data and the supervisor really are visible in this
        # distro before accepting jobs. No shell is evaluated and no login made.
        layout = ('import os,sys; cli,home,helper=sys.argv[1:]; '
                  'sys.exit(not (os.path.isfile(cli) and os.access(cli,os.X_OK) '
                  'and os.path.isdir(home) and os.access(home,os.R_OK|os.W_OK|os.X_OK) '
                  'and os.path.isfile(helper) and os.access(helper,os.R_OK) '
                  'and os.access("/usr/bin/timeout",os.X_OK)))')
        commands = (
            ([*self.prefix(directory), '/usr/bin/python3', '-B', '-c', layout, self.cli, self.home, supervisor],
             'Codex WSL paths unavailable: verify distro, CLI, private home, Python and /mnt drive access'),
            (self.command(directory, 8, 'login', 'status'),
             'Codex login status failed: sign in within the configured project Codex home'),
        )
        for command, message in commands:
            try:
                completed = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                raise ValueError(message) from None
            if completed.returncode:
                raise ValueError(message)
