#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# AI 羊毛快讯归档页生成器 v2：读 data/flash.json + data/bili_videos.json
# → dist/promo/index.html（单文件静态页，无外部依赖）
import json, html, pathlib

ROOT = pathlib.Path(__file__).parent
data = json.loads((ROOT / "data/flash.json").read_text(encoding="utf-8"))
entries = data.get("entries") or []
try:
    bili = json.loads((ROOT / "data/bili_videos.json").read_text(encoding="utf-8"))
except Exception:
    bili = {"collection": {"title": "AI 羊毛快讯", "url": "https://space.bilibili.com/475155110"},
            "videos": []}

KINDS = [
    ("new", "🆕 新上线", "#16a34a"),
    ("promo", "🎁 优惠活动", "#d97706"),
    ("deadline", "⏰ 即将到期", "#dc2626"),
    ("baseline", "📌 在期基线", "#64748b"),
]
KIND = {k: (label, color) for k, label, color in KINDS}

# 归档按日期新 → 旧；同一天保持原有顺序（稳定排序）
entries = sorted(entries, key=lambda e: e.get("date") or "", reverse=True)
vendor_counts = {}
for e in entries:
    v = e.get("vendor") or "未知"
    vendor_counts[v] = vendor_counts.get(v, 0) + 1
vendors = sorted(vendor_counts, key=lambda v: (-vendor_counts[v], v))
kind_counts = {k: sum(1 for e in entries if e.get("kind") == k) for k, _, _ in KINDS}


def esc(s):
    return html.escape(str(s or ""), quote=True)


def fmt_duration(sec):
    sec = int(sec or 0)
    m, s = divmod(sec, 60)
    return "%d:%02d" % (m, s)


cards = []
for e in entries:
    kind = e.get("kind") if e.get("kind") in KIND else "promo"
    label, color = KIND[kind]
    vendor = e.get("vendor") or "未知"
    search = " ".join([vendor, e.get("title") or "", e.get("body") or "",
                       e.get("action") or "", label]).lower()
    cards.append(f"""
      <article class="card k-{kind}" data-kind="{kind}" data-vendor="{esc(vendor)}" data-search="{esc(search)}">
        <div class="card-top">
          <span class="badge"><i></i>{esc(label)}</span>
          <span class="vendor">{esc(vendor)}</span>
          <time>{esc(e.get('date', ''))}</time>
        </div>
        <h3>{esc(e.get('title', ''))}</h3>
        <p class="body">{esc(e.get('body', ''))}</p>
        <p class="action"><span>💡</span><span>{esc(e.get('action', ''))}</span></p>
        <a class="src" href="{esc(e.get('link', '#'))}" target="_blank" rel="noopener">查看来源 ↗</a>
      </article>""")

vendor_opts = "".join(
    f'<option value="{esc(v)}">{esc(v)}（{vendor_counts[v]}）</option>' for v in vendors)

kind_tabs = '<button class="tab on" data-k="">全部 <span>%d</span></button>' % len(entries)
for k, label, _ in KINDS:
    kind_tabs += ('\n      <button class="tab" data-k="%s">%s <span>%d</span></button>'
                  % (k, esc(label), kind_counts.get(k, 0)))

collection = bili.get("collection") or {}
collection_url = collection.get("url") or "https://space.bilibili.com/475155110"
collection_title = collection.get("title") or "AI 羊毛快讯"
owner = collection.get("owner") or "厦大的Andy"
owner_url = collection.get("owner_url") or "https://space.bilibili.com/475155110"
videos = sorted(bili.get("videos") or [], key=lambda v: v.get("pubdate") or 0)

video_cards = []
for v in videos:
    ep = v.get("ep") or ""
    title = v.get("title") or ""
    bvid = v.get("bvid") or ""
    if not bvid:
        continue
    pic = v.get("pic") or ""
    video_cards.append(f"""
      <a class="vcard" href="https://www.bilibili.com/video/{esc(bvid)}" target="_blank" rel="noopener">
        <div class="thumb">
          <img src="{esc(pic)}" alt="{esc(title)}" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.style.display='none'">
          <span class="ep">第 {esc(ep)} 期</span>
          <span class="play"><b>▶</b></span>
          <span class="dur">{fmt_duration(v.get('duration'))}</span>
        </div>
        <div class="vbody">
          <h3>{esc(title)}</h3>
          <p class="vmeta"><span>{esc(v.get('date', ''))}</span><span>{int(v.get('views') or 0):,} 播放</span></p>
        </div>
      </a>""")

updated = data.get("updated") or ""
n_videos = len(video_cards)

CSS = r"""
:root{
  --bg:#f7f4ee; --bg-2:#efe9dd; --card:#fffdf9; --fg:#1c2430; --sub:#66707e;
  --line:#e6dece; --accent:#ea580c; --accent-2:#0f766e; --link:#1d4ed8;
  --shadow:0 1px 2px rgba(28,36,48,.05),0 12px 32px -18px rgba(28,36,48,.28);
  --radius:18px;
  color-scheme:light;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --bg:#0c1118; --bg-2:#131a24; --card:#141c27; --fg:#e7edf5; --sub:#93a1b3;
    --line:#253042; --accent:#fb923c; --accent-2:#2dd4bf; --link:#7dd3fc;
    --shadow:0 1px 2px rgba(0,0,0,.4),0 16px 40px -20px rgba(0,0,0,.8);
    color-scheme:dark;
  }
}
:root[data-theme="dark"]{
  --bg:#0c1118; --bg-2:#131a24; --card:#141c27; --fg:#e7edf5; --sub:#93a1b3;
  --line:#253042; --accent:#fb923c; --accent-2:#2dd4bf; --link:#7dd3fc;
  --shadow:0 1px 2px rgba(0,0,0,.4),0 16px 40px -20px rgba(0,0,0,.8);
  color-scheme:dark;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{
  margin:0;background:var(--bg);color:var(--fg);
  font:15px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans SC",sans-serif;
  -webkit-font-smoothing:antialiased;
}
body::before{
  content:"";position:fixed;inset:0;pointer-events:none;z-index:-1;
  background:
    radial-gradient(900px 420px at 85% -8%, rgba(251,146,60,.16), transparent 60%),
    radial-gradient(700px 380px at -8% 18%, rgba(45,212,191,.11), transparent 60%);
}
a{color:var(--link);text-underline-offset:3px}
button{font:inherit}
.wrap{max-width:1120px;margin:0 auto;padding:0 18px 56px}
/* head */
.site-head{
  position:sticky;top:0;z-index:50;
  backdrop-filter:saturate(1.4) blur(14px);-webkit-backdrop-filter:saturate(1.4) blur(14px);
  background:color-mix(in srgb, var(--bg) 78%, transparent);
  border-bottom:1px solid color-mix(in srgb, var(--line) 75%, transparent);
}
.head-inner{max-width:1120px;margin:0 auto;padding:11px 18px;display:flex;align-items:center;gap:14px}
.brand{display:flex;align-items:center;gap:8px;font-weight:800;font-size:16px;color:var(--fg);text-decoration:none;letter-spacing:.01em}
.brand .logo{font-size:20px;line-height:1}
.nav{display:flex;align-items:center;gap:4px;margin-left:auto}
.nav a{color:var(--sub);text-decoration:none;font-size:13.5px;padding:6px 10px;border-radius:999px;transition:.15s}
.nav a:hover{color:var(--fg);background:var(--bg-2)}
.theme-btn{border:1px solid var(--line);background:var(--card);color:var(--fg);width:34px;height:34px;border-radius:10px;cursor:pointer;display:grid;place-items:center;font-size:15px;transition:.15s}
.theme-btn:hover{border-color:var(--accent);transform:translateY(-1px)}
/* hero */
.hero{
  position:relative;overflow:hidden;margin-top:26px;border-radius:26px;padding:clamp(26px,5vw,52px);
  background:linear-gradient(135deg,#0b1220 0%,#14243b 46%,#3b1b0c 100%);
  color:#f4f7fb;box-shadow:0 24px 60px -28px rgba(11,18,32,.75);
}
.hero::before{content:"";position:absolute;inset:0;pointer-events:none;
  background:
    radial-gradient(520px 300px at 88% 10%, rgba(251,146,60,.32), transparent 65%),
    radial-gradient(440px 280px at 8% 95%, rgba(45,212,191,.22), transparent 65%),
    linear-gradient(rgba(255,255,255,.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.045) 1px, transparent 1px);
  background-size:auto,auto,34px 34px,34px 34px;
}
.hero-inner{position:relative;z-index:1}
.eyebrow{display:inline-flex;align-items:center;gap:7px;font:600 11.5px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
  letter-spacing:.12em;color:#fed7aa;background:rgba(251,146,60,.13);border:1px solid rgba(251,146,60,.32);
  padding:7px 11px;border-radius:999px}
.eyebrow i{width:6px;height:6px;border-radius:50%;background:#34d399;box-shadow:0 0 0 4px rgba(52,211,153,.18);animation:pulse 2.2s infinite}
@keyframes pulse{50%{box-shadow:0 0 0 7px rgba(52,211,153,0)}}
.hero h1{margin:16px 0 10px;font-size:clamp(34px,5.6vw,56px);line-height:1.08;letter-spacing:-.02em;font-weight:800;
  background:linear-gradient(100deg,#fff 10%,#ffd9b3 60%,#fdba74 100%);-webkit-background-clip:text;background-clip:text;color:transparent}
.lede{max-width:640px;color:#c8d5e6;font-size:15px;margin:0}
.lede b{color:#fff;font-weight:600}
.hero-actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:22px}
.btn{display:inline-flex;align-items:center;gap:6px;text-decoration:none;font-weight:600;font-size:14px;
  padding:10px 16px;border-radius:12px;transition:.16s;border:1px solid transparent}
.btn.primary{background:linear-gradient(180deg,#fdba74,#f97316);color:#1c1206;box-shadow:0 8px 22px -10px rgba(249,115,22,.8)}
.btn.primary:hover{transform:translateY(-1px);filter:brightness(1.05)}
.btn.ghost{color:#e8f0fa;border-color:rgba(255,255,255,.24);background:rgba(255,255,255,.06)}
.btn.ghost:hover{background:rgba(255,255,255,.12);border-color:rgba(255,255,255,.4)}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:26px}
.stat{background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.12);border-radius:14px;padding:12px 14px;backdrop-filter:blur(6px)}
.stat .n{font-size:22px;font-weight:800;line-height:1.2;color:#fff;font-variant-numeric:tabular-nums}
.stat .k{font-size:11.5px;color:#a9bcd2;margin-top:2px;letter-spacing:.04em}
/* sections */
.section{margin-top:46px;scroll-margin-top:72px}
.sec-head{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:16px;flex-wrap:wrap}
.sec-head h2{margin:0;font-size:22px;letter-spacing:-.01em}
.sec-head p{margin:5px 0 0;color:var(--sub);font-size:13.5px}
.more{font-size:13px;text-decoration:none;color:var(--accent);font-weight:600;white-space:nowrap;padding:6px 10px;border-radius:999px;border:1px solid color-mix(in srgb,var(--accent) 35%,transparent)}
.more:hover{background:color-mix(in srgb,var(--accent) 10%,transparent)}
/* videos */
.video-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.vcard{display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
  overflow:hidden;text-decoration:none;color:inherit;box-shadow:0 1px 2px rgba(0,0,0,.03);transition:transform .18s,box-shadow .18s,border-color .18s}
.vcard:hover{transform:translateY(-4px);box-shadow:var(--shadow);border-color:color-mix(in srgb,var(--accent) 45%,var(--line))}
.thumb{position:relative;aspect-ratio:16/9;background:linear-gradient(135deg,#1e293b,#3b1b0c);overflow:hidden}
.thumb img{width:100%;height:100%;object-fit:cover;display:block;transition:transform .35s}
.vcard:hover .thumb img{transform:scale(1.045)}
.ep{position:absolute;top:10px;left:10px;background:rgba(12,17,24,.78);color:#fff;font:600 11px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
  padding:6px 8px;border-radius:8px;backdrop-filter:blur(6px);letter-spacing:.04em}
.dur{position:absolute;right:10px;bottom:10px;background:rgba(12,17,24,.78);color:#fff;font:600 11px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
  padding:5px 7px;border-radius:7px}
.play{position:absolute;inset:0;display:grid;place-items:center;opacity:0;transition:.18s;background:rgba(12,17,24,.22)}
.vcard:hover .play{opacity:1}
.play b{width:48px;height:48px;border-radius:50%;background:rgba(255,255,255,.92);color:#c2410c;display:grid;place-items:center;font-size:17px;padding-left:3px;box-shadow:0 8px 22px rgba(0,0,0,.35)}
.vbody{padding:13px 15px 15px;display:flex;flex-direction:column;gap:8px;flex:1}
.vbody h3{margin:0;font-size:14.5px;line-height:1.5;font-weight:650;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.vmeta{display:flex;justify-content:space-between;gap:8px;margin:0;color:var(--sub);font-size:12px;font-variant-numeric:tabular-nums}
/* archive toolbar */
.toolbar{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:12px}
.search{position:relative;flex:1 1 260px}
.search svg{position:absolute;left:12px;top:50%;transform:translateY(-50%);width:16px;height:16px;color:var(--sub);pointer-events:none}
.search input{width:100%;padding:10px 14px 10px 36px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--fg);font-size:14px;outline:none;transition:.15s}
.search input:focus{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 16%,transparent)}
select{padding:10px 34px 10px 12px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--fg);font-size:13.5px;outline:none;cursor:pointer;max-width:220px}
select:focus{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 16%,transparent)}
.tabs{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:10px}
.tab{border:1px solid var(--line);background:var(--card);color:var(--sub);border-radius:999px;padding:6px 12px;font-size:13px;cursor:pointer;transition:.15s;display:inline-flex;align-items:center;gap:6px}
.tab span{font-size:11px;opacity:.75;font-variant-numeric:tabular-nums}
.tab:hover{color:var(--fg);border-color:color-mix(in srgb,var(--accent) 40%,var(--line))}
.tab.on{background:linear-gradient(180deg,#fb923c,#f97316);border-color:transparent;color:#1c1206;font-weight:650}
.tab.on span{opacity:.8}
.result-info{color:var(--sub);font-size:12.5px;margin-bottom:12px;font-variant-numeric:tabular-nums}
/* archive cards */
.cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.card{position:relative;background:var(--card);border:1px solid var(--line);border-top:3px solid var(--k,var(--accent));
  border-radius:16px;padding:16px 18px 14px;display:flex;flex-direction:column;gap:8px;transition:transform .16s,box-shadow .16s}
.card:hover{transform:translateY(-2px);box-shadow:var(--shadow)}
.k-new{--k:#16a34a;--kbg:#dcfce7}
.k-promo{--k:#d97706;--kbg:#fef3c7}
.k-deadline{--k:#dc2626;--kbg:#fee2e2}
.k-baseline{--k:#64748b;--kbg:#e2e8f0}
:root[data-theme="dark"] .k-new{--k:#4ade80;--kbg:rgba(74,222,128,.12)}
:root[data-theme="dark"] .k-promo{--k:#fbbf24;--kbg:rgba(251,191,36,.12)}
:root[data-theme="dark"] .k-deadline{--k:#f87171;--kbg:rgba(248,113,113,.12)}
:root[data-theme="dark"] .k-baseline{--k:#94a3b8;--kbg:rgba(148,163,184,.12)}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]) .k-new{--k:#4ade80;--kbg:rgba(74,222,128,.12)}
  :root:not([data-theme="light"]) .k-promo{--k:#fbbf24;--kbg:rgba(251,191,36,.12)}
  :root:not([data-theme="light"]) .k-deadline{--k:#f87171;--kbg:rgba(248,113,113,.12)}
  :root:not([data-theme="light"]) .k-baseline{--k:#94a3b8;--kbg:rgba(148,163,184,.12)}
}
.card-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--sub)}
.badge{display:inline-flex;align-items:center;gap:6px;color:var(--k);background:var(--kbg);font-weight:650;padding:3px 9px;border-radius:999px;font-size:11.5px}
.badge i{width:5px;height:5px;border-radius:50%;background:var(--k)}
.vendor{font-weight:700;color:var(--fg)}
.card-top time{margin-left:auto;font-variant-numeric:tabular-nums}
.card h3{margin:2px 0 0;font-size:16px;line-height:1.45;letter-spacing:-.005em}
.card .body{margin:0;color:var(--sub);font-size:13.5px;line-height:1.7}
.card .action{margin:2px 0 0;display:flex;gap:8px;align-items:flex-start;background:var(--bg-2);border-radius:10px;padding:9px 11px;font-size:13px;line-height:1.6}
.card .action span:first-child{flex:none}
.src{align-self:flex-start;margin-top:2px;font-size:12.5px;font-weight:600;text-decoration:none;color:var(--accent);
  padding:5px 10px;border-radius:9px;border:1px solid color-mix(in srgb,var(--accent) 32%,transparent)}
.src:hover{background:color-mix(in srgb,var(--accent) 10%,transparent)}
.empty{padding:38px 16px;text-align:center;color:var(--sub);border:1px dashed var(--line);border-radius:16px}
footer{margin-top:44px;padding-top:18px;border-top:1px solid var(--line);color:var(--sub);font-size:12px;
  display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
footer a{color:var(--sub)}
.hidden{display:none!important}
@media (max-width:900px){
  .video-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
  .stats{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:680px){
  .wrap{padding:0 14px 44px}
  .head-inner{padding:10px 14px}
  .nav a{padding:5px 7px;font-size:12px}
  .brand span{display:none}
  .hero{margin-top:16px;border-radius:20px}
  .cards{grid-template-columns:1fr}
  .video-grid{grid-template-columns:1fr}
  select{max-width:none;width:100%}
}
@media print{
  .site-head,.toolbar,.tabs,.result-info,.hero-actions{display:none!important}
  body{background:#fff}
  .card,.vcard{break-inside:avoid}
}
"""

HEAD_JS = """try{var t=localStorage.getItem('promo_theme');if(t)document.documentElement.setAttribute('data-theme',t)}catch(e){}"""

JS = r"""
(function(){
  var root = document.documentElement;
  var btn = document.getElementById('theme-btn');
  function setTheme(t){
    if(t) root.setAttribute('data-theme', t);
    try{ if(t) localStorage.setItem('promo_theme', t); else localStorage.removeItem('promo_theme'); }catch(e){}
    btn.textContent = root.getAttribute('data-theme') === 'dark' ? '☀️' : '🌙';
    btn.title = root.getAttribute('data-theme') === 'dark' ? '切换到浅色' : '切换到深色';
  }
  btn.addEventListener('click', function(){
    var cur = root.getAttribute('data-theme');
    var isDark = cur === 'dark' || (!cur && window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches);
    setTheme(isDark ? 'light' : 'dark');
  });
  setTheme(root.getAttribute('data-theme') || '');

  var cards = Array.prototype.slice.call(document.querySelectorAll('.card'));
  var tabs = Array.prototype.slice.call(document.querySelectorAll('.tab'));
  var q = document.getElementById('q');
  var vendor = document.getElementById('vendor');
  var count = document.getElementById('count');
  var empty = document.getElementById('empty');
  var state = { k: '', v: '', q: '' };
  function apply(){
    var n = 0;
    cards.forEach(function(card){
      var ok = (!state.k || card.dataset.kind === state.k) &&
               (!state.v || card.dataset.vendor === state.v) &&
               (!state.q || card.dataset.search.indexOf(state.q) !== -1);
      card.classList.toggle('hidden', !ok);
      if(ok) n++;
    });
    count.textContent = '显示 ' + n + ' / ' + cards.length + ' 条优惠';
    empty.classList.toggle('hidden', n > 0);
  }
  tabs.forEach(function(t){
    t.addEventListener('click', function(){
      tabs.forEach(function(x){ x.classList.remove('on'); });
      t.classList.add('on');
      state.k = t.dataset.k || '';
      apply();
    });
  });
  vendor.addEventListener('change', function(){ state.v = vendor.value; apply(); });
  var timer = null;
  q.addEventListener('input', function(){
    clearTimeout(timer);
    timer = setTimeout(function(){ state.q = (q.value || '').trim().toLowerCase(); apply(); }, 120);
  });
  apply();
})();
"""

page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="AI 羊毛快讯：大模型厂商免费额度 / 限免 / 折扣自动巡检归档，附 B 站视频速报。">
<title>AI 羊毛快讯 · 免费额度监控 &amp; 视频速报</title>
<script>{HEAD_JS}</script>
<style>{CSS}</style>
</head>
<body>
<header class="site-head">
  <div class="head-inner">
    <a class="brand" href="/promo/"><span class="logo">🐑</span><span>AI 羊毛快讯</span></a>
    <nav class="nav">
      <a href="#videos">🎬 视频速报</a>
      <a href="#archive">📦 优惠归档</a>
      <a href="{esc(collection_url)}" target="_blank" rel="noopener">▶ B 站合集</a>
      <button id="theme-btn" class="theme-btn" type="button" aria-label="切换主题">🌙</button>
    </nav>
  </div>
</header>
<main class="wrap">
  <section class="hero">
    <div class="hero-inner">
      <span class="eyebrow"><i></i>AUTO MONITOR · 服务器每 6 小时自动巡检</span>
      <h1>AI 羊毛快讯</h1>
      <p class="lede">覆盖 <b>{len(vendors)}</b> 家厂商的大模型免费额度 / 限免 / 折扣监控。服务器自动巡检官网与聚合源，
      命中新优惠即推送提醒，这里保留完整归档，并汇总 <b>B 站视频速报</b> 方便直接观看。</p>
      <div class="hero-actions">
        <a class="btn primary" href="#videos">🎬 看视频速报（{n_videos} 期）</a>
        <a class="btn ghost" href="#archive">浏览全部优惠 ↓</a>
      </div>
      <div class="stats">
        <div class="stat"><div class="n">{len(entries)}</div><div class="k">归档条目</div></div>
        <div class="stat"><div class="n">{len(vendors)}</div><div class="k">监控厂商</div></div>
        <div class="stat"><div class="n">{n_videos}</div><div class="k">B 站视频</div></div>
        <div class="stat"><div class="n">{esc(updated)}</div><div class="k">最近更新</div></div>
      </div>
    </div>
  </section>

  <section class="section" id="videos">
    <div class="sec-head">
      <div>
        <h2>🎬 视频速报 · {esc(collection_title)}</h2>
        <p>B 站合集《{esc(collection_title)}》已发布 {n_videos} 期，点击封面直达观看（UP 主：{esc(owner)}）</p>
      </div>
      <a class="more" href="{esc(collection_url)}" target="_blank" rel="noopener">查看合集主页 →</a>
    </div>
    <div class="video-grid">{''.join(video_cards)}
    </div>
  </section>

  <section class="section" id="archive">
    <div class="sec-head">
      <div>
        <h2>📦 优惠归档</h2>
        <p>共 {len(entries)} 条记录 · 可按类型 / 厂商筛选，或搜索关键词</p>
      </div>
    </div>
    <div class="toolbar">
      <div class="search">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.2-3.2"/></svg>
        <input id="q" type="search" placeholder="搜索标题 / 厂商 / 优惠内容…" autocomplete="off">
      </div>
      <select id="vendor" aria-label="按厂商筛选">
        <option value="">全部厂商（{len(vendors)}）</option>{vendor_opts}
      </select>
    </div>
    <div class="tabs" id="kinds">
      {kind_tabs}
    </div>
    <div class="result-info" id="count"></div>
    <div class="cards" id="cards">{''.join(cards)}
    </div>
    <div class="empty hidden" id="empty">没有符合条件的优惠，换个关键词或筛选试试。</div>
  </section>

  <footer>
    <span>挂于 <a href="https://xmuoj.com/promo/">xmuoj.com/promo</a> · 生成器 promo-monitor/site/build_page.py</span>
    <span><a href="{esc(collection_url)}" target="_blank" rel="noopener">B 站视频合集 ↗</a> · <a href="{esc(owner_url)}" target="_blank" rel="noopener">{esc(owner)}</a></span>
  </footer>
</main>
<script>{JS}</script>
</body>
</html>"""

out = ROOT / "dist/promo/index.html"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(page, encoding="utf-8")
print(f"OK {out} {len(entries)} entries {n_videos} videos {out.stat().st_size}B")
