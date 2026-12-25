"""内部 token 的文件读取语义（与 Java 侧 FileInternalTokenSource 对称）。

核心约束：文件是唯一默认来源；显式环境变量优先；文件被改写后重新读取；
读不到时返回空串（由调用方返回 503），绝不抛异常。
"""
import pytest

from core import internal_token


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """每个用例都指向独立文件，避免读到开发机上真实的 .secrets"""
    from core.config import config

    monkeypatch.setattr(internal_token, "TOKEN_FILE", tmp_path / "internal-token")
    monkeypatch.setattr(config, "INTERNAL_TOKEN", "", raising=False)
    internal_token.reset_cache()
    yield
    internal_token.reset_cache()


def test_missing_file_returns_empty():
    assert internal_token.get_internal_token() == ""


def test_reads_and_strips_file():
    internal_token.TOKEN_FILE.write_text("  file-token  \n", encoding="utf-8")

    assert internal_token.get_internal_token() == "file-token"


def test_explicit_env_wins_over_file():
    from core.config import config

    internal_token.TOKEN_FILE.write_text("file-token", encoding="utf-8")
    config.INTERNAL_TOKEN = "env-token"

    assert internal_token.get_internal_token() == "env-token"


def test_reloads_after_file_changed():
    internal_token.TOKEN_FILE.write_text("first", encoding="utf-8")
    assert internal_token.get_internal_token() == "first"

    internal_token.TOKEN_FILE.write_text("second", encoding="utf-8")
    # mtime 精度在部分文件系统上只有秒级，强制推进一次
    import os

    stat = os.stat(internal_token.TOKEN_FILE)
    os.utime(internal_token.TOKEN_FILE, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))

    assert internal_token.get_internal_token() == "second"


def test_blank_file_returns_empty():
    internal_token.TOKEN_FILE.write_text("   \n", encoding="utf-8")

    assert internal_token.get_internal_token() == ""


def test_unreadable_path_returns_empty(tmp_path, monkeypatch):
    target = tmp_path / "a-directory"
    target.mkdir()
    monkeypatch.setattr(internal_token, "TOKEN_FILE", target)
    internal_token.reset_cache()

    assert internal_token.get_internal_token() == ""


def test_rotation_even_if_mtime_is_unchanged():
    import os

    internal_token.TOKEN_FILE.write_text("first-token", encoding="utf-8")
    old = internal_token.TOKEN_FILE.stat()
    assert internal_token.get_internal_token() == "first-token"
    internal_token.TOKEN_FILE.write_text("other-token", encoding="utf-8")
    os.utime(internal_token.TOKEN_FILE, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert internal_token.get_internal_token() == "other-token"


def test_invalid_utf8_fails_closed():
    internal_token.TOKEN_FILE.write_bytes(bytes([0xff]))
    assert internal_token.get_internal_token() == ""
