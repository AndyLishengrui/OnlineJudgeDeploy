(function () {
  /* 蓝桥杯速通执行包 —— 打勾进度（本机 + xmuoj 账号同步）
     两个站点同源（xmuoj.com），所以本机 key 必须按站点分开：
       sut:v2:py:w01:0   /   sut:v2:cpp:w01:0
     旧版统一用 sut:v1:w01:0（两站会互相串），首次加载时迁移到当前站点命名空间。 */
  var SITE = (window.SUT_SITE === 'cpp' || /^\/SuTongCpp(\/|$)/i.test(location.pathname) ||
    /C\+\+\s*速通/.test(document.title || '')) ? 'cpp' : 'py';
  var PREFIX = 'sut:v2:' + SITE + ':';
  var LEGACY_PREFIX = 'sut:v1:';
  var META_UID = '__uid';
  var META_PENDING = '__pending';
  var META_MIGRATED = 'sut:v2:migrated:' + SITE;
  var ITEM_RE = /^w\d{2}:\d+$/;
  var API_BASE = location.pathname.replace(/[^\/]*$/, '') + 'api/';

  function rawRead(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function rawWrite(k, v) { try { localStorage.setItem(k, v); return true; } catch (e) { return false; } }
  function rawRemove(k) { try { localStorage.removeItem(k); } catch (e) { /* ignore */ } }
  function read(key) { return rawRead(PREFIX + key); }
  function write(key, value) { return rawWrite(PREFIX + key, value); }
  function clear(match) {
    try {
      var keys = [];
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k && k.indexOf(PREFIX) === 0) {
          var rest = k.slice(PREFIX.length);
          if (rest.indexOf('__') === 0) continue;   // 元数据不动
          if (match(rest)) keys.push(k);
        }
      }
      keys.forEach(function (k) { localStorage.removeItem(k); });
    } catch (e) { /* private mode */ }
  }

  /* 旧版 sut:v1:wXX:i 是两站共用的，迁到当前站点名下（标记只跑一次） */
  function migrateLegacy() {
    try {
      if (localStorage.getItem(META_MIGRATED) === '1') return;
      var legacy = [];
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k && k.indexOf(LEGACY_PREFIX) === 0) {
          var rest = k.slice(LEGACY_PREFIX.length);
          if (ITEM_RE.test(rest) && localStorage.getItem(k) === '1') legacy.push(rest);
        }
      }
      legacy.forEach(function (k) { if (read(k) === null) write(k, '1'); });
      localStorage.setItem(META_MIGRATED, '1');
    } catch (e) { /* ignore */ }
  }

  function listChecked() {
    var out = [];
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k && k.indexOf(PREFIX) === 0) {
          var rest = k.slice(PREFIX.length);
          if (ITEM_RE.test(rest) && localStorage.getItem(k) === '1') out.push(rest);
        }
      }
    } catch (e) { /* ignore */ }
    return out;
  }

  function readPending() {
    try {
      var p = JSON.parse(read(META_PENDING) || '{}');
      return (p && typeof p === 'object' && !Array.isArray(p)) ? p : {};
    } catch (e) { return {}; }
  }
  function writePending(p) { write(META_PENDING, JSON.stringify(p)); }
  function getLocalUid() {
    var v = parseInt(read(META_UID), 10);
    return isNaN(v) || v <= 0 ? 0 : v;
  }
  function setLocalUid(uid) { write(META_UID, String(uid)); }

  function applyDesired(desired) {
    listChecked().forEach(function (k) { if (!desired[k]) rawRemove(PREFIX + k); });
    Object.keys(desired).forEach(function (k) {
      if (desired[k] && read(k) !== '1') write(k, '1');
    });
  }

  /* ─────────── 账号同步（复用 PixelTyper sidecar 的 /me 与 /sut/progress） ─────────── */
  var loggedIn = null;      // null=检查中, false=未登录, true=已登录
  var user = null;
  var serverCount = 0;
  var synced = false;
  var syncNote = '';
  var syncing = false;
  var flushing = null;
  var lastSyncTry = 0;
  var flushTimer = null;
  var refreshPage = function () {};

  function api(path, opts) {
    opts = opts || {};
    var ctrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 6000) : null;
    var headers = {};
    if (opts.body) headers = { 'Content-Type': 'application/json', 'X-SUT-Client': 'sutong' };
    return fetch(API_BASE + path, {
      method: opts.method || 'GET',
      credentials: 'same-origin',
      headers: headers,
      signal: ctrl ? ctrl.signal : undefined,
      body: opts.body ? JSON.stringify(opts.body) : undefined
    }).then(function (resp) {
      if (timer) clearTimeout(timer);
      if (resp.redirected) {
        try { if (new URL(resp.url).origin !== location.origin) return { __moved: true }; } catch (e) { /* ignore */ }
      }
      if (resp.status === 401) return { __unauth: true };
      return resp.json().catch(function () { return null; }).then(function (data) {
        if (!resp.ok) {
          var msg = data && data.error;
          return { __error: typeof msg === 'string' ? msg : ('HTTP ' + resp.status), __status: resp.status };
        }
        return data || { __error: '响应为空' };
      });
    }).catch(function () {
      if (timer) clearTimeout(timer);
      return null;
    });
  }

  function ensureBar() {
    var header = document.querySelector('.topbar') || document.querySelector('header');
    if (!header || !header.parentNode) return null;
    var bar = document.getElementById('sut-syncbar');
    if (!bar) {
      if (!document.getElementById('sut-sync-style')) {
        var st = document.createElement('style');
        st.id = 'sut-sync-style';
        st.textContent =
          '.sut-syncbar{font-family:var(--mono,ui-monospace,SFMono-Regular,Menlo,monospace);' +
          'font-size:11.5px;line-height:1.6;color:var(--ink-3,#5b6577);padding:8px 2px 0;' +
          'letter-spacing:.02em}' +
          '.sut-syncbar a{color:var(--accent,#1d4f8f);text-decoration:underline;cursor:pointer}' +
          '.sut-syncbar.err{color:var(--copper,#a4520f)}' +
          '.sut-syncbar[data-clickable="1"]{cursor:pointer}' +
          '@media print{.sut-syncbar{display:none!important}}';
        document.head.appendChild(st);
      }
      bar = document.createElement('div');
      bar.id = 'sut-syncbar';
      bar.className = 'sut-syncbar';
      header.parentNode.insertBefore(bar, header.nextSibling);
      bar.addEventListener('click', function (ev) {
        if (ev.target && ev.target.tagName === 'A') return;
        if (loggedIn) syncProgress(true);
      });
    }
    return bar;
  }

  function renderBar() {
    var bar = ensureBar();
    if (!bar) return;
    bar.textContent = '';
    var err = loggedIn === true && !synced;
    bar.className = 'sut-syncbar' + (err ? ' err' : '');
    bar.setAttribute('data-clickable', loggedIn ? '1' : '0');
    bar.title = '';
    if (loggedIn === null) {
      bar.textContent = '☁ 正在检查 xmuoj 账号…';
    } else if (!loggedIn) {
      var off = syncNote && syncNote.indexOf('离线') === 0;
      bar.appendChild(document.createTextNode((off ? '⚫ 离线：' : '⚪ 未登录：') + '做题进度只保存在本机浏览器。'));
      var a = document.createElement('a');
      a.href = 'https://xmuoj.com/';
      a.target = '_blank';
      a.rel = 'noopener';
      a.textContent = '登录 xmuoj 账号';
      bar.appendChild(a);
      bar.appendChild(document.createTextNode('后会自动同步到账号（换设备也能看到）。'));
    } else {
      var who = (user && (user.name || user.username)) || '';
      if (synced) {
        bar.textContent = '☁ 已登录 xmuoj：' + who + ' · 做题进度已同步到账号（' + serverCount + ' 题）';
        bar.title = '打勾记录已保存在你的 xmuoj 账号，换电脑或清缓存后登录仍在。';
      } else {
        bar.textContent = '⚠ 已登录 xmuoj：' + who + ' · ' + (syncNote || '进度尚未同步') + '（会自动重试，也可点此重试）';
      }
    }
    var intro = document.querySelector('.intro');
    if (intro) {
      intro.textContent = loggedIn === true
        ? '按顺序做；勾选状态会自动同步到你的 xmuoj 账号，换设备登录后照常显示。'
        : '按顺序做；勾选状态自动保存在本机浏览器。登录 xmuoj 后会自动同步到账号。';
    }
  }

  function queueFlush(delay) {
    if (!loggedIn || !user) return;
    clearTimeout(flushTimer);
    flushTimer = setTimeout(function () {
      flushPending().then(function (ok) {
        if (ok && Object.keys(readPending()).length === 0) {
          synced = true;
          syncNote = '';
          serverCount = listChecked().length;
          renderBar();
        }
      });
    }, delay == null ? 250 : delay);
  }

  function markChanged(key, checked) {
    if (!loggedIn || !user) return;
    var pend = readPending();
    pend[key] = !!checked;
    writePending(pend);
    synced = false;
    renderBar();
    queueFlush();
  }

  function flushPending() {
    if (flushing) return flushing;
    if (!loggedIn || !user) return Promise.resolve(false);
    var pend = readPending();
    var keys = Object.keys(pend);
    if (!keys.length) return Promise.resolve(true);
    var changes = {};
    keys.forEach(function (k) { changes[k] = !!pend[k]; });
    flushing = api('sut/progress', { method: 'POST', body: { site: SITE, changes: changes } }).then(function (res) {
      flushing = null;
      if (res && res.ok) {
        var cur = readPending();
        keys.forEach(function (k) { if (cur[k] === changes[k]) delete cur[k]; });
        writePending(cur);
        if (Object.keys(cur).length) setTimeout(function () { flushPending(); }, 1200);
        renderBar();
        return true;
      }
      syncNote = res && res.__moved ? '页面已过期，请刷新'
        : res && res.__unauth ? '登录已过期，请重新登录'
        : res && res.__error ? res.__error : '离线或超时';
      renderBar();
      return false;
    });
    return flushing;
  }

  function syncProgress(force) {
    if (syncing) return Promise.resolve();
    var now = Date.now();
    if (!force && now - lastSyncTry < 5000) return Promise.resolve();
    lastSyncTry = now;
    syncing = true;
    renderBar();
    return api('me').then(function (me) {
      if (!me || me.__moved) {
        loggedIn = false;
        user = null;
        synced = false;
        syncNote = me && me.__moved ? '页面已过期，请刷新' : '离线（进度仅保存在本机）';
        return;
      }
      if (!me.logged_in) {
        loggedIn = false;
        user = null;
        synced = false;
        syncNote = '';
        return;
      }
      loggedIn = true;
      user = me.user;
      var uid = Number(user.id);
      var localUid = getLocalUid();
      if (localUid && localUid !== uid) {
        // 同一台电脑换了账号：清掉上一账号的本机进度，从服务器重建
        clear(function () { return true; });
        writePending({});
      }
      if (localUid !== uid) {
        // 首次登录/首次启用同步：本机已有的勾合并进待上传队列，不丢旧进度
        var pend = readPending();
        listChecked().forEach(function (k) { if (!(k in pend)) pend[k] = true; });
        writePending(pend);
        setLocalUid(uid);
      }
      return flushPending().then(function () {
        return api('sut/progress?site=' + encodeURIComponent(SITE));
      }).then(function (res) {
        if (!res || res.__unauth || res.__error || !res.items) {
          synced = false;
          syncNote = !res ? '离线或超时'
            : res.__unauth ? '登录已过期，请重新登录'
            : (res.__error || '响应异常');
          return;
        }
        var desired = {};
        res.items.forEach(function (k) { if (ITEM_RE.test(k)) desired[k] = true; });
        var pend = readPending();
        Object.keys(pend).forEach(function (k) {
          if (pend[k]) desired[k] = true; else delete desired[k];
        });
        applyDesired(desired);
        serverCount = Object.keys(desired).length;
        synced = Object.keys(pend).length === 0;
        syncNote = synced ? '' : '部分改动尚未上传';
        refreshPage();
      });
    }).catch(function () {
      syncNote = '同步失败';
    }).then(function () {
      syncing = false;
      renderBar();
    });
  }

  /* ─────────── week page ─────────── */
  var boxes = document.querySelectorAll('.chk input[data-key]');
  if (boxes.length) {
    var total = boxes.length;
    var bar = document.querySelector('.progress .bar i');
    var txt = document.querySelector('.progress .txt');

    function refresh() {
      var done = 0;
      boxes.forEach(function (box) {
        var on = read(box.getAttribute('data-key')) === '1';
        box.checked = on;
        if (on) done++;
        var tr = box.closest('tr');
        if (tr) tr.classList.toggle('checked', on);
      });
      if (bar) bar.style.width = (total ? (done / total * 100) : 0) + '%';
      if (txt) txt.textContent = done + ' / ' + total + ' 题';
    }
    refreshPage = refresh;

    boxes.forEach(function (box) {
      var key = box.getAttribute('data-key');
      box.checked = read(key) === '1';
      box.addEventListener('change', function () {
        write(key, box.checked ? '1' : '0');
        refresh();
        markChanged(key, box.checked);
      });
    });
    refresh();

    var resetWeek = document.querySelector('[data-reset="week"]');
    if (resetWeek) {
      var wm = /^(w\d\d):/.exec(boxes[0].getAttribute('data-key'));
      var weekPrefix = wm ? wm[1] : null;
      resetWeek.addEventListener('click', function () {
        if (!confirm('清空本周的打勾记录？')) return;
        var touched = [];
        boxes.forEach(function (box) {
          var key = box.getAttribute('data-key');
          if (box.checked) touched.push(key);
          box.checked = false;
        });
        if (weekPrefix) {
          clear(function (k) { return k.slice(0, 3) === weekPrefix; });
        }
        refresh();
        if (loggedIn && user && touched.length) {
          var pend = readPending();
          touched.forEach(function (k) { pend[k] = false; });
          writePending(pend);
          synced = false;
          renderBar();
          queueFlush();
        }
      });
    }
  }

  /* ─────────── index page ─────────── */
  var cards = document.querySelectorAll('.wcard[data-week]');
  if (cards.length) {
    var trackBtns = document.querySelectorAll('[data-track-btn]');
    var statWeeks = document.querySelector('[data-stat="weeks"]');
    var statProblems = document.querySelector('[data-stat="problems"]');
    var statMocks = document.querySelector('[data-stat="mocks"]');
    var phases = document.querySelectorAll('.phase[data-track]');
    var note = document.querySelector('[data-track-note]');

    function doneFor(week, total) {
      var n = 0;
      var ww = week < 10 ? '0' + week : String(week);
      for (var i = 0; i < total; i++) {
        if (read('w' + ww + ':' + i) === '1') n++;
      }
      return n;
    }

    function setTrack(track) {
      var weeks = 0, problems = 0, done = 0;
      cards.forEach(function (card) {
        var tracks = (card.getAttribute('data-track') || '4').split(' ');
        var show = tracks.indexOf(track) !== -1;
        card.hidden = !show;
        if (!show) return;
        var w = card.getAttribute('data-week');
        var t = parseInt(card.getAttribute('data-total'), 10) || 0;
        var d = doneFor(w, t);
        weeks++; problems += t; done += d;
        var badge = card.querySelector('.done');
        if (badge) {
          badge.textContent = d ? (d + '/' + t) : '';
        }
      });
      if (statWeeks) statWeeks.textContent = weeks;
      if (statProblems) statProblems.textContent = problems;
      if (statMocks) statMocks.textContent = track === '6' ? 4 : 2;
      phases.forEach(function (p) {
        p.hidden = (p.getAttribute('data-track') || '').split(' ').indexOf(track) === -1;
      });
      if (note) {
        note.innerHTML = track === '6'
          ? '6 个月 = 24 周、203 题：前 16 周共享 4 个月路线，后 8 周为往年真题与提高。当前已完成 <b>' + done + ' / ' + problems + '</b> 题。'
          : '4 个月 = 16 周、105 题；第 16 周为全真模拟。当前已完成 <b>' + done + ' / ' + problems + '</b> 题。';
      }
    }

    trackBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        trackBtns.forEach(function (b) { b.setAttribute('aria-pressed', 'false'); });
        btn.setAttribute('aria-pressed', 'true');
        setTrack(btn.getAttribute('data-track-btn'));
      });
    });

    var active = document.querySelector('[data-track-btn][aria-pressed="true"]');
    var renderIndex = function () { setTrack(active ? active.getAttribute('data-track-btn') : '4'); };
    refreshPage = renderIndex;
    renderIndex();

    var resetAll = document.querySelector('[data-reset="all"]');
    if (resetAll) {
      resetAll.addEventListener('click', function () {
        if (!confirm('清空全部 203 题的勾选进度？此操作不可撤销。')) return;
        var touched = listChecked();
        clear(function () { return true; });
        renderIndex();
        if (loggedIn && user && touched.length) {
          var pend = readPending();
          touched.forEach(function (k) { pend[k] = false; });
          writePending(pend);
          synced = false;
          renderBar();
          queueFlush();
        }
      });
    }
  }

  /* ─────────── 启动 ─────────── */
  migrateLegacy();
  if (boxes.length) refresh();
  if (cards.length) refreshPage();
  renderBar();
  syncProgress();

  window.addEventListener('focus', function () { syncProgress(); });
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) syncProgress();
  });
  window.addEventListener('online', function () { syncProgress(true); });
  setInterval(function () {
    if (loggedIn && user && Object.keys(readPending()).length) flushPending();
  }, 20000);
})();
