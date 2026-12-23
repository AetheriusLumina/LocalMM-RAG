"""Isolation guards must reject real path/version escapes, not only venv names."""
from copy import deepcopy
from pathlib import Path
import tempfile
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.environment_audit import validate_snapshot

class EnvironmentAuditTests(unittest.TestCase):
    def fixture(self,root):
        env=root/'env';base=root/'python';site=env/'Lib/site-packages'
        return {'prefix':str(env),'base_prefix':str(base),'include_system_site_packages':False,
                'user_site_enabled':False,'sys_path':[str(base/'Lib'),str(site)],
                'distributions':{'numpy':{'version':'2.2.6','location':str(site)}},
                'module_origins':{'numpy':[str(site/'numpy/__init__.py')]}}

    def test_base_standard_library_is_allowed_without_borrowing_packages(self):
        with tempfile.TemporaryDirectory() as directory:
            value=self.fixture(Path(directory))
            self.assertEqual(validate_snapshot(value,{'numpy':'2.2.6'}),[])

    def test_overlay_setting_is_rejected_even_when_installed_versions_match(self):
        with tempfile.TemporaryDirectory() as directory:
            value=self.fixture(Path(directory));value['include_system_site_packages']=True
            self.assertTrue(any('system_site' in e for e in validate_snapshot(value,{'numpy':'2.2.6'})))

    def test_distribution_outside_the_new_environment_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);value=self.fixture(root)
            value['distributions']['numpy']['location']=str(root/'old/Lib/site-packages')
            self.assertTrue(any('distribution:numpy' in e for e in validate_snapshot(value,{'numpy':'2.2.6'})))

    def test_sibling_prefix_does_not_pass_a_string_prefix_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);value=self.fixture(root)
            value['distributions']['numpy']['location']=str(root/'env-escape/site-packages')
            self.assertTrue(validate_snapshot(value,{'numpy':'2.2.6'}))

    def test_module_import_cannot_escape_a_correct_distribution_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);value=self.fixture(root)
            value['module_origins']['numpy']=[str(root/'old/numpy/__init__.py')]
            self.assertTrue(any('module:numpy' in e for e in validate_snapshot(value,{'numpy':'2.2.6'})))

    def test_external_site_packages_path_is_rejected_even_when_unused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);value=self.fixture(root)
            value['sys_path'].append(str(root/'old/Lib/site-packages'))
            self.assertTrue(any('sys_path' in e for e in validate_snapshot(value,{'numpy':'2.2.6'})))

    def test_metadata_free_external_import_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);value=self.fixture(root);external=root/'borrowed_modules';external.mkdir()
            (external/'unmanaged_probe.py').write_text('VALUE=1')
            value['sys_path'].append(str(external))
            self.assertTrue(any('sys_path' in e for e in validate_snapshot(value,{'numpy':'2.2.6'})))

    def test_user_site_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            value=self.fixture(Path(directory));value['user_site_enabled']=True
            self.assertTrue(any('user_site' in e for e in validate_snapshot(value,{'numpy':'2.2.6'})))

    def test_missing_and_wrong_versions_are_reported_without_mutating_input(self):
        with tempfile.TemporaryDirectory() as directory:
            value=self.fixture(Path(directory));original=deepcopy(value)
            errors=validate_snapshot(value,{'numpy':'1.0','jieba':'0.42.1'})
            self.assertTrue(any('version:numpy' in e for e in errors))
            self.assertTrue(any('missing:jieba' in e for e in errors))
            self.assertEqual(value,original)

    def test_base_interpreter_is_not_claimed_as_a_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            value=self.fixture(Path(directory));value['prefix']=value['base_prefix']
            self.assertTrue(any('not_a_venv' in e for e in validate_snapshot(value,{'numpy':'2.2.6'})))

if __name__=='__main__':unittest.main()
