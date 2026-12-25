"""A provider over real HTTP that answers from a list, for tests that need the wire itself."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USAGE = {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}


def text(content):
    return {
        "id": "gen-1",
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": USAGE,
    }


def tool(name, **arguments):
    call = {
        "id": f"call-{name}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }
    message = {"role": "assistant", "content": None, "tool_calls": [call]}
    return {
        "id": "gen-1",
        "choices": [{"message": message, "finish_reason": "tool_calls"}],
        "usage": USAGE,
    }


def message(content):
    return {
        "id": "msg-1",
        "type": "message",
        "content": [{"type": "text", "text": content}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 5, "output_tokens": 3},
    }


def chat_events(body):
    choice = body["choices"][0]
    delta = dict(choice["message"])
    if delta.get("tool_calls"):
        delta["tool_calls"] = [
            {**item, "index": index} for index, item in enumerate(delta["tool_calls"])
        ]
    return [
        {"id": body["id"], "choices": [{"delta": delta}]},
        {"id": body["id"], "choices": [{"delta": {}, "finish_reason": choice["finish_reason"]}]},
        {"id": body["id"], "choices": [], "usage": body["usage"]},
    ]


def message_events(body):
    block = body["content"][0]
    return [
        {"type": "message_start", "message": {"id": body["id"], "usage": body["usage"]}},
        {"type": "content_block_start", "index": 0, "content_block": {**block, "text": ""}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": block["text"]},
        },
        {"type": "message_delta", "delta": {"stop_reason": body["stop_reason"]}},
        {"type": "message_stop"},
    ]


class FakeProvider(ThreadingHTTPServer):
    """``answers`` holds a reply body, an ``(status, body)`` pair, or ``"cut"`` for a stream that
    stops half way; the last one repeats."""

    daemon_threads = True

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        super().__init__(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    def stop(self):
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        return

    def do_GET(self):
        self._json(200, {"data": [{"id": "model-a"}]})

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, dict(self.headers.items()), payload))
        answers = self.server.answers
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        status, body = answer if isinstance(answer, tuple) else (200, answer)
        if payload.get("stream") and status == 200:
            self._stream(body)
        else:
            self._json(status, body)

    def _json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _stream(self, body):
        cut = body == "cut"
        found = text("half") if cut else body
        events = message_events(found) if found.get("type") == "message" else chat_events(found)
        data = "".join(f"data: {json.dumps(item)}\n\n" for item in events[: 1 if cut else None])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        raw = data.encode()
        self.wfile.write(f"{len(raw):x}\r\n".encode() + raw + b"\r\n")
        if cut:
            self.close_connection = True
        else:
            self.wfile.write(b"0\r\n\r\n")
