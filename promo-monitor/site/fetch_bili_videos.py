#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取 B 站合集《AI 羊毛快讯》(sid=9487770) 的已发布视频 → data/bili_videos.json。
用法: python3 fetch_bili_videos.py   （失败时保留旧 JSON，不覆盖）"""
import json, os, re, sys, time, urllib.request, http.cookiejar

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "data", "bili_videos.json")
MID = 475155110
SID = 9487770
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


def get(url, opener, referer="https://space.bilibili.com/475155110"):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Referer": referer, "Accept": "application/json"})
    with opener.open(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def main():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    try:  # 先拿 buvid3 等 cookie，否则接口可能返回 -400
        req = urllib.request.Request("https://www.bilibili.com/", headers={"User-Agent": UA})
        opener.open(req, timeout=20).read(1)
    except Exception:
        pass
    archives = []
    page = 1
    while True:
        url = ("https://api.bilibili.com/x/polymer/web-space/seasons_archives_list"
               "?mid=%d&season_id=%d&page_num=%d&page_size=30" % (MID, SID, page))
        j = get(url, opener)
        if j.get("code") != 0:
            raise SystemExit("API error: %r" % (j,))
        d = j["data"]
        archives.extend(d.get("archives") or [])
        pg = d.get("page") or {}
        if page >= (pg.get("page_num") or 1) or page >= 20:
            break
        page += 1
    archives.sort(key=lambda a: a.get("pubdate") or 0)  # 旧 → 新，第 1 期在前
    videos = []
    for i, a in enumerate(archives):
        ts = a.get("pubdate") or 0
        date = time.strftime("%Y-%m-%d", time.gmtime(ts + 8 * 3600)) if ts else ""
        title = a.get("title") or ""
        m = re.search(r"第\s*(\d+)\s*期", title)
        ep = int(m.group(1)) if m else (i + 1)
        pic = a.get("pic") or ""
        if pic.startswith("http://"):
            pic = "https://" + pic[7:]
        videos.append({
            "ep": ep,
            "bvid": a.get("bvid"),
            "title": title,
            "date": date,
            "pubdate": ts,
            "duration": a.get("duration") or 0,
            "views": (a.get("stat") or {}).get("view") or 0,
            "pic": pic,
        })
    out = {
        "collection": {
            "title": "AI 羊毛快讯",
            "sid": SID,
            "url": "https://space.bilibili.com/475155110/channel/collectiondetail?sid=%d" % SID,
            "owner": "厦大的Andy",
            "owner_url": "https://space.bilibili.com/475155110",
        },
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "videos": videos,
    }
    # 只在视频列表/合集信息变化时落盘（忽略播放量波动，避免每轮都触发重建部署）
    def sig(d):
        return ([(v.get("ep"), v.get("bvid"), v.get("title"), v.get("date"),
                  v.get("pubdate"), v.get("duration"), v.get("pic")) for v in d.get("videos") or []],
                (d.get("collection") or {}).get("sid"), (d.get("collection") or {}).get("title"))
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        old = {}
    if old and sig(old) == sig(out):
        print("UNCHANGED %s %d videos" % (OUT, len(videos)))
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    print("OK %s %d videos (latest: %s)" % (OUT, len(videos), videos[-1]["date"] if videos else "-"))


if __name__ == "__main__":
    main()
