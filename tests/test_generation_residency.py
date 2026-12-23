"""Product residency is a per-request project setting, not a system env change."""
from pathlib import Path
import inspect
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.generation import chat_payload


class GenerationResidencyTests(unittest.TestCase):
    def test_explicit_residency_reaches_ollama_without_changing_context_or_model(self):
        self.assertIn('keep_alive',inspect.signature(chat_payload).parameters)
        payload=chat_payload('qwen3.5:9b','规则','问题',num_ctx=16384,keep_alive='15m')
        self.assertEqual(payload['keep_alive'],'15m')
        self.assertEqual(payload['model'],'qwen3.5:9b')
        self.assertEqual(payload['options']['num_ctx'],16384)
        self.assertEqual(chat_payload('model','规则','问题')['keep_alive'],'2m')


if __name__=='__main__':unittest.main()
