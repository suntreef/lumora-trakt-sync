import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.update(LUMORA_API_KEY="x", TRAKT_CLIENT_ID="x", TRAKT_CLIENT_SECRET="x")
import app

app._series_cache["s1"] = {"tmdb": 1399, "tvdb": 121361}
items = [
    {"Id": "m1", "Type": "Movie", "Name": "Dune", "ProviderIds": {"Tmdb": "438631", "Imdb": "tt1160419"},
     "UserData": {"Played": True, "LastPlayedDate": "2026-01-02T03:04:05Z", "PlayCount": 2}},
    {"Id": "e1", "Type": "Episode", "Name": "Winter Is Coming", "SeriesId": "s1", "SeriesName": "GoT",
     "ParentIndexNumber": 1, "IndexNumber": 1,
     "UserData": {"Played": True, "LastPlayedDate": "2026-01-03T00:00:00Z"}},
    {"Id": "e2", "Type": "Episode", "Name": "The Kingsroad", "SeriesId": "s1", "SeriesName": "GoT",
     "ParentIndexNumber": 1, "IndexNumber": 2,
     "UserData": {"Played": True, "LastPlayedDate": "2026-01-04T00:00:00Z"}},
    {"Id": "m2", "Type": "Movie", "Name": "无ID的片", "ProviderIds": {},
     "UserData": {"Played": True, "LastPlayedDate": "2026-01-05T00:00:00Z"}},
]
payload, keys, unmatched, rows = app.build_payload(items, "u1")
assert payload["movies"] == [{"watched_at": "2026-01-02T03:04:05Z",
                               "ids": {"tmdb": 438631, "imdb": "tt1160419"}}], payload
assert payload["shows"][0]["ids"] == {"tmdb": 1399, "tvdb": 121361}
assert payload["shows"][0]["seasons"][0]["number"] == 1
assert [e["number"] for e in payload["shows"][0]["seasons"][0]["episodes"]] == [1, 2]
assert len(keys) == 3 and len(unmatched) == 1 and unmatched[0]["name"] == "无ID的片"
body = app.scrobble_body(items[1], "u1", 42.5)
assert body == {"show": {"ids": {"tmdb": 1399, "tvdb": 121361}},
                "episode": {"season": 1, "number": 1}, "progress": 42.5}, body
print("OK: payload / unmatched / scrobble body 全部通过")
