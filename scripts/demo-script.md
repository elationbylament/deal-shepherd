# Deal Shepherd demo 脚本（30–45 秒，录屏）

目标：巡检 → 生成日报 → GitHub 多一条提交 → Sprite 里没有密钥。
全程不露任何 token；录之前关通知、开勿扰。

## 分镜

1. **0–5s 开场**：打开 Sprite 公开 URL，丑毛衣界面全屏。
   旁白/字幕：「Deal Shepherd — a personal agent on a Fly Sprite that herds
   freebies before they expire. Yes, the sweater is intentional.」
2. **5–15s 巡检**：点「🔔 摇铃巡检 Run patrol」，页面刷新，羊群进度条 +
   按截止排序的卡片（今晚赶回圈的红框在最前）。
   字幕：「It patrols public sources — Epic free games, HN free-tier tips —
   dedupes, drops expired, sorts by deadline. Unverified tips are labelled.」
3. **15–25s 发布**：点「📬 发日报 Publish via GitHub connector」，返回
   commit 链接；切到 GitHub 仓库，`reports/<今天>.md` 新提交，点开日报。
   字幕：「The daily report commits itself to GitHub through a Sprites
   connector.」
4. **25–35s 卖点收尾**：切 Sprite 终端，敲
   `env | grep -i -E 'token|secret|key'` → 空输出；
   再敲 `sprite-env connectors find github` → `match: connected`。
   字幕：「And the GitHub token? It never entered the Sprite. The gateway
   holds it. 🐑🧶」
5. **35–40s 结尾**：回丑毛衣界面定格，字幕放仓库链接 + @flydotio。

## 录制前检查
- [ ] Fei 已看过 demo 和简介并点头（发布前置条件）
- [ ] 巡检能抓到真实数据（不是 sample flock）；抓不到就换时间再录，不造假
- [ ] REPORT_REPO 指向公开仓库，提交真的能落
- [ ] 终端历史/环境里没有任何真实密钥出镜
- [ ] Fly 用量仍在 $1 额度内，录完让 Sprite 睡觉
