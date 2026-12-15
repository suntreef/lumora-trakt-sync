# Lumora → Trakt 观看历史同步

把 **拾光 Lumora** 里你**已经看完的**和**之后看的**电影/剧集，
自动同步到你的 **Trakt 观看历史**。Docker 一键部署，镜像直接拉取，
不用下载源码、不用自己构建。

![工作原理](docs/images/architecture.png)

> 上图及本文配图均为示意图，不是真实截图。

## 效果是什么样

- **历史补齐**：第一次运行把 Lumora 里所有标记已看的电影/剧集，
  按最后观看时间批量推到 Trakt，Trakt 个人页 History 里立刻能看到。
- **实时 scrobble**：之后你在 Lumora 播放时，Trakt 会显示「正在看」，
  暂停/停止/看完都会上报，看完自动进历史。
- **自动补漏**：每 5 分钟再扫一遍已看列表，就算实时上报漏了也会补上；
  本地记着已推过的，重启、更新都不会重复推。
- **只同步你一个人**：只同步你填的那个 Lumora 用户，不会把家人/朋友的观看算进来。

## 不支持什么（先说清，免得误会）

- **不**同步整个媒体库/收藏（collection），只同步已看。
- 没有 TMDB / IMDB / TVDB ID 的条目无法匹配（比如自己整理的、
  没有 TMDB 词条的综艺），会被列在 `data/preview.json` 的 `unmatched` 里跳过，
  不会乱推到别的片子上。
- 重看多次的，历史补齐时只推最后一次（Lumora 只给最后观看时间）；
  部署之后每次看完都会正常新增一条。
- Trakt 上如果已经有同一部同一时间的历史，可能出现重复条目，
  所以下面有「预览模式」先让你核对数量。

## 部署四步总览

![部署四步](docs/images/deploy-steps.png)

## 准备工作（5 分钟，拿两个东西）

### 1. Lumora API 密钥

1. 浏览器打开你的 Lumora，进入**管理控制台**
2. 左侧 **系统 → API 密钥**
3. 点创建（名字随便，如 `trakt-sync`），复制生成的密钥，存好

### 2. Trakt 应用 Client ID

1. 登录 Trakt，打开 https://trakt.tv/oauth/applications
2. 点 **New Application / Create app**
3. 填：
   - **App name**：随便，如 `Lumora Sync`
   - **Description**：空着
   - **App type**：选 **Development**（自己用足够）
   - **Redirect URIs**：填 `urn:ietf:wg:oauth:2.0:oob`
   - **Allowed origins**：空着
4. 点 **Create app**，复制页面上的 **Client ID**
5. 注意：Trakt 新应用走 PKCE，**没有 Client Secret**，页面写
   "Not issued" 是正常的，compose 里那一项留空就行。
   （老应用如果有 Secret，也可以填上，两种都支持。）

## 部署

### 方式 A：飞牛 / 群晖等 NAS（推荐，和 Lumora 同一台机器）

1. 在 NAS 上新建一个文件夹，如 `lumora-trakt-sync`
2. 把下面这份 `docker-compose.yml` 复制进去（仓库里也有同名文件）
3. 按注释改 4 处：`LUMORA_API_KEY`、`LUMORA_USERNAME`、`TRAKT_CLIENT_ID`，
   以及 Lumora 不在本机/改过端口时才改 `LUMORA_URL`
4. 飞牛：Docker → Compose → 新建项目，选这个文件，启动；
   群晖：Container Manager → 项目 → 新增，选这个文件，启动

### 方式 B：甲骨文 / 任意服务器 / 任意 Docker

```bash
mkdir lumora-trakt-sync && cd lumora-trakt-sync
# 把下面的 docker-compose.yml 存到这个目录，改好 4 处
docker compose up -d
docker logs -f lumora-trakt-sync
```

注意：这种部署下 `LUMORA_URL` 必须填**这台机器能访问到的** Lumora 地址
（内网 IP、域名或内网穿透地址）。只有局域网地址、服务器又不在家里的话够不着，
那就用方式 A 部署到 NAS 本机。

### docker-compose.yml 模板

```yaml
services:
  lumora-trakt-sync:
    image: ghcr.io/suntreef/lumora-trakt-sync:latest
    container_name: lumora-trakt-sync
    restart: unless-stopped
    extra_hosts:
      - "host.docker.internal:host-gateway"
    environment:
      TZ: "Asia/Shanghai"
      LUMORA_URL: "http://host.docker.internal:18096"
      LUMORA_API_KEY: "填你的Lumora_API密钥"
      LUMORA_USERNAME: "填你的Lumora用户名"
      TRAKT_CLIENT_ID: "填Trakt_Client_ID"
      TRAKT_CLIENT_SECRET: ""
      DRY_RUN: "1"
      SCROBBLE: "1"
      SCAN_INTERVAL_SECONDS: "300"
    volumes:
      - ./data:/data
```

密钥只填在你自己机器的这个文件里，不要发给任何人、不要提交到 GitHub。

## 第一次运行：先预览，再正式

### 第 1 步：预览模式（默认，别跳过）

保持 `DRY_RUN: "1"` 启动，看容器日志。库大的话第一轮扫描要十几到几十分钟，
日志会显示类似：

![日志示例](docs/images/log-example.png)

重点核对三件事：

1. **已看条目数**和你在 Lumora 里的已看数量对不对得上
2. **待同步电影/剧集数**合理，没有把别人的观看算进来
   （用户名填错会同步错人，这一步就是防这个）
3. **无法匹配数**能接受；明细看同目录 `data/preview.json` 的 `unmatched` 列表

预览模式不会往 Trakt 推任何东西，放心多跑几轮。

### 第 2 步：正式同步 + Trakt 授权

确认无误后，把 `DRY_RUN` 改成 `"0"`，重新启动容器
（飞牛/群晖在 Compose 项目里点重新部署；命令行 `docker compose up -d`）。

看日志，会出现一行：

```
打开 https://auth.trakt.tv/activate 输入验证码: XXXXXXXX
```

1. 浏览器打开 https://auth.trakt.tv/activate
2. 登录你的 Trakt 账号，输入日志里的验证码，点授权
   （验证码几分钟内有效，过期了重启容器会出新码）
3. 日志显示 `Trakt 授权成功` 后自动开始推历史，
   推完会显示接收数量，去 Trakt 个人页 History 核对

之后容器常驻运行：播放实时 scrobble + 每 5 分钟扫描补漏，不用再管。
所有日志时间均为北京时间（Asia/Shanghai）。

## 更新方法

镜像更新后，在部署目录执行：

```bash
docker compose pull
docker compose up -d
```

飞牛/群晖在 Compose 项目里点「更新/重新部署」并选择拉取最新镜像。
`data/` 文件夹里是授权 token 和同步状态，更新时不要删，删了会重新授权且历史可能重推。

## 常见问题

**Q：无法匹配很多，怎么办？**
A：先看 `data/preview.json` 的 `unmatched`。多数是 Lumora 里没刮到
TMDB/IMDB ID 的剧（综艺、老动画常见）：在 Lumora 里给这部剧手动匹配一下
元数据，下一轮扫描会自动补上。自己整理、确实没有 TMDB 词条的，
Trakt 上也没有对应条目，只能跳过，不影响其他条目。

**Q：日志报 HTTP 522 / 551 取剧集 ID 失败？**
A：这是 Lumora 接口对个别剧集返回的错误。本服务会依次换三个接口重试，
一般能拿到；实在拿不到的那部会进无法匹配列表，下一轮扫描还会再试。

**Q：日志时间不对，差 8 小时？**
A：确认 compose 里有 `TZ: "Asia/Shanghai"`，改完重启容器。
镜像默认也是北京时间。

**Q：Trakt 授权验证码过期了 / 没看到验证码？**
A：重启容器，日志会重新出一行验证码。注意只有 `DRY_RUN: "0"`
且还没授权过时才会出码；授权成功后 token 存在 `data/` 里，不用重复授权。

**Q：同步会不会把我整个库都推到 Trakt？**
A：不会。只推标记已看的条目和实时播放，不推收藏/媒体库。

**Q：换机器部署要注意什么？**
A：把整个部署目录（含 `data/`）一起拷过去，改好 `LUMORA_URL` 再启动，
不用重新授权，也不会重复推历史。

**Q：不想实时 scrobble，只想定时补？**
A：`SCROBBLE: "0"`。扫描间隔改 `SCAN_INTERVAL_SECONDS`（秒）。

## 环境变量一览

| 变量 | 必填 | 说明 |
|---|---|---|
| `LUMORA_URL` | 是 | Lumora 地址，同机默认 `http://host.docker.internal:18096` |
| `LUMORA_API_KEY` | 是 | Lumora 管理控制台 → 系统 → API 密钥 |
| `LUMORA_USERNAME` | 是 | 只同步这个 Lumora 用户 |
| `TRAKT_CLIENT_ID` | 是 | Trakt 应用 Client ID |
| `TRAKT_CLIENT_SECRET` | 否 | 新应用没有，留空；老应用有才填 |
| `DRY_RUN` | 否 | `1`=预览不推（默认），`0`=正式同步 |
| `SCROBBLE` | 否 | `1`=实时上报播放（默认），`0`=只定时扫描 |
| `SCAN_INTERVAL_SECONDS` | 否 | 扫描间隔秒数，默认 300 |
| `TZ` | 否 | 时区，默认 `Asia/Shanghai`（北京时间） |
