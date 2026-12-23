"""Operator-specific transport; no real credential or provider turn in contracts."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))


class PortableCodex(unittest.TestCase):
    def runtime(self):
        from localmm_rag.codex_runtime import WslCodexRuntime
        return WslCodexRuntime('Ubuntu-24.04', '/opt/localmm/codex', '/home/operator/localmm codex')

    def test_explicit_runtime_reaches_both_commands_without_legacy_identity(self):
        from localmm_rag.codex_catalog import CodexCatalog
        from localmm_rag.codex_fallback import codex_command
        runtime = self.runtime()
        command = codex_command('/mnt/c/isolated/job', '/mnt/c/s', '/mnt/c/out',
                                ['/mnt/c/test image.png'], runtime=runtime)
        catalog = CodexCatalog(Path('.'), runtime=runtime)
        metadata = catalog._command('/mnt/c/isolated', 18)
        for argv in (command, metadata):
            self.assertEqual(argv[:3], ['wsl.exe', '-d', 'Ubuntu-24.04'])
            self.assertIn('CODEX_HOME=/home/operator/localmm codex', argv)
            self.assertIn('/opt/localmm/codex', argv)
            self.assertIn('OPENAI_API_KEY', argv)
            self.assertEqual(sum(x.startswith('CODEX_HOME=') for x in argv), 1)
            self.assertNotIn('codex-linux', ' '.join(argv))
        self.assertIn('/mnt/c/test image.png', command)
        self.assertIn('app-server', metadata)

    def test_legacy_installation_follows_the_supplied_root(self):
        from localmm_rag.codex_catalog import CodexCatalog
        from localmm_rag.codex_fallback import codex_command
        with patch('localmm_rag.codex_catalog.linux_path',return_value='/opt/example') as convert:
            cmd=CodexCatalog(Path('.'))._command(None, 15)
            convert.assert_called_once_with(Path('.'))
        other=codex_command('/tmp/job','/tmp/schema','/tmp/result',[],
                            cli_path='/opt/example/codex-linux/bin/codex')
        for args in (cmd,other):
            self.assertIn('/opt/example/codex-linux/bin/codex',args)
            self.assertIn('CODEX_HOME=/opt/example/codex-linux/home',args)
            self.assertEqual(sum(x.startswith('CODEX_HOME=') for x in args),1)

    def test_catalog_prefers_operator_provider_default(self):
        from localmm_rag.codex_catalog import CodexCatalog
        catalog = CodexCatalog(Path('.'), runtime=self.runtime())
        options = [{'reasoningEffort': 'medium'}]
        rows = [{'model': name, 'supportedReasoningEfforts': options,
                 'defaultReasoningEffort': 'medium', 'isDefault': default}
                for name, default in (('gpt-6.1-sol', False), ('operator-default', True))]
        with patch.object(catalog, '_fetch', return_value={'data': rows}):
            self.assertEqual(catalog.get()['defaults']['model'], 'operator-default')

    def test_runtime_rejects_relative_paths_and_unqualified_distro(self):
        from localmm_rag.codex_runtime import WslCodexRuntime
        for values in (('-d', '/bin/codex', '/home/test'), ('Ubuntu', 'codex', '/home/test'),
                       ('Ubuntu', '/bin/codex', '/'), ('Ubuntu', '/bin/codex', '/home/../other')):
            with self.subTest(values=values), self.assertRaises(ValueError):
                WslCodexRuntime(*values)

    def test_missing_login_blocks_preflight_and_suppresses_provider_output(self):
        runtime = self.runtime()
        with patch('localmm_rag.codex_runtime.linux_path', return_value='/mnt/c/localmm'), \
             patch('localmm_rag.codex_runtime.subprocess.run',
                   side_effect=[SimpleNamespace(returncode=0), SimpleNamespace(returncode=1)]) as run:
            with self.assertRaisesRegex(ValueError, 'login status'):
                runtime.preflight(Path('.'))
        args, kwargs = run.call_args
        self.assertEqual(args[0][-2:], ['login', 'status'])
        self.assertEqual(kwargs['stdout'], kwargs['stderr'])

    def test_owned_supervisor_accepts_only_the_configured_distribution(self):
        from localmm_rag.runtime_process import run_owned_wsl
        argv = ['wsl.exe', '-d', 'Ubuntu-24.04', '--cd', '/mnt/c/job', '--', '/bin/codex']
        job = Mock()
        with patch('localmm_rag.runtime_process.current_cancellation', return_value=object()), \
             patch('localmm_rag.runtime_process.subprocess.Popen') as launch:
            with self.assertRaises(ValueError):
                run_owned_wsl(argv, job, None, None, 15, distro='Debian')
            launch.assert_not_called()

    def test_local_only_limits_still_report_mineru(self):
        from localmm_rag.service_limits import collect_service_limits
        with patch('localmm_rag.service_limits.api_json', return_value={'limits': {'max_pages_per_file': 12}}):
            result = collect_service_limits(None)
        codex, mineru = result['services']
        self.assertEqual(codex['status'], 'unavailable')
        self.assertEqual(mineru['limits']['max_pages_per_file'], 12)
