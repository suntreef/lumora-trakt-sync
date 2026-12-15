# Lumora → Trakt 观看同步（飞牛 NAS Docker 版）

把 Lumora 里**已经看完的**和**之后看的**同步到你的 Trakt 观看历史。
**不**同步整个媒体库/收藏，只同步已看条目。

## 它做两件事

1. **历史补同步（一次性 + 兜底）**：扫描 Lumora 里标记已看的电影/剧集，
   按最后观看时间（LastPlayedDate）批量推到 Trakt。每 5 分钟再扫一遍，
   新看完的自动补上。本地 `data/state.json` 记着已推过的，重启不会重复推。
2. **实时 scrobble**：播放时把开始/暂停/停止和进度报给 Trakt，
   Trakt 上能看到「正在看」，看完自动进历史（和上面第 1 条有去重状态兜底，
   就算 scrobble 漏了，扫描也会补）。

匹配靠 TMDB / IMDB / TVDB ID（剧集用系列 ID + 季/集号）。
没有这些 ID 的条目不会乱推，会列在 `data/preview.json` 的 `unmatched` 里。

## 部署（飞牛）

### 第 1 步：建 Trakt 应用（拿 Client ID，新应用无 Secret）

1. 登录 Trakt，打开 https://trakt.tv/oauth/applications ，点 **New Application**
2. Name 随便填，如 `Lumora Sync`
3. Redirect URI 填：`urn:ietf:wg:oauth:2.0:oob`
4. 保存，复制 **Client ID**（新应用走 PKCE，没有 Client Secret，正常）
   （如果 Trakt 不让你建应用，把页面截图发我，我再想办法）

### 第 2 步：填 docker-compose.yml

解压本包到飞牛任意目录，打开 `docker-compose.yml`，只改这 4 处：

- `LUMORA_API_KEY`：Lumora 管理控制台 → 系统 → API 密钥，创建一个填进去
- `LUMORA_USERNAME`：你的 Lumora 用户名（只同步你自己的，不同步其他用户）
- `TRAKT_CLIENT_ID`：第 1 步拿到的；`TRAKT_CLIENT_SECRET` 新应用没有（PKCE）就留空，老应用有才填
- `LUMORA_URL` 一般不用改（飞牛本机 18096 端口）；改过 Lumora 端口才改

密钥只填在你自己 NAS 的这个文件里，不要发到聊天里。

### 第 3 步：先预览，别急着推

保持 `DRY_RUN: "1"`，在飞牛 Docker 里用 Compose 部署（或命令行
`docker compose up -d --build`），看容器日志：会显示已看条目数、
待同步电影/剧集数、无法匹配数。明细在 `data/preview.json`。

确认数量对、没有把别人的观看算进来、无法匹配的能接受，再下一步。

### 第 4 步：正式同步 + Trakt 授权

把 `DRY_RUN` 改成 `"0"`，重新部署。看日志，会出现一行：

```
打开 https://trakt.tv/activate 输入验证码: XXXX-XXXX
```

打开那个网址，登录你的 Trakt 账号，输入验证码授权。
授权成功后自动开始推历史，日志会显示 Trakt 接收数量。
之后容器常驻：播放实时 scrobble + 每 5 分钟扫描补漏，不用再管。

## 注意

- **重看次数**：Lumora 只给最后观看时间和播放次数，历史里看过多次的，
  补同步只会推最后一次那一条；之后每次看完都会正常新增。
- **Trakt 上已有的历史**：如果 Trakt 里已经有同一部同一时间的记录，
  可能出现重复条目——所以先预览、数量对了再开。本地状态只防本服务重复推。
- **手动标记已看**也会被扫描同步（时间用标记时的 LastPlayedDate，
  没有就用同步当天）。
- 停用：停掉容器即可；`data/` 里是授权 token 和同步状态，删了会重新授权、
  且历史可能重推，备份时带上这个文件夹。
- 改扫描间隔：`SCAN_INTERVAL_SECONDS`；不想实时 scrobble：`SCROBBLE: "0"`。
