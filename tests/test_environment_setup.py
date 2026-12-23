"""A rebuild command must target only a new venv and keep offline work offline."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.environment_setup import build_plan
from localmm_rag import environment_setup

class EnvironmentSetupTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform=='win32' and sys.version_info[:2]==(3,10),'Windows Python3.10 installer boundary')
    def test_inherited_pip_configuration_cannot_redirect_any_child_install(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);env,cache,house=self.fixture(root);seen=[]
            inherited={'PIP_CONFIG_FILE':str(root/'old.ini'),'PIP_TARGET':str(root/'outside'),
                       'PIP_EXTRA_INDEX_URL':'https://unexpected.invalid/simple'}
            def run(command,**kwargs):seen.append(kwargs['env']);return SimpleNamespace(returncode=0)
            with patch.dict(os.environ,inherited),\
                 patch.object(environment_setup,'__file__',str(root/'src/localmm_rag/environment_setup.py')),\
                 patch.object(sys,'argv',['setup','--env',str(env),'--cache',str(cache),'--offline','--wheelhouse',str(house)]),\
                 patch.object(environment_setup.subprocess,'run',side_effect=run):
                self.assertEqual(environment_setup.main(),0)
            self.assertEqual(len(seen),5)
            for child in seen:
                self.assertEqual(child.get('PIP_CONFIG_FILE'),os.devnull)
                self.assertNotIn('PIP_TARGET',child);self.assertNotIn('PIP_EXTRA_INDEX_URL',child)

    def test_new_environment_and_cache_cannot_be_nested_inside_another_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);env,cache,_=self.fixture(root);old=root/'old_venv';old.mkdir()
            (old/'pyvenv.cfg').write_text('include-system-site-packages = false')
            for target,target_cache in ((old/'nested/new',cache),(env,old/'nested/cache')):
                with self.subTest(target=str(target)),self.assertRaisesRegex(ValueError,'environment'):
                    build_plan(root,target,target_cache)

    def test_other_conda_environment_ancestor_is_protected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,cache,_=self.fixture(root);old=root/'old_conda';(old/'conda-meta').mkdir(parents=True)
            with self.assertRaisesRegex(ValueError,'environment'):build_plan(root,old/'nested/new',cache)

    def fixture(self,root):
        for name in ('bootstrap.lock','backend-windows-cp310-cu128.lock','backend-windows-cp310-cu128.versions.json'):
            path=root/'requirements'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('{}')
        auditor=root/'src/localmm_rag/environment_audit.py';auditor.parent.mkdir(parents=True);auditor.write_text('')
        house=root/'wheels';house.mkdir()
        return root/'.local/env',root/'.local/cache',house

    def test_offline_plan_targets_new_python_and_never_adds_an_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve();env,cache,house=self.fixture(root)
            plan=build_plan(root,env,cache,wheelhouse=house,offline=True)
            installs=[row['command'] for row in plan if row['name'] in ('bootstrap','runtime')]
            self.assertEqual(len(installs),2)
            for command in installs:
                self.assertEqual(command[0],str(env/'Scripts/python.exe'))
                self.assertIn('--require-hashes',command);self.assertIn('--no-index',command)
                self.assertIn('--no-deps',command);self.assertNotIn('--extra-index-url',command)
                self.assertEqual(command[command.index('--find-links')+1],str(house))
            self.assertFalse(env.exists());self.assertFalse(cache.exists())

    def test_existing_environment_is_rejected_without_modification(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);env,cache,house=self.fixture(root);env.mkdir(parents=True)
            marker=env/'keep.txt';marker.write_text('original')
            with self.assertRaisesRegex(ValueError,'already exists'):build_plan(root,env,cache)
            self.assertEqual(marker.read_text(),'original');self.assertFalse(cache.exists())

    def test_offline_without_wheelhouse_fails_before_creating_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);env,cache,_=self.fixture(root)
            with self.assertRaisesRegex(ValueError,'wheelhouse'):build_plan(root,env,cache,offline=True)
            self.assertFalse(env.exists());self.assertFalse(cache.exists())

    def test_environment_or_cache_inside_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);env,cache,_=self.fixture(root)
            with self.assertRaisesRegex(ValueError,'source'):build_plan(root,root/'src/venv',cache)
            with self.assertRaisesRegex(ValueError,'source'):build_plan(root,env,root/'src/cache')

    def test_shared_nonempty_cache_without_owner_marker_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);env,cache,_=self.fixture(root);cache.mkdir(parents=True)
            (cache/'unrelated').write_text('keep')
            with self.assertRaisesRegex(ValueError,'cache'):build_plan(root,env,cache)
            self.assertEqual((cache/'unrelated').read_text(),'keep')

if __name__=='__main__':unittest.main()
