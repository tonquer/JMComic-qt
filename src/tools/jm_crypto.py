import base64
import hashlib
from typing import Optional, Tuple, Union

from Cryptodome.Cipher import AES
from Cryptodome.Util.Padding import unpad


class JmCryptoTool:
    """JMComic API 加解密工具（替代外部 jmcomic 包依赖）"""

    APP_TOKEN_SECRET = "18comicAPP"
    APP_TOKEN_SECRET_2 = "18comicAPPContent"
    APP_DATA_SECRET = "185Hcomic3PAPP7R"
    API_DOMAIN_SERVER_SECRET = "diosfjckwpqpdfjkvnqQjsik"

    @classmethod
    def md5hex(cls, key: str) -> str:
        if not isinstance(key, str):
            raise TypeError("key参数需为字符串")
        return hashlib.md5(key.encode("utf-8")).hexdigest()

    @classmethod
    def token_and_tokenparam(
        cls,
        ts: Union[int, str],
        ver: str,
        secret: Optional[str] = None,
    ) -> Tuple[str, str]:
        if secret is None:
            secret = cls.APP_TOKEN_SECRET
        tokenparam = f"{ts},{ver}"
        token = cls.md5hex(f"{ts}{secret}")
        return token, tokenparam

    @classmethod
    def decode_resp_data(
        cls,
        data: Union[str, bytes],
        ts: Union[int, str],
        secret: Optional[str] = None,
    ) -> str:
        """
        解密禁漫接口返回值 (Base64 -> AES-256-ECB -> PKCS7 unpad -> UTF-8)

        :param data: Base64 编码的密文 (str 或 bytes)
        :param ts: 时间戳 (int 或 str)
        :param secret: 密钥，默认使用 APP_DATA_SECRET
        :return: 解密后的 UTF-8 字符串
        """
        if secret is None:
            secret = cls.APP_DATA_SECRET

        data_b64 = base64.b64decode(data)
        key = cls.md5hex(f"{ts}{secret}").encode("utf-8")
        data_aes = AES.new(key, AES.MODE_ECB).decrypt(data_b64)
        raw = unpad(data_aes, AES.block_size)
        return raw.decode("utf-8")
