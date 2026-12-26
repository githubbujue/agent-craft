from pathlib import Path
import base64,hashlib,hmac,json,time
import pytest
from core import jwt_secret,auth

ONE="synthetic-only-shared-key-A0123456789abcdef-ABCDEFGHIJKLM"
TWO="synthetic-only-rotated-key-B0123456789abcdef-NOPQRSTUVWXYZ"

def file(tmp_path):
    private=tmp_path/".secrets";private.mkdir()
    return private/"jwt-secret.local"

def test_native_shared_file_and_absolute_override(tmp_path):
    p=file(tmp_path);p.write_bytes((ONE+"\r\n").encode("ascii"))
    assert jwt_secret.resolve_jwt_secret({},tmp_path)==ONE
    assert jwt_secret.resolve_jwt_secret({"JWT_SECRET_FILE":str(p)},tmp_path)==ONE

def test_explicit_environment_wins_invalid_never_falls_back(tmp_path):
    p=file(tmp_path);p.write_text(ONE,encoding="ascii")
    assert jwt_secret.resolve_jwt_secret({"JWT_SECRET":TWO,"JWT_SECRET_FILE":str(p)},tmp_path)==TWO
    for environment in ({"JWT_SECRET":""},{"JWT_SECRET":"short"},{"JWT_SECRET_FILE":"relative"},{"JWT_SECRET_FILE":str(tmp_path/"missing")}):
        with pytest.raises(RuntimeError):jwt_secret.resolve_jwt_secret(environment,tmp_path)

def test_missing_short_weak_multiline_fail_closed(tmp_path):
    p=file(tmp_path)
    with pytest.raises(RuntimeError):jwt_secret.resolve_jwt_secret({},tmp_path)
    for wrong in ("","short","x"*60,ONE+"\n"+TWO,ONE+" ",ONE+"\n\n"):
        p.write_text(wrong,encoding="ascii")
        with pytest.raises(RuntimeError):jwt_secret.resolve_jwt_secret({},tmp_path)

def issue(secret):
    enc=lambda b:base64.urlsafe_b64encode(b).rstrip(b"=")
    header=enc(b'{"alg":"HS256","typ":"JWT"}')
    claims={"sub":"9","userId":9,"role":"USER","exp":int(time.time())+60,"tokenType":"access","credentialStamp":auth.credential_stamp("USER",9,"synthetic-stored",secret)}
    payload=enc(json.dumps(claims).encode("utf8"))
    unsigned=header+b"."+payload
    return (unsigned+b"."+enc(hmac.new(secret.encode("ascii"),unsigned,hashlib.sha256).digest())).decode("ascii")

def test_secret_is_frozen_until_restart_and_old_token_rejected(monkeypatch,tmp_path):
    p=file(tmp_path);p.write_text(ONE,encoding="ascii")
    monkeypatch.delenv("JWT_SECRET",raising=False)
    monkeypatch.setenv("JWT_SECRET_FILE",str(p))
    monkeypatch.setattr(jwt_secret,"_ACTIVE_SECRET",None)
    monkeypatch.setattr(auth,"_lookup_stored_password",lambda role,id:"synthetic-stored")
    jwt_secret.initialize_jwt_secret()
    old=issue(ONE);assert auth.verify_access_credentials(old)["userId"]==9
    p.write_text(TWO,encoding="ascii")
    # Merely editing the file cannot split live processes: cached until restart.
    assert auth.verify_access_credentials(old)["userId"]==9
    with pytest.raises(ValueError):auth.verify_access_credentials(issue(TWO))
    monkeypatch.setattr(jwt_secret,"_ACTIVE_SECRET",None)
    jwt_secret.initialize_jwt_secret()
    with pytest.raises(ValueError):auth.verify_access_credentials(old)
    assert auth.verify_access_credentials(issue(TWO))["userId"]==9
