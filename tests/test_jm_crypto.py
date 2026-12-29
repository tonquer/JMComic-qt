import base64
import hashlib
import json
import sys
import unittest
from pathlib import Path

from Cryptodome.Cipher import AES
from Cryptodome.Util.Padding import pad

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tools.jm_crypto import JmCryptoTool


def _encrypt_jm_payload(text: str, ts, secret: str) -> str:
    key = hashlib.md5(f"{ts}{secret}".encode("utf-8")).hexdigest().encode("utf-8")
    ct = AES.new(key, AES.MODE_ECB).encrypt(pad(text.encode("utf-8"), AES.block_size))
    return base64.b64encode(ct).decode("ascii")


class JmCryptoToolTests(unittest.TestCase):
    def test_decode_resp_data_default_secret_str(self):
        ts = 1700566805
        payload = json.dumps({"id": 123456, "title": "测试漫画", "tags": ["中文", "完结"]}, ensure_ascii=False)
        encoded = _encrypt_jm_payload(payload, ts, JmCryptoTool.APP_DATA_SECRET)

        decoded = JmCryptoTool.decode_resp_data(encoded, ts=ts)
        self.assertEqual(decoded, payload)
        self.assertEqual(json.loads(decoded)["title"], "测试漫画")

    def test_decode_resp_data_server_secret_bytes(self):
        payload = json.dumps({"Server": ["www.example.com", "cdn.example.com"]})
        encoded_bytes = _encrypt_jm_payload(
            payload, "", JmCryptoTool.API_DOMAIN_SERVER_SECRET
        ).encode("ascii")

        decoded = JmCryptoTool.decode_resp_data(
            encoded_bytes, "", JmCryptoTool.API_DOMAIN_SERVER_SECRET
        )
        self.assertEqual(json.loads(decoded), {"Server": ["www.example.com", "cdn.example.com"]})

    def test_decode_resp_data_exact_block_boundary(self):
        # 16 bytes -> full 16-byte PKCS7 padding block
        payload = "0123456789abcdef"
        ts = 1700000000
        encoded = _encrypt_jm_payload(payload, ts, JmCryptoTool.APP_DATA_SECRET)
        self.assertEqual(JmCryptoTool.decode_resp_data(encoded, ts=ts), payload)

    def test_decode_resp_data_wrong_key_raises(self):
        payload = json.dumps({"ok": True})
        encoded = _encrypt_jm_payload(payload, 1700566805, JmCryptoTool.APP_DATA_SECRET)
        with self.assertRaises((ValueError, UnicodeDecodeError)):
            JmCryptoTool.decode_resp_data(encoded, ts=1700566806)

    def test_token_and_tokenparam(self):
        ts = 1700566805
        token, tokenparam = JmCryptoTool.token_and_tokenparam(ts, "2.1.14")
        self.assertEqual(tokenparam, "1700566805,2.1.14")
        self.assertEqual(
            token,
            hashlib.md5(f"{ts}18comicAPP".encode("utf-8")).hexdigest(),
        )

    def test_md5hex_type_check(self):
        with self.assertRaises(TypeError):
            JmCryptoTool.md5hex(12345)


if __name__ == "__main__":
    unittest.main()
