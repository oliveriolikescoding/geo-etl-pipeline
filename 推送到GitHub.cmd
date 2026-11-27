@echo off
chcp 65001 >nul
cd /d %~dp0
git add -A
git commit -m "feat: 成都生活设施端到端 ETL 管线（原始 4789 要素 → 双库 + 双图）"
git push -u origin main --force
pause