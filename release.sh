#!/bin/bash
# 一键发布新版本：校验 → 提交 → 打 tag → 推送 → 建 GitHub Release（附三个脚本）
#
# 用法：
#   bash release.sh v0.2.0 "本次更新说明（可多行）"
#   bash release.sh v0.2.0        # 不写说明时，用 git log 自动生成
#
# 约定（见 README「版本与发布约定」）：
#   修 bug → patch(vX.Y.Z+1)   加规则/加参数 → minor   动状态机主结构 → major
set -e
cd "$(dirname "$0")"

V="${1:-}"
NOTES="${2:-}"
[ -n "$V" ] || { echo "用法：bash release.sh vX.Y.Z \"更新说明\""; exit 1; }
case "$V" in
  v[0-9]*.[0-9]*.[0-9]*) ;;
  *) echo "版本号格式应为 vX.Y.Z，当前：$V"; exit 1 ;;
esac

echo "== 1/6 语法检查 =="
python3 -m py_compile xianyu_task1_channel.py xianyu_tasks_auto.py xianyu_video_auto.py
rm -rf __pycache__
echo "   ok"

echo "== 2/6 离线自检（不碰设备） =="
python3 xianyu_tasks_auto.py --selfcheck | tail -1

echo "== 3/6 密钥扫描 =="
if git ls-files -z | xargs -0 grep -ln "sk-[A-Za-z0-9]\{20,\}\|github_pat_" 2>/dev/null; then
  echo "   发现疑似真实密钥，终止发布"; exit 1
fi
echo "   ok"

echo "== 4/6 提交 =="
if [ -n "$(git status --porcelain)" ]; then
  git add -A
  if [ -n "$NOTES" ]; then
    git commit -q -m "$V: $NOTES"
  else
    git commit -q -m "$V"
  fi
else
  echo "   无改动，跳过提交"
fi

echo "== 5/6 打 tag 并推送 =="
git tag "$V"
git push origin main
git push origin --tags

echo "== 6/6 创建 GitHub Release =="
if [ -z "$NOTES" ]; then
  NOTES="$(git log -1 --pretty=%b)"
fi
gh release create "$V" \
  xianyu_task1_channel.py xianyu_tasks_auto.py xianyu_video_auto.py \
  --title "闲鱼自动化脚本 $V" \
  --notes "$NOTES"

echo "=== $V 发布完成 ==="
