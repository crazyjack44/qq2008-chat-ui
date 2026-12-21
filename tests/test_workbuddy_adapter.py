import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from adapters import workbuddy_adapter as wb
import mcp_server as mcp


def _write_fake_workbuddy_home(root: Path) -> Path:
    spaces_dir = root / "space-history" / "spaces"
    convs_dir = root / "space-history" / "conversations"
    proj_dir = root / "projects" / "E-demo-app"
    spaces_dir.mkdir(parents=True, exist_ok=True)
    convs_dir.mkdir(parents=True, exist_ok=True)
    proj_dir.mkdir(parents=True, exist_ok=True)

    (spaces_dir / "sp_1.json").write_text(
        json.dumps({
            "version": 1,
            "spaceId": "sp_1",
            "snapshots": [{
                "at": 1000,
                "primaryFolderPath": r"C:\demo\app",
                "folders": [r"C:\demo\app"],
            }],
        }),
        encoding="utf-8",
    )
    (convs_dir / "sess_1.json").write_text(
        json.dumps({
            "version": 1,
            "sessionId": "sess_1",
            "spaceIdHistory": [{"spaceId": "sp_1", "at": 1000}],
        }),
        encoding="utf-8",
    )
    lines = [
        {
            "id": "u1", "timestamp": 1797769861890, "type": "message", "role": "user",
            "cwd": r"C:\demo\app",
            "content": [
                {"type": "input_text", "text": "<system-reminder data-role=\"user-context\">secret</system-reminder>"},
                {"type": "input_text", "text": "<user_query>安装该mcp</user_query>"},
            ],
        },
        {"type": "ai-title", "timestamp": 1797769862000, "aiTitle": "安装该 MCP", "cwd": r"C:\demo\app"},
        {
            "id": "r1", "timestamp": 1797769863000, "type": "reasoning",
            "content": [], "rawContent": [{"type": "reasoning_text", "text": "thinking step 1"}],
        },
        {"id": "fc1", "timestamp": 1797769864000, "type": "function_call", "name": "Read"},
        {"id": "fcr1", "timestamp": 1797769865000, "type": "function_call_result", "name": "Read"},
        {
            "id": "a1_mid", "timestamp": 1797769866000, "type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": "中间播报，应被最终回复合并"}],
        },
        {
            "id": "r2", "timestamp": 1797769867000, "type": "reasoning",
            "content": [], "rawContent": [{"type": "reasoning_text", "text": "thinking step 2"}],
        },
        {
            "id": "a1_final", "timestamp": 1797769868000, "type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": "MCP 已安装完成。"}],
        },
        {"type": "acp-terminal-state", "timestamp": 1797769869000, "stopReason": "end_turn"},
        {
            "id": "u2", "timestamp": 1797769870000, "type": "message", "role": "user",
            "cwd": r"C:\demo\app",
            "content": [{"type": "input_text", "text": "<system-reminder>time</system-reminder>继续检查"}],
        },
        {
            "id": "a2_final", "timestamp": 1797769871000, "type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": "检查完成。"}],
        },
    ]
    (proj_dir / "sess_1.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines), encoding="utf-8")
    (proj_dir / "sess_1.file-rollback.ndjson").write_text("{}", encoding="utf-8")
    return root


class WorkBuddyAdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)
        self.wb_home = _write_fake_workbuddy_home(self.tmp_path / "wb_home")

    def test_parse_jsonl_and_catalog(self):
        with patch.object(wb, "workbuddy_home", return_value=self.wb_home):
            ws = wb.WorkBuddyAdapter().list_workspaces()
            self.assertEqual(len(ws["projects"]), 1)
            self.assertEqual(ws["projects"][0]["id"], "sp_1")
            self.assertEqual(ws["projects"][0]["name"], "app")
            self.assertEqual(ws["projects"][0]["threads"], [{"id": "sess_1", "name": "安装该 MCP"}])

            proj, thread, msgs = wb.WorkBuddyAdapter().read_workspace("sp_1", "sess_1")
            self.assertEqual(proj["name"], "app")
            self.assertEqual(thread["name"], "安装该 MCP")
            self.assertEqual([m["role"] for m in msgs], ["user", "assistant", "user", "assistant"])
            self.assertEqual(msgs[0]["content"], "安装该mcp")
            self.assertNotIn("system-reminder", msgs[0]["content"])
            self.assertEqual(msgs[1]["content"], "MCP 已安装完成。")
            self.assertEqual(msgs[1]["reasoning"], "thinking step 1\n\nthinking step 2")
            self.assertEqual(msgs[2]["content"], "继续检查")
            self.assertEqual(msgs[3]["content"], "检查完成。")
            self.assertTrue(all(m["origin"] == "workbuddy" for m in msgs))

    def test_provider_missing_cli_falls_back_to_api_in_store(self):
        with patch.object(wb, "executable", side_effect=RuntimeError("missing")), \
             patch.object(wb, "workbuddy_home", return_value=self.wb_home), \
             patch.object(mcp, "_probe_agy_status", side_effect=AssertionError("must not probe agy")):
            store = mcp.QQStore(self.tmp_path / ".workbuddy" / "qq-data")
            server = mcp.McpServer(store, mcp.ChatJobManager(store))
            server.handle_request({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "WorkBuddy"}, "capabilities": {}}})
            self.assertEqual(store.host, "workbuddy")
            tools = [t["name"] for t in server.handle_request({"id": 2, "method": "tools/list"})["result"]["tools"]]
            self.assertIn("qq_host_workspaces", tools)
            self.assertIn("qq_host_open", tools)
            self.assertFalse(any(t.endswith("_antigravity") for t in tools))

            opened = server._call_tool("open_qq2008", {})
            st = opened["structuredContent"]["state"]
            self.assertEqual(st["settings"]["providers"][0]["kind"], "workbuddy")
            self.assertFalse(st["settings"]["providers"][0]["hasKey"])
            # Smart fallback: active provider switched away from unavailable CLI to API provider
            self.assertNotIn(st["settings"]["activeProviderId"], ("antigravity", "workbuddy"))
            self.assertIn("http://127.0.0.1:", opened["content"][0]["text"])
            if server._web_bridge is not None:
                server._web_bridge.stop()

            copied = server._call_tool("qq_host_open", {"projectId": "sp_1", "threadId": "sess_1"})["structuredContent"]["conversation"]
            self.assertEqual(len(copied["messages"]), 4)
            self.assertNotIn(copied["providerId"], ("antigravity", "workbuddy"))

    def test_provider_with_cli_and_stream_via_acp(self):
        calls = []

        class FakeRpc:
            def call(self, method, params=None, timeout=30, on_notification=None, cancel_event=None, on_cancel=None):
                calls.append((method, params))
                if method == "session/new":
                    return {
                        "sessionId": "cb_tmp",
                        "configOptions": [
                            {"id": "mode", "options": [{"value": "plan"}]},
                            {"id": "model", "options": [{"value": "hunyuan-t1"}]},
                        ],
                    }
                if method == "session/prompt":
                    on_notification({"method": "session/update", "params": {"sessionId": "cb_tmp", "update": {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thought"}}}})
                    on_notification({"method": "session/update", "params": {"sessionId": "cb_tmp", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "ok!"}}}})
                    return {"stopReason": "end_turn"}
                return {}

            def send(self, packet):
                calls.append(("notify", packet))

        with patch.object(wb, "executable", return_value="codebuddy.cmd"), \
             patch.object(wb, "acp_session", return_value=nullcontext((FakeRpc(), {}))):
            prov = wb.WorkBuddyAdapter().provider()
            self.assertTrue(prov["hasKey"])
            self.assertEqual(prov["models"], ["hunyuan-t1"])

            calls.clear()
            job = mcp.StreamJob("j1", "c1", "WorkBuddy", "workbuddy", "hunyuan-t1")
            wb.WorkBuddyAdapter().stream(job, {"systemPrompt": "hi"}, [{"role": "user", "content": "ping"}])
            self.assertEqual(job.reasoning, "thought")
            self.assertEqual(job.content, "ok!")
            self.assertEqual([c[0] for c in calls], ["session/new", "session/set_config_option", "session/set_config_option", "session/prompt"])

    def test_cmd_shim_unwrap_and_models_field_parsing(self):
        fake_dir = self.tmp_path / "node_bin"
        entry = fake_dir / "node_modules" / "@tencent-ai" / "codebuddy-code" / "bin" / "codebuddy"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text("// stub", encoding="utf-8")
        node_exe = fake_dir / "node.exe"
        node_exe.write_text("", encoding="utf-8")
        shim = fake_dir / "codebuddy.cmd"
        shim.write_text("@ECHO off\r\n", encoding="utf-8")

        with patch.object(wb, "executable", return_value=str(shim)):
            self.assertEqual(wb.acp_command(), [str(node_exe), str(entry), "--acp"])

        class FakeRpc:
            def __init__(self):
                self.methods = []

            def call(self, method, params=None, timeout=10.0):
                self.methods.append(method)
                if method == "session/new":
                    return {
                        "sessionId": "cb_1",
                        "models": {
                            "currentModelId": "hy4std",
                            "availableModels": [{"modelId": "hy4std"}, {"modelId": "hy4flash-free"}],
                        },
                        "modes": {"availableModes": [{"id": "default"}, {"id": "plan"}]},
                    }
                raise AssertionError(f"unexpected {method}")

        rpc = FakeRpc()
        with patch.object(wb, "acp_session", return_value=nullcontext((rpc, {"agentCapabilities": {}}))):
            models, default, err = wb._probe_acp_models(["node.exe", "codebuddy", "--acp"])
        self.assertEqual(models, ["hy4std", "hy4flash-free"])
        self.assertEqual(default, "hy4std")
        self.assertEqual(err, "")
        self.assertEqual(rpc.methods, ["session/new"])  # delete skipped when unsupported

    def test_probe_error_is_surfaced_in_key_hint(self):
        with patch.object(wb, "acp_command", return_value=["node.exe", "codebuddy", "--acp"]), \
             patch.object(wb, "_probe_acp_models", return_value=([], "", "timeout")):
            prov = wb.WorkBuddyAdapter().provider()
        self.assertEqual(prov["models"], ["auto"])
        self.assertIn("timeout", prov["keyHint"])

    def test_prepare_host_promotes_keyless_gemini_and_upgrades_auto_model(self):
        data_dir = self.tmp_path / ".workbuddy" / "promote-test"
        store = mcp.QQStore(data_dir)
        store.configure_host({"name": "WorkBuddy"})
        # Simulate prior fallback state (gemini active without key, workbuddy conv stuck on auto)
        store._state["settings"]["activeProviderId"] = "gemini"
        store._state["settings"]["providers"].insert(0, {
            "id": "workbuddy", "kind": "workbuddy", "name": "WorkBuddy", "baseUrl": "",
            "defaultModel": "auto", "models": ["auto"], "hasKey": True,
            "keySource": "workbuddy", "keyHint": "old",
        })
        store._state["conversations"].insert(0, {
            "id": "conv_wb_old", "projectId": "proj_friends", "name": "OldWB",
            "signature": "", "avatar": "qq_classic_01", "peerPortrait": "qqshow_11",
            "vip": False, "pinned": False, "systemPrompt": "",
            "providerId": "workbuddy", "model": "auto", "temperature": 0.7,
            "multiTurn": True, "updatedAt": "2026-12-20 22:00:00",
            "messageCount": 0, "lastMessagePreview": "", "totalTokens": 0,
        })
        store._save_state_locked()

        live_prov = {
            "id": "workbuddy", "kind": "workbuddy", "name": "WorkBuddy", "baseUrl": "",
            "defaultModel": "hy4std", "models": ["hy4std", "hy4flash-free"], "hasKey": True,
            "keySource": "workbuddy", "keyHint": "2 models",
        }
        with patch.object(wb.WorkBuddyAdapter, "provider", return_value=live_prov):
            store.prepare_host()
        saved = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["settings"]["activeProviderId"], "workbuddy")
        self.assertTrue(saved["settings"].get("workbuddyNativePromoted"))
        wb_prov = next(p for p in saved["settings"]["providers"] if p["id"] == "workbuddy")
        self.assertEqual(wb_prov["models"], ["hy4std", "hy4flash-free"])
        wb_conv = next(c for c in saved["conversations"] if c["id"] == "conv_wb_old")
        self.assertEqual(wb_conv["model"], "hy4std")

    def test_prepare_host_does_not_hold_store_lock(self):
        store = mcp.QQStore(self.tmp_path / ".workbuddy" / "lock-test")
        store.configure_host({"name": "WorkBuddy"})
        entered = threading.Event()
        release = threading.Event()

        def slow_provider():
            entered.set()
            release.wait(timeout=3.0)
            return {
                "id": "workbuddy", "kind": "workbuddy", "name": "WorkBuddy", "baseUrl": "",
                "defaultModel": "hy4std", "models": ["hy4std"], "hasKey": True,
                "keySource": "workbuddy", "keyHint": "OK",
            }

        with patch.object(wb.WorkBuddyAdapter, "provider", side_effect=slow_provider):
            t = threading.Thread(target=store.prepare_host)
            t.start()
            self.assertTrue(entered.wait(timeout=2.0))
            # Concurrent store lock acquisition must succeed while provider() is still running!
            acquired = store._lock.acquire(timeout=0.5)
            try:
                self.assertTrue(acquired, "QQStore._lock must NOT be held during adapter.provider()")
            finally:
                if acquired:
                    store._lock.release()
            release.set()
            t.join(timeout=3.0)
        self.assertFalse(t.is_alive())
        self.assertEqual(store._native_provider["defaultModel"], "hy4std")

    def test_acp_env_strips_workbuddy_host_bundle_vars(self):
        cleaned = wb.acp_env({
            "PATH": "x",
            "USERPROFILE": r"C:\u",
            "CODEBUDDY_FORCE_LITE_WB_BUNDLE": "1",
            "codebuddy_force_headless_bundle": "1",
            "SERVER__PORT": "9999",
            "CODEBUDDY_SESSION_KIND": "daemon",
        })
        self.assertEqual(cleaned, {"PATH": "x", "USERPROFILE": r"C:\u"})

        captured = {}

        class FakeRpc:
            def call(self, method, params=None, timeout=10.0):
                if method == "session/new":
                    return {"sessionId": "cb_1", "models": {"currentModelId": "hy4std", "availableModels": [{"modelId": "hy4std"}]}}
                raise AssertionError(f"unexpected {method}")

        def fake_session(cmd, cwd=None, env=None, job=None, init_timeout=15.0):
            captured["env"] = env
            return nullcontext((FakeRpc(), {"agentCapabilities": {}}))

        with patch.dict(os.environ, {"CODEBUDDY_FORCE_LITE_WB_BUNDLE": "1", "CODEBUDDY_FORCE_HEADLESS_BUNDLE": "1"}, clear=False), \
             patch.object(wb, "acp_session", side_effect=fake_session):
            models, default, err = wb._probe_acp_models(["node.exe", "codebuddy", "--acp"])
        self.assertEqual(models, ["hy4std"])
        self.assertEqual(default, "hy4std")
        self.assertEqual(err, "")
        self.assertIsNotNone(captured["env"])
        self.assertNotIn("CODEBUDDY_FORCE_LITE_WB_BUNDLE", captured["env"])
        self.assertNotIn("CODEBUDDY_FORCE_HEADLESS_BUNDLE", captured["env"])

    def test_probe_auth_error_hint_mentions_sandbox(self):
        with patch.object(wb, "acp_command", return_value=["node.exe", "codebuddy", "--acp"]), \
             patch.object(wb, "_probe_acp_models", return_value=([], "", "ACP session/new: Authentication required")):
            prov = wb.WorkBuddyAdapter().provider()
        self.assertEqual(prov["models"], ["auto"])
        self.assertIn("Authentication required", prov["keyHint"])
        self.assertIn("沙盒", prov["keyHint"])
        self.assertIn("PowerShell", prov["keyHint"])

    def test_open_qq2008_declares_workbuddy_panel_surface(self):
        store = mcp.QQStore(self.tmp_path / ".workbuddy" / "surface-test")
        server = mcp.McpServer(store, mcp.ChatJobManager(store))
        server.handle_request({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "WorkBuddy"}, "capabilities": {}}})
        tools = server.handle_request({"id": 2, "method": "tools/list"})["result"]["tools"]
        open_tool = next(t for t in tools if t["name"] == "open_qq2008")
        self.assertEqual(open_tool["_meta"]["workbuddy"]["ui"]["launchSurface"], "panel")
        self.assertEqual(open_tool["_meta"]["ui"]["resourceUri"], "ui://qq2008-chat/app.html")
        self.assertTrue(open_tool["_meta"]["com.google.antigravity/ui"]["entrypoints"])

        with patch.dict(os.environ, {"QQ2008_WORKBUDDY_SURFACE": "inline"}, clear=False):
            tools2 = server.handle_request({"id": 3, "method": "tools/list"})["result"]["tools"]
        open_tool2 = next(t for t in tools2 if t["name"] == "open_qq2008")
        self.assertEqual(open_tool2["_meta"]["workbuddy"]["ui"]["launchSurface"], "inline")
        self.assertEqual(mcp.TOOLS_DEF[0]["_meta"]["workbuddy"]["ui"]["launchSurface"], "panel")


if __name__ == "__main__":
    unittest.main()
