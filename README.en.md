<img src="assets/witchup-vault.svg" alt="Witchup Vault" height="76">

# Witchup Vault · DiskSense v0.0.5

[简体中文](README.md) · [MIT](LICENSE) · [Third-party notices](THIRD_PARTY.md)

DiskSense is a Windows x64 desktop tool with a Chinese interface. Review disk usage, small-file growth, Codex worktrees and AI model dependencies in one local snapshot.

![Overview with synthetic data](assets/overview.png)

## First scan

1. Download the Windows x64 ZIP from Releases. Extract it into a writable, private folder. The executable is unsigned.
2. Open DiskSense.exe. Select 扫描设置 to change the default C drive or add model locations on other drives. Choose 开始扫描.
3. In 空间总览, select an item to see consequences, confidence in the rule match and recovery cost. Compare changes across scans. Overlapping totals and logical file sizes can overstate recoverable space.
4. Use the suggested management entry. Manage Wallpaper Engine subscriptions in Steam. Never delete its Workshop directory directly. Save a protection decision or defer for 30 or 90 days. Review saved choices under 管理中心 → 保护规则.

## Safety and privacy

Quarantine keeps files on the same volume and frees no space. Automatic recycling, scheduled checks and expiry are off by default. Check Git remotes only for trusted projects. A pushed branch and inclusion in the default branch are checked separately. Model replacements, memory estimates and missing workflow references require human review.

Snapshots, paths and logs are unencrypted in DiskSense-data beside the executable or data for source runs. Exported HTML contains private paths. Do not publish it. Public model catalog updates, downloads, Git checks and dependency tools can use the network. The optional local AI feature sends summaries to a local service.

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

The build produces dist/DiskSense.exe. Third-party dependencies retain their own licenses. See [security notes](SECURITY.md) before sharing reports or rebuilding.
