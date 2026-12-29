import http.client
import io
import json
import re
import unittest
import urllib.error
from pathlib import Path

from checker.azure import Azure, AzureError, read_account

ROOT = Path(__file__).parent.parent


class FakeInternet:
    """Plays back prepared answers and keeps every request that was made."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())


def refusal(status, body=b"", headers=None):
    return urllib.error.HTTPError("https://management.azure.com/", status, "no", headers or {}, io.BytesIO(body))


def azure(*answers):
    internet = FakeInternet(*answers)
    waits = []
    return Azure("secret-token", "sub", internet, waits.append), internet, waits


class OnlyReads(unittest.TestCase):
    def test_every_request_is_a_get(self):
        client, internet, _ = azure({"value": [1], "nextLink": "https://management.azure.com/next"}, {"value": [2]})
        self.assertEqual(client.list("/x", "2020-01-01"), [1, 2])
        self.assertEqual([request.get_method() for request in internet.requests], ["GET", "GET"])
        self.assertTrue(all(request.data is None for request in internet.requests))

    def test_the_code_has_no_other_way_to_reach_azure(self):
        for file in (ROOT / "checker").glob("*.py"):
            code = file.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"method=\"(?!GET)|\bdata=|requests\.|HTTPSConnection|os\.system|shell=True", code), file.name)
            self.assertEqual("subprocess.run" in code, file.name == "azure.py")

    def test_the_token_goes_to_azure_only(self):
        for link in ("https://evil.example/next", "http://management.azure.com/next",
                     "https://management.azure.com.evil.example/", "https://management.azure.com@evil.example/"):
            client, internet, _ = azure({"value": [], "nextLink": link})
            with self.assertRaises(AzureError):
                client.list("/x", "2020-01-01")
            self.assertEqual(len(internet.requests), 1, link)


class Trouble(unittest.TestCase):
    def test_waits_when_azure_is_busy(self):
        client, _, waits = azure(refusal(429, headers={"Retry-After": "7"}), refusal(503), {"value": []})
        self.assertEqual(client.list("/x", "1"), [])
        self.assertEqual(waits, [7, 2])

    def test_gives_up_in_the_end(self):
        client, internet, _ = azure(*[refusal(500) for _ in range(4)])
        with self.assertRaises(AzureError):
            client.get("/x", "1")
        self.assertEqual(len(internet.requests), 4)

    def test_a_cut_connection_is_tried_again(self):
        client, _, _ = azure(http.client.IncompleteRead(b""), ConnectionResetError(), {"id": "x"})
        self.assertEqual(client.get("/x", "1"), {"id": "x"})

    def test_a_refusal_is_not_repeated(self):
        client, internet, _ = azure(refusal(403, b'{"error":{"code":"AuthorizationFailed","message":"long text"}}'))
        with self.assertRaises(AzureError) as caught:
            client.get("/x", "1")
        self.assertEqual(caught.exception.code, "AuthorizationFailed")
        self.assertEqual(len(internet.requests), 1)

    def test_endless_pages_stop(self):
        page = {"value": [], "nextLink": "https://management.azure.com/same"}
        client, _, _ = azure(page, page, page)
        with self.assertRaises(AzureError):
            client.list("/x", "1")

    def test_a_service_that_was_never_used_is_simply_empty(self):
        class NeverUsed:
            subscription = "sub"

            def get(self, path, version):
                return {"id": path}

            def list(self, path, version, **query):
                raise AzureError("MissingSubscriptionRegistration", "not registered")

        account = read_account(NeverUsed())
        self.assertEqual(account["problems"], {})
        self.assertEqual(account["storage"], [])
