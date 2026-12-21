"""Local Codex App Server adapter for QQ. Never reads auth or session files."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
import threading
import time

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def detect_host(client, data_dir):
    from adapters import detect_host as _detect_host
    return _detect_host(client, data_dir)


def executable():
    for path in (os.getenv("CODEX_APP_RUNTIME_CLI_PATH"), shutil.which("codex.exe"),
                 shutil.which("codex"), os.getenv("QQ2008_CODEX_BIN")):
        if path and Path(path).is_file():
            return path
    raise RuntimeError("未找到 Codex CLI，请检查 Codex 安装或 QQ2008_CODEX_BIN。")


class Rpc:
    def __init__(self, proc):
        self.proc = proc
        self.seq = 0
        self.inbox = Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.inbox.put(json.loads(line))
        finally:
            self.inbox.put(None)

    def send(self, packet):
        self.proc.stdin.write(json.dumps(packet, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def receive(self, deadline):
        try:
            packet = self.inbox.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise RuntimeError("Codex 响应超时") from None
        if packet is None:
            raise RuntimeError("Codex 进程已退出")
        if "method" in packet and "id" in packet:
            self.send({"id": packet["id"], "error": {"code": -32601, "message": "Unsupported request"}})
        return packet

    def call(self, method, params=None, timeout=12):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        while True:
            packet = self.receive(deadline)
            if packet.get("id") != self.seq or "method" in packet:
                continue
            if "error" in packet:
                raise RuntimeError(f"Codex {method}: {packet['error'].get('message', '调用失败')}")
            return packet["result"]

    def pages(self, method, **params):
        cursor = None
        while True:
            page = self.call(method, dict(params, limit=100, cursor=cursor))
            yield from page["data"]
            cursor = page.get("nextCursor")
            if not cursor:
                break


@contextmanager
def session(job=None):
    proc = subprocess.Popen(
        [executable(), "app-server", "--stdio", "-c", "mcp_servers.qq2008_chat.enabled=false"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        encoding="utf-8", creationflags=FLAGS, cwd=Path.home(),
    )
    if job:
        with job.lock:
            job.proc = proc
    try:
        rpc = Rpc(proc)
        rpc.call("initialize", {"clientInfo": {"name": "qq2008", "version": "1.3.0"},
                                "capabilities": {"experimentalApi": True}})
        rpc.send({"method": "initialized"})
        yield rpc
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=5)
        proc.stdin.close()
        proc.stdout.close()
        if job:
            with job.lock:
                job.proc = None


def provider():
    models, default, ready = [], "auto", False
    try:
        status = subprocess.run([executable(), "login", "status"], capture_output=True,
                                timeout=5, creationflags=FLAGS)
        ready = status.returncode == 0
        hint = "使用本机 Codex 登录状态" if ready else "请先运行 codex login"
        with session() as rpc:
            catalog = list(rpc.pages("model/list"))
            models = [m["id"] for m in catalog if not m.get("hidden")]
            config = rpc.call("config/read")["config"]
            default = config.get("model") or next((m["id"] for m in catalog if m.get("isDefault")), "auto")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        hint = str(exc)
        ready = False
    if default not in models:
        models.insert(0, default)
    return dict(id="codex", kind="codex", name="Codex", baseUrl="", defaultModel=default,
                models=models, hasKey=ready, keySource="codex" if ready else "none", keyHint=hint)


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def catalog(rpc):
    projects = []
    for p in rpc.pages("project/list"):
        paths = [root["path"] for root in p["roots"] if root.get("path")]
        if paths:
            projects.append(dict(id=p["id"], name=p["name"], paths=paths, threads=[]))
    by_id = {p["id"]: p for p in projects}
    by_dir = {_norm(path): p for p in projects for path in p["paths"]}
    active = by_dir.get(_norm(os.getcwd()))
    for t in rpc.pages("thread/list", archived=False, currentAccountOnly=True, useStateDbOnly=True):
        project = by_id.get(t["projectId"]) if t.get("projectId") else by_dir.get(_norm(t["cwd"]))
        if not project or t.get("ephemeral") or t.get("parentThreadId"):
            continue
        if t["id"] == os.getenv("CODEX_THREAD_ID"):
            active = project
        project["threads"].append(dict(id=t["id"], name=t.get("name") or "未命名对话"))
    return {"projects": projects, "activeId": active["id"] if active else None}


def messages(thread):
    # Only the user's text and final assistant answers belong in the QQ transcript.
    result = []
    for turn in thread.get("turns", []):
        stamp = turn.get("startedAt") or thread.get("createdAt") or 0
        for item in turn.get("items", []):
            if item["type"] == "userMessage":
                text = "\n".join(x["text"] for x in item["content"] if x["type"] == "text")
                role = "user"
            elif item["type"] == "agentMessage" and item.get("phase") in (None, "final_answer", "finalAnswer"):
                text, role = item["text"], "assistant"
            else:
                continue
            if text.strip():
                result.append(dict(id=item["id"], role=role, sender="我" if role == "user" else "Codex",
                                   content=text, time=datetime.fromtimestamp(stamp).strftime("%H:%M:%S"),
                                   timestamp=stamp, origin="codex"))
    return result


def read_workspace(project_id, thread_id):
    with session() as rpc:
        workspace = catalog(rpc)
        project = next((p for p in workspace["projects"] if p["id"] == project_id), None)
        if not project:
            raise ValueError("工作区不可用，请刷新")
        if not thread_id:
            return project, None, []
        thread = next((t for t in project["threads"] if t["id"] == thread_id), None)
        if not thread:
            raise ValueError("此对话不属于当前工作区或已归档")
        data = rpc.call("thread/read", dict(threadId=thread_id, includeTurns=True), 30)
        return project, thread, messages(data["thread"])


def start_chat(rpc, model, prompt, cwd):
    # The chat surface never runs project commands or writes back to desktop threads.
    params = dict(ephemeral=True, isolatedDynamicTools=True, dynamicTools=[], environments=[],
                  sandbox="read-only", approvalPolicy="never", cwd=str(cwd),
                  baseInstructions="You are Codex, a helpful assistant in QQ 2008. Reply in the user's language.",
                  developerInstructions=prompt or "Answer the user directly.")
    if model and model != "auto":
        params["model"] = model
    return rpc.call("thread/start", params, 30)["thread"]["id"]


def stream(job, conv, history):
    if not history:
        raise ValueError("缺少消息内容")
    cwd = Path.home()
    with session(job) as rpc:
        if conv.get("codexProjectId"):
            project = next((p for p in rpc.pages("project/list") if p["id"] == conv["codexProjectId"]), None)
            if not project or not project["roots"]:
                raise ValueError("Codex 工作区已失效，请刷新")
            cwd = Path(project["roots"][0]["path"])
        thread = start_chat(rpc, job.model, conv.get("systemPrompt", ""), cwd)
        text = history[-1]["content"]
        if len(history) > 1:
            text = ("以下是对话历史，仅作上下文参考。\n" + json.dumps(history[:-1], ensure_ascii=False)
                    + "\n当前用户消息\n" + text)
        if job.cancel_event.is_set():
            return
        turn = rpc.call("turn/start", {"threadId": thread, "input": [
            {"type": "text", "text": text, "text_elements": []}]}, 30)["turn"]
        deadline = time.monotonic() + 300
        while not job.cancel_event.is_set():
            packet = rpc.receive(deadline)
            method, params = packet.get("method"), packet.get("params") or {}
            if params.get("threadId") != thread or params.get("turnId", turn["id"]) != turn["id"]:
                continue
            if method == "item/agentMessage/delta":
                with job.lock:
                    job.content += params["delta"]
            elif method == "item/completed":
                item = params["item"]
                if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                    with job.lock:
                        job.content = item["text"]
            elif method == "turn/completed" and params["turn"]["id"] == turn["id"]:
                final = params["turn"]
                if final["status"] != "completed":
                    raise RuntimeError((final.get("error") or {}).get("message") or "Codex 回复中断")
                if not job.content:
                    raise RuntimeError("Codex 未返回回复")
                return
