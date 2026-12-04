"""图片解密：manwarp.cc 的正文图是 AES-128-CBC 加密的 webp。

实测（2026-12-04）：`data-r-src` 指向的 *.webp 直接下载得到的是密文，
密钥与 IV 同为 `my2ecret782ecret`，解密后是标准 RIFF/WEBP（带 PKCS7 填充）。
如果站点以后不再加密，这里按文件头自动跳过，不会破坏正常图片。
"""

from __future__ import annotations

KEY = b"my2ecret782ecret"

_MAGIC_RIFF = b"RIFF"
_MAGIC_PNG = b"\x89PNG\r\n\x1a\n"
_MAGIC_JPEG = b"\xff\xd8\xff"
_MAGIC_GIF = b"GIF8"


def looks_like_image(data: bytes) -> bool:
    return (
        data.startswith(_MAGIC_RIFF)
        or data.startswith(_MAGIC_PNG)
        or data.startswith(_MAGIC_JPEG)
        or data.startswith(_MAGIC_GIF)
    )


def _strip_pkcs7(data: bytes) -> bytes:
    if not data:
        return data
    pad = data[-1]
    if 1 <= pad <= 16 and len(data) >= pad and data[-pad:] == bytes([pad]) * pad:
        return data[:-pad]
    return data


def decrypt_image(data: bytes) -> bytes:
    """密文 -> 明文。已经是图片则原样返回；解密失败抛 ValueError。"""
    if looks_like_image(data):
        return data
    if not data or len(data) % 16 != 0:
        raise ValueError(f"不是 16 字节对齐的密文（{len(data)}B）")

    try:
        from Crypto.Cipher import AES
    except ImportError as exc:  # pragma: no cover
        raise ValueError("缺少 pycryptodome 依赖，无法解密图片") from exc

    plain = AES.new(KEY, AES.MODE_CBC, KEY).decrypt(data)
    plain = _strip_pkcs7(plain)
    if not looks_like_image(plain):
        raise ValueError("解密结果不是图片，密钥可能已变更")
    return plain
