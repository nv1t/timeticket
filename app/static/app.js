// TimeTicket client: live clocks (server holds authoritative state),
// drag-and-drop reordering, and toast feedback. htmx can't tick on its own,
// so we run small JS clocks that resync against the server periodically.

(function () {
  "use strict";

  // Attach the CSRF token to every htmx request (declarative + htmx.ajax).
  document.body.addEventListener("htmx:configRequest", function (evt) {
    if (window.TT_CSRF) evt.detail.headers["X-CSRFToken"] = window.TT_CSRF;
  });

  // ---- toasts -----------------------------------------------------------
  // One shared bottom-right toast. Success messages are brief; errors are red
  // and linger, and identical errors fired in a burst (a failed action plus a
  // background refresh erroring at once) collapse into one.
  var toastTimer = null, lastError = { msg: "", at: 0 };
  function showToast(msg, opts) {
    opts = opts || {};
    var t = document.getElementById("toast");
    if (!t) return;
    if (opts.error) {
      var now = Date.now();
      if (msg === lastError.msg && now - lastError.at < 3000) return;
      lastError = { msg: msg, at: now };
    }
    t.textContent = msg;
    t.classList.toggle("error", !!opts.error);
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove("show"); },
      opts.ms || (opts.error ? 5000 : 1500));
  }
  window.ttToast = showToast;

  // Turn a failed request into something the user can act on. status 0 means
  // the request never got a response (server down / connection dropped).
  function httpErrorMessage(status) {
    if (!status) return "Can't reach the server — your change wasn't saved.";
    if (status === 401 || status === 403) return "Session expired — reload the page to sign in again.";
    if (status === 404) return "That item no longer exists — try reloading.";
    if (status === 409) return "That conflicted with another change — reload and retry.";
    if (status === 413) return "That file is too large to upload.";
    if (status >= 500) return "Server error — your change wasn't saved.";
    if (status >= 400) return "That request couldn't be completed (" + status + ").";
    return "Something went wrong (" + status + ").";
  }
  // Server answered with an error status (4xx/5xx). htmx swallows these by
  // default, which is exactly why an action could fail with no visible sign.
  document.body.addEventListener("htmx:responseError", function (evt) {
    var xhr = evt.detail && evt.detail.xhr;
    showToast(httpErrorMessage(xhr ? xhr.status : 0), { error: true });
  });
  // Network failure — server unreachable, DNS/connection dropped mid-request.
  document.body.addEventListener("htmx:sendError", function () {
    showToast("Can't reach the server — check your connection and try again.", { error: true });
  });
  document.body.addEventListener("htmx:timeout", function () {
    showToast("The server took too long to respond — try again.", { error: true });
  });

  // ---- helpers ----------------------------------------------------------
  function fmt(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    var mm = String(m).padStart(2, "0"), ss = String(s).padStart(2, "0");
    return h > 0 ? h + ":" + mm + ":" + ss : mm + ":" + ss;
  }
  function api(url) { return fetch(url, { headers: { "X-Requested-With": "fetch" } }).then(function (r) { return r.json(); }); }

  // ---- quick-add parser (JS port of app/quickparse.py) ------------------
  // Lets the detailed new-task modal fill its fields live as you type.
  var QA_PRIORITY = { p1: 3, p2: 2, p3: 1, p4: 0 };
  var QA_WEEKDAYS = {
    monday: 0, mon: 0, tuesday: 1, tue: 1, tues: 1, wednesday: 2, wed: 2,
    thursday: 3, thu: 3, thurs: 3, friday: 4, fri: 4, saturday: 5, sat: 5,
    sunday: 6, sun: 6,
  };
  var QA_MONTHS = {
    jan: 1, january: 1, feb: 2, february: 2, mar: 3, march: 3, apr: 4, april: 4,
    may: 5, jun: 6, june: 6, jul: 7, july: 7, aug: 8, august: 8, sep: 9,
    sept: 9, september: 9, oct: 10, october: 10, nov: 11, november: 11,
    dec: 12, december: 12,
  };
  function qaPyDow(d) { return (d.getDay() + 6) % 7; }   // JS Sun=0 -> Mon=0..Sun=6
  function qaAddDays(d, n) { var r = new Date(d); r.setDate(r.getDate() + n); return r; }
  function qaFmt(d) {
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") +
      "-" + String(d.getDate()).padStart(2, "0");
  }
  function qaResolveMD(month, day, today) {
    var d = new Date(today.getFullYear(), month - 1, day);
    if (d.getMonth() !== month - 1) return null;  // e.g. feb 30 rolled over
    var midnight = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    return d < midnight ? new Date(today.getFullYear() + 1, month - 1, day) : d;
  }
  function qaNextWeekday(today, target) {
    var delta = (target - qaPyDow(today) + 7) % 7;
    return qaAddDays(today, delta || 7);
  }
  function qaStrip(text, m) {
    return (text.slice(0, m.index) + " " + text.slice(m.index + m[0].length))
      .replace(/\s{2,}/g, " ").trim();
  }
  function qaExtractRecurrence(text) {
    var pats = [
      [/\bevery\s+day\b|\bdaily\b/i, "daily"],
      [/\bevery\s+week\b|\bweekly\b/i, "weekly"],
      [/\bevery\s+month\b|\bmonthly\b/i, "monthly"],
      [/\bevery\s+(?=mon|tue|wed|thu|fri|sat|sun)/i, "weekly"],
    ];
    for (var i = 0; i < pats.length; i++) {
      var m = pats[i][0].exec(text);
      if (m) return [qaStrip(text, m), pats[i][1]];
    }
    return [text, ""];
  }
  function qaParseEstimate(tok) {
    var body = tok.slice(1).toLowerCase();
    if (!body) return null;
    if (/^\d+$/.test(body)) return parseInt(body, 10);
    var m = /^(?:(\d+)h)?(?:(\d+)m)?$/.exec(body);
    if (!m || !(m[1] || m[2])) return null;
    return parseInt(m[1] || 0, 10) * 60 + parseInt(m[2] || 0, 10);
  }
  function qaExtractDate(text, today) {
    var handlers = [
      [/\bin (\d+) (days?|weeks?)\b/i, function (m) {
        var n = parseInt(m[1], 10);
        return /^week/i.test(m[2]) ? qaAddDays(today, n * 7) : qaAddDays(today, n);
      }],
      [/\bnext week\b/i, function () { return qaAddDays(today, 7 - qaPyDow(today)); }],
      [/\bnext month\b/i, function () { return new Date(today.getFullYear(), today.getMonth() + 1, 1); }],
      [/\b(today|tonight)\b/i, function () { return today; }],
      [/\b(tomorrow|tmr)\b/i, function () { return qaAddDays(today, 1); }],
      [/\b(\d{4})-(\d{2})-(\d{2})\b/, function (m) {
        var d = new Date(parseInt(m[1], 10), parseInt(m[2], 10) - 1, parseInt(m[3], 10));
        return isNaN(d.getTime()) ? null : d;
      }],
      [/\b([a-z]{3,9}) (\d{1,2})\b/i, function (m) {
        var mo = QA_MONTHS[m[1].toLowerCase()];
        return mo ? qaResolveMD(mo, parseInt(m[2], 10), today) : null;
      }],
      [/\b(\d{1,2}) ([a-z]{3,9})\b/i, function (m) {
        var mo = QA_MONTHS[m[2].toLowerCase()];
        return mo ? qaResolveMD(mo, parseInt(m[1], 10), today) : null;
      }],
      [new RegExp("\\b(" + Object.keys(QA_WEEKDAYS).sort(function (a, b) {
        return b.length - a.length;
      }).join("|") + ")\\b", "i"), function (m) {
        return qaNextWeekday(today, QA_WEEKDAYS[m[1].toLowerCase()]);
      }],
    ];
    for (var i = 0; i < handlers.length; i++) {
      var m = handlers[i][0].exec(text);
      if (!m) continue;
      var d = handlers[i][1](m);
      if (!d) continue;
      return [qaStrip(text, m), d];
    }
    return [text, null];
  }
  function ttParseQuickAdd(text, today) {
    today = today || new Date();
    var res = { title: "", project: null, tags: [], priority: null, estimateMinutes: null, dueDate: null, recurrence: "" };
    text = text.replace(/@"([^"]+)"/g, function (_, v) { res.project = v.trim(); return " "; });
    text = text.replace(/#"([^"]+)"/g, function (_, v) { res.tags.push(v.trim()); return " "; });
    var rec = qaExtractRecurrence(text); text = rec[0]; res.recurrence = rec[1];
    var dd = qaExtractDate(text, today); text = dd[0]; res.dueDate = dd[1];
    var parts = [];
    text.split(/\s+/).forEach(function (tok) {
      if (!tok) return;
      var low = tok.toLowerCase();
      if (tok[0] === "@" && tok.length > 1) res.project = tok.slice(1);
      else if (tok[0] === "#" && tok.length > 1) res.tags.push(tok.slice(1));
      else if (QA_PRIORITY.hasOwnProperty(low)) res.priority = QA_PRIORITY[low];
      else if (tok[0] === "~" && tok.length > 1) {
        var est = qaParseEstimate(tok);
        if (est != null) res.estimateMinutes = est; else parts.push(tok);
      } else parts.push(tok);
    });
    res.title = parts.join(" ").replace(/\s{2,}/g, " ").trim();
    var seen = {};
    res.tags = res.tags.filter(function (t) {
      var k = t.toLowerCase(); if (seen[k]) return false; seen[k] = 1; return true;
    });
    return res;
  }
  window.ttParseQuickAdd = ttParseQuickAdd;

  // Live-fill the detailed new-task form from its smart input.
  function ttPopulateSmart(input) {
    var form = input.closest("form"); if (!form) return;
    var p = ttParseQuickAdd(input.value);
    function set(name, val) { var el = form.elements[name]; if (el) el.value = val; }
    set("title", p.title);
    set("project", p.project || "");
    set("tags", p.tags.join(", "));
    set("priority", String(p.priority == null ? 0 : p.priority));
    set("estimate_minutes", p.estimateMinutes == null ? "" : p.estimateMinutes);
    set("scheduled_date", p.dueDate ? qaFmt(p.dueDate) : "");
    set("recurrence", p.recurrence || "");
  }
  // Live chip preview of the parsed tokens for the single-field quick-add.
  var QA_PRIO_LABEL = ["None", "Low", "Medium", "High"];
  function ttRenderPreview(input) {
    var box = (input.closest("form") || document).querySelector("[data-qa-preview-out]");
    if (!box) return;
    var p = ttParseQuickAdd(input.value);
    box.textContent = "";
    function chip(label, val) {
      if (val == null || val === "") return;
      var s = document.createElement("span");
      s.className = "qa-chip";
      s.textContent = label + " " + val;
      box.appendChild(s);
    }
    chip("📁", p.project);
    if (p.tags.length) chip("🏷", p.tags.join(", "));
    if (p.priority) chip("⚑", QA_PRIO_LABEL[p.priority]);
    if (p.estimateMinutes != null) chip("⏱", p.estimateMinutes + "m");
    if (p.dueDate) chip("📅", qaFmt(p.dueDate));
    if (p.recurrence) chip("🔁", p.recurrence);
  }
  document.body.addEventListener("input", function (e) {
    var t = e.target;
    if (!t || !t.matches) return;
    if (t.matches("[data-smart-input]")) ttPopulateSmart(t);
    if (t.matches("[data-qa-preview]")) ttRenderPreview(t);
  });

  // ---- attachment drop zone ---------------------------------------------
  // The <label> opens the file picker on click natively; here we add drag &
  // drop and auto-submit (the form is htmx-posted) so picking a file uploads.
  function ttDropzone(e) { return e.target.closest && e.target.closest("[data-dropzone]"); }
  document.addEventListener("dragover", function (e) {
    var dz = ttDropzone(e); if (!dz) return;
    e.preventDefault(); dz.classList.add("dragover");
  });
  document.addEventListener("dragleave", function (e) {
    var dz = ttDropzone(e); if (!dz) return;
    if (!dz.contains(e.relatedTarget)) dz.classList.remove("dragover");
  });
  document.addEventListener("drop", function (e) {
    var dz = ttDropzone(e); if (!dz) return;
    e.preventDefault(); dz.classList.remove("dragover");
    var input = dz.querySelector("input[type=file]");
    if (input && e.dataTransfer && e.dataTransfer.files.length) {
      input.files = e.dataTransfer.files;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
  document.addEventListener("change", function (e) {
    if (e.target.matches && e.target.matches("[data-dropzone] input[type=file]")) {
      var form = e.target.closest("form");
      if (form && form.requestSubmit) form.requestSubmit();
    }
  });

  // Ctrl/Cmd+Enter submits the comment box (plain Enter keeps a newline).
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter" &&
        e.target.matches && e.target.matches(".comment-add textarea")) {
      e.preventDefault();
      var form = e.target.closest("form");
      if (form && form.requestSubmit) form.requestSubmit();
    }
  });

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

  // A bright bell-like "pling" when a task is marked done: a clear note plus a
  // softer octave overtone, with a long decay so it actually rings.
  function playDing() {
    var ctx = getCtx();
    if (!ctx) return;
    tone(ctx, 1318.51, 0, 0.5, 0.38);   // E6 fundamental
    tone(ctx, 2637.02, 0, 0.32, 0.14);  // +1 octave overtone, quieter
  }
  // The server sends HX-Trigger: task-done when a task transitions to done.
  document.body.addEventListener("task-done", function () {
    if (soundEnabled()) playDing();
  });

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
  function completePomo() {
    // Prefer the htmx form (re-renders the panel + fires tasks-changed). Fall
    // back to a direct POST + panel refresh if the form/htmx isn't available,
    // so a missing form can't leave the session stranded.
    var form = document.getElementById("pomo-complete-form");
    if (form && window.htmx) {
      window.htmx.trigger(form, "submit");
    } else {
      fetch("/pomodoro/complete", { method: "POST", headers: { "X-Requested-With": "fetch" } })
        .then(function () {
          if (window.htmx) { window.htmx.ajax("GET", "/pomodoro/", { target: "#pomodoro", swap: "innerHTML" }); }
        })
        .catch(function () {});
    }
  }
  function paintPomo() {
    var clock = document.getElementById("pomo-clock");
    if (!clock || !pomo.active) return;
    var left = pomo.remaining - (Date.now() - pomo.since) / 1000;
    clock.textContent = fmt(left);
    if (left <= 0) {
      if (!pomo._fired) {
        pomo._fired = true;
        if (soundEnabled()) { playAlarm(pomo.kind); }
        notify((pomo.kind || "Session").replace("_", " ") + " finished!");
      }
      // Self-heal: keep retrying completion (throttled) until the server
      // confirms the session ended. A single dropped submit used to leave the
      // clock stuck at 00:00 with no way forward but a page reload.
      var now = Date.now();
      if (!pomo._lastComplete || now - pomo._lastComplete > 4000) {
        pomo._lastComplete = now;
        completePomo();
      }
    }
  }

  // ---- office clock -----------------------------------------------------
  // The header widget carries the session's absolute start time, so we can
  // tick the elapsed display purely client-side (no drift, no polling). The
  // widget re-renders itself on `office-refresh` when state changes.
  function paintOffice() {
    var el = document.getElementById("office-time");
    if (!el) return;
    var secs = parseInt(el.getAttribute("data-base") || "0", 10);
    var startAttr = el.getAttribute("data-start");  // present only while clocked in
    if (startAttr) {
      var start = Date.parse(startAttr);
      if (!isNaN(start)) secs += (Date.now() - start) / 1000;
    }
    el.textContent = fmt(secs);
  }

  // ---- wake / reconnect recovery ---------------------------------------
  // A laptop returning from sleep (or a network that dropped and came back)
  // leaves our periodic polls having failed silently, so the header clocks
  // stick at their last value and htmx-driven bits look dead until a manual
  // reload. Re-pull all live state the moment the page becomes visible again,
  // the network returns, or we notice a gap in the 1s tick (the tell-tale sign
  // the machine was asleep). Every sync here already swallows failures, so a
  // still-unreachable server just no-ops and the next trigger retries.
  var lastResync = 0;
  function resyncAll() {
    var now = Date.now();
    if (now - lastResync < 1500) return;   // collapse bursts (focus+visibility+online often fire together)
    lastResync = now;
    syncTimer();
    if (document.getElementById("pomodoro-card")) syncPomo();
    syncReminders();
    // The office widget ticks client-side, but re-pull server state too (a
    // clock-in/out may have happened elsewhere). htmx re-renders it on this.
    document.body.dispatchEvent(new CustomEvent("office-refresh", { bubbles: true }));
    paintOffice();
  }
  window.addEventListener("online", resyncAll);
  window.addEventListener("pageshow", resyncAll);
  window.addEventListener("focus", resyncAll);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") resyncAll();
  });

  // ---- 1s tick ----------------------------------------------------------
  var lastTick = Date.now();
  setInterval(function () {
    var now = Date.now();
    // A jump well past the 1s cadence means the timers were frozen (sleep or a
    // long stall); recover the same way we do on visibility/network events.
    if (now - lastTick > 5000) resyncAll();
    lastTick = now;
    paintTimer(); paintPomo(); paintOffice();
  }, 1000);
  // Resync with server periodically (cheap, single-user self-host).
  setInterval(function () { if (timerState.running) syncTimer(); }, 30000);
  // Pomodoro watchdog: re-check the server even when no swap happened, so a
  // session that finished while the tab was backgrounded (or whose completion
  // submit failed) gets reconciled and retried instead of sticking at zero.
  setInterval(function () { if (document.getElementById("pomodoro-card")) syncPomo(); }, 20000);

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
      target: "body",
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
    initBoardSortable();
    initCalendarSortable();
  }

  // Kanban board: drag cards between columns to reschedule / complete.
  function initBoardSortable() {
    if (!window.Sortable) return;
    document.querySelectorAll(".board-list").forEach(function (list) {
      if (list._sortable) return;
      list._sortable = new window.Sortable(list, {
        group: "board", animation: 150, draggable: ".board-card",
        onEnd: function (evt) {
          var dest = evt.to;
          var ids = Array.prototype.map.call(
            dest.querySelectorAll(":scope > .board-card"), function (c) { return c.dataset.id; }
          );
          if (window.htmx && ROUTES.boardMove) {
            window.htmx.ajax("POST", ROUTES.boardMove, {
              values: { to: dest.dataset.col, "ids[]": ids },
              target: "#board", swap: "innerHTML",
            });
          }
        },
      });
    });
  }

  // Calendar day view: drag tasks onto an hour, the Unscheduled rail, or
  // back to the Backlog. Every .cal-slot shares one group so a card can move
  // between any of them; the destination's data-hour ("", "backlog", or a
  // number) tells the server what to set.
  function initCalendarSortable() {
    if (!window.Sortable) return;
    document.querySelectorAll(".cal-slot").forEach(function (list) {
      if (list._sortable) return;
      list._sortable = new window.Sortable(list, {
        group: "calendar", handle: ".drag-handle", animation: 150, draggable: ".cal-card",
        onEnd: function (evt) {
          var dest = evt.to;
          var layout = dest.closest(".cal-layout");
          var viewDate = layout ? layout.dataset.viewDate : "";
          var hour = dest.dataset.hour;

          // Dropped onto a real time slot (not the Unscheduled rail or
          // Backlog) with no estimate yet -> the calendar can't show its
          // real length, so ask for a duration before finishing the move.
          var movedToRealHour = hour !== "" && hour !== "backlog";
          var changedSlot = evt.from !== dest;
          if (movedToRealHour && changedSlot && !evt.item.dataset.estimate && window.htmx) {
            var url = "/tasks/" + evt.item.dataset.id + "/duration-prompt" +
              "?hour=" + encodeURIComponent(hour) +
              "&minute=" + encodeURIComponent(dest.dataset.minute || "0") +
              "&date=" + encodeURIComponent(viewDate);
            window.htmx.ajax("GET", url, { target: "#modal", swap: "innerHTML" });
            return;
          }

          var ids = Array.prototype.map.call(
            dest.querySelectorAll(":scope > .cal-card"), function (c) { return c.dataset.id; }
          );
          if (window.htmx && ROUTES.calendarMove) {
            // Swapping #calendar's innerHTML replaces #cal-grid with a fresh
            // element that starts scrolled to the top — carry the scroll
            // position across so a drop doesn't jump the view back to 00:00.
            var oldGrid = document.getElementById("cal-grid");
            var scrollTop = oldGrid ? oldGrid.scrollTop : 0;
            var done = window.htmx.ajax("POST", ROUTES.calendarMove, {
              values: { hour: dest.dataset.hour, minute: dest.dataset.minute || "0", date: viewDate, "ids[]": ids },
              target: "#calendar", swap: "innerHTML",
            });
            Promise.resolve(done).then(function () {
              var newGrid = document.getElementById("cal-grid");
              if (newGrid) newGrid.scrollTop = scrollTop;
            });
          }
        },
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
      // focus the primary field of input-style modals (quick-add, schedule)
      var input = document.querySelector("#modal .qa-input, #modal input[name=project_name], #modal input[autofocus]");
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
    // ⌘K / Ctrl-K opens the command palette (works even while typing).
    if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) {
      e.preventDefault(); cmdkOpen(); return;
    }
    // Escape always works: close palette/dialog, otherwise drop focus.
    if (e.key === "Escape") {
      if (!document.getElementById("cmdk").classList.contains("hidden")) { cmdkClose(); e.preventDefault(); }
      else if (modalOpen()) { closeModal(); e.preventDefault(); }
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

  // ---- quick-add @project / #tag completion ----------------------------
  // Completes the sigil token under the cursor in the single-line quick-add
  // input (@ -> projects, # -> tags), reusing the shared .ac-menu.
  function initSmartAutocomplete(scope) {
    (scope || document).querySelectorAll("input[data-smart-input], input[data-qa-preview]").forEach(function (input) {
      if (input._smartac) return;
      input._smartac = true;
      var active = -1, matches = [], sigil = "";

      // The whitespace-delimited token ending at the cursor.
      function token() {
        var v = input.value, pos = input.selectionStart, start = pos;
        while (start > 0 && !/\s/.test(v[start - 1])) start--;
        return { start: start, pos: pos, raw: v.slice(start, pos) };
      }
      function render() {
        var t = token();
        sigil = t.raw.charAt(0);
        if (sigil !== "@" && sigil !== "#") { hideMenu(); return; }
        var q = t.raw.slice(1).replace(/^"/, "").toLowerCase();
        var source = sigil === "@" ? (window.TT_PROJECTS || []) : (window.TT_TAGS || []);
        var chosen = sigil === "#"
          ? ttParseQuickAdd(input.value).tags.map(function (s) { return s.toLowerCase(); })
          : [];
        matches = source.filter(function (name) {
          var low = name.toLowerCase();
          return low.indexOf(q) !== -1 && (sigil !== "#" || low === q || chosen.indexOf(low) === -1);
        }).slice(0, 6);
        if (!matches.length) { hideMenu(); return; }
        active = 0;
        acChoose = choose;
        var m = menu();
        m.innerHTML = matches.map(function (name, i) {
          return '<div class="ac-item' + (i === active ? " active" : "") + '" data-i="' + i + '">' + esc(name) + "</div>";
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
        var t = token(), name = matches[i];
        var ins = sigil + (/\s/.test(name) ? '"' + name + '"' : name) + " ";
        var head = input.value.slice(0, t.start), tail = input.value.slice(t.pos);
        input.value = head + ins + tail;
        var caret = head.length + ins.length;
        input.focus();
        input.setSelectionRange(caret, caret);
        hideMenu();
        input.dispatchEvent(new Event("input", { bubbles: true }));  // refill the fields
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

  // ---- task reminders (browser notifications while a tab is open) ------
  var remTimers = {};
  function remFired() { try { return JSON.parse(localStorage.getItem("tt-fired-rem") || "[]"); } catch (e) { return []; } }
  function remSaveFired(a) { localStorage.setItem("tt-fired-rem", JSON.stringify(a.slice(-300))); }

  // Meetings carry a fixed duration (their estimate), so an auto-started
  // meeting also auto-stops — but only if it's still the task running by
  // then (the user may have switched to something else in the meantime).
  function autoStopMeeting(taskId, minutes) {
    if (!minutes) return;
    setTimeout(function () {
      api("/timers/status").then(function (d) {
        if (d.running && d.task_id === taskId && window.htmx) {
          window.htmx.ajax("POST", "/timers/stop", { target: "body", swap: "none" });
        }
      }).catch(function () {});
    }, minutes * 60000);
  }

  function autoStartTracker(r) {
    if (!window.htmx) return;
    window.htmx.ajax("POST", "/timers/start/" + r.id, { target: "body", swap: "none" });
    if (r.kind === "meeting") autoStopMeeting(r.id, r.estimate_minutes);
  }

  function fireReminder(r) {
    var key = r.id + "|" + r.at, fired = remFired();
    if (fired.indexOf(key) !== -1) return;
    fired.push(key); remSaveFired(fired);
    var label = r.kind === "meeting" ? "📅 " : "🔔 ";
    if (r.auto_start) {
      autoStartTracker(r);
      label = "▶️ Started: ";
    }
    notify(label + r.title);
    if (soundEnabled()) playAlarm("work");
    showToast(label + r.title, { ms: 4000 });
  }
  // Auto-start must only ever fire in real time, counting down while the tab
  // is open — never as a "catch up" the moment it's noticed (e.g. right after
  // saving the task, or on page load for a schedule that's already passed).
  // A few seconds of slack covers setTimeout/poll-interval imprecision only.
  var AUTO_START_GRACE_MS = 5000;

  function syncReminders() {
    if (!ROUTES.reminders) return;
    api(ROUTES.reminders).then(function (list) {
      var now = Date.now(), fired = remFired();
      list.forEach(function (r) {
        var key = r.id + "|" + r.at;
        if (fired.indexOf(key) !== -1) return;
        var delay = new Date(r.at).getTime() - now;
        if (r.auto_start) {
          if (delay > 0 && delay <= 86400000 && !remTimers[key]) {  // schedule for the real moment
            remTimers[key] = setTimeout(function () { fireReminder(r); delete remTimers[key]; }, delay);
          } else if (delay <= 0 && delay >= -AUTO_START_GRACE_MS) {  // just missed it by a hair -> still fire
            fireReminder(r);
          }                                                         // otherwise: skip, don't retroactively start
          return;
        }
        if (delay <= 0) { fireReminder(r); }                  // due / overdue -> fire now
        else if (delay <= 86400000 && !remTimers[key]) {      // within 24h -> schedule
          remTimers[key] = setTimeout(function () { fireReminder(r); delete remTimers[key]; }, delay);
        }
      });
    }).catch(function () {});
  }

  // ---- command palette (⌘K) --------------------------------------------
  function cmdActions() {
    return [
      { label: "New task", run: function () { openModal(ROUTES.quickAdd); } },
      { label: "Start working", run: function () { openModal(ROUTES.picker); } },
      { label: "Go to Today", run: function () { location.assign(ROUTES.home); } },
      { label: "Go to Board", run: function () { location.assign(ROUTES.board); } },
      { label: "Go to Reports", run: function () { location.assign(ROUTES.reports); } },
      { label: "Go to Manage", run: function () { location.assign(ROUTES.manage); } },
      { label: "Go to Settings", run: function () { location.assign(ROUTES.settings); } },
      { label: "Toggle theme", run: toggleTheme },
      { label: "Keyboard shortcuts", run: function () { openModal(ROUTES.shortcuts); } },
    ];
  }
  var cmdItems = [], cmdSel = 0, cmdToken = 0;
  function cmdkEl() { return document.getElementById("cmdk"); }
  function cmdkOpen() {
    var box = cmdkEl(); box.classList.remove("hidden");
    var input = document.getElementById("cmdk-input");
    input.value = ""; input.focus();
    cmdRender("");
  }
  function cmdkClose() { cmdkEl().classList.add("hidden"); }

  function cmdItemHTML(it, i) {
    var meta = it.type === "task" && it.project ? '<span class="cmdk-meta">' + esc(it.project) + "</span>" : "";
    var tag = it.type === "action" ? '<span class="cmdk-tag">action</span>' : "";
    return '<li class="cmdk-item' + (i === cmdSel ? " active" : "") + '" data-i="' + i + '">' +
      '<span class="cmdk-label' + (it.done ? " done" : "") + '">' + esc(it.label) + "</span>" + meta + tag + "</li>";
  }
  function cmdSetGroups(groups) {
    cmdItems = [];
    var html = "";
    groups.forEach(function (g) {
      if (!g.items.length) return;
      var key = g.key ? '<span class="cmdk-key">' + esc(g.key) + "</span>" : "";
      html += '<li class="cmdk-group">' + esc(g.title) + key + "</li>";
      g.items.forEach(function (it) { html += cmdItemHTML(it, cmdItems.length); cmdItems.push(it); });
    });
    document.getElementById("cmdk-results").innerHTML =
      html || '<li class="cmdk-empty muted">No matches</li>';
  }
  function cmdPaintSel() {
    document.querySelectorAll("#cmdk-results .cmdk-item").forEach(function (el) {
      var on = parseInt(el.dataset.i, 10) === cmdSel;
      el.classList.toggle("active", on);
      if (on) el.scrollIntoView({ block: "nearest" });
    });
  }
  // Filter language: ">" -> commands only, "#" -> tasks only, else both.
  function cmdParse(raw) {
    if (raw[0] === ">") return { mode: "commands", term: raw.slice(1).replace(/^\s+/, "") };
    if (raw[0] === "#") return { mode: "tasks", term: raw.slice(1).replace(/^\s+/, "") };
    return { mode: "all", term: raw };
  }
  function cmdRender(raw) {
    var p = cmdParse(raw), ql = p.term.toLowerCase();
    var actions = p.mode === "tasks" ? [] :
      cmdActions().filter(function (a) { return a.label.toLowerCase().indexOf(ql) !== -1; })
        .map(function (a) { return { type: "action", label: a.label, run: a.run }; });
    cmdSel = 0;
    cmdSetGroups([{ title: "Commands", key: ">", items: actions }]);  // show commands immediately
    cmdPaintSel();
    if (p.mode === "commands") return;                                // no task lookup needed
    var token = ++cmdToken;
    api(ROUTES.commandTasks + "?q=" + encodeURIComponent(p.term)).then(function (tasks) {
      if (token !== cmdToken) return;  // stale response
      var taskItems = tasks.map(function (t) {
        return { type: "task", label: t.title, project: t.project, done: t.done, url: t.url };
      });
      cmdSel = 0;
      cmdSetGroups([
        { title: "Commands", key: ">", items: actions },
        { title: "Tasks", key: "#", items: taskItems },
      ]);
      cmdPaintSel();
    }).catch(function () {});
  }
  function cmdExec(i) {
    var it = cmdItems[i]; if (!it) return;
    cmdkClose();
    if (it.type === "action") it.run();
    else openModal(it.url);
  }
  document.addEventListener("DOMContentLoaded", function () {
    var input = document.getElementById("cmdk-input");
    if (!input) return;
    var deb;
    input.addEventListener("input", function () { clearTimeout(deb); deb = setTimeout(function () { cmdRender(input.value); }, 120); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { cmdSel = Math.min(cmdItems.length - 1, cmdSel + 1); cmdPaintSel(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { cmdSel = Math.max(0, cmdSel - 1); cmdPaintSel(); e.preventDefault(); }
      else if (e.key === "Enter") { cmdExec(cmdSel); e.preventDefault(); }
    });
    document.getElementById("cmdk-results").addEventListener("mousedown", function (e) {
      var li = e.target.closest(".cmdk-item"); if (li) { e.preventDefault(); cmdExec(parseInt(li.dataset.i, 10)); }
    });
    cmdkEl().addEventListener("mousedown", function (e) { if (e.target === cmdkEl()) cmdkClose(); });
  });

  // ---- inline rename (double-click a task title) -----------------------
  var titleClickTimer = null;
  document.body.addEventListener("click", function (e) {
    var title = e.target.closest(".task-title");
    if (!title || !title.dataset.detail || e.ctrlKey || e.metaKey) return;
    clearTimeout(titleClickTimer);
    var url = title.dataset.detail;
    titleClickTimer = setTimeout(function () { openModal(url); }, 200);  // let dblclick cancel
  });
  document.body.addEventListener("dblclick", function (e) {
    var title = e.target.closest(".task-title");
    if (!title || !title.dataset.rename) return;
    clearTimeout(titleClickTimer);
    startRename(title);
  });
  function startRename(title) {
    if (title._editing) return;
    title._editing = true;
    var orig = title.textContent, url = title.dataset.rename, done = false;
    var input = document.createElement("input");
    input.type = "text"; input.value = orig; input.className = "inline-edit";
    title.replaceWith(input); input.focus(); input.select();
    function commit(save) {
      if (done) return; done = true;
      var v = input.value.trim();
      if (save && v && v !== orig && window.htmx) {
        // target must be given explicitly: htmx.ajax() with no source element
        // falls back to <body>, which has no hx-target and would otherwise
        // throw htmx:targetError before the request is even sent.
        window.htmx.ajax("POST", url, { values: { title: v }, target: "body", swap: "none" });  // planner reloads via tasks-changed
      } else {
        input.replaceWith(title); title.textContent = orig; title._editing = false;
      }
    }
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); commit(true); }
      else if (ev.key === "Escape") { ev.preventDefault(); commit(false); }
    });
    input.addEventListener("blur", function () { commit(false); });
  }

  // ---- bulk select (Ctrl/Cmd-click) ------------------------------------
  var selectedIds = new Set();
  function refreshBulkBar() {
    var bar = document.getElementById("bulk-bar");
    document.getElementById("bulk-n").textContent = selectedIds.size;
    bar.classList.toggle("hidden", selectedIds.size === 0);
  }
  function applySelection() {
    document.querySelectorAll("#planner .task").forEach(function (li) {
      li.classList.toggle("selected", selectedIds.has(li.dataset.id));
    });
  }
  document.addEventListener("click", function (e) {
    if (!(e.ctrlKey || e.metaKey)) return;
    var li = e.target.closest("#planner .task");
    if (!li) return;
    e.preventDefault(); e.stopPropagation();
    var id = li.dataset.id;
    if (selectedIds.has(id)) selectedIds.delete(id); else selectedIds.add(id);
    li.classList.toggle("selected");
    refreshBulkBar();
  }, true);
  document.addEventListener("DOMContentLoaded", function () {
    var bar = document.getElementById("bulk-bar");
    if (!bar) return;
    bar.addEventListener("click", function (e) {
      var b = e.target.closest("[data-bulk]"); if (!b) return;
      var action = b.dataset.bulk;
      if (action === "clear") { selectedIds.clear(); applySelection(); refreshBulkBar(); return; }
      var ids = Array.from(selectedIds);
      if (ids.length && window.htmx) {
        window.htmx.ajax("POST", ROUTES.bulk, { values: { action: action, "ids[]": ids }, target: "#planner", swap: "innerHTML" });
      }
      selectedIds.clear(); refreshBulkBar();
    });
  });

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

  // ---- task/edit form: picking "Meeting" suggests auto-start -------------
  // Meetings have a fixed start time, so flipping Kind to "meeting" turns
  // the auto-start toggle on for you. Switching back doesn't turn it off —
  // that'd fight a deliberate choice the user just made.
  document.body.addEventListener("change", function (e) {
    var input = e.target.matches && e.target.matches('input[name="kind"]') ? e.target : null;
    if (!input || input.value !== "meeting") return;
    var form = input.closest("form");
    var cb = form && form.querySelector('input[name="auto_start"][type="checkbox"]');
    if (cb && !cb.checked) cb.checked = true;
  });

  // ---- task/edit form: show "Every N <unit>" + weekday chips only for
  // "Custom…" repeats (Daily/Weekly/Monthly stay plain single-unit presets).
  function updateRecurFields(root) {
    (root || document).querySelectorAll('select[name="recurrence"][data-recur-select]').forEach(function (sel) {
      var form = sel.closest("form");
      if (!form) return;
      var customWrap = form.querySelector("[data-recur-custom-wrap]");
      var weekdaysWrap = form.querySelector("[data-recur-weekdays-wrap]");
      var unitSel = form.querySelector("[data-recur-unit]");
      var isCustom = sel.value === "custom";
      if (customWrap) customWrap.classList.toggle("hidden", !isCustom);
      if (weekdaysWrap) {
        weekdaysWrap.classList.toggle("hidden", !(isCustom && unitSel && unitSel.value === "week"));
      }
    });
  }
  document.body.addEventListener("change", function (e) {
    if (e.target.matches && e.target.matches(
      'select[name="recurrence"][data-recur-select], select[name="recurrence_unit"][data-recur-unit]'
    )) updateRecurFields(e.target.closest("form") || document);
  });

  // Flag when auto-start is on but the scheduled date/time has already
  // passed — the #2 way this silently "doesn't work" is a stale date left
  // over from an earlier edit (only the time got updated).
  function checkAutoStartPast(root) {
    (root || document).querySelectorAll(".auto-start-row").forEach(function (row) {
      var form = row.closest("form");
      var warn = row.querySelector(".auto-start-warn");
      if (!form || !warn) return;
      var dateEl = form.querySelector('input[name="scheduled_date"]');
      var timeEl = form.querySelector('input[name="scheduled_time"]');
      var cb = form.querySelector('input[name="auto_start"][type="checkbox"]');
      var isPast = false;
      if (cb && cb.checked && dateEl && dateEl.value && timeEl && timeEl.value) {
        var when = new Date(dateEl.value + "T" + timeEl.value);
        isPast = !isNaN(when.getTime()) && when.getTime() < Date.now();
      }
      warn.classList.toggle("hidden", !isPast);
    });
  }
  document.body.addEventListener("input", function (e) {
    if (e.target.matches && e.target.matches(
      'input[name="scheduled_date"], input[name="scheduled_time"], input[name="auto_start"]'
    )) checkAutoStartPast(e.target.closest("form") || document);
  });
  document.body.addEventListener("change", function (e) {
    if (e.target.matches && e.target.matches(
      'input[name="scheduled_date"], input[name="scheduled_time"], input[name="auto_start"]'
    )) checkAutoStartPast(e.target.closest("form") || document);
  });

  // ---- sidebar clock (browser time) --------------------------------------
  function tickClocks() {
    var el = document.getElementById("site-clock");
    if (!el) return;
    el.textContent = new Date().toLocaleTimeString([], { hour12: false });
  }
  setInterval(tickClocks, 1000);

  // ---- wire up ----------------------------------------------------------
  // Land the calendar day-view scrolled to roughly the current time instead
  // of midnight, so a fresh visit doesn't start with a long scroll-past.
  function scrollCalendarToNow() {
    var grid = document.getElementById("cal-grid");
    var now = grid && grid.querySelector(".cal-row-now");
    if (now) now.scrollIntoView({ block: "center" });
  }

  function boot() {
    tickClocks();
    pomo._fired = false;
    syncTimer(); syncPomo(); paintOffice(); initSortable(); initTagAutocomplete(); initSmartAutocomplete(); applyPomoCollapse();
    scrollCalendarToNow();
    syncReminders();
    if ("Notification" in window && Notification.permission === "default") {
      Notification.requestPermission();
    }
  }
  document.addEventListener("DOMContentLoaded", boot);
  setInterval(syncReminders, 120000);                              // re-check reminders
  document.body.addEventListener("tasks-changed", syncReminders);  // after edits

  // After any htmx swap, state may have changed (timer started/stopped,
  // pomodoro panel re-rendered) — resync.
  document.body.addEventListener("htmx:afterSwap", function (evt) {
    pomo._fired = false;
    syncTimer();
    paintOffice();
    if (evt.target && (evt.target.id === "pomodoro" || evt.target.closest && evt.target.closest("#pomodoro"))) {
      syncPomo();
      applyPomoCollapse();
    }
    if (evt.target && evt.target.id === "planner") { kbIndex = -1; applySelection(); refreshBulkBar(); }
    initSortable();
    initTagAutocomplete(evt.target || document);
    initSmartAutocomplete(evt.target || document);
    checkAutoStartPast(evt.target || document);
    updateRecurFields(evt.target || document);
  });

  // Toast + timer resync on successful mutating requests.
  document.body.addEventListener("htmx:afterRequest", function (evt) {
    var c = evt.detail && evt.detail.requestConfig;
    if (c && c.verb && c.verb.toLowerCase() !== "get" && evt.detail.successful) {
      showToast("Saved");
      // keep the tracking bar / mini-timer accurate after any change
      var path = (c.path || "");
      if (path.indexOf("/timers/") !== -1 || path.indexOf("/pomodoro/") !== -1) { syncTimer(); }
    }
  });
})();
