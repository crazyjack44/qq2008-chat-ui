import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import mcp_server as m
from adapters.deepseek_adapter import DeepSeekAdapter


class DiscussionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch.object(DeepSeekAdapter, "provider", return_value=dict(
            kind="deepseek", id="deepseek", name="Harness", hasKey=True, baseUrl="",
            models=["flash"], defaultModel="flash", keyHint="", keySource="deepseek"))
        mock.start()
        self.addCleanup(mock.stop)
        self.store = self.open()
        self.jobs = m.ChatJobManager(self.store)
        self.a, self.b = [c["id"] for c in self.store.get_public_state()["conversations"][:2]]

    def open(self):
        store = m.QQStore(self.root, forced_host="deepseek")
        store.configure_host({})
        store.prepare_host()
        return store

    def action(self, action, **args):
        return self.store.workspace(dict(action=action, conversationId=self.a, **args))["conversation"]

    def send(self, cid, **args):
        res = self.jobs.start_send(dict(conversationId=cid, content="任务", providerId="deepseek", **args))
        job = self.jobs._jobs[res["jobId"]]
        self.assertTrue(job.settled.wait(5))
        return self.jobs.poll_job(job.job_id)

    def test_json_migration_fulltext_paging_and_star(self):
        path = self.store._msg_path(self.b)
        rows = [dict(id=str(i), role="user", sender="我", content=f"搜索中文 {i}") for i in range(101)]
        path.write_text(json.dumps(rows), "utf8")
        with self.store.db.connect() as db:
            db.execute("DELETE FROM migrated WHERE cid=?", (self.b,))
            db.execute("DELETE FROM messages WHERE cid=?", (self.b,))
        db = self.open().db
        tail = db.page(self.b, 550000)
        self.assertEqual(len(tail["messages"]), 100)
        self.assertEqual(db.find(self.b, before=tail["before"])["items"][0]["message"]["id"], "0")
        self.assertEqual(len(db.page(self.b, 10)["messages"]), 1)
        page = db.find(self.b, "索中文")
        self.assertEqual(len(page["items"]), 50)
        self.assertEqual(db.find(self.b, "中文", page["before"])["items"][0]["message"]["id"], "50")
        db.star(self.b, "5", True)
        self.assertEqual(self.open().db.find(favorites=True)["items"][0]["message"]["id"], "5")
        self.store.save_conversation(dict(conversationId=self.b,action="clear"))
        self.assertEqual(self.open().db.load(self.b), [])
        self.assertEqual(len(json.loads(path.read_text("utf8"))), 101)

    def test_scoped_invite_group_and_topic(self):
        self.store.append_message(self.a, "user", "我", "私密")
        quote = self.store.append_message(self.a, "user", "我", "可引用")["messages"][-1]["id"]
        self.action("memory", memory="话题记忆", friendMemory="好友记忆", projectMemory="项目记忆")
        topic = self.action("topic", name="新主题", messageIds=[quote])
        self.assertEqual(topic["friendId"], self.a)
        self.assertEqual(topic["friendMemory"], "好友记忆")
        self.assertNotIn("memory", topic)
        self.assertEqual(len(topic["messages"]), 1)
        team = self.action("team", name="新群", members=[self.a, self.b], announcement="群公告")
        self.assertEqual(team["messages"], [])
        self.assertEqual(self.open().get_conversation_summary(team["id"])["members"], [self.a,self.b])
        captured = []
        def stream(job, conv, hist):
            captured.append((conv["delegates"], conv["systemPrompt"], hist))
            job.content = "答复"
        with patch.object(DeepSeekAdapter, "stream", side_effect=stream):
            self.send(self.a, groupChat=True, messageIds=[quote], members=[self.b])
            self.send(team["id"], groupChat=True, target=self.b)
        self.assertIn("可引用", str(captured[0]))
        self.assertNotIn("私密", str(captured))
        self.assertNotIn("好友记忆", str(captured))
        self.assertNotIn("项目记忆", str(captured[0]))
        self.assertIn("项目记忆", captured[1][1])
        self.assertIn("群公告", captured[1][1])
        self.assertEqual(len(captured[1][0]), 1)

    def test_member_survives_failure_delta_and_retry(self):
        def stream(job, conv, hist):
            row = dict(id="one", model="群友", sender="A", agentId="a", content="已收到", time="12:00", timestamp=1)
            job.members.append(row)
            job.on_member(row)
            job.content = "部分输出"
            raise RuntimeError("超时")
        with patch.object(DeepSeekAdapter, "stream", side_effect=stream) as mock:
            result = self.send(self.a, groupChat=True, requestId="once")
            self.send(self.a, groupChat=True, requestId="once")
            self.assertEqual(mock.call_count,1)
        self.assertEqual(result["status"], "error")
        history = self.open().db.load(self.a)
        self.assertEqual([m["content"] for m in history[-4:]], ["任务","已收到","部分输出","超时"])
        self.assertNotIn("部分输出",str(self.jobs._build_history({"messages":history})))
        delta=self.jobs.poll_job(result["jobId"],{})
        self.assertEqual(self.jobs.poll_job(result["jobId"],delta["cursor"])["members"],[])

    def test_backup_restores_members_and_memory(self):
        self.action("memory", memory="我的备注", friendMemory="好友偏好", projectMemory="项目约定")
        team = self.action("team", name="开发组", members=[self.a,self.b], announcement="公告")
        self.store.append_message(team["id"], "assistant", "角色", "已完成")
        self.action("topic", name="开发")
        export = self.store.export_backup()
        self.root = self.root / "restored"
        other = self.open()
        out = other.import_file({"format":"qq_backup","filePath":export["path"]})
        restored = out["state"]["conversations"]
        group = next(c for c in restored if c.get("team"))
        thread = next(c for c in restored if c.get("topic"))
        self.assertEqual(len(group["members"]),2)
        self.assertIn(thread["friendId"], group["members"])
        self.assertEqual(thread["friendMemory"],"好友偏好")
        self.assertEqual(other.db.load(group["id"])[0]["content"], "已完成")
        self.assertEqual(group["announcement"],"公告")
        project = next(p for p in out["state"]["projects"] if p["id"] == group["projectId"])
        self.assertEqual(project.get("memory"), "项目约定")

    def test_sse_and_poll_use_same_cursor(self):
        job = m.StreamJob("sse", self.a, "QQ", "deepseek", "flash")
        self.jobs._jobs["sse"] = job
        job.content = "示例🌱"
        cursor = self.jobs.poll_job("sse", {})["cursor"]
        job.content += "第二段"
        job.status = "done"
        bridge = m.LocalWebBridge(m.McpServer(self.store,self.jobs))
        base = bridge.start().split("/?")[0]
        self.addCleanup(bridge.stop)
        req = urllib.request.Request(base+"/api/tool/qq_poll_job", headers={
            "X-QQ-Token":bridge.token, "Accept":"text/event-stream"},
            data=json.dumps({"jobId":"sse", "cursor":cursor}).encode())
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=5) as response:
            self.assertIn("text/event-stream",response.headers["Content-Type"])
            packet = json.loads(response.readline().decode().removeprefix("data: "))
            self.assertEqual(packet["content"], "第二段")
            self.assertEqual(packet["status"], "done")

    def test_restart_does_not_replay_an_accepted_job(self):
        job = m.StreamJob("unfinished", self.a, "QQ", "deepseek", "flash")
        self.store.db.record("request-1", job)
        reopened = self.open()
        manager = m.ChatJobManager(reopened)
        server = m.McpServer(reopened, manager)
        recent = server._call_tool("qq_workspace", {"action":"jobs"})["structuredContent"]["items"]
        self.assertEqual(recent[0]["status"], "interrupted")
        with self.assertRaisesRegex(ValueError, "已受理"):
            manager.start_send(dict(requestId="request-1", conversationId=self.a, content="不会重复发送"))
        self.assertEqual(manager.running(), [])

    def test_group_aliases_and_host_only(self):
        group = self.action("team", name="讨论", members=[self.a, self.b])
        self.store.prepare_turn(group, dict(groupChat=True))
        aliases = [d["agentName"] for d in group["delegates"]]
        self.assertNotEqual(*aliases)
        for alias in aliases:
            self.assertRegex(alias, r"^[a-z][a-z0-9-]{0,31}$")
        self.store.prepare_turn(group, dict(groupChat=True, target=self.a))
        self.assertEqual(group["delegates"][0]["agentName"], aliases[0])
        self.store.prepare_turn(group, dict(groupChat=True, target="__leader__"))
        self.assertEqual(group["delegates"], [])
        with self.assertRaises(ValueError):
            self.store.prepare_turn(group, dict(groupChat=True, target="missing"))

    def test_concurrent_and_cancel(self):
        barrier = threading.Barrier(3, timeout=5)
        def stream(job, conv, hist):
            barrier.wait()
            job.cancel_event.wait(4)
        with patch.object(DeepSeekAdapter, "stream", side_effect=stream):
            args = dict(providerId="deepseek", content="one")
            ids = [self.jobs.start_send(dict(conversationId=c, **args))["jobId"] for c in (self.a,self.b)]
            barrier.wait()
            self.assertEqual(len(self.jobs.running()), 2)
            with self.assertRaises(ValueError):
                self.jobs.start_send(dict(conversationId=self.a, **args))
            for jid in ids:
                self.assertEqual(self.jobs.cancel_job(jid)["status"],"cancelled")
            self.assertFalse(self.jobs.running())
