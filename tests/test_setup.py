import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "server"))

import setup as setup_mod  # noqa: E402
from adapters import deepseek_adapter as dsh  # noqa: E402


class SetupInjectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fake_home = Path(tmp.name) / "home"
        self.fake_home.mkdir()

    def test_dry_run_writes_nothing_and_returns_all_targets(self):
        with patch.object(setup_mod, "_detect_host_binaries", return_value={}):
            plan = setup_mod.build_plan(
                targets=list(setup_mod.TARGETS),
                home=self.fake_home,
                python_bin="/usr/bin/python3",
                inject_python=False,
                plugin_dir_override=None,
                data_dir_override=None,
                workbuddy_surface="panel",
                detected_bins={},
            )
        self.assertEqual([p["target"] for p in plan], list(setup_mod.TARGETS))
        self.assertEqual(list(self.fake_home.iterdir()), [])
        wb = next(p for p in plan if p["target"] == "workbuddy")
        self.assertEqual(wb["env"]["QQ2008_WORKBUDDY_SURFACE"], "panel")

    def test_apply_preserves_siblings_and_is_idempotent(self):
        # Seed preexisting configs across hosts
        codex_cfg = self.fake_home / ".codex" / "config.toml"
        codex_cfg.parent.mkdir(parents=True)
        codex_cfg.write_text(
            '[mcp_servers.other]\ncommand = "node"\nargs = ["other.js"]\n',
            encoding="utf-8",
        )

        oc_cfg = self.fake_home / ".config" / "opencode" / "opencode.json"
        oc_cfg.parent.mkdir(parents=True)
        oc_cfg.write_text(json.dumps({"mcp": {"other": {"type": "local"}}}), encoding="utf-8")

        wb_cfg = self.fake_home / ".workbuddy" / "mcp.json"
        wb_cfg.parent.mkdir(parents=True)
        wb_cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "echo"}}}), encoding="utf-8")

        dsh_cfg = self.fake_home / ".dsh" / "profiles" / "desktop" / "cordis.patch.yml"
        dsh_cfg.parent.mkdir(parents=True)
        dsh_cfg.write_text(
            '- id: ui-settings\n'
            '  config:\n'
            '    enabled: true\n'
            '- insert:\n'
            '    - id: other-mcp\n'
            '      name: "@deepseek-ai/dsh-mcp-manager/server"\n'
            '      config:\n'
            '        serverName: other\n'
            '    - id: mcp-server-qq2008_chat\n'
            '      name: "@deepseek-ai/dsh-mcp-manager/server"\n'
            '      config:\n'
            '        serverName: qq2008_chat\n'
            '        command: old-python\n',
            encoding="utf-8",
        )

        fake_bins = {"workbuddy": "/opt/bin/codebuddy", "deepseek": "/opt/bin/dsh"}
        with patch.object(setup_mod, "_detect_host_binaries", return_value=fake_bins), redirect_stdout(io.StringIO()):
            rc1 = setup_mod.main(["--target", "all", "--home", str(self.fake_home), "--python", "/opt/py/python3", "--apply", "--json"])
            rc2 = setup_mod.main(["--target", "all", "--home", str(self.fake_home), "--python", "/opt/py/python3", "--apply", "--json"])
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)

        # Antigravity plugin bundle
        plug_dir = self.fake_home / ".gemini" / "config" / "plugins" / "qq2008-chat"
        self.assertTrue((plug_dir / "plugin.json").is_file())
        self.assertTrue((plug_dir / "assets" / "logo.svg").is_file())
        self.assertTrue((plug_dir / "server" / "mcp_server.py").is_file())
        self.assertTrue((plug_dir / "server" / "adapters" / "deepseek_adapter.py").is_file())
        agy_mcp = json.loads((plug_dir / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertEqual(agy_mcp["mcpServers"]["qq2008_chat"]["command"], "/opt/py/python3")

        # Codex config preserved sibling & appears exactly once
        codex_text = codex_cfg.read_text(encoding="utf-8")
        self.assertIn("[mcp_servers.other]", codex_text)
        self.assertEqual(codex_text.count("[mcp_servers.qq2008_chat]"), 1)
        self.assertEqual(codex_text.count("[mcp_servers.qq2008_chat.env]"), 1)

        # OpenCode preserved sibling
        oc_data = json.loads(oc_cfg.read_text(encoding="utf-8"))
        self.assertIn("other", oc_data["mcp"])
        self.assertEqual(oc_data["mcp"]["qq2008_chat"]["command"][0], "/opt/py/python3")

        # WorkBuddy preserved sibling & injected detected binary
        wb_data = json.loads(wb_cfg.read_text(encoding="utf-8"))
        self.assertIn("other", wb_data["mcpServers"])
        self.assertEqual(wb_data["mcpServers"]["qq2008_chat"]["env"]["QQ2008_WORKBUDDY_BIN"], "/opt/bin/codebuddy")

        # DeepSeek preserved sibling item inside same `- insert:` & replaced old qq2008_chat once
        dsh_text = dsh_cfg.read_text(encoding="utf-8")
        self.assertIn("id: ui-settings", dsh_text)
        self.assertIn("id: other-mcp", dsh_text)
        self.assertEqual(dsh_text.count("id: mcp-server-qq2008_chat"), 1)
        self.assertNotIn("old-python", dsh_text)
        self.assertIn("QQ2008_DEEPSEEK_BIN", dsh_text)

    def test_deepseek_discover_desktop_dirs_returns_paths_without_error(self):
        dirs = dsh._discover_desktop_dirs()
        self.assertIsInstance(dirs, list)
        self.assertTrue(all(isinstance(p, Path) for p in dirs))


if __name__ == "__main__":
    unittest.main()
