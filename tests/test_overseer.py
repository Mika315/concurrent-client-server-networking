"""HTTP status/body/header behavior, recovery, and ambiguous timeout handling."""

import io
import json
import socket
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from email.utils import format_datetime
from unittest.mock import patch

# Import the actual submission modules, not duplicate test copies.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission"))

import depot as api


def http_error(code, body, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("http://localhost/adjudicate", code, "Error",
                                  headers, io.BytesIO(body))


def response(body, status=200):
    resp = io.BytesIO(json.dumps(body).encode())
    resp.status = status
    return resp


class HTTPTest(unittest.TestCase):
    def call(self, log=lambda message: None):
        return api.adjudicate("Ada", "first", "Bob", "second", log=log)

    def test_rate_limit_body_and_header_then_success(self):
        error = http_error(429, b'{"error":"slow down"}', "2")
        logs = []
        with patch.object(api.urllib.request, "urlopen",
                          side_effect=[error, response({"winner": 1, "rationale": "OK"})]) as post, \
                patch.object(api.time, "sleep") as sleep:
            self.assertEqual(self.call(logs.append), (1, "OK"))
            self.assertEqual(post.call_count, 2)
            sleep.assert_called_once_with(2.0)
            self.assertIn("HTTP 429: slow down (Retry-After: 2)", logs[0])
            self.assertTrue(error.fp.closed)
            sent = post.call_args.args[0]
            self.assertEqual(sent.get_method(), "POST")
            self.assertEqual(sent.get_header("Content-type"), "application/json")
            self.assertEqual(len(json.loads(sent.data)["petitions"]), 2)

    def test_permanent_error_no_retry(self):
        error = http_error(400, b'{"error":"invalid petition"}')
        with patch.object(api.urllib.request, "urlopen", side_effect=error) as post:
            with self.assertRaisesRegex(api.OverseerUnavailableError, "invalid petition"):
                self.call()
            post.assert_called_once()

    def test_long_retry_after_not_retried_early(self):
        error = http_error(503, b"maintenance", "120")
        with patch.object(api.urllib.request, "urlopen", side_effect=error) as post, \
                patch.object(api.time, "sleep") as sleep:
            with self.assertRaisesRegex(api.OverseerUnavailableError, "maintenance"):
                self.call()
            post.assert_called_once()
            sleep.assert_not_called()

    def test_retry_after_date(self):
        headers = Message()
        headers["Retry-After"] = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=10))
        self.assertGreater(api._retry_delay_from_headers(headers), 7)
        self.assertLessEqual(api._retry_delay_from_headers(headers), 10)

    def test_restart_connection_refused_then_recovery(self):
        import errno
        refused = urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "restart"))
        with patch.object(api.urllib.request, "urlopen",
                          side_effect=[refused, response({"winner": 0, "rationale": "back"})]) as post, \
                patch.object(api.time, "sleep"):
            self.assertEqual(self.call(), (0, "back"))
            self.assertEqual(post.call_count, 2)

    def test_timeout_not_replayed(self):
        with patch.object(api.urllib.request, "urlopen", side_effect=socket.timeout("read timed out")) as post:
            with self.assertRaises(api.OverseerUnavailableError):
                self.call()
            post.assert_called_once()

    def test_bad_success_body(self):
        for body in ([], {"winner": True, "rationale": "bad"},
                     {"winner": 2, "rationale": "bad"}, {"winner": 0}):
            with self.subTest(body=body), patch.object(api.urllib.request, "urlopen",
                                                       return_value=response(body)):
                with self.assertRaises(api.OverseerUnavailableError):
                    self.call()


    def test_retry_after_30_seconds_not_shortened(self):
        error = http_error(429, b'{"error":"wait"}', "30")
        with patch.object(api.urllib.request, "urlopen",
                          side_effect=[error, response({"winner": 0, "rationale": "OK"})]) as post, \
                patch.object(api.time, "sleep") as sleep:
            self.assertEqual(self.call(), (0, "OK"))
            self.assertEqual(post.call_count, 2)
            sleep.assert_called_once_with(30.0)

    def test_invalid_retry_after(self):
        for value in ("-1", "NaN", "Infinity", "not a date"):
            with self.subTest(value=value):
                headers = Message()
                headers["Retry-After"] = value
                self.assertIsNone(api._retry_delay_from_headers(headers))

    def test_non_200_success_status_is_unavailable(self):
        with patch.object(api.urllib.request, "urlopen",
                          return_value=response({"winner": 0, "rationale": "OK"}, status=201)) as post:
            with self.assertRaisesRegex(api.OverseerUnavailableError, "expected HTTP 200"):
                self.call()
            post.assert_called_once()

    def test_retry_budget_limits_wait_and_socket_timeout(self):
        error = http_error(503, b'{"error":"busy"}', "30")
        with patch.object(api, "HTTP_TOTAL_TIMEOUT", 5), \
                patch.object(api.urllib.request, "urlopen", side_effect=error) as post, \
                patch.object(api.time, "sleep") as sleep:
            with self.assertRaises(api.OverseerUnavailableError):
                self.call()
            post.assert_called_once()
            self.assertLessEqual(post.call_args.kwargs["timeout"], 5)
            sleep.assert_not_called()

    def test_invalid_json_is_unavailable(self):
        resp = io.BytesIO(b"not JSON")
        resp.status = 200
        with patch.object(api.urllib.request, "urlopen", return_value=resp):
            with self.assertRaises(api.OverseerUnavailableError):
                self.call()
