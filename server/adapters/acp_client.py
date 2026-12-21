"""Reusable Agent Client Protocol (ACP) JSON-RPC 2.0 stdio client.

Designed to be shared by ACP-compatible hosts such as OpenCode (`opencode acp`)
and DeepSeek Harness (`dsh --profile acp`).
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import threading
import time
from typing import Any, Callable

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def extract_acp_text(update: dict[str, Any]) -> str:
    """Extract text content from an ACP `session/update` payload."""
    content = update.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        if content.get("type") in (None, "text") and isinstance(content.get("text"), str):
            return content["text"]
        return ""
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in (None, "text") and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts)
    if isinstance(update.get("text"), str):
        return update["text"]
    return ""


class AcpRpc:
    """Minimal threaded JSON-RPC 2.0 stdio client for ACP agents."""

    def __init__(self, proc: subprocess.Popen[str]) -> None:
        self.proc = proc
        self.seq = 0
        self.inbox: Queue[dict[str, Any] | None] = Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        try:
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    self.inbox.put(json.loads(raw))
                except json.JSONDecodeError:
                    continue
        except Exception:
            pass
        finally:
            self.inbox.put(None)

    def send(self, packet: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        payload = {"jsonrpc": "2.0", **packet}
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _handle_server_request(self, packet: dict[str, Any]) -> None:
        method = packet.get("method")
        req_id = packet.get("id")
        if method == "session/request_permission":
            # QQ 2008 chat surface is non-destructive; cancel privileged tool requests.
            self.send({
                "id": req_id,
                "result": {"outcome": {"outcome": "cancelled"}},
            })
        else:
            self.send({
                "id": req_id,
                "error": {"code": -32601, "message": f"Unsupported client request: {method}"},
            })

    def receive(self, deadline: float, poll_interval: float | None = None) -> dict[str, Any] | None:
        remaining = max(0.0, deadline - time.monotonic())
        wait_for = min(remaining, poll_interval) if poll_interval is not None else remaining
        try:
            packet = self.inbox.get(timeout=wait_for)
        except Empty:
            if poll_interval is not None and time.monotonic() < deadline:
                return None
            raise RuntimeError("ACP 响应超时") from None
        if packet is None:
            raise RuntimeError("ACP 进程已退出")
        if "method" in packet and "id" in packet:
            self._handle_server_request(packet)
        return packet

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float = 30.0,
        on_notification: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        self.seq += 1
        req_id = self.seq
        self.send({"id": req_id, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        cancel_sent = False
        cancel_grace_deadline: float | None = None
        poll_interval = 0.15 if cancel_event is not None else None
        while True:
            if cancel_event is not None and cancel_event.is_set():
                if not cancel_sent:
                    cancel_sent = True
                    cancel_grace_deadline = min(deadline, time.monotonic() + 2.5)
                    if on_cancel is not None:
                        try:
                            on_cancel()
                        except Exception:
                            pass
                elif cancel_grace_deadline is not None and time.monotonic() >= cancel_grace_deadline:
                    return {"stopReason": "cancelled"}
            eff_deadline = cancel_grace_deadline if cancel_grace_deadline is not None else deadline
            try:
                packet = self.receive(eff_deadline, poll_interval=poll_interval)
            except RuntimeError:
                if cancel_sent:
                    return {"stopReason": "cancelled"}
                raise
            if packet is None:
                continue
            if "method" in packet and "id" not in packet:
                if on_notification is not None:
                    on_notification(packet)
                continue
            if packet.get("id") != req_id or "method" in packet:
                continue
            if "error" in packet:
                err = packet["error"]
                msg = err.get("message", "调用失败") if isinstance(err, dict) else str(err)
                raise RuntimeError(f"ACP {method}: {msg}")
            return packet.get("result") or {}


def supports_session_delete(init_res: dict[str, Any] | None) -> bool:
    caps = (init_res or {}).get("agentCapabilities") if isinstance(init_res, dict) else None
    sess_caps = caps.get("sessionCapabilities") if isinstance(caps, dict) else None
    return isinstance(sess_caps, dict) and isinstance(sess_caps.get("delete"), dict)


def _terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except Exception:
            pass
    if proc.poll() is None:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=5,
                    creationflags=FLAGS,
                )
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        else:
            try:
                proc.terminate()
            except Exception:
                pass
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            proc.wait(timeout=3)
        except Exception:
            pass


@contextmanager
def acp_session(
    cmd: list[str],
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    job: Any = None,
    init_timeout: float = 15.0,
):
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        creationflags=FLAGS,
        cwd=str(cwd or Path.home()),
        env=env,
    )
    if job is not None:
        with job.lock:
            job.proc = proc
    rpc: AcpRpc | None = None
    try:
        rpc = AcpRpc(proc)
        init_res = rpc.call(
            "initialize",
            {"protocolVersion": 1, "clientCapabilities": {}},
            timeout=init_timeout,
        )
        yield rpc, init_res
    finally:
        _terminate_process_tree(proc)
        if rpc is not None:
            rpc._reader.join(timeout=2.0)
        if proc.stdout is not None and (rpc is None or not rpc._reader.is_alive()):
            try:
                proc.stdout.close()
            except Exception:
                pass
        if job is not None:
            with job.lock:
                job.proc = None
