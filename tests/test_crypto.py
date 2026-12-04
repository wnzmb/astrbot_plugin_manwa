import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core import crypto  # noqa: E402


def _pad(data: bytes, block: int = 16) -> bytes:
    length = block - len(data) % block
    return data + bytes([length]) * length


class CryptoTest(unittest.TestCase):
    def test_decrypts_aes_cbc_webp(self):
        from Crypto.Cipher import AES

        plain = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 20
        cipher = AES.new(crypto.KEY, AES.MODE_CBC, crypto.KEY).encrypt(_pad(plain))
        self.assertFalse(crypto.looks_like_image(cipher))
        self.assertEqual(crypto.decrypt_image(cipher), plain)

    def test_plain_image_passthrough(self):
        data = b"\x89PNG\r\n\x1a\n" + b"0" * 32
        self.assertTrue(crypto.looks_like_image(data))
        self.assertEqual(crypto.decrypt_image(data), data)

    def test_unaligned_cipher_rejected(self):
        with self.assertRaises(ValueError):
            crypto.decrypt_image(b"not-a-16-byte-block")

    def test_wrong_key_result_rejected(self):
        from Crypto.Cipher import AES

        # 对齐的密文但明文不是图片：必须报「密钥可能已变更」，不能当图片发出去
        cipher = AES.new(crypto.KEY, AES.MODE_CBC, crypto.KEY).encrypt(_pad(b"not an image data!"))
        with self.assertRaises(ValueError):
            crypto.decrypt_image(cipher)


if __name__ == "__main__":
    unittest.main()
