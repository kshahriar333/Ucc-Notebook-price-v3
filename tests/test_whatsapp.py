import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import whatsapp_sender


class FakeResp:
    def __init__(self, status=200, text="<p>Message queued.</p>"):
        self.status_code = status
        self.text = text


class FakeSession:
    def __init__(self, resp=None):
        self.resp = resp or FakeResp()
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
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
        self.assertEqual(url, whatsapp_sender.API_URL)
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


if __name__ == "__main__":
    unittest.main()
