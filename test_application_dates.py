import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import requests
import application_dates as dates


class ApplicationDatesTests(unittest.TestCase):
    def setUp(self):
        dates._cache = None
        self.minimum = datetime.now(timezone(timedelta(hours=8))).date() + timedelta(days=10)
        self.maximum = self.minimum + timedelta(days=60)
        self.session = MagicMock()
        self.session.post.return_value.json.return_value = {
            "ac125024": {"wdRangeA": self.minimum.strftime("%Y/%m/%d"),
                         "wdRangeB": self.maximum.strftime("%Y/%m/%d")}}
        self.patcher = patch.object(dates.requests, "Session")
        self.factory = self.patcher.start()
        self.factory.return_value.__enter__.return_value = self.session
        self.addCleanup(self.patcher.stop)
        self.addCleanup(setattr, dates, "_cache", None)

    def test_get_then_post_and_cache(self):
        self.assertEqual(dates.application_date_range(), (self.minimum, self.maximum))
        self.assertEqual(dates.application_date_range(), (self.minimum, self.maximum))
        self.session.get.assert_called_once_with(dates.BASE_URL + "Ac125024.action", timeout=(5, 15))
        self.assertEqual(self.session.post.call_args.args[0], dates.BASE_URL + "addAc125024.action")
        self.session.post.assert_called_once()

    def test_expired_cache_refetches(self):
        dates.application_date_range()
        with patch.object(dates, "monotonic", return_value=dates._cache[1] + 301):
            dates.application_date_range()
        self.assertEqual(self.session.post.call_count, 2)

    def test_previous_day_cache_refetches(self):
        dates.application_date_range()
        day, stamp, bounds = dates._cache
        dates._cache = (day - timedelta(days=1), stamp, bounds)
        dates.application_date_range()
        self.assertEqual(self.session.post.call_count, 2)

    def test_network_failure_has_no_local_fallback(self):
        self.session.get.side_effect = requests.Timeout()
        with self.assertRaises(dates.ApplicationDatesError):
            dates.application_date_range()
        self.assertIsNone(dates._cache)

    def test_invalid_payloads_are_rejected(self):
        for payload in ({}, {"ac125024": None}, {"ac125024": {"wdRangeA": "bad"}},
                        {"ac125024": {"wdRangeA": self.maximum.strftime("%Y/%m/%d"),
                                      "wdRangeB": self.minimum.strftime("%Y/%m/%d")}}):
            with self.subTest(payload=payload):
                self.session.post.return_value.json.return_value = payload
                with self.assertRaises(dates.ApplicationDatesError):
                    dates.application_date_range()

    def test_http_error_is_rejected(self):
        self.session.post.return_value.raise_for_status.side_effect = requests.HTTPError()
        with self.assertRaises(dates.ApplicationDatesError):
            dates.application_date_range()


if __name__ == "__main__":
    unittest.main()
