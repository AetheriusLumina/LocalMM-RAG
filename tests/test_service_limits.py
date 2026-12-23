"""Quota fields are source data: unknown is not zero and local is not cloud."""
import copy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import threading
from localmm_rag.service_limits import codex_limits, mineru_limits


class ServiceLimitTests(unittest.TestCase):
    def test_codex_prefers_real_multiple_buckets_and_strips_account_data(self):
        raw = {'accountId': 'PRIVATE', 'rateLimitUpsell': '<script>PRIVATE</script>',
            'rateLimits': {'primary': {'usedPercent': 99}},
            'rateLimitsByLimitId': {'codex': {'limitName': 'Codex', 'primary': {'usedPercent': 30,
                'windowDurationMins': 300, 'resetsAt': 1800000000}, 'secondary': None}}}
        before = copy.deepcopy(raw)
        out = codex_limits(raw)
        self.assertEqual(out['windows'][0]['remaining_percent'], 70)
        self.assertEqual(out['windows'][0]['resets_at'], 1800000000)
        self.assertNotIn('PRIVATE', str(out))
        self.assertEqual(raw, before)

    def test_missing_usage_remains_unknown_not_zero(self):
        out = codex_limits({'rateLimits': {'primary': {'usedPercent': None, 'resetsAt': None}}})
        self.assertIsNone(out['windows'][0]['used_percent'])
        self.assertIsNone(out['windows'][0]['remaining_percent'])
        self.assertIsNone(out['windows'][0]['resets_at'])

    def test_used_percentage_above_hundred_never_negative_remaining(self):
        out = codex_limits({'rateLimits': {'primary': {'usedPercent': 105, 'windowDurationMins': 5}}})
        self.assertEqual(out['windows'][0]['remaining_percent'], 0)

    def test_invalid_nan_or_boolean_usage_is_rejected(self):
        for value in (True, float('nan'), float('inf'), -1, '20'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                codex_limits({'rateLimits': {'primary': {'usedPercent': value}}})

    def test_empty_fresh_multibucket_is_not_replaced_by_stale_legacy(self):
        out = codex_limits({'rateLimitsByLimitId': {}, 'rateLimits': {'primary': {'usedPercent': 99}}})
        self.assertEqual(out['windows'], [])

    def test_local_mineru_keeps_actual_limits_without_fabricating_daily_quota(self):
        out = mineru_limits({'object': 'usage', 'access_level': 'anonymous',
            'current': {'pages_processed': 0}, 'limits': {'max_pages_per_file': 1000,
             'max_file_size_bytes': 209715200, 'max_files_per_job': 100, 'max_concurrent_jobs': 1,
             'secret_internal': 'PRIVATE'}})
        self.assertEqual(out['mode'], 'local')
        self.assertEqual(out['limits']['max_file_size_bytes'], 209715200)
        self.assertEqual(out['windows'], [])
        self.assertNotIn('PRIVATE', str(out))
        self.assertNotIn('daily', out['limits'])

    def test_mineru_unknown_limit_is_none_not_unlimited(self):
        out = mineru_limits({'limits': {'max_pages_per_file': None}})
        self.assertIsNone(out['limits']['max_pages_per_file'])
        with self.assertRaises(ValueError): mineru_limits({'limits': {'max_concurrent_jobs': -1}})

    def test_provider_failure_is_private_and_mineru_read_has_bounded_deadline(self):
        from localmm_rag.service_limits import collect_service_limits
        catalog = SimpleNamespace(read_limits=Mock(side_effect=RuntimeError('PRIVATE account path')))
        with patch('localmm_rag.service_limits.api_json', return_value={'limits': {}}) as read, \
             patch('localmm_rag.service_limits.time.monotonic', return_value=100):
            result = collect_service_limits(catalog)
        read.assert_called_once_with('http://127.0.0.1:8000/v1/usage', deadline=110)
        self.assertEqual(result['services'][0]['status'], 'unavailable')
        self.assertEqual(result['services'][1]['status'], 'available')
        self.assertNotIn('PRIVATE', str(result))

    def test_quota_cache_is_separate_read_only_and_returns_a_copy(self):
        from localmm_rag.codex_catalog import CodexCatalog
        catalog = CodexCatalog(Path('.'))
        catalog._fetch = Mock(return_value={'rateLimits': {'primary': {'usedPercent': 30}}})
        first = catalog.read_limits()
        first['windows'][0]['used_percent'] = 99
        self.assertEqual(catalog.read_limits()['windows'][0]['used_percent'], 30)
        catalog._fetch.assert_called_once()
        self.assertEqual(catalog._fetch.call_args.kwargs['method'], 'account/rateLimits/read')
        self.assertIsNone(catalog._cached)

    def test_concurrent_quota_read_does_not_wait_forever_for_the_cache_lock(self):
        from localmm_rag.codex_catalog import CodexCatalog
        catalog = CodexCatalog(Path('.'), timeout=.02)
        catalog._fetch = Mock(return_value={'rateLimits': {}})
        errors = []
        def read():
            try: catalog.read_limits()
            except Exception as error: errors.append(error)
        catalog._limits_lock.acquire()
        worker = threading.Thread(target=read)
        try:
            worker.start(); worker.join(timeout=.2)
            finished = not worker.is_alive()
        finally:
            catalog._limits_lock.release(); worker.join(timeout=1)
        self.assertTrue(finished, 'Quota read waited without its provider deadline')
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], TimeoutError)
        catalog._fetch.assert_not_called()


if __name__ == '__main__': unittest.main()
