import json

from panel import (
    check_token,
    html_response,
    json_response,
    parse_http_request,
    render_page,
)


def test_render_page_embeds_nonce_and_endpoints():
    html = render_page("abc123")
    assert isinstance(html, str)
    assert "abc123" in html
    for endpoint in (
        "/state", "/config", "/preset", "/tab", "/activate",
        "/rescan", "/learn", "/pause", "/resume", "/log",
    ):
        assert endpoint in html, f"missing endpoint reference: {endpoint}"
    # The token header must be sent on POSTs.
    assert "X-Autopilot-Token" in html


def test_render_page_nonce_safely_quoted():
    # A nonce with a quote must not break out of the JS string literal.
    html = render_page('a"b')
    assert 'const TOKEN = "a\\"b";' in html


def test_parse_get_request():
    raw = b"GET /state?token=x HTTP/1.1\r\nHost: x\r\n\r\n"
    req = parse_http_request(raw)
    assert req["method"] == "GET"
    assert req["path"] == "/state"
    assert req["query"] == {"token": "x"}
    assert "host" in req["headers"]
    assert req["headers"]["host"] == "x"
    assert req["body"] == ""


def test_parse_post_request_with_json_body():
    payload = json.dumps({"name": "yolo"})
    raw = (
        "POST /preset HTTP/1.1\r\n"
        "Host: localhost\r\n"
        "X-Autopilot-Token: tok\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        "\r\n"
        f"{payload}"
    ).encode("utf-8")
    req = parse_http_request(raw)
    assert req["method"] == "POST"
    assert req["path"] == "/preset"
    assert req["headers"]["x-autopilot-token"] == "tok"
    assert req["body"] == payload
    assert json.loads(req["body"]) == {"name": "yolo"}


def test_parse_request_tolerates_missing_body():
    req = parse_http_request(b"GET / HTTP/1.1\r\n")
    assert req["method"] == "GET"
    assert req["path"] == "/"
    assert req["query"] == {}
    assert req["body"] == ""


def test_check_token():
    assert check_token({"x-autopilot-token": "n"}, {}, "n") is True
    assert check_token({}, {"token": "n"}, "n") is True
    assert check_token({"x-autopilot-token": "bad"}, {"token": "bad"}, "n") is False
    assert check_token({}, {}, "n") is False


def test_json_response():
    resp = json_response({"a": 1})
    assert resp.startswith(b"HTTP/1.1 200")
    head, _, body = resp.partition(b"\r\n\r\n")
    assert b"Content-Type: application/json; charset=utf-8" in head
    assert b"Connection: close" in head
    expected = json.dumps({"a": 1}).encode("utf-8")
    assert b"Content-Length: %d" % len(expected) in head
    assert len(body) == len(expected)
    assert json.loads(body) == {"a": 1}


def test_json_response_status():
    resp = json_response({"error": "no"}, status=404)
    assert resp.startswith(b"HTTP/1.1 404")


def test_html_response():
    resp = html_response("<b>hi</b>")
    assert resp.startswith(b"HTTP/1.1 200")
    head, _, body = resp.partition(b"\r\n\r\n")
    assert b"Content-Type: text/html; charset=utf-8" in head
    assert body == b"<b>hi</b>"
    assert b"Content-Length: 9" in head
