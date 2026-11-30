# 每天自动更新的 IPTV 源（GitHub Actions + APTV）

这是一套**零服务器成本**的方案：用 GitHub Actions 每天定时把公开、合法的直播列表聚合去重，生成一条 `playlist.m3u`，Apple TV 上的 APTV 订阅这条链接并开启自动刷新。

---

## ⚠️ 先读：合规边界

- 本方案只包含 **iptv-org** 这类只索引「公开可访问流」、自身不存储视频的开源项目，以及你自己添加的公开源。
- **不接入、不提供**盗版源、破解源、他人付费账号共享源、需要抓包鉴权的源。
- 请仅在你有权观看的范围内使用，并遵守所在地区的法律与版权规定。
- 公开源的可用性完全取决于源头，今天能看的频道明天可能失效，这是免费方案的固有局限。

---

## 一、它是怎么做到「每天自动更新」的

更新发生在两段，缺一不可：

| 段 | 做什么 | 谁负责 |
|---|---|---|
| 源端 | 每天 UTC 16:00（北京时间 00:00）跑脚本，重新拉取各公开源、去重、生成 `playlist.m3u`，提交回仓库 | GitHub Actions |
| 播放器端 | 每次打开 APTV 时，若距上次更新超过 8 小时就重新拉取订阅链接 | APTV「自动刷新配置」开关 |

所以你每天打开 APTV 看的时候，拿到的就是当天凌晨生成的最新列表。

---

## 二、部署步骤（约 5 分钟）

### 1. 建仓库

1. 登录 GitHub → 右上角 `+` → **New repository**
2. Repository name 随便填，例如 `my-iptv-source`
3. 选择 **Public**（**必须是公开仓库**，否则 raw 直链无法被 APTV 匿名访问）
4. 不要勾选 `Add a README file`（保持空仓库最省事）
5. 点 **Create repository**

### 2. 上传文件

把本目录的文件按原结构上传到仓库：

```
my-iptv-source/
├── .github/
│   └── workflows/
│       └── update.yml
├── generate.py
├── requirements.txt
└── README.md
```

> 在仓库页面点 **uploading an existing file**，把 `.github/workflows/update.yml` 一起拖进去即可；GitHub 网页端支持拖拽整个文件夹。

### 3. 先手动跑一次

1. 打开仓库的 **Actions** 标签
2. 左侧点 **每日搜刮更新 IPTV 源**
3. 右侧点 **Run workflow** → **Run workflow**
4. 等 2–5 分钟，看到绿色对勾即成功
5. 刷新仓库首页，应能看到新生成的 `playlist.m3u` 和 `last_update.txt`

> 如果显示红色叉，点进去看日志。最常见原因是仓库没开 Actions 权限：进入 **Settings → Actions → General**，把 Workflow permissions 设为 **Read and write permissions**。

### 4. 拿到直链

仓库首页点 `playlist.m3u` → 点右上角 **Raw**，浏览器地址栏就是你要的直链，格式：

```
https://raw.githubusercontent.com/<你的用户名>/<仓库名>/main/playlist.m3u
```

> 若你的默认分支是 `master`，把链接里的 `main` 换成 `master`。

**备选（更稳，推荐）**：开启 GitHub Pages 后用 Pages 链接。
进入 **Settings → Pages → Build and deployment**，Source 选 `Deploy from a branch`，Branch 选 `main` / `/ (root)`，保存。几天后可用：

```
https://<你的用户名>.github.io/<仓库名>/playlist.m3u
```

---

## 三、APTV 上添加并开启自动刷新

1. Apple TV 打开 **APTV** → 底部点 **配置**
2. 右上角 `+` → 选择 **订阅配置**
3. 填写：
   - **配置链接**：粘贴上一步的 `playlist.m3u` 直链（必须是文件直链，不是网页地址）
   - **配置名称**：如 `每日更新`
   - **节目单地址**：可留空，后续再配 EPG
   - **自动刷新配置**：**务必打开**
4. 保存后，**点一下刚添加的配置**，让右侧出现绿色对勾（不点 = 没启用）
5. 底部切到 **频道**，即可看到列表

**输入长链接的技巧**：用 iPhone 下拉控制中心启动遥控器键盘功能，在手机上粘贴，避免用 Siri Remote 逐字输入。

> APTV 免费版只能添加 1 条订阅配置。本方案生成的是**已经聚合好的单条源**（国内外频道都在里面），所以免费版完全够用。

---

## 四、自定义调整

编辑 `generate.py` 顶部的 CONFIG 区块：

| 想做什么 | 改哪里 |
|---|---|
| 加自己的公开源 | 在 `CUSTOM_SOURCES` 里按格式加 `(分组名, m3u 直链)` |
| 减少同台重复线路 | 调小 `MAX_LINES_PER_NAME`（默认 6） |
| 开启测活剔除失效流 | 在 workflow 里加环境变量 `CHECK_STREAMS: 'true'` |
| 改更新时间 | 改 `update.yml` 里的 cron，UTC 时间 = 北京时间 − 8 |

**关于测活**：默认关闭。因为 GitHub Actions 服务器在海外，测活结果代表不了你家里的网络——很多国内频道流对海外 IP 有限制，会被误杀。如果你主要看国际频道且追求干净，可以开启。

---

## 五、重要提醒

1. **仓库必须 Public**，且不要删掉 `last_update.txt`：脚本每天都写入时间戳，从而每天产生一次提交，这是防止 GitHub「连续 60 天无活动自动停用定时任务」的关键。
2. **定时执行有延迟**：GitHub 的 cron 不保证准点，通常延迟几分钟到几十分钟。
3. **raw 链接有约 5 分钟 CDN 缓存**：每天更新一次的场景无感；若刚手动跑完没变化，稍等几分钟再刷新 APTV。
4. **国内频道的现实**：iptv-org 的国内源主要是央视及部分公开流，卫视数量有限且不稳定；标了 Geo-blocked 的频道在你所在地可能打不开。想要完整稳定的国内频道，正规渠道仍是运营商 IPTV。
5. **EPG 节目单**：APTV 支持在订阅配置里填 XML 或 diyp 接口地址，但需要根据你实际使用的源匹配 `tvg-id`，属于进阶项，可先留空。

---

## 六、常见问题

**Q：Actions 显示成功，但 APTV 里没有频道？**
先在电脑浏览器打开直链，确认能下载到文本且含 `#EXTINF`。若 APTV 仍不显示，上划关闭 App 后重开。

**Q：提示「加载成功但没有频道」？**
检查是否把网页地址当成了文件直链；直链必须以 `.m3u` 结尾或返回纯文本。

**Q：有些频道点开黑屏 / 转圈？**
公开源质量参差，画质从 360p 到 1080p 都有，失效流随时可能出现。脚本每天会自动重新聚合，但无法保证每条都可用。

**Q：想换个播放器？**
iPlayTV、IPTV Smarters、VLC、SeeClap 都支持 M3U URL 订阅，配置方式类似；APTV 的优势是实时预览、EPG 和 iCloud 多端同步。
