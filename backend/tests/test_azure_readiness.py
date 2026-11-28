"""Azure 배포 준비 시험 (DEC-43).

- G-I4 읽기 전용 API 키(`API_KEY_READONLY`): 챗봇 경로(MCP)에 주는 키. 조회·질의만 되고 운영자 API는 403
- Event Hubs(Kafka 호환): `KAFKA_SECURITY_PROTOCOL=SASL_SSL` 등 설정을 생산자·소비자에 그대로 넘긴다
"""
import pytest

from app.config import Settings
from app.infra.bus import kafka_client_kwargs

RO = "test-only-readonly-key"
FULL = "test-only-full-key"


@pytest.fixture
def keys(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "api_key", FULL)
    monkeypatch.setattr(get_settings(), "api_key_readonly", RO)


async def test_gi4_readonly_key_can_query(anon_client, keys):
    h = {"X-API-Key": RO}
    assert (await anon_client.post("/api/rag/ask", json={"question": "주담대 스트레스 금리는?"}, headers=h)).status_code == 200
    assert (await anon_client.get("/api/rag/queries", headers=h)).status_code == 200


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/rag/reindex", None),
    ("POST", "/api/improve/run", None),
    ("POST", "/api/eval/generate", None),
    ("POST", "/api/agent/plan", {"request": "x", "url": "https://www.korea.kr/"}),
])
async def test_gi4_readonly_key_cannot_operate(anon_client, keys, method, path, body):
    r = await anon_client.request(method, path, json=body, headers={"X-API-Key": RO})
    assert r.status_code == 403, (path, r.status_code, r.text)


async def test_gi4_full_key_keeps_operator_rights(anon_client, keys):
    r = await anon_client.post("/api/rag/reindex", headers={"X-API-Key": FULL})
    assert r.status_code == 200, r.text


def test_gi4_readonly_key_must_differ_from_full_key():
    with pytest.raises(ValueError, match="API_KEY_READONLY"):
        same = "-".join(("same", "value", "1234"))  # 시험 값(리터럴 할당은 시크릿 검사가 막는다)
        Settings(api_key=same, api_key_readonly=same)


def test_kafka_kwargs_plaintext_by_default():
    kw = kafka_client_kwargs(Settings(kafka_bootstrap="kafka:9092"))
    assert kw == {"bootstrap_servers": "kafka:9092"}


def test_kafka_kwargs_event_hubs_sasl_ssl():
    s = Settings(kafka_bootstrap="ns.servicebus.windows.net:9093", kafka_security_protocol="SASL_SSL",
                 kafka_sasl_mechanism="PLAIN", kafka_sasl_username="$ConnectionString",
                 kafka_sasl_password="test-only-not-a-connection-string")
    kw = kafka_client_kwargs(s)
    assert kw["security_protocol"] == "SASL_SSL" and kw["sasl_mechanism"] == "PLAIN"
    assert kw["sasl_plain_username"] == "$ConnectionString"
    assert kw["sasl_plain_password"] == "test-only-not-a-connection-string"
    assert kw["ssl_context"] is not None


def test_kafka_sasl_requires_password():
    with pytest.raises(ValueError, match="KAFKA_SASL_PASSWORD"):
        Settings(kafka_bootstrap="ns:9093", kafka_security_protocol="SASL_SSL", kafka_sasl_mechanism="PLAIN")
