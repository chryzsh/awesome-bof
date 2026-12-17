import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import Mock, patch

import requests

from scripts.find_new_bofs import (
    _code_search_wait_seconds,
    _paginate_code_search,
    _paginate_search,
    _repo_in_date_window,
)


class FindNewBofsTests(unittest.TestCase):
    def test_repo_in_date_window_by_pushed(self):
        repo = {
            "pushed_at": "2026-02-02T17:18:28Z",
            "created_at": "2026-01-01T00:00:00Z",
        }
        self.assertTrue(_repo_in_date_window(repo, "2026-01-09"))

    def test_repo_in_date_window_by_created(self):
        repo = {
            "pushed_at": "2026-01-01T00:00:00Z",
            "created_at": "2026-01-21T17:28:00Z",
        }
        self.assertTrue(_repo_in_date_window(repo, "2026-01-09"))

    def test_repo_outside_date_window(self):
        repo = {
            "pushed_at": "2025-12-31T23:59:59Z",
            "created_at": "2025-12-31T00:00:00Z",
        }
        self.assertFalse(_repo_in_date_window(repo, "2026-01-09"))

    def test_repository_search_returns_partial_results_when_rate_limited(self):
        for status in (403, 429):
            with self.subTest(status=status):
                response = Mock(status_code=status, headers={})
                with patch("scripts.find_new_bofs.requests.get", return_value=response):
                    self.assertEqual(_paginate_search("bof", {}), [])

    def test_repository_search_returns_empty_results_after_transient_errors(self):
        with patch(
            "scripts.find_new_bofs.requests.get",
            side_effect=requests.exceptions.Timeout("timed out"),
        ), patch("scripts.find_new_bofs.time.sleep") as sleep:
            self.assertEqual(_paginate_search("bof", {}), [])

        self.assertEqual(sleep.call_count, 2)

    def test_code_search_returns_partial_results_when_rate_limited(self):
        for status in (403, 429):
            with self.subTest(status=status):
                response = Mock(status_code=status, headers={})
                with patch("scripts.find_new_bofs._throttle_code_search"), patch(
                    "scripts.find_new_bofs.requests.get", return_value=response
                ) as get, patch("scripts.find_new_bofs.time.sleep") as sleep:
                    items, partial = _paginate_code_search("extension:cna", {})

                self.assertEqual(items, [])
                self.assertTrue(partial)
                # one initial request plus two retries, each after a wait
                self.assertEqual(get.call_count, 3)
                self.assertEqual(sleep.call_count, 2)

    def test_code_search_waits_for_reset_and_retries(self):
        limited = Mock(status_code=429, headers={"Retry-After": "61"})
        ok = Mock(status_code=200, headers={})
        ok.json.return_value = {"total_count": 1, "items": [{"repository": {}}]}
        with patch("scripts.find_new_bofs._throttle_code_search"), patch(
            "scripts.find_new_bofs.requests.get", side_effect=[limited, ok]
        ), patch("scripts.find_new_bofs.time.sleep") as sleep:
            items, partial = _paginate_code_search("extension:cna", {})

        sleep.assert_called_once_with(61)
        self.assertEqual(len(items), 1)
        self.assertFalse(partial)

    def test_code_search_wait_is_capped(self):
        self.assertEqual(_code_search_wait_seconds({"Retry-After": "3600"}), 120)
        self.assertEqual(_code_search_wait_seconds({}), 60)

    def test_code_search_returns_partial_results_after_transient_errors(self):
        with patch("scripts.find_new_bofs._throttle_code_search"), patch(
            "scripts.find_new_bofs.requests.get",
            side_effect=requests.exceptions.ConnectionError("offline"),
        ), patch("scripts.find_new_bofs.time.sleep"):
            items, partial = _paginate_code_search("extension:cna", {})

        self.assertEqual(items, [])
        self.assertTrue(partial)

    def test_code_search_rate_limit_is_logged_as_partial(self):
        response = Mock(status_code=429, headers={})
        stderr = io.StringIO()
        with patch("scripts.find_new_bofs._throttle_code_search"), patch(
            "scripts.find_new_bofs.requests.get", return_value=response
        ), patch("scripts.find_new_bofs.time.sleep"), redirect_stderr(stderr):
            _paginate_code_search("extension:cna", {})

        self.assertIn("result is partial", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
