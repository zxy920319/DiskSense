<img src="assets/witchup-vault.svg" alt="Witchup Vault" height="76">

# Witchup Vault v0.0.8

[简体中文](README.md) · [MIT](LICENSE) · [Third-party notices](THIRD_PARTY.md)

Witchup Vault is a Windows x64 desktop tool with a Chinese interface. Review disk usage, small-file growth, Codex worktrees and AI model dependencies in one local snapshot.

[Previous overview with synthetic data](assets/overview.png)

## Witchup Skill

Use the Skill button in Execution and Permissions or run `python start.py --sync-skill`. Vault calls `~/.local/bin/witchup.exe skill sync`. Update the CLI first for new content. Known legacy files are backed up in place as previous-*.bak. Review unknown variants manually. Installation grants no access.

## First scan

1. Download the Windows x64 ZIP from Releases. Extract it into a writable, private folder. The executable is unsigned.
2. Open Witchup Vault.exe. Select 扫描设置 to change the default C drive or add model locations on other drives. Choose 扫描磁盘.
3. In 空间总览, select an item to see consequences, confidence in the rule match and recovery cost. Compare changes across scans. Overlapping totals and logical file sizes can overstate recoverable space.
4. Use the suggested management entry. Manage Wallpaper Engine subscriptions in Steam. Never delete its Workshop directory directly. Save a protection decision or defer for 30 or 90 days. Review saved choices under 清理与恢复 → 保护规则.

## Safety and privacy

Quarantine keeps files on the same volume and frees no space. Automatic recycling, scheduled checks and expiry are off by default. Check Git remotes only for trusted projects. A pushed branch and inclusion in the default branch are checked separately. Model replacements, memory estimates and missing workflow references require human review.

Snapshots, paths and logs are unencrypted in Witchup Vault-data beside the executable or data for source runs. Exported HTML contains private paths. Do not publish it. Public model catalog updates, downloads, Git checks and dependency tools can use the network. The optional local AI feature sends summaries to a local service.

## Build and test

Use Windows x64 with Python 3.14 including Tk, Node.js and a fresh virtual environment. Integration tests also require Git for Windows and uv. Run the following in the checkout.

```powershell
python -m pip install -r requirements.txt
npm.cmd ci --ignore-scripts --no-audit --no-fund
python -m unittest test_rules
python test_fixture.py
python start.py --self-test
python start.py
.\build.ps1
```

The build produces dist/Witchup Vault.exe. Third-party dependencies retain their own licenses. See [security notes](SECURITY.md) before sharing reports or rebuilding.

## AI environment inventory

Open AI 环境 to refresh local metadata, or add a project folder in 项目. Review the Skills and MCP matrices, plugin caches, links, configuration switches and potential conflicts. Sources include known user and project locations and selected workspace indexes. The read-only Codex index snapshot may lag behind recent activity. Shared locations and cached files do not establish active use. Missing switches and runtime state remain unknown.

The inventory does not launch agents, MCP servers or AI models. Results stay in memory and manually selected roots are saved locally. Configuration arguments and environment values are omitted from the inventory. No uninstall or configuration changes are performed.

Upgrade in place. If Witchup Vault-data does not exist, the app reuses an existing DiskSense-data directory. Legacy quarantine and disabled models remain supported. Re-save startup settings to update a previous login entry.
