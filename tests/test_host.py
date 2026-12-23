import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from adapters import path_basename
import codex_bridge as bridge
import mcp_server as mcp


class CodexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / ".codex" / "qq2008-chat-data"
        self.provider = dict(id="codex", name="Codex", kind="codex", models=["test-model"],
                             defaultModel="test-model", hasKey=True, keySource="codex", keyHint="OK", baseUrl="")
        probe = patch.object(bridge, "provider", side_effect=lambda: self.provider.copy())
        self.addCleanup(probe.stop)
        probe.start()

    def start(self, client, directory=None):
        store = mcp.QQStore(directory or self.directory)
        server = mcp.McpServer(store, mcp.ChatJobManager(store))
        server.handle_request(dict(id=1, method="initialize", params={"clientInfo": {"name": client}}))
        return server

    def test_host_and_persisted_choice(self):
        with patch.object(mcp, "_probe_agy_status", side_effect=AssertionError("wrong host")):
            server = self.start("codex-desktop")
            result = server._call_tool("open_qq2008", {})["structuredContent"]
            self.assertEqual(result["activeConversation"]["providerId"], "codex")
            self.assertEqual(result["activeConversation"]["model"], "test-model")
            self.assertNotIn("Antigravity", result["activeConversation"]["messages"][0]["content"])
            self.assertEqual(result["state"]["settings"]["activeProviderId"], "codex")
            server.store.save_settings({"activeProviderId": "openai"})
            self.assertEqual(self.start("MCP client").store.get_public_state()["settings"]["activeProviderId"], "openai")

    def test_non_codex_host_keeps_original_provider(self):
        with patch.object(mcp, "_probe_agy_status", return_value=dict(installed=True, loggedIn=True)):
            server = self.start("Antigravity", self.directory.parent.parent / ".gemini" / "qq")
            state = server.store.get_public_state()
            self.assertEqual(state["host"], "antigravity")
            self.assertEqual(state["settings"]["providers"][0]["kind"], "antigravity")
            self.assertNotIn("codex", [p["kind"] for p in state["settings"]["providers"]])

    def test_only_explicit_messages_imported_and_local_tail_preserved(self):
        messages = bridge.messages({"turns": [{"items": [
            {"id":"u", "type":"userMessage", "content":[{"type":"text", "text":"hello"}]},
            {"id":"cmd", "type":"commandExecution", "text":"excluded"},
            {"id":"note", "type":"agentMessage", "phase":"commentary", "text":"excluded"},
            {"id":"answer", "type":"agentMessage", "phase":"final_answer", "text":"world"},
        ]}]})
        self.assertEqual([m["content"] for m in messages], ["hello", "world"])
        server = self.start("Codex")
        def source(*_):
            return {"name":"Project"}, {"name":"Thread"}, messages.copy()
        with patch.object(bridge, "read_workspace", side_effect=source):
            result = server._call_tool("qq_codex_open", {"projectId":"p", "threadId":"t"})["structuredContent"]
            cid = result["conversation"]["id"]
            server.store.append_message(cid, "user", "我", "local")
            messages.append(dict(messages[0], id="late", content="later edit"))
            reopened = server.store.open_codex_copy("p", "t")["conversation"]
            self.assertEqual(reopened["localStartId"], reopened["messages"][-1]["id"])
            self.assertTrue(reopened["hostSyncedAt"])
            self.assertEqual(reopened["id"], cid)
            self.assertEqual([m["content"] for m in reopened["messages"]], ["hello", "world", "local"])

            server.store.save_conversation({"action": "clear", "conversationId": cid})
            synced = server.store.open_codex_copy("p", "t")["conversation"]
            self.assertEqual([m["content"] for m in synced["messages"]], ["hello", "world", "later edit"])

    def test_stream_with_app_server_events(self):
        class Fake:
            events = iter([
                dict(method="item/agentMessage/delta", params=dict(threadId="t", turnId="m", delta="a")),
                dict(method="item/agentMessage/delta", params=dict(threadId="t", turnId="m", delta="b")),
                dict(method="turn/completed", params=dict(threadId="t", turn=dict(id="m",status="completed"))),
            ])

            def call(self, method, params, timeout):
                if method == "thread/start":
                    assert params["sandbox"] == "read-only" and params["ephemeral"] and params["isolatedDynamicTools"]
                    return {"thread":{"id":"t"}}
                assert method == "turn/start" and params["threadId"] == "t"
                return {"turn":{"id":"m"}}

            def receive(self, deadline):
                return next(self.events)

        server = self.start("Codex")
        conv = server._call_tool("open_qq2008", {})["structuredContent"]["activeConversation"]
        conv = server.store.append_message(conv["id"], "user", "我", "测试流式回答")
        self.assertEqual(server.jobs._build_history(conv), [{"role": "user", "content": "测试流式回答"}])
        job = mcp.StreamJob("job", conv["id"], "QQ", "codex", "test-model")
        with patch.object(bridge, "session", return_value=nullcontext(Fake())):
            server.jobs._run_job(job, conv, False)
        self.assertEqual(job.status, "done")
        self.assertEqual(job.content, "ab")
        self.assertEqual(server.store.get_conversation_with_messages(conv["id"])["messages"][-1]["content"], "ab")

    def test_path_basename_handles_windows_and_posix_paths(self):
        self.assertEqual(path_basename(r"C:\demo\proj"), "proj")
        self.assertEqual(path_basename(r"C:\demo\app\\"), "app")
        self.assertEqual(path_basename("/home/demo/repo/"), "repo")
        self.assertEqual(path_basename("/"), "")


if __name__ == "__main__":
    unittest.main()
