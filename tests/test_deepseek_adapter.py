import json
import os
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from adapters import deepseek_adapter as dsh
import mcp_server as mcp


def _compress_zstd(raw_bytes: bytes) -> bytes | None:
    try:
        from compression import zstd as stdlib_zstd  # type: ignore[import-not-found]
        return stdlib_zstd.compress(raw_bytes)
    except Exception:
        pass
    try:
        import zstandard  # type: ignore[import-not-found]
        return zstandard.ZstdCompressor().compress(raw_bytes)
    except Exception:
        return None


def _write_fake_dsh_home(root: Path) -> tuple[Path, bool]:
    ws_dir = root / "storages"
    pc_dir = ws_dir / "session_projcache" / "sessions"
    prof_dir = root / "profiles" / "desktop"
    ws_slug = root / "sessions" / "--C-demo-workspace--"
    sess_dir = ws_slug / "session-real-1234"
    blank_dir = ws_slug / "blank-probe-1234"
    arch_dir = ws_slug / "session-arch-1234"
    for d in (ws_dir, pc_dir, prof_dir, sess_dir, blank_dir, arch_dir):
        d.mkdir(parents=True, exist_ok=True)

    (prof_dir / "cordis.patch.yml").write_text(
        "- id: agent-default-model\n"
        "  name: \"@deepseek-ai/dsh-agent-default-model\"\n"
        "  config:\n"
        "    provider: deepseek-account\n"
        "    model: deepseek-flash\n"
        "    reasoningEffort: high\n"
        "- id: ui-settings\n"
        "  config:\n"
        "    enabled: true\n",
        encoding="utf-8",
    )
    (ws_dir / "workspace.json").write_text(
        json.dumps({
            "unit": {"name": "workspace", "version": 2},
            "global": {
                "workspaceIds": ["ws_1"],
                "archivedSessionIds": ["session-arch-1234"],
                "defaultWorkspaceId": "ws_1",
            },
            "tables": {
                "workspaces": {
                    "ws_1": {
                        "path": r"C:\demo\workspace",
                        "title": "demo-workspace",
                        "sessionIds": ["session-real-1234"],
                    }
                }
            },
        }),
        encoding="utf-8",
    )
    (pc_dir / "session-real-1234.json").write_text(
        json.dumps({
            "version": 7,
            "record": {
                "identity": {"createdAt": 1797784126389, "cwd": r"C:\demo\workspace"},
                "rows": {
                    "title": {"ver": 1, "seq": 10, "val": "启动 qq2008 应用"},
                    "sessionListMetadata": {"ver": 1, "seq": 10, "val": {"blank": False, "lastPromptAt": 1797784681599}},
                    "workingDirectory": {"ver": 3, "seq": 10, "val": r"C:\demo\workspace"},
                },
            },
        }),
        encoding="utf-8",
    )
    (pc_dir / "blank-probe-1234.json").write_text(
        json.dumps({
            "version": 7,
            "record": {
                "identity": {"createdAt": 1797784126000, "cwd": r"C:\demo\workspace"},
                "rows": {
                    "title": {"ver": 1, "seq": 1, "val": ""},
                    "sessionListMetadata": {"ver": 1, "seq": 1, "val": {"blank": True, "lastPromptAt": 0}},
                    "workingDirectory": {"ver": 3, "seq": 1, "val": r"C:\demo\workspace"},
                },
            },
        }),
        encoding="utf-8",
    )

    events = [
        {"type": "session", "version": 4, "id": "session-real-1234", "createdAt": 1797784126389, "cwd": r"C:\demo\workspace"},
        {
            "type": "user/message", "seq": 8, "time": 1797784637622,
            "data": {
                "id": "u1",
                "source": {"kind": "user"},
                "content": [{"type": "text", "text": "<system-reminder>hidden</system-reminder>启动 qq2008"}],
            },
        },
        {
            "type": "user/message", "seq": 9, "time": 1797784637623,
            "data": {
                "id": "sys_inject",
                "source": {"kind": "cua-activity"},
                "content": [{"type": "text", "text": "<system-reminder>ignored</system-reminder>not user"}],
            },
        },
        {"type": "session/title", "seq": 18, "time": 1797784641518, "data": {"title": "启动 qq2008 应用"}},
        {
            "type": "assistant/message", "seq": 19, "time": 1797784641573,
            "data": {
                "turn": 1, "step": 1,
                "message": {
                    "id": "a1_step1",
                    "role": "assistant",
                    "source": {"kind": "model", "provider": "deepseek-account", "model": "deepseek-flash"},
                    "content": [
                        {"type": "reasoning", "text": "thinking step 1"},
                        {"type": "tool-call", "id": "tc1", "name": "mcp__qq2008_chat__open_qq2008", "arguments": "{}"},
                    ],
                },
            },
        },
        {
            "type": "assistant/message", "seq": 28, "time": 1797784644000,
            "data": {
                "turn": 1, "step": 2,
                "message": {
                    "id": "a1_final",
                    "role": "assistant",
                    "source": {"kind": "model", "provider": "deepseek-account", "model": "deepseek-flash"},
                    "content": [
                        {"type": "reasoning", "text": "thinking step 2"},
                        {"type": "text", "text": "QQ 2008 已启动。"},
                    ],
                },
            },
        },
        {"type": "turn/end", "seq": 30, "time": 1797784644982, "data": {"turn": 1, "reason": {"kind": "completed"}}},
        {
            "type": "user/message", "seq": 35, "time": 1797784681599,
            "data": {
                "id": "u2",
                "source": {"kind": "user"},
                "content": [{"type": "text", "text": "关闭"}],
            },
        },
        {
            "type": "assistant/message", "seq": 37, "time": 1797784682000,
            "data": {
                "turn": 2, "step": 1,
                "message": {
                    "id": "a2_toolonly",
                    "role": "assistant",
                    "source": {"kind": "model", "provider": "deepseek-account", "model": "deepseek-flash"},
                    "content": [
                        {"type": "reasoning", "text": "aborted tool reasoning"},
                        {"type": "tool-call", "id": "tc2", "name": "pwsh", "arguments": "{}"},
                    ],
                },
            },
        },
        {"type": "turn/end", "seq": 365, "time": 1797784855000, "data": {"turn": 2, "reason": {"kind": "aborted"}}},
    ]
    jsonl_bytes = "\n".join(json.dumps(e, ensure_ascii=False) for e in events).encode("utf-8")
    zstd_bytes = _compress_zstd(jsonl_bytes)
    if zstd_bytes is not None:
        (sess_dir / "session.v4.jsonl.zstd").write_bytes(zstd_bytes)
        (blank_dir / "session.v4.jsonl.zstd").write_bytes(zstd_bytes)
        (arch_dir / "session.v4.jsonl.zstd").write_bytes(zstd_bytes)
        used_zstd = True
    else:
        (sess_dir / "session.jsonl").write_bytes(jsonl_bytes)
        (blank_dir / "session.jsonl").write_bytes(jsonl_bytes)
        (arch_dir / "session.jsonl").write_bytes(jsonl_bytes)
        used_zstd = False
    return root, used_zstd


class DeepSeekAdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)
        self.dsh_home, self.used_zstd = _write_fake_dsh_home(self.tmp_path / ".dsh")

    def test_catalog_skips_blank_and_archived_and_parses_transcript(self):
        with patch.object(dsh, "dsh_home", return_value=self.dsh_home):
            ws = dsh.DeepSeekAdapter().list_workspaces()
            self.assertEqual(ws["activeId"], "ws_1")
            self.assertEqual(len(ws["projects"]), 1)
            self.assertEqual(ws["projects"][0]["name"], "demo-workspace")
            self.assertEqual(ws["projects"][0]["threads"], [{"id": "session-real-1234", "name": "启动 qq2008 应用"}])

            proj, thread, msgs = dsh.DeepSeekAdapter().read_workspace("ws_1", "session-real-1234")
            self.assertEqual(proj["name"], "demo-workspace")
            self.assertEqual(thread["name"], "启动 qq2008 应用")
            self.assertEqual([m["role"] for m in msgs], ["user", "assistant", "user"])
            self.assertEqual(msgs[0]["content"], "启动 qq2008")
            self.assertEqual(msgs[1]["content"], "QQ 2008 已启动。")
            self.assertEqual(msgs[1]["reasoning"], "thinking step 1\n\nthinking step 2")
            self.assertEqual(msgs[1]["model"], "deepseek-flash")
            self.assertEqual(msgs[2]["content"], "关闭")
            self.assertTrue(all(m["origin"] == "deepseek" for m in msgs))

    def test_grouped_models_and_compact_json_resolution(self):
        created = {
            "sessionId": "tmp-1",
            "configOptions": [{
                "id": "model",
                "currentValue": '["deepseek-official","deepseek-v4-flash"]',
                "options": [
                    {
                        "group": "deepseek-official",
                        "options": [{"value": '["deepseek-official","deepseek-v4-flash"]', "name": "deepseek-v4-flash"}],
                    },
                    {
                        "group": "deepseek-account",
                        "options": [
                            {"value": '["deepseek-account","deepseek-flash"]', "name": "DeepSeek-V4.1-Flash"},
                            {"value": '["deepseek-account","deepseek-v4-pro"]', "name": "DeepSeek-V4-Pro"},
                        ],
                    },
                ],
            }],
        }
        preferred = dsh._read_desktop_default_model(self.dsh_home)
        self.assertEqual(preferred, "deepseek-account/deepseek-flash")
        models, default, mapping = dsh._extract_acp_models(created, preferred_default=preferred)
        self.assertEqual(
            models,
            ["deepseek-account/deepseek-flash", "deepseek-account/deepseek-v4-pro", "deepseek-official/deepseek-v4-flash"],
        )
        self.assertEqual(default, "deepseek-account/deepseek-flash")
        self.assertEqual(
            dsh._resolve_acp_model_value("deepseek-account/deepseek-flash", mapping),
            '["deepseek-account","deepseek-flash"]',
        )
        self.assertEqual(
            dsh._resolve_acp_model_value("deepseek-account/deepseek-v4-pro", {}),
            '["deepseek-account","deepseek-v4-pro"]',
        )

    def test_desktop_launch_detection_and_missing_fallback(self):
        fake_app = self.tmp_path / "DeepSeek Harness"
        (fake_app / "resources").mkdir(parents=True)
        exe = fake_app / "DeepSeek Harness.exe"
        exe.write_text("", encoding="utf-8")
        asar = fake_app / "resources" / "app.asar"
        asar.write_text("", encoding="utf-8")
        with patch.dict(os.environ, {"QQ2008_DEEPSEEK_BIN": str(exe)}, clear=False), \
             patch.object(dsh, "dsh_home", return_value=self.dsh_home):
            cmd, env = dsh.acp_launch()
        self.assertEqual(cmd[0], str(exe))
        self.assertIn("app.asar", cmd[1])
        self.assertEqual(cmd[2:], ["--profile", "acp"])
        self.assertEqual(env["ELECTRON_RUN_AS_NODE"], "1")
        self.assertEqual(env["DSH_HOME"], str(self.dsh_home))

        with patch.object(dsh, "acp_launch", side_effect=RuntimeError("missing")), \
             patch.object(dsh, "dsh_home", return_value=self.dsh_home), \
             patch.object(mcp, "_probe_agy_status", side_effect=AssertionError("must not probe agy")):
            store = mcp.QQStore(self.tmp_path / ".dsh" / "qq-data")
            server = mcp.McpServer(store, mcp.ChatJobManager(store))
            server.handle_request({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "dsh-mcp-client"}, "capabilities": {}}})
            self.assertEqual(store.host, "deepseek")
            tools = [t["name"] for t in server.handle_request({"id": 2, "method": "tools/list"})["result"]["tools"]]
            self.assertIn("qq_host_workspaces", tools)
            self.assertIn("qq_host_open", tools)
            self.assertFalse(any(t.endswith("_antigravity") for t in tools))

            opened = server._call_tool("open_qq2008", {})
            st = opened["structuredContent"]["state"]
            self.assertEqual(st["settings"]["providers"][0]["kind"], "deepseek")
            self.assertFalse(st["settings"]["providers"][0]["hasKey"])
            self.assertNotIn(st["settings"]["activeProviderId"], ("antigravity", "deepseek"))
            self.assertIn("http://127.0.0.1:", opened["content"][0]["text"])
            if server._web_bridge is not None:
                server._web_bridge.stop()

    def test_group_send_enables_team_for_one_turn_and_saves_real_replies(self):
        launches, prompts, patches = [], [], []
        folder = self.dsh_home / "sessions" / "test" / "group-session-1"

        class FakeRpc:
            def call(self, method, params, **kwargs):
                if method == "session/new":
                    return {"sessionId": folder.name}
                if method == "session/prompt":
                    prompts.append(params["prompt"][0]["text"])
                    if len(prompts) == 1:
                        folder.mkdir(parents=True)
                        events = [
                            {"type": "subagent/catalog", "data": {"childId": "a", "name": "Alice"}},
                            {"type": "subagent/catalog", "data": {"childId": "b", "name": "Bob"}},
                            {"type": "user/message", "data": {
                                "source": {"kind": "agent-message", "senderSessionId": "a"},
                                "content": ["Agent Alice sent a message: ", "建议 A"],
                            }},
                            {"type": "user/message", "data": {
                                "source": {"kind": "subagent-settled", "senderSessionId": "b", "summary": "finished"},
                                "content": ["finished", "Its closing message:", "建议 B", "diagnostic"],
                            }},
                        ]
                        (folder / "session.jsonl").write_text("\n".join(map(json.dumps, events)), "utf8")
                    kwargs["on_notification"]({"method": "session/update", "params": {"update": {
                        "sessionUpdate": "agent_message_chunk", "content": "汇总",
                    }}})
                return {}

        def session(cmd, **kwargs):
            launches.append(cmd)
            if "--patch" in cmd:
                path = Path(cmd[-1])
                patches.append(path)
                self.assertIn("defaultEnabled: true", path.read_text("utf8"))
            return nullcontext((FakeRpc(), {}))

        with patch.object(dsh, "dsh_home", return_value=self.dsh_home), \
             patch.object(dsh, "acp_launch", return_value=(["dsh", "--profile", "acp"], {})), \
             patch.object(dsh, "_probe_acp_models", return_value=(["flash"], "flash", "")), \
             patch.object(dsh, "acp_session", side_effect=session):
            store = mcp.QQStore(self.tmp_path / "qq", forced_host="deepseek")
            store.configure_host({})
            jobs = mcp.ChatJobManager(store)
            state = store.get_public_state()
            self.assertTrue(state["hostMeta"]["supportsGroupChat"])
            args = {"conversationId": state["conversations"][0]["id"], "providerId": "deepseek",
                    "model": "flash", "content": "讨论"}
            with self.assertRaisesRegex(ValueError, "DeepSeek Harness"):
                jobs.start_send({**args, "providerId": "gemini", "groupChat": True})
            jid = jobs.start_send({**args, "groupChat": True})["jobId"]
            self.assertTrue(jobs._jobs[jid].settled.wait(5))
            result = jobs.poll_job(jid)
            self.assertEqual(result["status"], "done", result.get("error"))
            self.assertEqual(len(patches), 1)
            self.assertFalse(patches[0].exists())
            self.assertIn(dsh.GROUP_REQUEST, prompts[0])
            rows = result["conversation"]["messages"][-4:]
            self.assertEqual([m["content"] for m in rows], ["讨论", "建议 A", "建议 B", "汇总"])
            self.assertEqual([m["sender"] for m in rows[1:3]], ["Alice", "Bob"])
            self.assertTrue(jobs._jobs[jobs.start_send(args)["jobId"]].settled.wait(5))
            self.assertNotIn("--patch", launches[1])
            self.assertNotIn(dsh.GROUP_REQUEST, prompts[1])
            group = store.workspace(dict(action="team", name="设计组", conversationId=args["conversationId"],
                                         members=[args["conversationId"]]))["conversation"]
            leader = jobs.start_send({**args, "conversationId": group["id"], "groupChat": True,
                                      "target": "__leader__"})
            self.assertTrue(jobs._jobs[leader["jobId"]].settled.wait(5))
            self.assertNotIn("--patch", launches[2])
            self.assertIn("本轮仅由群主回答", prompts[2])

    def test_stream_sets_compact_model_closes_and_cleans_ephemeral_session(self):
        calls = []
        eph_id = "eph-session-9999"
        eph_dir = self.dsh_home / "sessions" / "--C-demo-workspace--" / eph_id
        eph_pc = self.dsh_home / "storages" / "session_projcache" / "sessions" / f"{eph_id}.json"
        real_dir = self.dsh_home / "sessions" / "--C-demo-workspace--" / "session-real-1234"
        eph_dir.mkdir(parents=True, exist_ok=True)
        eph_pc.write_text("{}", encoding="utf-8")

        events = [
            {"type": "user/message", "data": {
                "source": {"kind": kind, "senderSessionId": sender, "summary": "finished"},
                "content": [{"type": "text", "text": text}],
            }}
            for kind, sender, text in [
                ("agent-message", "one", "hello"),
                ("subagent-report", "two", "report"),
                ("runtime-context", "other", "hidden"),
                ("agent-message", eph_id, "self"),
                ("subagent-settled", "one", "diagnostic"),
            ]
        ]
        (eph_dir / "session.jsonl").write_text("\n".join(map(json.dumps, events)), "utf8")

        class FakeRpc:
            def call(self, method, params=None, timeout=30, on_notification=None, cancel_event=None, on_cancel=None):
                calls.append((method, params))
                if method == "session/new":
                    return {
                        "sessionId": eph_id,
                        "configOptions": [{
                            "id": "model",
                            "currentValue": '["deepseek-official","deepseek-v4-flash"]',
                            "options": [{
                                "group": "deepseek-account",
                                "options": [{"value": '["deepseek-account","deepseek-flash"]', "name": "Flash"}],
                            }],
                        }],
                    }
                if method == "session/prompt":
                    on_notification({"method": "session/update", "params": {"sessionId": eph_id, "update": {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thinking..."}}}})
                    on_notification({"method": "session/update", "params": {"sessionId": eph_id, "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "你好"}}}})
                    return {"stopReason": "end_turn"}
                return {}

            def send(self, packet):
                calls.append(("notify", packet))

        with patch.object(dsh, "dsh_home", return_value=self.dsh_home), \
             patch.object(dsh, "acp_launch", return_value=(["dsh", "--profile", "acp"], {"DSH_HOME": str(self.dsh_home)})), \
             patch.object(dsh, "acp_session", return_value=nullcontext((FakeRpc(), {"agentCapabilities": {"sessionCapabilities": {"close": {}}}}))):
            job = mcp.StreamJob("j1", "c1", "DeepSeek Harness", "deepseek", "deepseek-account/deepseek-flash")
            dsh.DeepSeekAdapter().stream(job, {"systemPrompt": "hi"}, [{"role": "user", "content": "ping"}])

        self.assertEqual([m["content"] for m in job.members], ["hello", "report", "finished"])
        self.assertEqual(job.members[0]["sender"], job.members[2]["sender"])
        self.assertNotEqual(job.members[0]["sender"], job.members[1]["sender"])
        self.assertEqual(job.reasoning, "thinking...")
        self.assertEqual(job.content, "你好")
        self.assertEqual([c[0] for c in calls], ["session/new", "session/set_config_option", "session/prompt", "session/close"])
        self.assertEqual(calls[1][1]["value"], '["deepseek-account","deepseek-flash"]')
        self.assertFalse(eph_dir.exists())
        self.assertFalse(eph_pc.exists())
        self.assertTrue(real_dir.exists())


if __name__ == "__main__":
    unittest.main()
