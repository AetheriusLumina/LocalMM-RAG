"""The release bootstrap must reject mutable or foreign model state."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / 'deploy/windows/prepare_models.py'
if not SETUP.exists() and (ROOT / 'build_user_chatflow.py').exists():
    SETUP = ROOT / 'deploy/prepare_models.py'


class ModelSetup(unittest.TestCase):
    def load(self):
        spec = importlib.util.spec_from_file_location('localmm_model_setup', SETUP)
        self.assertIsNotNone(spec)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_existing_wrong_digest_is_not_treated_as_missing(self):
        module = self.load()
        generation = module.load_lock()['generation']
        with patch.object(module, 'api_json', return_value={
            'models': [{'name': generation['tag'], 'digest': '0' * 64}]
        }):
            with self.assertRaisesRegex(ValueError, 'digest'):
                module.has_model(12436, generation)

    def test_unexpected_registry_digest_stops_before_the_pull(self):
        module = self.load()
        embedding = module.load_lock()['embedding']
        with patch.object(module, 'read_manifest', return_value=b'replaced upstream tag'), \
             patch.object(module, 'api_json') as api:
            with self.assertRaisesRegex(ValueError, 'digest'):
                module.pull_model(12435, embedding)
            api.assert_not_called()

    def test_plan_keeps_compose_mounts_in_separate_private_directories(self):
        module = self.load()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'private'
            plan = module.prepare_plan(root, 12435, 12436)
            self.assertEqual(plan['compose_env']['LOCALMM_MODEL_ROOT'], (root.resolve() / 'models').as_posix())
            self.assertEqual(plan['embedding_api'], 'http://127.0.0.1:12435')
            self.assertEqual(plan['generation_api'], 'http://127.0.0.1:12436')
            self.assertFalse(root.exists())
        with self.assertRaisesRegex(ValueError, 'separate'):
            module.prepare_plan(Path(tempfile.gettempdir()) / 'localmm', 12435, 12435)
