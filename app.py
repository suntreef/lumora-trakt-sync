#!/usr/bin/env python3
"""Lumora (Emby-compatible) -> Trakt watch-history sync.

Two parts, as requested:
  1. History backfill: every Movie/Episode already marked played in Lumora
     is pushed to Trakt /sync/history with its LastPlayedDate.
  2. Future playback: scrobble start/pause/stop from live Sessions, plus a
     periodic played-scan catch-up so nothing is missed if scrobbling fails.

Safety defaults:
  - DRY_RUN=1 by default: only writes data/preview.json, pushes nothing.
  - Local state (data/state.json) records item+LastPlayedDate already sent,
    so restarts / re-scans never re-push the same play.
  - Whole library / collection is NEVER synced, only played items.
Stdlib only, no pip dependencies.
"""
import json, os, sys, time, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone

DATA = os.environ.get("DATA_DIR", "/data" if os.path.isdir("/data") else "data")
LUMORA_URL = os.environ.get("LUMORA_URL", "http://host.docker.internal:18096").rstrip("/")
LUMORA_KEY = os.environ.get("LUMORA_API_KEY", "")
LUMORA_USER = os.environ.get("LUMORA_USERNAME", "")      # name or id; empty = first user (logged)
TRAKT_ID = os.environ.get("TRAKT_CLIENT_ID", "")
TRAKT_SECRET = os.environ.get("TRAKT_CLIENT_SECRET", "")
DRY_RUN = os.environ.get("DRY_RUN", "1") not in ("0", "false", "False", "")
SCROBBLE = os.environ.get("SCROBBLE", "1") not in ("0", "false", "False", "")
SCAN_INTERVAL = int(os.environ.get("SCAN_INTERVAL_SECONDS", "300"))
ONCE = os.environ.get("RUN_ONCE", "") in ("1", "true", "True")

def log(*a): print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)

def http(method, url, headers=None, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
        headers={"Content-Type": "application/json", "User-Agent": "lumora-trakt-sync/1.0", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try: return e.code, json.loads(raw) if raw.strip() else {}
        except Exception: return e.code, {"raw": raw[:500]}

# ---------- Lumora / Emby ----------
def lumora(path, params=None):
    q = dict(params or {}); q["api_key"] = LUMORA_KEY
    url = f"{LUMORA_URL}/emby/{path}?" + urllib.parse.urlencode(q)
    status, data = http("GET", url, {"X-Emby-Token": LUMORA_KEY})
    if status != 200: raise RuntimeError(f"Lumora {path} HTTP {status}: {str(data)[:300]}")
    return data

def resolve_user():
    users = lumora("Users")
    if not users: raise RuntimeError("Lumora 返回了空用户列表，检查 API 密钥权限")
    if LUMORA_USER:
        for u in users:
            if LUMORA_USER in (u.get("Name"), u.get("Id")): return u
        raise RuntimeError(f"找不到 Lumora 用户 {LUMORA_USER!r}，现有用户: {[u.get('Name') for u in users]}")
    log(f"未设置 LUMORA_USERNAME，使用第一个用户: {users[0].get('Name')}（不对就改 compose 里的 LUMORA_USERNAME）")
    return users[0]

def played_items(user_id):
    items, start = [], 0
    while True:
        page = lumora(f"Users/{user_id}/Items", {
            "Recursive": "true", "IncludeItemTypes": "Movie,Episode",
            "Filters": "IsPlayed",
            "Fields": "ProviderIds,SeriesName,ParentIndexNumber,IndexNumber",
            "EnableUserData": "true", "StartIndex": start, "Limit": 500,
            "SortBy": "DatePlayed", "SortOrder": "Ascending"})
        batch = page.get("Items", []) if isinstance(page, dict) else []
        items += batch
        if len(batch) < 500: return items
        start += len(batch)

_series_cache = {}
def series_ids(user_id, series_id):
    if series_id not in _series_cache:
        ids, errors = {}, []
        attempts = [
            (f"Users/{user_id}/Items/{series_id}", {"Fields": "ProviderIds"}, False),
            (f"Users/{user_id}/Items",
             {"Ids": series_id, "Fields": "ProviderIds"}, True),
            (f"Items/{series_id}", {"Fields": "ProviderIds"}, False),
        ]
        for path, params, is_list in attempts:
            try:
                resp = lumora(path, params)
                if is_list:
                    batch = resp.get("Items", []) if isinstance(resp, dict) else []
                    it = batch[0] if batch else {}
                else:
                    it = resp if isinstance(resp, dict) else {}
                ids = clean_ids(it.get("ProviderIds"))
                if ids: break
                errors.append(f"{path}: 无 ProviderIds")
            except Exception as e:
                errors.append(f"{path}: {e}")
        if not ids:
            log("取剧集 ProviderIds 失败（已试全部端点）:", series_id, "; ".join(errors))
        _series_cache[series_id] = ids
    return _series_cache[series_id]

def clean_ids(p):
    p = p or {}; out = {}
    for src, dst in (("Tmdb", "tmdb"), ("Imdb", "imdb"), ("Tvdb", "tvdb")):
        v = p.get(src) or p.get(src.lower()) or p.get(src.upper())
        if v in (None, "", 0): continue
        if dst in ("tmdb", "tvdb"):
            try: v = int(v)
            except Exception: continue
        out[dst] = v
    return out

def watched_at(item):
    d = (item.get("UserData") or {}).get("LastPlayedDate")
    return d or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def build_payload(items, user_id):
    """Returns (trakt_payload, sent_keys, unmatched, matched_rows)."""
    movies, shows, keys, unmatched, rows = [], {}, [], [], []
    for it in items:
        key = f"{it.get('Id')}|{watched_at(it)}"
        if it.get("Type") == "Movie":
            ids = clean_ids(it.get("ProviderIds"))
            if not ids: unmatched.append(row(it, "电影无 TMDB/IMDB/TVDB ID")); continue
            movies.append({"watched_at": watched_at(it), "ids": ids})
        elif it.get("Type") == "Episode":
            ids = series_ids(user_id, it.get("SeriesId")) if it.get("SeriesId") else {}
            season, number = it.get("ParentIndexNumber"), it.get("IndexNumber")
            if not ids or season is None or number is None:
                unmatched.append(row(it, "剧集无系列 ID 或季/集号")); continue
            show = shows.setdefault(json.dumps(ids, sort_keys=True), {"ids": ids, "seasons": {}})
            show["seasons"].setdefault(season, []).append({"number": number, "watched_at": watched_at(it)})
        else:
            continue
        keys.append(key); rows.append(row(it, ""))
    show_list = [{"ids": s["ids"],
                  "seasons": [{"number": n, "episodes": eps} for n, eps in sorted(s["seasons"].items())]}
                 for s in shows.values()]
    return {"movies": movies, "shows": show_list}, keys, unmatched, rows

def row(it, reason):
    name = it.get("Name") or "?"
    if it.get("Type") == "Episode":
        name = f"{it.get('SeriesName') or '?'} S{it.get('ParentIndexNumber')}E{it.get('IndexNumber')} {name}"
    return {"name": name, "type": it.get("Type"), "watched_at": watched_at(it),
            "play_count": (it.get("UserData") or {}).get("PlayCount"), "reason": reason}

# ---------- Trakt ----------
class Trakt:
    def __init__(self):
        self.token_file = os.path.join(DATA, "trakt_token.json")
        self.tok = self._load()
    def _load(self):
        try:
            with open(self.token_file) as f: return json.load(f)
        except Exception: return {}
    def _save(self):
        os.makedirs(DATA, exist_ok=True)
        with open(self.token_file, "w") as f: json.dump(self.tok, f)
        try: os.chmod(self.token_file, 0o600)
        except Exception: pass
    def headers(self):
        return {"trakt-api-version": "2", "trakt-api-key": TRAKT_ID,
                "Authorization": f"Bearer {self.tok.get('access_token','')}"}
    def ensure_auth(self):
        if self.tok.get("access_token"):
            exp = self.tok.get("created_at", 0) + self.tok.get("expires_in", 0)
            if exp - time.time() > 86400: return
            if self._refresh(): return
        self._device_flow()
    def _refresh(self):
        if not self.tok.get("refresh_token"): return False
        body = {"refresh_token": self.tok["refresh_token"], "client_id": TRAKT_ID,
                "redirect_uri": "urn:ietf:wg:oauth:2.0:oob", "grant_type": "refresh_token"}
        if TRAKT_SECRET: body["client_secret"] = TRAKT_SECRET  # PKCE 新应用无 Secret，不带此字段
        s, d = http("POST", "https://api.trakt.tv/oauth/token", {}, body)
        if s == 200 and d.get("access_token"):
            self.tok = d; self._save(); log("Trakt token 已刷新"); return True
        log("Trakt token 刷新失败，重新走设备授权:", s); return False
    def _device_flow(self):
        s, d = http("POST", "https://api.trakt.tv/oauth/device/code", {}, {"client_id": TRAKT_ID})
        if s != 200: raise RuntimeError(f"Trakt 设备码申请失败 HTTP {s}: {str(d)[:300]}（检查 Client ID）")
        log("=" * 56)
        log(f"打开 {d.get('verification_url','https://trakt.tv/activate')} 输入验证码: {d.get('user_code')}")
        log("授权后本服务会自动继续（验证码几分钟内有效，过期重启容器会重新出码）")
        log("=" * 56)
        interval, deadline = int(d.get("interval", 5)), time.time() + int(d.get("expires_in", 600))
        while time.time() < deadline:
            time.sleep(interval)
            body = {"code": d["device_code"], "client_id": TRAKT_ID}
            if TRAKT_SECRET: body["client_secret"] = TRAKT_SECRET
            s, t = http("POST", "https://api.trakt.tv/oauth/device/token", {}, body)
            if s == 200 and t.get("access_token"):
                self.tok = t; self._save(); log("Trakt 授权成功 ✅"); return
            if s == 429: interval += 5
            elif s in (404, 409, 410, 418):
                raise RuntimeError(f"Trakt 设备授权失败 HTTP {s}（过期/拒绝），重启容器重试")
        raise RuntimeError("Trakt 设备授权超时，重启容器重试")
    def post(self, path, body):
        self.ensure_auth()
        s, d = http("POST", f"https://api.trakt.tv{path}", self.headers(), body)
        if s == 401 and self._refresh():
            s, d = http("POST", f"https://api.trakt.tv{path}", self.headers(), body)
        return s, d

# ---------- sync ----------
def load_state():
    try:
        with open(os.path.join(DATA, "state.json")) as f: return set(json.load(f).get("sent", []))
    except Exception: return set()

def save_state(sent):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "state.json"), "w") as f:
        json.dump({"sent": sorted(sent)}, f, ensure_ascii=False)

def scan_once(trakt, user):
    items = played_items(user["Id"])
    sent = load_state()
    fresh = [it for it in items if f"{it.get('Id')}|{watched_at(it)}" not in sent]
    payload, keys, unmatched, rows = build_payload(fresh, user["Id"])
    n_m, n_e = len(payload["movies"]), sum(len(s_["episodes"]) for sh in payload["shows"] for s_ in sh["seasons"])
    log(f"已看条目 {len(items)}，待同步电影 {n_m} / 剧集 {n_e}，无法匹配 {len(unmatched)}")
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "preview.json"), "w") as f:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(), "dry_run": DRY_RUN,
                   "movies": n_m, "episodes": n_e, "matched": rows, "unmatched": unmatched},
                  f, ensure_ascii=False, indent=1)
    if DRY_RUN:
        log("DRY_RUN=1 预览模式：没推任何东西。看 data/preview.json，确认无误后改 DRY_RUN=0 重启。")
        return
    if not keys: return
    # batch in chunks of 200 movies / whole shows (Trakt accepts large, chunk to be safe)
    chunks, cur = [], {"movies": [], "shows": []}
    for m in payload["movies"]:
        cur["movies"].append(m)
        if len(cur["movies"]) >= 200: chunks.append(cur); cur = {"movies": [], "shows": []}
    cur["shows"] = payload["shows"]; chunks.append(cur)
    for c in chunks:
        if not c["movies"] and not c["shows"]: continue
        s, d = trakt.post("/sync/history", c)
        if s not in (200, 201): raise RuntimeError(f"Trakt /sync/history HTTP {s}: {str(d)[:400]}")
        log("Trakt 已接收:", json.dumps(d.get("added", d), ensure_ascii=False)[:300],
            "未找到:", json.dumps(d.get("not_found", {}), ensure_ascii=False)[:300])
    save_state(sent | set(keys))
    log(f"同步完成并记录状态 {len(keys)} 条，后续只推新增/新看完的。")

def scrobble_loop(trakt, user):
    """Live start/pause/stop for the configured user; played-scan is the backstop."""
    active = {}
    while True:
        try:
            sessions = lumora("Sessions")
            seen = set()
            for s_ in sessions if isinstance(sessions, list) else []:
                if s_.get("UserId") != user["Id"] and s_.get("UserName") != user.get("Name"): continue
                item, state = s_.get("NowPlayingItem") or {}, s_.get("PlayState") or {}
                if not item.get("Id"): continue
                seen.add(s_.get("Id"))
                pos, run = state.get("PositionTicks") or 0, item.get("RunTimeTicks") or 0
                progress = round(100.0 * pos / run, 2) if run else 0
                body = scrobble_body(item, user["Id"], progress)
                if not body: continue
                prev = active.get(s_.get("Id"))
                paused = bool(state.get("IsPaused"))
                if prev is None:
                    if not DRY_RUN: trakt.post("/scrobble/start", body)
                    log("scrobble start:", body)
                elif paused != prev["paused"]:
                    if not DRY_RUN: trakt.post("/scrobble/pause" if paused else "/scrobble/start", body)
                active[s_.get("Id")] = {"paused": paused, "body": body, "progress": progress}
            for sid in list(active):
                if sid not in seen:
                    b = dict(active.pop(sid)["body"])
                    if not DRY_RUN: trakt.post("/scrobble/stop", b)
                    log("scrobble stop:", b)
        except Exception as e:
            log("scrobble 轮询出错（不影响历史同步）:", e)
        time.sleep(15)

def scrobble_body(item, user_id, progress):
    if item.get("Type") == "Movie":
        ids = clean_ids(item.get("ProviderIds"))
        return {"movie": {"ids": ids}, "progress": progress} if ids else None
    if item.get("Type") == "Episode":
        ids = series_ids(user_id, item.get("SeriesId")) if item.get("SeriesId") else {}
        if ids and item.get("ParentIndexNumber") is not None and item.get("IndexNumber") is not None:
            return {"show": {"ids": ids},
                    "episode": {"season": item["ParentIndexNumber"], "number": item["IndexNumber"]},
                    "progress": progress}
    return None

def main():
    missing = [n for n, v in (("LUMORA_API_KEY", LUMORA_KEY), ("TRAKT_CLIENT_ID", TRAKT_ID)) if not v]
    if missing: log("缺少配置:", ", ".join(missing), "——填好 docker-compose.yml 再重启"); sys.exit(1)
    user = resolve_user()
    log(f"Lumora 用户: {user.get('Name')}  DRY_RUN={DRY_RUN}  SCROBBLE={SCROBBLE}")
    trakt = Trakt()
    if not DRY_RUN: trakt.ensure_auth()
    scan_once(trakt, user)
    if ONCE: return
    if SCROBBLE and not DRY_RUN:
        import threading; threading.Thread(target=scrobble_loop, args=(trakt, user), daemon=True).start()
    while True:
        time.sleep(SCAN_INTERVAL)
        try: scan_once(trakt, user)
        except Exception as e: log("本轮扫描失败，下轮重试:", e)

if __name__ == "__main__":
    main()
