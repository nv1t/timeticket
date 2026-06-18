// TimeTicket client: live clocks (server holds authoritative state),
// drag-and-drop reordering, and toast feedback. htmx can't tick on its own,
// so we run small JS clocks that resync against the server periodically.

(function () {
  "use strict";

  // ---- helpers ----------------------------------------------------------
  function fmt(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    var mm = String(m).padStart(2, "0"), ss = String(s).padStart(2, "0");
    return h > 0 ? h + ":" + mm + ":" + ss : mm + ":" + ss;
  }
  function api(url) { return fetch(url, { headers: { "X-Requested-With": "fetch" } }).then(function (r) { return r.json(); }); }

  // ---- alarm sounds (WebAudio, no audio files to ship) ------------------
  var audioCtx = null;
  function getCtx() {
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    if (!audioCtx) { try { audioCtx = new AC(); } catch (e) { return null; } }
    if (audioCtx.state === "suspended") { audioCtx.resume(); }
    return audioCtx;
  }
  // Browsers only allow audio after a user gesture — unlock on the first one.
  ["click", "keydown", "touchstart"].forEach(function (ev) {
    document.addEventListener(ev, function unlock() {
      getCtx();
      document.removeEventListener(ev, unlock);
    }, { once: true });
  });
  function tone(ctx, freq, startOffset, dur, vol) {
    var o = ctx.createOscillator(), g = ctx.createGain();
    o.type = "sine"; o.frequency.value = freq;
    o.connect(g); g.connect(ctx.destination);
    var t = ctx.currentTime + startOffset;
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(vol, t + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.start(t); o.stop(t + dur + 0.03);
  }
  function soundEnabled() {
    return (document.body.getAttribute("data-pomodoro-sound") || "1") === "1";
  }
  // A repeating 3-note chime so it's hard to miss. Ascending when a *work*
  // block ends (time to relax), descending when a break ends (back to work).
  function playAlarm(kind) {
    var ctx = getCtx();
    if (!ctx) return;
    var isWork = (kind || "work") === "work";
    var notes = isWork ? [659.25, 783.99, 987.77] : [987.77, 783.99, 659.25];
    var vol = 0.35, repeats = 3, gap = 0.95, noteLen = 0.18, step = 0.22;
    for (var r = 0; r < repeats; r++) {
      var base = r * gap;
      notes.forEach(function (f, i) { tone(ctx, f, base + i * step, noteLen, vol); });
    }
  }
  // Let the settings page preview the sound.
  window.ttTestSound = function () { playAlarm("work"); };

  function notify(text) {
    if ("Notification" in window && Notification.permission === "granted") {
      new Notification("TimeTicket", { body: text });
    }
  }

  // ---- task timer (header mini clock + tracking bar) --------------------
  var timerState = { running: false, base: 0, since: 0, task: "" };
  function syncTimer() {
    api("/timers/status").then(function (d) {
      if (d.running) {
        timerState.running = true;
        timerState.base = d.elapsed_seconds;
        timerState.since = Date.now();
        timerState.task = d.task_title || "Tracking";
      } else {
        timerState.running = false;
      }
      paintTimer();
    }).catch(function () {});
  }
  function paintTimer() {
    var box = document.getElementById("mini-timer");
    var txt = document.getElementById("mini-timer-text");
    var bar = document.getElementById("tracking-bar");
    var elapsed = timerState.base + (Date.now() - timerState.since) / 1000;
    if (box && txt) {
      if (timerState.running) { txt.textContent = fmt(elapsed); box.classList.remove("hidden"); }
      else { box.classList.add("hidden"); }
    }
    if (bar) {
      if (timerState.running) {
        document.getElementById("tb-task").textContent = timerState.task;
        document.getElementById("tb-time").textContent = fmt(elapsed);
        bar.classList.remove("hidden");
      } else {
        bar.classList.add("hidden");
      }
    }
  }

  // ---- pomodoro countdown ----------------------------------------------
  var pomo = { active: false, remaining: 0, since: 0, kind: "" };
  function syncPomo() {
    var card = document.getElementById("pomodoro-card");
    if (!card) { pomo.active = false; return; }
    api("/pomodoro/status").then(function (d) {
      if (d.active) {
        pomo.active = true;
        pomo.remaining = d.remaining_seconds;
        pomo.since = Date.now();
        pomo.kind = d.kind;
      } else {
        pomo.active = false;
      }
      paintPomo();
    }).catch(function () {});
  }
  function paintPomo() {
    var clock = document.getElementById("pomo-clock");
    if (!clock || !pomo.active) return;
    var left = pomo.remaining - (Date.now() - pomo.since) / 1000;
    clock.textContent = fmt(left);
    if (left <= 0 && !pomo._fired) {
      pomo._fired = true;
      if (soundEnabled()) { playAlarm(pomo.kind); }
      notify((pomo.kind || "Session").replace("_", " ") + " finished!");
      var form = document.getElementById("pomo-complete-form");
      if (form && window.htmx) { window.htmx.trigger(form, "submit"); }
    }
  }

  // ---- 1s tick ----------------------------------------------------------
  setInterval(function () { paintTimer(); paintPomo(); }, 1000);
  // Resync with server periodically (cheap, single-user self-host).
  setInterval(function () { if (timerState.running) syncTimer(); }, 30000);

  // ---- drag & drop reordering / replanning -----------------------------
  // Today and Backlog share a Sortable group, so dragging a task between them
  // also (re)schedules it. The server persists order + schedule via /replan.
  function listIds(list) {
    return list
      ? Array.prototype.map.call(
          list.querySelectorAll(":scope > .task"), function (li) { return li.dataset.id; }
        )
      : [];
  }
  function postReplan() {
    if (!window.htmx) return;
    window.htmx.ajax("POST", "/tasks/replan", {
      values: {
        "today_ids[]": listIds(document.getElementById("today-list")),
        "backlog_ids[]": listIds(document.getElementById("backlog-list")),
      },
      swap: "none",
    });
  }
  function initSortable() {
    if (!window.Sortable) return;
    ["today-list", "backlog-list"].forEach(function (id) {
      var list = document.getElementById(id);
      if (!list || list._sortable) return;
      list._sortable = new window.Sortable(list, {
        group: "planner", handle: ".drag-handle", animation: 150,
        onEnd: postReplan,
      });
    });
  }

  // ---- modal helpers + keyboard shortcuts ------------------------------
  var ROUTES = window.TT_ROUTES || {};
  function modalBox() { return document.getElementById("modal"); }
  function modalOpen() { var m = modalBox(); return m && m.children.length > 0; }
  function closeModal() { var m = modalBox(); if (m) m.innerHTML = ""; }
  function openModal(url) {
    if (!url || !window.htmx) return;
    var done = window.htmx.ajax("GET", url, { target: "#modal", swap: "innerHTML" });
    Promise.resolve(done).then(function () {
      var input = document.querySelector("#modal input[type=text], #modal input:not([type=hidden])");
      if (input) input.focus();
    });
  }
  function focusSearch() {
    var s = document.querySelector('input[type="search"]');
    if (s) { s.focus(); s.select(); }
  }
  function toggleTheme() {
    if (!ROUTES.themeToggle) return;
    var cur = document.documentElement.getAttribute("data-theme") || "dark";
    fetch(ROUTES.themeToggle, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: "theme=" + encodeURIComponent(cur),
    }).then(function () { location.reload(); });
  }

  function isTyping(el) {
    if (!el) return false;
    var tag = el.tagName;
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
  }

  document.addEventListener("keydown", function (e) {
    // Escape always works: close a dialog, otherwise drop focus (leave search).
    if (e.key === "Escape") {
      if (modalOpen()) { closeModal(); e.preventDefault(); }
      else if (document.activeElement && document.activeElement.blur) { document.activeElement.blur(); }
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (isTyping(e.target)) return;     // don't hijack typing
    if (modalOpen()) return;            // let the open dialog handle keys

    switch (e.key) {
      case " ":
        // Space clicks a focused button as usual; otherwise opens quick-add.
        if (document.activeElement && document.activeElement.tagName === "BUTTON") return;
        e.preventDefault(); openModal(ROUTES.quickAdd); break;
      case "s": case "S": e.preventDefault(); openModal(ROUTES.picker); break;
      case "/": e.preventDefault(); focusSearch(); break;
      case "t": case "T": if (ROUTES.home) location.assign(ROUTES.home); break;
      case "r": case "R": if (ROUTES.reports) location.assign(ROUTES.reports); break;
      case ",": if (ROUTES.settings) location.assign(ROUTES.settings); break;
      case "d": case "D": e.preventDefault(); toggleTheme(); break;
      case "?": e.preventDefault(); openModal(ROUTES.shortcuts); break;
      case "j": case "k": case "x": case "e": e.preventDefault(); listKey(e.key); break;
      case "Enter": if (kbIndex >= 0) { e.preventDefault(); clickIn(".task-title"); } break;
    }
  });

  // ---- keyboard navigation of the task list ----------------------------
  var kbIndex = -1;
  function kbTasks() { return Array.prototype.slice.call(document.querySelectorAll("#planner .task")); }
  function paintKb(tasks) {
    tasks.forEach(function (t, i) { t.classList.toggle("kb-active", i === kbIndex); });
    if (kbIndex >= 0 && tasks[kbIndex]) tasks[kbIndex].scrollIntoView({ block: "nearest" });
  }
  function clickIn(sel) {
    var tasks = kbTasks();
    if (kbIndex >= 0 && tasks[kbIndex]) {
      var el = tasks[kbIndex].querySelector(sel);
      if (el) el.click();
    }
  }
  function listKey(key) {
    var tasks = kbTasks();
    if (!tasks.length) return;
    if (key === "j") { kbIndex = kbIndex < 0 ? 0 : Math.min(tasks.length - 1, kbIndex + 1); paintKb(tasks); }
    else if (key === "k") { kbIndex = kbIndex <= 0 ? 0 : kbIndex - 1; paintKb(tasks); }
    else if (key === "x") { clickIn(".check"); }          // toggle done
    else if (key === "e") { clickIn(".task-title"); }      // open details
  }

  // ---- tag autocomplete (token-aware) ----------------------------------
  // Projects use a native <datalist>; tags are comma-separated so they need a
  // little custom logic to complete the token under the cursor.
  var acMenu, acChoose = null;
  function menu() {
    if (!acMenu) {
      acMenu = document.createElement("div");
      acMenu.className = "ac-menu hidden";
      document.body.appendChild(acMenu);
      acMenu.addEventListener("mousedown", function (e) {
        var item = e.target.closest(".ac-item");
        if (item && acChoose) { e.preventDefault(); acChoose(parseInt(item.dataset.i, 10)); }
      });
    }
    return acMenu;
  }
  function hideMenu() { menu().classList.add("hidden"); }
  function esc(s) { return s.replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }

  function initTagAutocomplete(scope) {
    (scope || document).querySelectorAll("input[data-ac-tags]").forEach(function (input) {
      if (input._tagac) return;
      input._tagac = true;
      var active = -1, matches = [];

      function token() {
        var v = input.value, pos = input.selectionStart;
        var start = v.lastIndexOf(",", pos - 1) + 1;
        return { start: start, pos: pos, text: v.slice(start, pos).trim() };
      }
      function render() {
        var t = token(), q = t.text.toLowerCase();
        var chosen = input.value.toLowerCase().split(",").map(function (s) { return s.trim(); });
        matches = (window.TT_TAGS || []).filter(function (tag) {
          return tag.toLowerCase().indexOf(q) !== -1 && chosen.indexOf(tag.toLowerCase()) === -1;
        }).slice(0, 6);
        if (!q || !matches.length) { hideMenu(); return; }
        active = 0;
        acChoose = choose;
        var m = menu();
        m.innerHTML = matches.map(function (tag, i) {
          return '<div class="ac-item' + (i === active ? " active" : "") + '" data-i="' + i + '">' + esc(tag) + "</div>";
        }).join("");
        var r = input.getBoundingClientRect();
        m.style.left = (r.left + window.scrollX) + "px";
        m.style.top = (r.bottom + window.scrollY + 2) + "px";
        m.style.width = r.width + "px";
        m.classList.remove("hidden");
      }
      function paint() {
        Array.prototype.forEach.call(menu().children, function (el, i) {
          el.classList.toggle("active", i === active);
        });
      }
      function choose(i) {
        if (i < 0 || i >= matches.length) return;
        var v = input.value, pos = input.selectionStart;
        var start = v.lastIndexOf(",", pos - 1) + 1;
        var head = v.slice(0, start).replace(/\s*$/, "");
        if (head) head += " ";
        var tail = v.slice(pos).replace(/^\s*,?\s*/, "");
        var mid = head + matches[i] + ", ";
        input.value = mid + tail;
        input.focus();
        input.setSelectionRange(mid.length, mid.length);
        hideMenu();
      }

      input.addEventListener("input", render);
      input.addEventListener("focus", render);
      input.addEventListener("blur", function () { setTimeout(hideMenu, 150); });
      input.addEventListener("keydown", function (e) {
        if (menu().classList.contains("hidden")) return;
        if (e.key === "ArrowDown") { active = Math.min(active + 1, matches.length - 1); paint(); e.preventDefault(); }
        else if (e.key === "ArrowUp") { active = Math.max(active - 1, 0); paint(); e.preventDefault(); }
        else if (e.key === "Enter" || e.key === "Tab") { if (active >= 0) { choose(active); e.preventDefault(); } }
        else if (e.key === "Escape") { hideMenu(); e.stopPropagation(); }
      });
    });
  }

  // ---- pomodoro collapse (persisted) -----------------------------------
  function applyPomoCollapse() {
    var card = document.getElementById("pomodoro-card");
    if (!card) return;
    card.classList.toggle("pomo-collapsed", localStorage.getItem("tt-pomo-collapsed") === "1");
  }
  document.body.addEventListener("click", function (e) {
    if (!e.target.closest(".pomo-collapse")) return;
    var collapsed = localStorage.getItem("tt-pomo-collapsed") === "1";
    localStorage.setItem("tt-pomo-collapsed", collapsed ? "0" : "1");
    applyPomoCollapse();
  });

  // ---- wire up ----------------------------------------------------------
  function boot() {
    pomo._fired = false;
    syncTimer(); syncPomo(); initSortable(); initTagAutocomplete(); applyPomoCollapse();
    if ("Notification" in window && Notification.permission === "default") {
      Notification.requestPermission();
    }
  }
  document.addEventListener("DOMContentLoaded", boot);

  // After any htmx swap, state may have changed (timer started/stopped,
  // pomodoro panel re-rendered) — resync.
  document.body.addEventListener("htmx:afterSwap", function (evt) {
    pomo._fired = false;
    syncTimer();
    if (evt.target && (evt.target.id === "pomodoro" || evt.target.closest && evt.target.closest("#pomodoro"))) {
      syncPomo();
      applyPomoCollapse();
    }
    if (evt.target && evt.target.id === "planner") { kbIndex = -1; }
    initSortable();
    initTagAutocomplete(evt.target || document);
  });

  // Toast + timer resync on successful mutating requests.
  document.body.addEventListener("htmx:afterRequest", function (evt) {
    var c = evt.detail && evt.detail.requestConfig;
    if (c && c.verb && c.verb.toLowerCase() !== "get" && evt.detail.successful) {
      var t = document.getElementById("toast");
      if (t) { t.textContent = "Saved"; t.classList.add("show"); setTimeout(function () { t.classList.remove("show"); }, 1200); }
      // keep the tracking bar / mini-timer accurate after any change
      var path = (c.path || "");
      if (path.indexOf("/timers/") !== -1 || path.indexOf("/pomodoro/") !== -1) { syncTimer(); }
    }
  });
})();
