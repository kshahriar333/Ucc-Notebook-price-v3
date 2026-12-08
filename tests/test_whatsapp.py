import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import whatsapp_sender
from whatsapp_sender import send_whatsapp as _real_send

# Avoid real 6-second waits while testing the rate-limit retry.
def _instant_sleep(_):
    pass


def send_whatsapp(*args, **kwargs):
    with patch.object(whatsapp_sender, "sleep", _instant_sleep):
        return _real_send(*args, **kwargs)


class FakeResp:
    def __init__(self, status=200, text="<p>Message queued.</p>", data=None):
        self.status_code = status
        self.text = text
        self._data = data

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


class FakeSession:
    def __init__(self, resp=None, responses=None):
        self.resp = resp or FakeResp()
        self.responses = responses
        self.calls = []
        self.posts = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        if self.responses is not None:
            return self.responses.pop(0)
        return self.resp

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append((url, json, headers))
        if self.responses is not None:
            return self.responses.pop(0)
        return self.resp


class WhatsAppSenderTests(unittest.TestCase):
    def test_normalize_phone(self):
        self.assertEqual(whatsapp_sender.normalize_phone("+880 1712-345678"), "8801712345678")
        self.assertEqual(whatsapp_sender.normalize_phone("008801712345678"), "8801712345678")
        self.assertEqual(whatsapp_sender.normalize_phone(""), "")

    def test_is_configured(self):
        self.assertTrue(whatsapp_sender.is_configured("+8801712345678", "abc123"))
        self.assertFalse(whatsapp_sender.is_configured("", "abc123"))
        self.assertFalse(whatsapp_sender.is_configured("+8801712345678", ""))
        self.assertFalse(whatsapp_sender.is_configured("+8801712345678", "abc123", enabled=False))

    def test_send_success_passes_params(self):
        sess = FakeSession()
        whatsapp_sender.send_whatsapp("Price drop!", "+880 1712-345678", "secretkey", session=sess)
        self.assertEqual(len(sess.calls), 1)
        url, params = sess.calls[0]
        self.assertEqual(url, whatsapp_sender.CALLMEBOT_URL)
        self.assertEqual(params["phone"], "8801712345678")
        self.assertEqual(params["text"], "Price drop!")
        self.assertEqual(params["apikey"], "secretkey")

    def test_send_chunks_long_text_on_newlines(self):
        sess = FakeSession()
        text = "\n".join("line-%03d %s" % (i, "x" * 20) for i in range(300))
        whatsapp_sender.send_whatsapp(text, "8801712345678", "k", session=sess)
        self.assertGreater(len(sess.calls), 1)
        for _, params in sess.calls:
            self.assertLessEqual(len(params["text"]), whatsapp_sender.MESSAGE_LIMIT)
        self.assertEqual("\n".join(p["text"] for _, p in sess.calls), text)

    def test_send_http_error_raises(self):
        sess = FakeSession(FakeResp(500, "boom"))
        with self.assertRaises(RuntimeError):
            whatsapp_sender.send_whatsapp("hi", "8801712345678", "k", session=sess)

    def test_send_wrong_key_body_raises(self):
        sess = FakeSession(FakeResp(200, "Error: Your API key is wrong"))
        with self.assertRaises(RuntimeError):
            whatsapp_sender.send_whatsapp("hi", "8801712345678", "bad", session=sess)

    def test_send_missing_config_raises(self):
        with self.assertRaises(ValueError):
            whatsapp_sender.send_whatsapp("hi", "", "", session=FakeSession())


    def test_textmebot_send_params(self):
        sess = FakeSession()
        whatsapp_sender.send_whatsapp("hello", "+8801712345678", textmebot_apikey="tm123", session=sess)
        url, params = sess.calls[0]
        self.assertEqual(url, whatsapp_sender.TEXTMEBOT_URL)
        self.assertEqual(params["recipient"], "8801712345678")
        self.assertEqual(params["apikey"], "tm123")
        self.assertEqual(params["text"], "hello")

    def test_meta_send_success(self):
        resp = FakeResp(200, '{"messages":[{"id":"wamid.1"}]}', data={"messages": [{"id": "wamid.1"}]})
        sess = FakeSession(resp)
        whatsapp_sender.send_whatsapp("Price drop!", "+8801712345678",
                                      meta_token="tok123", phone_number_id="999888", session=sess)
        url, payload, headers = sess.posts[0]
        self.assertTrue(url.endswith("/v22.0/999888/messages"))
        self.assertEqual(headers["Authorization"], "Bearer tok123")
        self.assertEqual(payload["to"], "8801712345678")
        self.assertEqual(payload["type"], "text")
        self.assertEqual(payload["text"]["body"], "Price drop!")

    def test_meta_template_send_success(self):
        resp = FakeResp(200, '{"messages":[{"id":"wamid.2"}]}', data={"messages": [{"id": "wamid.2"}]})
        sess = FakeSession(resp)
        whatsapp_sender.send_whatsapp("Price drop alert text", "+8801712345678",
                                      meta_token="tok123", phone_number_id="999888",
                                      template_name="price_alert", template_lang="en_US", session=sess)
        url, payload, headers = sess.posts[0]
        self.assertTrue(url.endswith("/v22.0/999888/messages"))
        self.assertEqual(payload["type"], "template")
        self.assertEqual(payload["template"]["name"], "price_alert")
        self.assertEqual(payload["template"]["language"]["code"], "en_US")
        param = payload["template"]["components"][0]["parameters"][0]
        self.assertEqual(param, {"type": "text", "text": "Price drop alert text"})

    def test_meta_template_chunks_long_text(self):
        resp = FakeResp(200, '{"messages":[{"id":"x"}]}', data={"messages": [{"id": "x"}]})
        sess = FakeSession(resp)
        long_text = "\n".join("line %03d price" % i for i in range(200))
        whatsapp_sender.send_whatsapp(long_text, "8801712345678",
                                      meta_token="tok", phone_number_id="42",
                                      template_name="price_alert", session=sess)
        self.assertGreater(len(sess.posts), 1)
        for _, payload, _ in sess.posts:
            text = payload["template"]["components"][0]["parameters"][0]["text"]
            self.assertLessEqual(len(text), whatsapp_sender.TEMPLATE_PARAM_LIMIT)

    def test_meta_error_raises(self):
        resp = FakeResp(401, '{"error":{"message":"bad token"}}', data={"error": {"message": "bad token"}})
        sess = FakeSession(resp)
        with self.assertRaises(RuntimeError):
            whatsapp_sender.send_whatsapp("hi", "8801712345678",
                                          meta_token="bad", phone_number_id="1", session=sess)

    def test_meta_preferred_over_callmebot(self):
        resp = FakeResp(200, '{"messages":[{"id":"x"}]}', data={"messages": [{"id": "x"}]})
        sess = FakeSession(resp)
        whatsapp_sender.send_whatsapp("hi", "8801712345678", apikey="cmkey",
                                      meta_token="tok", phone_number_id="42", session=sess)
        self.assertEqual(len(sess.posts), 1)
        self.assertEqual(sess.calls, [])

    def test_is_configured_meta_and_forced_provider(self):
        self.assertTrue(whatsapp_sender.is_configured(
            "8801712345678", meta_token="t", phone_number_id="42"))
        self.assertFalse(whatsapp_sender.is_configured(
            "8801712345678", meta_token="t"))
        self.assertFalse(whatsapp_sender.is_configured(
            "8801712345678", apikey="cm", provider="meta"))

    def test_textmebot_rate_limit_is_retried(self):
        throttled = FakeResp(403, "<p><b>ERROR: limit of 1 messages per 5 seconds. Please add a delay between messages sent.</p></b>")
        sess = FakeSession(responses=[throttled, throttled, FakeResp()])
        with patch.object(whatsapp_sender, "sleep", side_effect=_instant_sleep) as sleeper:
            _real_send("hi", "8801712345678", textmebot_apikey="tm123", session=sess)
        # 2 throttled responses -> two backoff waits before the success.
        self.assertEqual(len(sess.calls), 3)
        self.assertEqual(sleeper.call_count, 2)

    def test_textmebot_persistent_rate_limit_raises(self):
        throttled = FakeResp(403, "<b>limit of 1 messages per 5 seconds</b>")
        sess = FakeSession(responses=[throttled] * 4)
        with patch.object(whatsapp_sender, "sleep", _instant_sleep):
            with self.assertRaises(RuntimeError):
                send_whatsapp("hi", "8801712345678", textmebot_apikey="tm123", session=sess)
        self.assertEqual(len(sess.calls), 4)


if __name__ == "__main__":
    unittest.main()
