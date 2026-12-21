import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import adapters
from adapters import opencode_adapter as oc
from adapters.acp_client import AcpRpc
import mcp_server as mcp


class HostDetectionTests(unittest.TestCase):
    def test_detect_host_matrix(self):
        clean_env = {k: v for k, v in os.environ.items() if k not in ("ANTIGRAVITY_LS_ADDRESS", "CODEX_THREAD_ID", "OPENCODE_SERVER_URL", "OPENCODE", "QQ2008_HOST")}
        with patch.dict(os.environ, clean_env, clear=True):
            self.assertEqual(adapters.detect_host({"name": "Antigravity"}, Path("/tmp/x")), "antigravity")
            self.assertEqual(adapters.detect_host({"name": "codex-desktop"}, Path("/tmp/x")), "codex")
            self.assertEqual(adapters.detect_host({"name": "opencode-tui"}, Path("/tmp/x")), "opencode")
            self.assertEqual(adapters.detect_host({"name": "WorkBuddy"}, Path("/tmp/.gemini/x")), "workbuddy")
            self.assertEqual(adapters.detect_host({"name": "deepseek-harness"}, Path("/tmp/x")), "deepseek")
            self.assertEqual(adapters.detect_host({"name": "dsh-mcp-client"}, Path("/tmp/x")), "deepseek")
            self.assertEqual(adapters.detect_host({}, Path("/tmp/.dsh/qq2008")), "deepseek")
            self.assertEqual(adapters.detect_host({}, Path("/tmp/.opencode/qq2008")), "opencode")
            self.assertEqual(adapters.detect_host({}, Path("/tmp/.codex/qq2008")), "codex")
            self.assertEqual(adapters.detect_host({}, Path("/tmp/.gemini/qq2008")), "antigravity")
            self.assertEqual(adapters.detect_host({}, Path("/tmp/.workbuddy/qq2008")), "workbuddy")
            self.assertEqual(adapters.detect_host({}, Path("/tmp/unknown")), "generic")
            self.assertEqual(adapters.detect_host({"name": "codex"}, Path("/tmp/x"), forced_host="opencode"), "opencode")


class OpenCodeAdapterTests(unittest.TestCase):
    def test_provider_parses_models(self):
        fake_proc = MagicMock(returncode=0, stdout="opencode/mimo-v2.6-flash-free\nnoise line\nopencode/big-pickle\nopencode/mimo-v2.6-flash-free\n", stderr="")
        with patch.object(oc, "executable", return_value="opencode-cli.exe"), patch.object(oc.subprocess, "run", return_value=fake_proc):
            prov = oc.OpenCodeAdapter().provider()
        self.assertTrue(prov["hasKey"])
        self.assertEqual(prov["kind"], "opencode")
        self.assertEqual(prov["models"], ["opencode/mimo-v2.6-flash-free", "opencode/big-pickle"])
        self.assertEqual(prov["defaultModel"], "opencode/mimo-v2.6-flash-free")

    def test_catalog_handles_repeating_cursor_and_sorts_messages(self):
        class FakeClient:
            def __init__(self):
                self.session_calls = 0

            def get_json(self, path, timeout=15.0):
                if path == "/api/project":
                    return [{"id": "p1", "canonical": r"C:\demo\proj", "sandboxes": [], "time": {"active": 200}}]
                if path.startswith("/api/session/s1/message"):
                    return {
                        "data": [
                            {"id": "m_idle", "type": "idle", "time": {"created": 3000}},
                            {
                                "id": "m_asst",
                                "type": "assistant",
                                "time": {"created": 2000},
                                "model": {"id": "mimo", "providerID": "opencode"},
                                "content": [
                                    {"type": "reasoning", "text": "thinking"},
                                    {"type": "text", "text": "final answer"},
                                    {"type": "tool", "name": "read"},
                                ],
                            },
                            {"id": "m_user", "type": "user", "time": {"created": 1000}, "text": "hello"},
                        ],
                        "cursor": {"next": "same-cursor"},
                    }
                if path.startswith("/api/session"):
                    self.session_calls += 1
                    return {
                        "data": [
                            {"id": "s1", "projectID": "p1", "title": "Main", "time": {"updated": 200}},
                            {"id": "s_sub", "projectID": "p1", "parentID": "s1", "title": "Child", "time": {"updated": 300}},
                            {"id": "s_arch", "projectID": "p1", "title": "Old", "time": {"updated": 100, "archived": 1}},
                        ],
                        "cursor": {"next": "repeat-me"},
                    }
                raise AssertionError(f"unexpected path {path}")

        client = FakeClient()
        cat = oc.build_catalog(client)
        self.assertEqual(client.session_calls, 2)  # stopped once cursor repeated / no new ids
        self.assertEqual(cat["activeId"], "p1")
        self.assertEqual(cat["projects"][0]["threads"], [{"id": "s1", "name": "Main"}])
        with patch.object(oc, "api_session", return_value=nullcontext(client)):
            proj, thread, msgs = oc.OpenCodeAdapter().read_workspace("p1", "s1")
        self.assertEqual(proj["name"], "proj")
        self.assertEqual(thread["id"], "s1")
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant"])
        self.assertEqual(msgs[0]["content"], "hello")
        self.assertEqual(msgs[1]["content"], "final answer")
        self.assertEqual(msgs[1]["reasoning"], "thinking")
        self.assertEqual(msgs[1]["origin"], "opencode")

    def test_stream_sets_plan_mode_handles_chunks_and_deletes_session(self):
        calls = []

        class FakeRpc:
            def call(self, method, params=None, timeout=30, on_notification=None, cancel_event=None, on_cancel=None):
                calls.append((method, params))
                if method == "session/new":
                    return {
                        "sessionId": "ses_tmp",
                        "configOptions": [
                            {"id": "mode", "options": [{"value": "build"}, {"value": "plan"}]},
                            {"id": "model", "options": [{"value": "opencode/mimo-v2.6-flash-free"}]},
                        ],
                    }
                if method == "session/prompt":
                    on_notification({"method": "session/update", "params": {"sessionId": "ses_tmp", "update": {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "r1"}}}})
                    on_notification({"method": "session/update", "params": {"sessionId": "ses_tmp", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "hi "}}}})
                    on_notification({"method": "session/update", "params": {"sessionId": "ses_tmp", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "there"}}}})
                    return {"stopReason": "end_turn"}
                return {}

            def send(self, packet):
                calls.append(("notify:" + packet.get("method", ""), packet.get("params")))

        job = mcp.StreamJob("j1", "c1", "OC", "opencode", "opencode/mimo-v2.6-flash-free")
        with patch.object(oc, "executable", return_value="opencode-cli.exe"), patch.object(oc, "acp_session", return_value=nullcontext((FakeRpc(), {}))):
            oc.OpenCodeAdapter().stream(job, {"systemPrompt": "be brief"}, [{"role": "user", "content": "ping"}])
        self.assertEqual(job.reasoning, "r1")
        self.assertEqual(job.content, "hi there")
        methods = [c[0] for c in calls]
        self.assertEqual(methods, ["session/new", "session/set_config_option", "session/set_config_option", "session/prompt", "session/delete"])
        self.assertEqual(calls[1][1]["value"], "plan")
        self.assertEqual(calls[2][1]["value"], "opencode/mimo-v2.6-flash-free")

    def test_acp_permission_request_is_cancelled(self):
        sent = []
        rpc = AcpRpc.__new__(AcpRpc)
        rpc.send = sent.append
        rpc._handle_server_request({"id": 9, "method": "session/request_permission", "params": {}})
        self.assertEqual(sent[0]["result"]["outcome"]["outcome"], "cancelled")


class ServerHostAndBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_opencode_server_and_web_bridge(self):
        fake_prov = {
            "id": "opencode",
            "kind": "opencode",
            "name": "OpenCode",
            "baseUrl": "",
            "defaultModel": "opencode/mimo-v2.6-flash-free",
            "models": ["opencode/mimo-v2.6-flash-free"],
            "hasKey": True,
            "keySource": "opencode",
            "keyHint": "OK",
        }
        store = mcp.QQStore(self.tmp_path / ".opencode" / "qq")
        server = mcp.McpServer(store, mcp.ChatJobManager(store))
        with patch.object(oc.OpenCodeAdapter, "provider", return_value=fake_prov), \
             patch.object(oc.OpenCodeAdapter, "list_workspaces", return_value={"activeId": "p1", "projects": [{"id": "p1", "name": "proj", "paths": [], "threads": []}]}), \
             patch.object(mcp, "_probe_agy_status", side_effect=AssertionError("must not probe agy")):
            server.handle_request({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "opencode"}, "capabilities": {}}})
            tools = [t["name"] for t in server.handle_request({"id": 2, "method": "tools/list"})["result"]["tools"]]
            self.assertIn("qq_host_workspaces", tools)
            self.assertIn("qq_host_open", tools)
            self.assertNotIn("qq_sync_antigravity", tools)
            ws = server._call_tool("qq_host_workspaces", {})["structuredContent"]
            self.assertEqual(ws["activeId"], "p1")
            res = server._call_tool("qq_test_provider", {"providerId": "opencode"})["structuredContent"]
            self.assertTrue(res["ok"])
            opened = server._call_tool("open_qq2008", {})
            self.assertIn("http://127.0.0.1:", opened["content"][0]["text"])
            self.assertIsNotNone(server._web_bridge)
            bridge = server._web_bridge
            try:
                # Wrong token -> 403
                base = bridge.url.split("/?token=", 1)[0]
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base + "/?token=wrong", timeout=5)
                self.assertEqual(ctx.exception.code, 403)
                # Valid GET injects bridge token
                html = urllib.request.urlopen(bridge.url, timeout=5).read().decode("utf-8")
                self.assertIn("__QQ_HTTP_BRIDGE__", html)
                # Valid POST returns JSON state
                req = urllib.request.Request(
                    base + "/api/tool/qq_get_state",
                    data=b"{}",
                    headers={"Content-Type": "application/json", "X-QQ-Token": bridge.token},
                    method="POST",
                )
                body = json.loads(urllib.request.urlopen(req, timeout=5).read().decode("utf-8"))
                self.assertEqual(body["state"]["host"], "opencode")
                # Bad X-QQ-Token -> 403
                bad_req = urllib.request.Request(
                    base + "/api/tool/qq_get_state",
                    data=b"{}",
                    headers={"Content-Type": "application/json", "X-QQ-Token": "nope"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    urllib.request.urlopen(bad_req, timeout=5)
                self.assertEqual(ctx2.exception.code, 403)
            finally:
                bridge.stop()

    def test_generic_host_hides_antigravity(self):
        store = mcp.QQStore(self.tmp_path / ".custom" / "qq")
        server = mcp.McpServer(store, mcp.ChatJobManager(store))
        clean_env = {
            k: v for k, v in os.environ.items()
            if k not in ("ANTIGRAVITY_LS_ADDRESS", "CODEX_THREAD_ID", "OPENCODE_SERVER_URL", "OPENCODE", "WORKBUDDY_SESSION_ID", "DSH_HOME", "DEEPSEEK_HARNESS_SESSION_ID", "QQ2008_HOST")
        }
        with patch.dict(os.environ, clean_env, clear=True), \
             patch.object(mcp, "_probe_agy_status", side_effect=AssertionError("must not probe agy")):
            server.handle_request({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "unknown-mcp-client"}}})
            self.assertEqual(store.host, "generic")
            tools = [t["name"] for t in server.handle_request({"id": 2, "method": "tools/list"})["result"]["tools"]]
            self.assertFalse(any(t.endswith("_antigravity") for t in tools))
            st = server._call_tool("qq_get_state", {})["structuredContent"]["state"]
            self.assertEqual(st["host"], "generic")
            self.assertNotIn(st["settings"]["activeProviderId"], ("antigravity", "codex", "opencode", "workbuddy", "deepseek"))


if __name__ == "__main__":
    unittest.main()
