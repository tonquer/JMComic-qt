import base64
import hashlib
import json
from typing import Any, Dict, Optional, Tuple, Union

from Cryptodome.Cipher import AES
from Cryptodome.Util.Padding import unpad


class JmCryptoTool:
    APP_TOKEN_SECRET_2 = "18comicAPPContent"
    APP_DATA_SECRET = "185Hcomic3PAPP7R"
    API_DOMAIN_SERVER_SECRET = "diosfjckwpqpdfjkvnqQjsik"
    BACKUP_HOST_CODE = (
        "X+bnzYIcwF6C7Rd3T7njPM0aeKgOoB+o/+lwS/klMzdv/yrVPk0UikahXv/MGxHqaSCwOCfGQjX0QpMp"
        "Sxvr4+vsg/4ohUY8jspsJ7gSoQU5ANBMM99J2WtKxGgIBLq9PjCaS/34KK9HSiLJdaXz40oGSEHkBl8L"
        "0tTfPRC+dmPlp2CJ/97anZkSqForX+hTFgVoS0BZl/gXUQdF2njjAjgJwg13qbTJd3QB0CExaztlrC1Z"
        "1QGhXNjxM0Zk5v8i8JoPtTe7LWW55r96oLJrDOG60uspZxlV+Jp3FOdRXFH++Mann1Vo88iv9kbTa1f1"
        "FkaUCEgPpxNKmnCpnNUhNgCZExIlg7RcQQ6Ru+ys1D4+GAhA3Z1gUDMsYIit/bD8H30ZoBip59iW0Nx4"
        "haPYM5Pb9GyYRAkIJfQRP46w1JQXMPir0MCxMnvFahb0xzOULRx+WBrOe/oMKD1Dsohhxw=="
    )

    APP_VERSION_DEFAULT = "2.1.17"
    APP_DATA_SECRET_FALLBACKS = (APP_DATA_SECRET, APP_TOKEN_SECRET_2)

    SCRAMBLE_ID_DEFAULT = 220980
    SCRAMBLE_BOUNDARY_1 = 268850
    SCRAMBLE_BOUNDARY_3 = 421926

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
            secret = cls.APP_DATA_SECRET
        tokenparam = f"{ts},{ver}"
        token = cls.md5hex(f"{ts}{secret}")
        return token, tokenparam

    @classmethod
    def token_and_tokenparam_v3(
        cls,
        ts: Union[int, str],
        ver: str = APP_VERSION_DEFAULT,
    ) -> Tuple[str, str]:
        return cls.token_and_tokenparam(ts, ver, secret=cls.APP_DATA_SECRET)

    @classmethod
    def _decrypt_aes_ecb(cls, data_b64: bytes, key_material: str) -> str:
        key = cls.md5hex(key_material).encode("utf-8")
        data_aes = AES.new(key, AES.MODE_ECB).decrypt(data_b64)
        raw = unpad(data_aes, AES.block_size)
        return raw.decode("utf-8")

    @classmethod
    def decode_resp_data(
        cls,
        data: Union[str, bytes],
        ts: Union[int, str],
        secret: Optional[str] = None,
    ) -> str:
        if data is None or data == "" or data == b"":
            return ""

        data_b64 = base64.b64decode(data)
        if secret is not None:
            return cls._decrypt_aes_ecb(data_b64, f"{ts}{secret}")

        first_err: Optional[Exception] = None
        for sec in cls.APP_DATA_SECRET_FALLBACKS:
            try:
                return cls._decrypt_aes_ecb(data_b64, f"{ts}{sec}")
            except (ValueError, UnicodeDecodeError) as es:
                if first_err is None:
                    first_err = es
        assert first_err is not None
        raise first_err

    @classmethod
    def decode_host_config(cls, data: Union[str, bytes]) -> Dict[str, Any]:
        if isinstance(data, bytes):
            cleaned: Union[str, bytes] = data.strip()
        elif isinstance(data, str):
            cleaned = data.strip()
        else:
            raise TypeError("host config data must be str or bytes")
        if not cleaned:
            raise ValueError("empty host config data")
        raw = cls.decode_resp_data(cleaned, "", cls.API_DOMAIN_SERVER_SECRET)
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("host config payload must be a JSON object")
        return parsed

    @classmethod
    def get_backup_host_config(cls) -> Dict[str, Any]:
        return cls.decode_host_config(cls.BACKUP_HOST_CODE)

    @classmethod
    def get_segmentation_num(
        cls,
        eps_id: Union[int, str],
        scramble_id: Union[int, str],
        picture_name: str,
    ) -> int:
        eps_int = int(eps_id)
        scramble_int = int(scramble_id)
        if eps_int < scramble_int:
            return 0
        if eps_int < cls.SCRAMBLE_BOUNDARY_1:
            return 10

        digest = cls.md5hex(f"{eps_int}{picture_name}")
        code = ord(digest[-1])
        if eps_int >= cls.SCRAMBLE_BOUNDARY_3:
            code %= 8
        else:
            code %= 10
        return code * 2 + 2
