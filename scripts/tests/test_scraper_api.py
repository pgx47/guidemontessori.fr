import sys
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

import requests

sys.path.insert(0, str(Path(__file__).parents[1]))
import scraper_api
from scraper_api import ScraperExhausted


def response(status):
    mock = MagicMock()
    mock.status_code = status
    return mock


class ScraperApiTests(unittest.TestCase):
    def setUp(self):
        scraper_api._exhausted.clear()

    def tearDown(self):
        scraper_api._exhausted.clear()

    def test_401_rotates_to_next_key(self):
        responses = {'K1': response(401), 'K2': response(200)}

        def fake_get(url, params=None, timeout=None):
            return responses[params['api_key']]

        with patch.dict('os.environ', {'SCRAPER_API_KEYS': 'K1,K2'}), \
                patch.object(scraper_api.requests, 'get', side_effect=fake_get):
            result = scraper_api.get('', {'url': 'https://example.com'})
        self.assertEqual(result.status_code, 200)
        self.assertIn('K1', scraper_api._exhausted)
        self.assertNotIn('K2', scraper_api._exhausted)

    def test_all_keys_exhausted_raises(self):
        with patch.dict('os.environ', {'SCRAPER_API_KEYS': 'K1'}), \
                patch.object(scraper_api.requests, 'get', return_value=response(401)):
            with self.assertRaises(ScraperExhausted):
                scraper_api.get('', {})
        self.assertIn('K1', scraper_api._exhausted)

    def test_500_retries_then_succeeds(self):
        calls = []

        def fake_get(url, params=None, timeout=None):
            calls.append(params['api_key'])
            return response(500) if len(calls) < 3 else response(200)

        with patch.dict('os.environ', {'SCRAPER_API_KEYS': 'K1'}), \
                patch.object(scraper_api.requests, 'get', side_effect=fake_get), \
                patch.object(scraper_api.time, 'sleep') as sleep:
            result = scraper_api.get('', {})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(calls), 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 3])

    def test_timeout_retries_then_succeeds(self):
        with patch.dict('os.environ', {'SCRAPER_API_KEYS': 'K1'}), \
                patch.object(scraper_api.requests, 'get', side_effect=[requests.exceptions.Timeout, response(200)]), \
                patch.object(scraper_api.time, 'sleep'):
            result = scraper_api.get('', {})
        self.assertEqual(result.status_code, 200)

    def test_500_on_every_attempt_rotates_to_next_key(self):
        def fake_get(url, params=None, timeout=None):
            return response(500) if params['api_key'] == 'K1' else response(200)

        with patch.dict('os.environ', {'SCRAPER_API_KEYS': 'K1,K2'}), \
                patch.object(scraper_api.requests, 'get', side_effect=fake_get), \
                patch.object(scraper_api.time, 'sleep'):
            result = scraper_api.get('', {})
        self.assertEqual(result.status_code, 200)
        self.assertNotIn('K2', scraper_api._exhausted)


if __name__ == '__main__':
    unittest.main()
