import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from witchup_vault.inventory import scan, OFF, ON, UNKNOWN, SHARED
from witchup_vault.agent_ui import view, TABS


class InventoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def write(self, path, value):
        f = self.root / path
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf8")
        return f

    def test_scopes_and_refresh(self):
        content = "---\nname: sketch\n---\n"
        shared = self.write(".agents/skills/design/SKILL.md", content)
        self.write(
            ".codex/config.toml", "[[skills.config]]\npath=" + json.dumps(str(shared)) + "\nenabled=false"
        )
        self.write(".claude/skills/sketch/SKILL.md", content)
        self.write("project/.cursor/skills/sketch/SKILL.md", content + "v2")
        result = scan(self.root, [self.root / "project"])
        items = result.groups["Skill", "sketch"]
        self.assertEqual(len(items), 4)
        self.assertEqual(next(r.state for r in items if r.agent == "Codex"), OFF)
        self.assertEqual(next(r.state for r in items if r.agent == SHARED), UNKNOWN)
        self.assertEqual(sum("内容相同" in r.flags for r in items), 2)
        self.assertIn("同名内容不同", items[0].flags)
        self.assertTrue(any(r.scope == "项目级" for r in items))
        self.assertEqual(len(scan(self.root).groups["Skill", "sketch"]), 3)

    def test_mcp_no_execution_or_leak(self):
        secret = "test-secret-never-return"
        self.write(
            ".cursor/mcp.json",
            {
                "mcpServers": {
                    "demo": {
                        "command": "node",
                        "args": [secret, "tool@latest"],
                        "env": {"API_KEY": secret},
                        "disabled": True,
                    }
                }
            },
        )
        self.write(
            ".codex/config.toml",
            '[mcp_servers.demo]\nenabled=true\nurl="https://invalid/?key=' + secret + '"',
        )
        self.write(".hermes/config.yaml", "mcp_servers:\n  local:\n    command: echo\n")
        with (
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket.connect", side_effect=AssertionError),
        ):
            result = scan(self.root)
        self.assertEqual({e.state for e in result.items}, {ON, OFF, UNKNOWN})
        self.assertIn("疑似明文凭据", next(e.flags for e in result.items if e.agent == "Cursor"))
        for tab in TABS:
            self.assertNotIn(secret, str(view(result, tab)))
        self.assertNotIn(secret, str(vars(result)))

    def test_project_index(self):
        p = self.root / "project"
        self.write("project/.mcp.json", {"mcpServers": {"local": {"command": "echo"}}})
        self.write(".claude.json", {"projects": {str(p): {}}})
        (self.root / ".codex").mkdir()
        db = sqlite3.connect(self.root / ".codex/state_5.sqlite")
        db.execute("create table threads(cwd,updated_at)")
        db.execute("insert into threads values (?,1234)", (str(p),))
        db.commit()
        db.close()
        result = scan(self.root)
        self.assertEqual(len(result.projects), 1)
        self.assertEqual(result.projects[p]["agents"], {"Claude Code", "Codex"})
        self.assertEqual(result.projects[p]["count"], 1)
        self.assertEqual(result.items[0].project, str(p))

    def test_malformed_and_plugin(self):
        self.write(".claude/settings.json", "not-json")
        self.write(".codex/config.toml", '[plugins."tool@market"]\nenabled=false')
        self.write(".codex/plugins/cache/market/tool/1/skills/demo/SKILL.md", "name")
        self.write(
            ".codex/plugins/cache/market/tool/1/.mcp.json",
            {"mcpServers": {"server": {"command": "example"}}},
        )
        i = scan(self.root)
        self.assertEqual(len(i.issues), 1)
        self.assertEqual(sum(r.state == "插件禁用" for r in i.items), 2)

    def test_no_unc_or_traversal(self):
        i = scan(self.root, [r"\\example.invalid\test\folder", self.root / ".." / "x"])
        self.assertFalse(i.projects)
