#!/usr/bin/env python3
# AI羊毛巡检器（服务器自运行，纯标准库，python3.6+）
# 一轮 = L2 RSS + L1 官网页采集 → 关键词粗筛 → new-api 网关 LLM 判读 → 去重
#       → Server酱推送 + 更新 flash.json + 重建归档页 + docker cp 部署
# 用法: python3 monitor.py [--dry-run]   (--dry-run: 不推送、不改归档、不标 seen)
import json, os, re, sys, hashlib, urllib.request, urllib.parse, subprocess, datetime, traceback
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(BASE, "state")
RUNS_DIR = os.path.join(BASE, "runs")
SITE_DIR = os.path.join(BASE, "site")
DRY = "--dry-run" in sys.argv

def _cfg(name, default):
    f = os.path.join(BASE, name)
    return open(f).read().strip() if os.path.exists(f) else default


# 判读端可用三个文件覆盖：judge_gateway.txt / judge_keyfile.txt / judge_model.txt
GATEWAY = _cfg("judge_gateway.txt", "http://127.0.0.1:3100/v1/chat/completions")
JUDGE_MODEL = _cfg("judge_model.txt", "sensenova-6.8-flash-lite")
TOKEN_FILE = _cfg("judge_keyfile.txt", "/home/ubuntu/new-api/.andy_master_token")
SCT_FILE = "/home/ubuntu/new-api/.sct_sendkey"

KEYWORDS = re.compile(r"免费|限免|赠送|体验金|代金券|折扣|半价|额度|积分|credits|token|plan|公测|新人|试用|free", re.I)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def log(msg):
    print("[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def now_cn():
    return (datetime.datetime.utcnow() + datetime.timedelta(hours=8))


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return raw.decode("utf-8", "ignore")


def sha(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def load_json(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def html_to_text(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?s)<[^>]+>", "\n", h)
    h = re.sub(r"&nbsp;", " ", h)
    h = re.sub(r"&amp;", "&", h)
    lines = [ln.strip() for ln in h.splitlines()]
    return "\n".join(ln for ln in lines if len(ln) > 1)


def collect_candidates(sources, seen, l1hash, snapdir):
    """返回候选列表 [{origin, vendor_hint, title, text, link}]"""
    cands = []
    # --- L2 RSS/Atom：新条目即候选 ---
    for src in sources["l2_rss"]:
        try:
            xml = fetch(src["url"])
            open(os.path.join(snapdir, "l2_%s.xml" % src["name"].replace("/", "_")), "w", encoding="utf-8").write(xml)
            root = ET.fromstring(xml)
            ns = {"a": "http://www.w3.org/2005/Atom"}
            items = root.findall(".//a:entry", ns) or root.findall(".//item")
            for it in items[:15]:
                if it.tag.endswith("entry"):
                    title = (it.findtext("a:title", "", ns) or "").strip()
                    link_el = it.find("a:link", ns)
                    link = link_el.get("href", "") if link_el is not None else ""
                    summary = (it.findtext("a:summary", "", ns) or it.findtext("a:content", "", ns) or "")
                else:
                    title = (it.findtext("title") or "").strip()
                    link = (it.findtext("link") or "").strip()
                    summary = it.findtext("description") or ""
                if not title:
                    continue
                key = sha("rss|" + (link or title))
                if key in seen:
                    continue
                text = html_to_text(summary)[:600]
                if KEYWORDS.search(title + text):
                    cands.append({"origin": "L2/" + src["name"], "vendor_hint": "", "title": title[:80],
                                  "text": text, "link": link, "key": key})
                else:
                    seen[key] = 1  # 不含关键词的也标 seen，免得每轮重判
            log("L2 %s OK" % src["name"])
        except Exception as e:
            log("L2 %s FAIL %s" % (src["name"], e))
    # --- L1 官网页：文本 hash 变化时，抽含关键词的行做候选 ---
    for src in sources["l1_pages"]:
        try:
            page = fetch(src["url"])
            open(os.path.join(snapdir, "l1_%s.html" % src["vendor"]), "w", encoding="utf-8").write(page)
            text = html_to_text(page)
            if len(text) < 300:
                log("L1 %s 疑似SPA壳(%d字符)，跳过（需渲染，人工周巡覆盖）" % (src["vendor"], len(text)))
                continue
            h = sha(text)
            if l1hash.get(src["url"]) == h:
                log("L1 %s 无变化" % src["vendor"])
                continue
            first = src["url"] not in l1hash
            l1hash[src["url"]] = h
            if first:
                log("L1 %s 首轮建基线，不判读" % src["vendor"])
                continue
            hits = [ln for ln in text.splitlines() if KEYWORDS.search(ln) and len(ln) > 6][:8]
            for i, ln in enumerate(hits):
                key = sha("l1|%s|%s" % (src["url"], ln))
                if key not in seen:
                    cands.append({"origin": "L1/" + src["vendor"], "vendor_hint": src["vendor"],
                                  "title": ln[:80], "text": ln[:600], "link": src["url"], "key": key})
            log("L1 %s 有变化，候选 %d 条" % (src["vendor"], len(hits)))
        except Exception as e:
            log("L1 %s FAIL %s" % (src["vendor"], e))
    # --- L0 模型目录：JSON /models 轮询，diff 出新增 $0 模型（学 dsh-our-free-model 的路数） ---
    catstate_file = os.path.join(STATE_DIR, "catalog.json")
    catstate = json.load(open(catstate_file)) if os.path.exists(catstate_file) else {}

    def probe(src, mid):
        """对新增免费模型发一条最小调用，返回实测结论字符串"""
        p = src.get("probe")
        if not p:
            return "未实测（该源无可匿名探测端点）"
        try:
            body = json.dumps({"model": mid, "max_tokens": 5,
                               "messages": [{"role": "user", "content": "hi"}]}).encode()
            req = urllib.request.Request(p["url"], data=body,
                                         headers=dict(src.get("headers", {}),
                                                      **{"Content-Type": "application/json"}))
            with urllib.request.urlopen(req, timeout=25) as r:
                r.read()
            return "实测可用"
        except urllib.error.HTTPError as e:
            detail = e.read()[:160].decode("utf-8", "ignore") if e.fp else ""
            if e.code == 429 or "UsageLimit" in detail or "rate" in detail.lower():
                return "通道存在，当前配额已满/限流"
            return "实测拒绝 HTTP %d %s" % (e.code, detail[:80])
        except Exception as e:
            return "实测失败：%s" % str(e)[:80]


    for src in sources.get("l0_catalogs", []):
        try:
            req = urllib.request.Request(src["url"], headers=dict(src.get("headers", {})))
            with urllib.request.urlopen(req, timeout=30) as r:
                models = json.loads(r.read().decode("utf-8"))
            items = models.get("data", models if isinstance(models, list) else [])
            free_ids = set()
            for m in items:
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("id", ""))
                pr = m.get("pricing") or {}
                zero = str(pr.get("prompt", "1")) == "0" and str(pr.get("completion", "1")) == "0"
                if mid.endswith("-free") or mid.endswith(":free") or (zero and mid):
                    free_ids.add(mid)
            prev = set(catstate.get(src["url"], []))
            catstate[src["url"]] = sorted(free_ids)
            new_ids = free_ids - prev
            if not prev:
                log("L0 %s 首轮建基线 %d 个免费模型" % (src["vendor"], len(free_ids)))
                continue
            for mid in sorted(new_ids):
                key = sha("l0|%s|%s" % (src["url"], mid))
                if key not in seen:
                    verdict = probe(src, mid)
                    cands.append({"origin": "L0/" + src["vendor"], "vendor_hint": src["vendor"],
                                  "title": "%s 目录新增免费模型 %s" % (src["vendor"], mid),
                                  "text": "上游模型目录（%s）新出现免费模型：%s。实测结论：%s。当前免费池：%s"
                                          % (src["url"], mid, verdict, ", ".join(sorted(free_ids))[:400]),
                                  "link": src.get("doc", src["url"]), "key": key})
                    log("L0 %s 探测 %s → %s" % (src["vendor"], mid, verdict))
            if new_ids:
                log("L0 %s 新增免费模型 %d 个：%s" % (src["vendor"], len(new_ids), ",".join(sorted(new_ids))[:80]))
            else:
                log("L0 %s 无变化（免费 %d 个）" % (src["vendor"], len(free_ids)))
        except Exception as e:
            log("L0 %s FAIL %s" % (src["vendor"], e))
    json.dump(catstate, open(catstate_file, "w"))
    return cands


def judge(cand, token, existing):
    """网关 LLM 判读，返回 dict 或 None（失败/非优惠/重复）"""
    prompt = (
        "你是「AI 羊毛快讯」监控系统的判读器。今天是 %s。\n"
        "下面是一条采集到的文本。只收【大模型 API / AI 编程工具】的免费额度、赠送、限免、折扣、收口截止情报。\n"
        "以下情况一律 is_promo=false：\n"
        "- 多家厂商混合的日报/盘点/清单/教程类内容（只收单一厂商的单一活动）\n"
        "- 与【已有条目】重复的活动（同一活动换个说法也算重复）\n"
        "- 截止日期早于今天的活动，或已下架/已停发的内容\n"
        "- 非大模型/AI 编程工具的内容（排班软件、云电脑、VPN、普通 C 端 App 等）\n"
        "- 泛泛技术新闻、版本发布、与优惠无关的内容\n\n"
        "收录时输出：{\"is_promo\": true, \"vendor\": \"厂商名\", \"kind\": \"new|promo|deadline\", "
        "\"title\": \"<=20字标题\", \"body\": \"<=60字：额度多少、期限多久\", \"action\": \"<=30字建议动作\"}\n"
        "否则输出：{\"is_promo\": false}\n"
        "只输出 JSON，别的什么都不要写。\n\n"
        "已有条目：%s\n\n"
        "来源：%s（厂商线索：%s）\n标题：%s\n片段：%s\n链接：%s"
    ) % (now_cn().strftime("%Y-%m-%d"), "；".join(existing)[:1500],
         cand["origin"], cand["vendor_hint"] or "未知", cand["title"], cand["text"], cand["link"])
    body = json.dumps({
        "model": JUDGE_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": 1000,
    }).encode("utf-8")
    req = urllib.request.Request(GATEWAY, data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=90) as r:
        resp = json.loads(r.read().decode("utf-8"))
    msg = resp["choices"][0]["message"]
    content = msg.get("content") or msg.get("reasoning") or ""
    # 输出是扁平 JSON（无嵌套）；reasoning 里可能混入花括号，逐个尝试解析
    for m in re.finditer(r"\{[^{}]*\}", content, re.S):
        try:
            obj = json.loads(m.group(0))
        except Exception:
            continue
        if "is_promo" in obj:
            return obj if obj.get("is_promo") else None
    return None


def push_sct(title, desp):
    key = open(SCT_FILE).read().strip()
    data = urllib.parse.urlencode({"title": title, "desp": desp}).encode("utf-8")
    urllib.request.urlopen("https://sctapi.ftqq.com/%s.send" % key, data=data, timeout=30)


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    snapdir = os.path.join(RUNS_DIR, now_cn().strftime("%Y%m%d_%H%M"))
    os.makedirs(snapdir, exist_ok=True)
    sources = json.load(open(os.path.join(BASE, "sources.json"), encoding="utf-8"))
    seen = load_json(os.path.join(STATE_DIR, "seen.json"), {})
    l1hash = load_json(os.path.join(STATE_DIR, "l1hash.json"), {})
    token = open(TOKEN_FILE).read().strip()

    cands = collect_candidates(sources, seen, l1hash, snapdir)
    log("候选 %d 条，进入判读" % len(cands))

    flash_path = os.path.join(SITE_DIR, "data", "flash.json")
    flash = load_json(flash_path, {"updated": "", "entries": []})
    existing = {e["title"] for e in flash["entries"]}
    new_entries = []

    for c in cands:
        try:
            obj = judge(c, token, existing)
        except Exception as e:
            log("判读失败(%s)：%s —— 不标 seen，下轮重试" % (c["title"][:20], e))
            continue
        seen[c["key"]] = 1
        if not obj:
            log("× 非优惠：%s" % c["title"][:30])
            continue
        # 兜底过滤：模板残留/过短/聚合日报/多厂商 vendor，判读漏网的在这里再拦一次
        t = (obj.get("title") or "").strip()
        v = (obj.get("vendor") or "").strip()
        if re.search(r"ppio|派欧", v + t, re.I):
            log("× 用户黑名单：%s" % t[:30])
            seen[c["key"]] = 1
            continue
        if len(t) < 4 or t.startswith("<") or "日报" in t or "/" in v:
            log("× 低质条目：[%s] %s" % (v or "?", t[:30]))
            continue
        obj["title"] = t
        if obj["title"] in existing:
            log("× 归档已有：%s" % obj["title"])
            continue
        entry = {
            "date": now_cn().strftime("%Y-%m-%d"),
            "vendor": obj.get("vendor") or c["vendor_hint"] or "未知",
            "kind": obj.get("kind") if obj.get("kind") in ("new", "promo", "deadline") else "promo",
            "title": obj["title"],
            "body": obj.get("body", ""),
            "action": obj.get("action", ""),
            "link": c["link"],
            "status": "active",
        }
        new_entries.append(entry)
        existing.add(entry["title"])
        log("★ 优惠：[%s] %s" % (entry["vendor"], entry["title"]))
        if not DRY:
            try:
                push_sct("🐑 [%s] %s" % (entry["vendor"], entry["title"]),
                         "%s\n\n💡 %s\n\n🔗 %s" % (entry["body"], entry["action"], entry["link"]))
            except Exception as e:
                log("Server酱推送失败：%s" % e)

    deploy_needed = bool(new_entries)
    if new_entries and not DRY:
        flash["entries"] = new_entries + flash["entries"]
        flash["updated"] = now_cn().strftime("%Y-%m-%d")
        save_json(flash_path, flash)

    if not DRY:
        # 每轮顺手同步 B 站《AI 羊毛快讯》合集视频列表（有变化才重建部署）
        vpath = os.path.join(SITE_DIR, "data", "bili_videos.json")
        try:
            before = open(vpath, "rb").read()
        except Exception:
            before = b""
        try:
            rv = subprocess.run(["python3", os.path.join(SITE_DIR, "fetch_bili_videos.py")],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            if rv.returncode != 0:
                log("B站视频抓取失败：%s" % (rv.stderr or rv.stdout)[:120].replace("\n", " "))
            else:
                after = open(vpath, "rb").read()
                if after != before:
                    deploy_needed = True
                    log("B站视频更新：%s" % rv.stdout.strip())
        except Exception as e:
            log("B站视频抓取异常：%s" % e)

    if deploy_needed and not DRY:
        r = subprocess.run(["python3", os.path.join(SITE_DIR, "build_page.py")],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        log("重建页面：%s" % r.stdout.strip())
        r = subprocess.run(["sudo", "-n", "docker", "cp",
                            os.path.join(SITE_DIR, "dist/promo/."), "oj-backend:/app/dist/promo/"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        log("部署：%s" % ("OK" if r.returncode == 0 else "FAIL " + r.stderr[:100]))

    if not DRY:
        # seen 表截断防膨胀
        if len(seen) > 3000:
            seen = dict(list(seen.items())[-2000:])
        save_json(os.path.join(STATE_DIR, "seen.json"), seen)
        save_json(os.path.join(STATE_DIR, "l1hash.json"), l1hash)
    log("一轮结束：新增 %d 条%s" % (len(new_entries), "（dry-run，未落盘）" if DRY else ""))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
