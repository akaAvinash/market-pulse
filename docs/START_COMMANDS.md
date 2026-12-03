# Windows startup commands (bootstrap only)
Use a new PowerShell terminal in a separate empty location. Do not run in Finshot or extracted starter directory. Check `git --version`, `gh --version`, `gh auth status`, `gh api user --jq .login`. If needed install GitHub CLI from https://cli.github.com/ and run `gh auth login` interactively. Confirm owner is akaAvinash, repository name available, and user has approved public creation. If any command fails, stop and diagnose. Do not print access tokens.

```powershell
mkdir market-pulse
cd market-pulse
git init -b main
git commit --allow-empty -m "chore: initialize Market Pulse"
gh repo create akaAvinash/market-pulse --public --source=. --remote=origin --push
gh repo view akaAvinash/market-pulse --json url,visibility
```
Then follow bootstrap prompt: enable review, branch, copy curated files from extracted folder (not .git or local secrets), open M0 PR, review and merge with owner approval. Run `git fetch origin` before creating separate worktrees from reviewed `origin/main`. Codex app may manage worktrees for you; choose one method only.

Local validation for starter (not app): `python -m pip install jsonschema==4.23.0` then `python scripts/validate_contract.py`. Actual frontend/backend startup commands will be supplied by implementation threads. Do not run any release or publish step automatically.
