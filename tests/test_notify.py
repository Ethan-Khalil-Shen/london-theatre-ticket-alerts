from datetime import datetime, timezone

from ticketbot.notify import Notifier

UTC = timezone.utc


class FakeResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code
        self.text = ""


class FakeClient:
    """代替 httpx.Client，记下发出去的请求。"""

    def __init__(self, status_code: int = 200):
        self.status_code = status_code
        self.calls: list[tuple[str, str, dict | None]] = []

    def request(self, method, url, json=None):
        self.calls.append((method, url, json))
        return FakeResponse(self.status_code)


def test_send_posts_json_to_server_root():
    client = FakeClient()
    n = Notifier("https://ntfy.example/", "t", client=client)
    assert n.send("标题", "正文", url="https://x.example", priority="high", tags=("zap",))
    method, url, payload = client.calls[0]
    assert (method, url) == ("POST", "https://ntfy.example/")
    assert payload == {
        "topic": "t", "title": "标题", "message": "正文", "priority": 4, "tags": ["zap"],
        "click": "https://x.example", "actions": [{"action": "view", "label": "打开链接", "url": "https://x.example"}],
    }


def test_schedule_adds_delay_and_sequence_id():
    client = FakeClient()
    at = datetime(2026, 12, 7, 9, 55, tzinfo=UTC)
    n = Notifier("https://ntfy.example", "t", client=client)
    assert n.schedule("标题", "正文", at=at, sequence_id="tbabc123")
    method, url, payload = client.calls[0]
    assert (method, url) == ("POST", "https://ntfy.example/")
    assert payload["delay"] == str(int(at.timestamp()))
    assert payload["sequence_id"] == "tbabc123"
    assert payload["topic"] == "t" and payload["title"] == "标题"


def test_cancel_deletes_by_sequence_id_and_treats_missing_as_done():
    client = FakeClient(status_code=404)
    n = Notifier("https://ntfy.example", "t", client=client)
    assert n.cancel("tbabc123")
    assert client.calls == [("DELETE", "https://ntfy.example/t/tbabc123", None)]


def test_bad_request_is_not_retried():
    client = FakeClient(status_code=400)
    n = Notifier("https://ntfy.example", "t", client=client, retries=3)
    assert not n.send("标题", "正文")
    assert len(client.calls) == 1
