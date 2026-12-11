/* App shell behaviour. Loaded (deferred) on every signed-in page.
 * Pages work without this file: links and forms fall back to normal requests.
 * Never builds HTML from data: all text goes through textContent.
 */
(function () {
  "use strict";

  var doc = document;
  var root = doc.documentElement;
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  function $(sel, ctx) { return (ctx || doc).querySelector(sel); }
  function $$(sel, ctx) { return Array.prototype.slice.call((ctx || doc).querySelectorAll(sel)); }
  function el(tag, attrs, text) {
    var node = doc.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
  function icon(name, cls) {
    var svg = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", cls || "icon");
    svg.setAttribute("aria-hidden", "true");
    var use = doc.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", (root.dataset.sprite || "") + "#i-" + name);
    svg.appendChild(use);
    return svg;
  }
  function isTyping(target) {
    if (!target) return false;
    var tag = target.tagName;
    return target.isContentEditable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
  }
  function readJson(id) {
    var node = doc.getElementById(id);
    if (!node) return null;
    try { return JSON.parse(node.textContent); } catch (e) { return null; }
  }

  var portal = window.portal = window.portal || {};
  portal.icon = icon;
  portal.el = el;

  /* ======================================================================
     Toasts: top-right, stack, auto-dismiss after 4 s
     ====================================================================== */
  var TOAST_ICONS = { success: "check-circle", error: "x-circle", warning: "alert-triangle", info: "info" };
  function toast(opts) {
    if (typeof opts === "string") opts = { message: opts };
    var type = opts.type || "info";
    var region = $("#toasts");
    if (!region) return;
    var node = el("div", { "class": "toast toast-" + type, role: type === "error" ? "alert" : "status" });
    node.appendChild(icon(TOAST_ICONS[type] || "info"));
    var body = el("div", { "class": "toast-body" });
    if (opts.title) body.appendChild(el("div", { "class": "toast-title" }, opts.title));
    if (opts.message) body.appendChild(el("div", {}, opts.message));
    (opts.lines || []).forEach(function (line) { body.appendChild(el("div", { "class": "small" }, line)); });
    if (opts.actions && opts.actions.length) {
      var actions = el("div", { "class": "toast-actions" });
      opts.actions.forEach(function (a) {
        var link = el(a.href ? "a" : "button", a.href ? { href: a.href, "class": "btn btn-sm btn-secondary" }
          : { type: "button", "class": "btn btn-sm btn-secondary" }, a.label);
        if (a.onClick) link.addEventListener("click", function () { a.onClick(); dismiss(); });
        actions.appendChild(link);
      });
      body.appendChild(actions);
    }
    node.appendChild(body);
    var close = el("button", { type: "button", "class": "icon-btn icon-btn-sm", "aria-label": "Dismiss" });
    close.appendChild(icon("x", "icon-sm"));
    close.addEventListener("click", dismiss);
    node.appendChild(close);
    region.appendChild(node);
    var timeout = opts.timeout === 0 ? 0 : (opts.timeout || (type === "error" ? 8000 : 4000));
    var timer = timeout ? setTimeout(dismiss, timeout) : null;
    node.addEventListener("mouseenter", function () { clearTimeout(timer); });
    node.addEventListener("mouseleave", function () { if (timeout) timer = setTimeout(dismiss, 2000); });
    function dismiss() {
      clearTimeout(timer);
      if (reduceMotion.matches) return node.remove();
      node.classList.add("is-leaving");
      node.addEventListener("animationend", function () { node.remove(); }, { once: true });
      setTimeout(function () { node.remove(); }, 400);
    }
    return { dismiss: dismiss };
  }
  portal.toast = toast;

  /* ======================================================================
     Dialogs: native <dialog> with fade-and-scale; confirm() replacement
     ====================================================================== */
  function closeDialog(dialog, value) {
    if (!dialog || !dialog.open || dialog.classList.contains("is-closing")) return;
    if (reduceMotion.matches) { dialog.close(value); return; }
    var done = false;
    function finish() {
      if (done) return;
      done = true;
      dialog.removeEventListener("animationend", onEnd);
      dialog.classList.remove("is-closing");
      if (dialog.open) dialog.close(value);
    }
    function onEnd(e) { if (e.target === dialog) finish(); }
    dialog.addEventListener("animationend", onEnd);
    dialog.classList.add("is-closing");
    setTimeout(finish, 260);  // safety net if no animation runs
  }
  portal.closeDialog = closeDialog;

  /* confirmDialog({title, message, confirmLabel, danger, requireText}) -> Promise<{ok, reason}> */
  function confirmDialog(opts) {
    var dialog = $("#confirm-dialog");
    if (!dialog) return Promise.resolve({ ok: window.confirm(opts.message || opts.title) });
    $("#confirm-title", dialog).textContent = opts.title || "Are you sure?";
    $("#confirm-message", dialog).textContent = opts.message || "";
    var ok = $("#confirm-ok", dialog);
    ok.textContent = opts.confirmLabel || "Confirm";
    ok.className = "btn " + (opts.danger ? "btn-danger" : "btn-primary");
    var iconBox = $("#confirm-icon", dialog);
    iconBox.className = "dialog-icon" + (opts.danger ? "" : " info");
    var typeWrap = $("#confirm-type-wrap", dialog);
    var typeInput = $("#confirm-type", dialog);
    var typeLabel = $("#confirm-type-label", dialog);
    var reasonWrap = $("#confirm-reason-wrap", dialog);
    var reasonInput = $("#confirm-reason", dialog);
    typeWrap.hidden = !opts.requireText;
    reasonWrap.hidden = !opts.askReason;
    typeInput.value = "";
    reasonInput.value = "";
    if (opts.requireText) typeLabel.textContent = 'Type "' + opts.requireText + '" to confirm';
    function sync() {
      var okText = !opts.requireText || typeInput.value.trim() === opts.requireText;
      var okReason = !opts.askReason || reasonInput.value.trim().length >= 3;
      ok.disabled = !(okText && okReason);
    }
    typeInput.oninput = sync;
    reasonInput.oninput = sync;
    sync();
    return new Promise(function (resolve) {
      function done(result) {
        ok.removeEventListener("click", onOk);
        dialog.removeEventListener("close", onClose);
        resolve(result);
      }
      function onOk() { var r = { ok: true, reason: reasonInput.value.trim() }; closeDialog(dialog, "ok"); done(r); }
      function onClose() { if (dialog.returnValue !== "ok") done({ ok: false }); }
      ok.addEventListener("click", onOk);
      dialog.addEventListener("close", onClose);
      dialog.returnValue = "";
      dialog.showModal();
      (opts.requireText ? typeInput : opts.askReason ? reasonInput : ok).focus();
    });
  }
  portal.confirmDialog = confirmDialog;

  doc.addEventListener("click", function (e) {
    var closer = e.target.closest("[data-close-dialog]");
    if (closer) { var d = closer.closest("dialog"); if (d) closeDialog(d, "cancel"); }
    var opener = e.target.closest("[data-open-dialog]");
    if (opener) { var target = doc.getElementById(opener.dataset.openDialog); if (target) target.showModal(); }
  });
  // Click on the backdrop closes a dialog (not the drawer: it has its own guard).
  doc.addEventListener("click", function (e) {
    if (e.target.tagName === "DIALOG" && e.target.classList.contains("dialog")) closeDialog(e.target, "cancel");
  });

  /* ======================================================================
     Side drawer (claim / user detail). Content is loaded by htmx into
     #drawer-content; Esc closes with an "unsaved changes" guard.
     ====================================================================== */
  // Always look the drawer up: never keep a reference to an element that a
  // page swap may have replaced (calling showModal() on it would throw).
  function getDrawer() {
    var d = doc.getElementById("drawer");
    return d && d.isConnected ? d : null;
  }
  function drawerDirty() { var d = getDrawer(); return !!(d && $("form[data-dirty='true']", d)); }
  function openDrawer() {
    var d = getDrawer();
    if (!d) return;
    if (!d.open) {
      try { d.showModal(); } catch (err) { d.setAttribute("open", ""); }
    }
    doc.dispatchEvent(new CustomEvent("portal:drawer-open"));
  }
  async function requestCloseDrawer() {
    var d = getDrawer();
    if (!d || !d.open) return true;
    if (drawerDirty()) {
      var answer = await confirmDialog({ title: "Discard unsaved changes?", danger: true, confirmLabel: "Discard",
        message: "You have changes that have not been saved. If you close now they will be lost." });
      if (!answer.ok) return false;
    }
    closeDialog(d);
    var url = new URL(window.location.href);
    if (url.searchParams.has("open")) { url.searchParams.delete("open"); history.replaceState(history.state, "", url); }
    doc.dispatchEvent(new CustomEvent("portal:drawer-closed"));
    return true;
  }
  portal.openDrawer = openDrawer;
  portal.closeDrawer = requestCloseDrawer;
  portal.drawerDirty = drawerDirty;
  portal.getDrawer = getDrawer;
  // Delegated listeners: they keep working even if the drawer element is re-created.
  doc.addEventListener("cancel", function (e) {
    if (e.target && e.target.id === "drawer") { e.preventDefault(); requestCloseDrawer(); }
  }, true);
  doc.addEventListener("click", function (e) {
    var d = getDrawer();
    if (!d || !d.open) return;
    if (e.target === d) requestCloseDrawer();  // backdrop
    else if (e.target.closest && e.target.closest("#drawer [data-close-drawer]")) requestCloseDrawer();
  });
  function autoOpenDrawer() {
    var d = getDrawer();
    if (d && d.dataset.autoopen === "true") { d.dataset.autoopen = "done"; openDrawer(); }
  }
  autoOpenDrawer();
  doc.addEventListener("htmx:afterSettle", autoOpenDrawer);
  doc.addEventListener("htmx:beforeRequest", function (e) {
    var target = e.detail.target;
    if (target && target.id === "drawer-content") {
      openDrawer();
      if (!e.detail.requestConfig.triggeringEvent || !target.querySelector("form[data-dirty='true']")) {
        var skeleton = $("#drawer-skeleton");
        if (skeleton && e.detail.elt && !e.detail.elt.closest("#drawer")) target.replaceChildren(skeleton.content.cloneNode(true));
      }
    }
  });

  /* ======================================================================
     htmx integration: CSRF, progress bar, toasts from HX-Trigger, errors
     ====================================================================== */
  /* Loading bar + busy cursor while the user waits on the server.
     Every start is paired with exactly one end (see trackRequest), and a
     safety timer clears anything that slips through, so the bar can never
     get stuck on screen. */
  var progress = $("#progress");
  var progressTimer = null;
  var progressSafety = null;
  var inFlight = 0;
  var MAX_WAIT_MS = 20000;  // a little over the htmx / api timeouts
  function progressShow() {
    if (!progress) return;
    progress.classList.remove("is-done");
    progress.classList.add("is-active");
    doc.documentElement.classList.add("is-busy");
  }
  function progressHide() {
    clearTimeout(progressTimer);
    clearTimeout(progressSafety);
    doc.documentElement.classList.remove("is-busy");
    if (progress && progress.classList.contains("is-active")) {
      progress.classList.remove("is-active");
      progress.classList.add("is-done");
    }
  }
  function progressStart() {
    inFlight++;
    if (inFlight === 1) {
      clearTimeout(progressTimer);
      progressTimer = setTimeout(progressShow, 80);  // skip the flash on instant responses
    }
    clearTimeout(progressSafety);
    progressSafety = setTimeout(function () { inFlight = 0; progressHide(); }, MAX_WAIT_MS);
  }
  function progressEnd() {
    inFlight = Math.max(0, inFlight - 1);
    if (inFlight === 0) progressHide();
  }
  /* Start the bar and mark the clicked control busy; returns a function that
     undoes both exactly once. */
  function trackRequest(busyEl) {
    var finished = false;
    if (busyEl) { busyEl.classList.add("is-loading"); busyEl.setAttribute("aria-busy", "true"); }
    progressStart();
    var safety = setTimeout(finish, MAX_WAIT_MS);
    function finish() {
      if (finished) return;
      finished = true;
      clearTimeout(safety);
      if (busyEl) { busyEl.classList.remove("is-loading"); busyEl.removeAttribute("aria-busy"); }
      progressEnd();
    }
    return finish;
  }
  // The control the user actually clicked (button, link, menu item), if any.
  function clickedControl(elt, event) {
    var el = (event && event.submitter) || elt;
    if (el && el.tagName === "FORM") {
      if (!event || event.type !== "submit") return null;  // e.g. filters applied on change
      el = el.querySelector("button[type=submit], button:not([type])");
    }
    return el && el.matches && el.matches("button, a, .btn, .menu-item, [role=button]") ? el : null;
  }
  // Requests made through window.api (fetch) report in here too.
  doc.addEventListener("portal:request", function (e) {
    var done = trackRequest(e.detail && e.detail.elt);
    if (e.detail) e.detail.done = done;
  });
  // Ordinary (non-htmx) form posts and the back/forward cache.
  doc.addEventListener("submit", function (e) {
    if (e.defaultPrevented || e.target.hasAttribute("hx-get") || e.target.hasAttribute("hx-post")) return;
    if (e.target.getAttribute("target") === "_blank") return;
    trackRequest(clickedControl(e.target, e));
  });
  window.addEventListener("pageshow", function () {
    inFlight = 0;
    progressHide();
    $$(".is-loading[aria-busy='true']").forEach(function (el) { el.classList.remove("is-loading"); el.removeAttribute("aria-busy"); });
  });
  /* View Transitions ONLY for page navigation (#main) and never while a dialog
     or the drawer is open: the transition snapshot is painted above the top
     layer, which made the dimmed backdrop cover open dialogs. */
  function anyDialogOpen() { return !!doc.querySelector("dialog[open]"); }
  doc.addEventListener("htmx:beforeSwap", function (e) {
    var target = e.detail.target;
    if (!target || target.id !== "main" || !e.detail.shouldSwap) return;
    if (!doc.startViewTransition || reduceMotion.matches || anyDialogOpen()) return;
    e.detail.swapOverride = "outerHTML transition:true";
  });
  doc.addEventListener("htmx:beforeTransition", function (e) {
    if (anyDialogOpen()) e.preventDefault();  // swap without the transition
  });

  doc.addEventListener("htmx:configRequest", function (e) {
    e.detail.headers["X-CSRFToken"] = window.api ? window.api.csrfToken() : "";
  });
  doc.addEventListener("htmx:beforeRequest", function (e) {
    var verb = (e.detail.requestConfig && e.detail.requestConfig.verb) || "get";
    if (verb !== "get" && !navigator.onLine) {
      e.preventDefault();
      toast({ type: "warning", title: "You are offline", message: "Changes are disabled until the connection returns." });
      return;
    }
    // Leaving a page with an unsaved form?
    if (e.detail.boosted && drawerDirty()) {
      e.preventDefault();
      requestCloseDrawer().then(function (closed) { if (closed) e.detail.elt.click(); });
      return;
    }
    // Hover preloads are silent background fetches: the preload extension
    // cancels this request and sends its own, so no "afterRequest" ever
    // follows. Counting them is what left the bar stuck on screen.
    var headers = (e.detail.requestConfig && e.detail.requestConfig.headers) || {};
    if (headers["HX-Preloaded"] === "true") return;
    var xhr = e.detail.xhr;
    var done = trackRequest(clickedControl(e.detail.elt, e.detail.requestConfig && e.detail.requestConfig.triggeringEvent));
    // loadend fires on success, error, abort and timeout, even when the
    // element that sent the request was swapped out of the page meanwhile.
    if (xhr) xhr.addEventListener("loadend", done);
    else doc.addEventListener("htmx:afterRequest", done, { once: true });
  });
  doc.addEventListener("htmx:afterRequest", function () {
    doc.dispatchEvent(new CustomEvent("portal:server-contact"));
  });
  doc.addEventListener("htmx:responseError", function (e) {
    var xhr = e.detail.xhr;
    if (xhr.status === 401 || xhr.status === 403) {
      var redirect = xhr.getResponseHeader("HX-Redirect");
      if (redirect) return;
    }
    var rid = xhr.getResponseHeader("X-Request-ID");
    toast({ type: "error", title: xhr.status >= 500 ? "Something went wrong on our side" : "Request failed",
      message: xhr.status >= 500 ? "Please try again. If it keeps happening, contact support." : "Please try again.",
      lines: rid ? ["Reference: " + rid] : [] });
  });
  doc.addEventListener("htmx:sendError", function () {
    toast({ type: "error", title: "Network error", message: "Check your connection and try again." });
  });
  doc.addEventListener("htmx:timeout", function () {
    toast({ type: "error", title: "Timed out", message: "The server took too long to respond. Please try again." });
  });
  // Server-sent toasts: HX-Trigger: {"toast": {...}}
  doc.addEventListener("toast", function (e) { toast(e.detail || {}); });
  doc.addEventListener("closeDrawer", function () { var drawer = getDrawer(); if (drawer) { drawer.querySelectorAll("form").forEach(function (f) { f.dataset.dirty = "false"; }); requestCloseDrawer(); } });
  // hx-confirm uses our dialog instead of window.confirm
  doc.addEventListener("htmx:confirm", function (e) {
    var source = e.detail.elt;
    var question = e.detail.question;
    if (!question) return;
    e.preventDefault();
    confirmDialog({ title: source.dataset.confirmTitle || "Please confirm", message: question,
      confirmLabel: source.dataset.confirmLabel || "Confirm", danger: source.dataset.confirmDanger === "true",
      requireText: source.dataset.confirmType || null, askReason: source.dataset.confirmReason === "true" })
      .then(function (answer) {
        if (!answer.ok) return;
        if (answer.reason) {
          source.addEventListener("htmx:configRequest", function add(ev) {
            ev.detail.parameters.reason = answer.reason;
            source.removeEventListener("htmx:configRequest", add);
          });
        }
        e.detail.issueRequest(true);
      });
  });
  // Django messages rendered into the page become toasts.
  function flushMessages(scope) {
    $$("script[data-messages]", scope).forEach(function (node) {
      var list = [];
      try { list = JSON.parse(node.textContent); } catch (err) { list = []; }
      node.remove();
      list.forEach(function (m) {
        var type = m.level === "error" ? "error" : m.level === "warning" ? "warning" : m.level === "success" ? "success" : "info";
        toast({ type: type, message: m.message });
      });
    });
  }

  /* ======================================================================
     Navigation: active sidebar item, mobile nav, sidebar collapse
     ====================================================================== */
  var shell = $(".shell");
  function markActiveNav() {
    var path = window.location.pathname;
    var best = null;
    $$(".nav a[href]").forEach(function (a) {
      var href = a.getAttribute("href");
      if (!href || href === "#") return;
      var p = new URL(href, window.location.origin).pathname;
      var match = p === path || (p !== "/" && path.indexOf(p) === 0 && a.dataset.prefix === "true");
      if (match && (!best || p.length > best.p.length)) best = { a: a, p: p };
    });
    $$(".nav a[aria-current]").forEach(function (a) { a.removeAttribute("aria-current"); });
    if (best) best.a.setAttribute("aria-current", "page");
  }
  doc.addEventListener("click", function (e) {
    var toggle = e.target.closest("[data-sidebar-toggle]");
    if (!toggle || !shell) return;
    if (window.matchMedia("(max-width: 1023px)").matches) {
      shell.dataset.mobileNav = shell.dataset.mobileNav === "open" ? "closed" : "open";
    } else {
      var collapsed = shell.dataset.sidebar === "collapsed" ? "expanded" : "collapsed";
      shell.dataset.sidebar = collapsed;
      try { localStorage.setItem("portal.sidebar", collapsed); } catch (err) { /* private mode */ }
    }
  });
  if (shell) {
    try { var saved = localStorage.getItem("portal.sidebar"); if (saved) shell.dataset.sidebar = saved; } catch (err) { /* ignore */ }
  }

  /* ======================================================================
     Menus (account, kebab, column chooser)
     ====================================================================== */
  function closeMenus(except) {
    $$("[data-menu-toggle][aria-expanded='true']").forEach(function (btn) {
      if (btn === except) return;
      btn.setAttribute("aria-expanded", "false");
      var menu = doc.getElementById(btn.getAttribute("aria-controls"));
      if (menu) menu.hidden = true;
    });
  }
  doc.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-menu-toggle]");
    if (btn) {
      e.preventDefault();
      e.stopPropagation();
      var menu = doc.getElementById(btn.getAttribute("aria-controls"));
      var open = btn.getAttribute("aria-expanded") !== "true";
      closeMenus(btn);
      btn.setAttribute("aria-expanded", String(open));
      if (menu) {
        menu.hidden = !open;
        if (open) {
          // Fit the menu into the space left below its button; it scrolls inside if longer.
          var spaceBelow = window.innerHeight - btn.getBoundingClientRect().bottom - 16;
          menu.style.maxHeight = Math.max(240, Math.min(560, spaceBelow)) + "px";
          if (spaceBelow < 240) menu.scrollIntoView({ block: "nearest" });
          var first = menu.querySelector("a, button, input");
          if (first) first.focus({ preventScroll: true });
        }
      }
      return;
    }
    if (!e.target.closest(".menu")) closeMenus();
    else if (e.target.closest(".menu-item")) closeMenus();
  });

  /* ======================================================================
     Keyboard shortcuts:  /  search   N  new claim   G D  dashboard   ?  help
     ====================================================================== */
  var gPressed = 0;
  doc.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { closeMenus(); if (shell) shell.dataset.mobileNav = "closed"; }
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
    if (doc.querySelector("dialog.dialog[open]")) return;
    var key = e.key;
    if (key === "/") {
      var search = $("#global-search-input");
      if (search) { e.preventDefault(); search.focus(); search.select(); }
    } else if (key === "?") {
      var help = $("#shortcuts-dialog");
      if (help) { e.preventDefault(); help.showModal(); }
    } else if (key === "n" || key === "N") {
      var openDr = getDrawer(); if (openDr && openDr.open) return;
      var newBtn = $("[data-shortcut='new-claim']");
      if (newBtn) { e.preventDefault(); newBtn.click(); }
    } else if (key === "g" || key === "G") {
      gPressed = Date.now();
    } else if ((key === "d" || key === "D") && Date.now() - gPressed < 1200) {
      gPressed = 0;
      var dash = $("[data-shortcut='dashboard']");
      if (dash) { e.preventDefault(); dash.click(); }
    }
  });

  /* ======================================================================
     Global search dropdown: keyboard navigation of results
     ====================================================================== */
  doc.addEventListener("keydown", function (e) {
    if (e.target.id !== "global-search-input") return;
    var results = $$("#global-search-results .search-result");
    if (!results.length) return;
    var current = results.findIndex(function (r) { return r.getAttribute("aria-selected") === "true"; });
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      var next = e.key === "ArrowDown" ? Math.min(current + 1, results.length - 1) : Math.max(current - 1, 0);
      results.forEach(function (r, i) { r.setAttribute("aria-selected", String(i === next)); });
      e.target.setAttribute("aria-activedescendant", results[next].id);
    } else if (e.key === "Enter" && current >= 0) {
      e.preventDefault();
      results[current].click();
    } else if (e.key === "Escape") {
      $("#global-search-results").replaceChildren();
      e.target.blur();
    }
  });
  doc.addEventListener("click", function (e) {
    var box = $("#global-search-results");
    if (box && !e.target.closest(".global-search")) box.replaceChildren();
  });

  /* ======================================================================
     Relative dates ("2 days ago", exact date on hover)
     ====================================================================== */
  var rtf = window.Intl && Intl.RelativeTimeFormat ? new Intl.RelativeTimeFormat("en", { numeric: "auto" }) : null;
  function relative(date) {
    var diff = (date.getTime() - Date.now()) / 1000;
    var abs = Math.abs(diff);
    var units = [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]];
    if (!rtf) return date.toLocaleString();
    for (var i = 0; i < units.length; i++) {
      if (abs >= units[i][1]) return rtf.format(Math.round(diff / units[i][1]), units[i][0]);
    }
    return "just now";
  }
  function renderRelative(scope) {
    $$("time[data-relative]", scope).forEach(function (node) {
      var date = new Date(node.getAttribute("datetime"));
      if (isNaN(date)) return;
      if (!node.title) node.title = date.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
      node.textContent = relative(date);
    });
  }
  setInterval(function () { renderRelative(doc); }, 60000);

  /* ======================================================================
     KPI counters: animate 0 -> value once (600 ms) when first visible
     ====================================================================== */
  function animateCounters(scope) {
    var nodes = $$("[data-count-to]", scope).filter(function (n) { return !n.dataset.counted; });
    if (!nodes.length) return;
    function run(node) {
      node.dataset.counted = "1";
      var target = parseFloat(node.dataset.countTo);
      var decimals = parseInt(node.dataset.decimals || "0", 10);
      if (isNaN(target) || reduceMotion.matches) return;
      var start = performance.now();
      var fmt = new Intl.NumberFormat("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
      var final = node.textContent;
      (function frame(now) {
        var t = Math.min((now - start) / 600, 1);
        var eased = 1 - Math.pow(1 - t, 3);
        node.textContent = t < 1 ? fmt.format(target * eased) : final;
        if (t < 1) requestAnimationFrame(frame);
      })(start);
    }
    if (!("IntersectionObserver" in window)) return nodes.forEach(run);
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) { if (entry.isIntersecting) { io.unobserve(entry.target); run(entry.target); } });
    });
    nodes.forEach(function (n) { io.observe(n); });
  }

  /* ======================================================================
     Offline banner; writes disabled until the connection returns
     ====================================================================== */
  function syncOnline() {
    var banner = $("#offline-banner");
    var offline = !navigator.onLine;
    doc.body.classList.toggle("is-offline", offline);
    if (banner) banner.hidden = !offline;
    $$("[data-requires-online]").forEach(function (b) { b.toggleAttribute("disabled", offline); });
  }
  window.addEventListener("online", function () { syncOnline(); toast({ type: "success", message: "You're back online." }); });
  window.addEventListener("offline", syncOnline);

  /* ======================================================================
     Idle timeout: warn one minute before the server signs the user out
     ====================================================================== */
  var idleSeconds = parseInt(doc.body.dataset.idleTimeout || "0", 10);
  var lastContact = Date.now();
  var idleDialog = $("#idle-dialog");
  doc.addEventListener("portal:server-contact", function () {
    lastContact = Date.now();
    if (idleDialog && idleDialog.open) closeDialog(idleDialog);
  });
  if (idleSeconds > 0 && idleDialog) {
    setInterval(function () {
      var elapsed = (Date.now() - lastContact) / 1000;
      var left = Math.round(idleSeconds - elapsed);
      if (left <= 0) {
        window.location.href = "/login/?reason=idle&next=" + encodeURIComponent(window.location.pathname + window.location.search);
      } else if (left <= 60) {
        $("#idle-seconds", idleDialog).textContent = String(left);
        if (!idleDialog.open) idleDialog.showModal();
      }
    }, 1000);
    var stay = $("#idle-stay", idleDialog);
    if (stay) stay.addEventListener("click", function () {
      window.api.post("/session/keepalive/", {}, { background: true }).catch(function () { /* sign-in handler covers it */ });
    });
  }
  portal.signedOut = function (redirect) {
    var dialog = $("#signed-out-dialog");
    if (!dialog) { window.location.href = redirect || "/login/"; return; }
    var link = $("#signed-out-link", dialog);
    link.href = redirect || ("/login/?next=" + encodeURIComponent(window.location.pathname));
    if (!dialog.open) dialog.showModal();
  };
  doc.addEventListener("htmx:beforeSwap", function (e) {
    var redirect = e.detail.xhr.getResponseHeader("HX-Redirect");
    if (redirect && redirect.indexOf("/login/") === 0 && e.detail.xhr.status >= 400) {
      e.detail.shouldSwap = false;
      portal.signedOut(redirect);
    }
  });

  /* ======================================================================
     Forms: dirty guard and double-submit protection
     ====================================================================== */
  doc.addEventListener("input", function (e) {
    var form = e.target.closest("form[data-dirty-guard]");
    if (form) form.dataset.dirty = "true";
  });
  doc.addEventListener("submit", function (e) {
    var form = e.target;
    if (form.dataset.dirtyGuard !== undefined) form.dataset.dirty = "false";
    if (form.hasAttribute("data-once") && !form.getAttribute("hx-post") && !form.getAttribute("hx-get")) {
      if (form.dataset.submitted === "true") { e.preventDefault(); return; }
      form.dataset.submitted = "true";
      $$("button[type=submit]", form).forEach(function (b) { b.classList.add("is-loading"); b.setAttribute("aria-disabled", "true"); });
    }
  });
  window.addEventListener("beforeunload", function (e) {
    if ($("form[data-dirty='true']")) { e.preventDefault(); e.returnValue = ""; }
  });

  /* ======================================================================
     Preferences: theme, density (saved per user)
     ====================================================================== */
  function savePref(data) {
    if (!window.api) return;
    window.api.post("/preferences/", data, { background: true }).catch(function () { /* not critical */ });
  }
  portal.savePref = savePref;
  doc.addEventListener("click", function (e) {
    var t = e.target.closest("[data-set-theme]");
    if (t) {
      var theme = t.dataset.setTheme;
      root.dataset.theme = theme === "system"
        ? (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : theme;
      savePref({ theme: theme });
    }
    var d = e.target.closest("[data-set-density]");
    if (d) {
      root.dataset.density = d.dataset.setDensity;
      savePref({ density: d.dataset.setDensity });
      $$("[data-set-density]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === d)); });
    }
    var c = e.target.closest("[data-copy]");
    if (c) {
      var text = c.dataset.copy;
      (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject())
        .then(function () { toast({ type: "success", message: "Copied " + text }); })
        .catch(function () { toast({ type: "warning", message: "Could not copy to the clipboard." }); });
    }
    var p = e.target.closest("[data-print]");
    if (p) window.print();
  });
  if (root.dataset.themePref === "system" && window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function (m) {
      root.dataset.theme = m.matches ? "dark" : "light";
    });
  }

  /* ======================================================================
     Front-end error reporting (-> server logs -> Sentry). No personal data.
     ====================================================================== */
  var reported = 0;
  function report(message, source, line, col, stack) {
    if (reported >= 5 || !navigator.sendBeacon) return;
    reported++;
    var payload = JSON.stringify({ message: String(message).slice(0, 500), source: String(source || "").slice(0, 300),
      line: line || 0, col: col || 0, stack: String(stack || "").slice(0, 2000), page: window.location.pathname });
    var blob = new Blob([payload], { type: "application/json" });
    navigator.sendBeacon("/api/client-errors/?csrf=" + encodeURIComponent(window.api ? window.api.csrfToken() : ""), blob);
  }
  window.addEventListener("error", function (e) { report(e.message, e.filename, e.lineno, e.colno, e.error && e.error.stack); });
  window.addEventListener("unhandledrejection", function (e) {
    var r = e.reason || {};
    if (r.name === "ApiError") return;  // already shown to the user
    report(r.message || String(r), "promise", 0, 0, r.stack);
  });

  /* ======================================================================
     Init (first load and after every htmx swap)
     ====================================================================== */
  function init(scope) {
    renderRelative(scope);
    animateCounters(scope);
    flushMessages(scope);
  }
  doc.addEventListener("htmx:afterSettle", function (e) {
    init(e.detail.elt);
    markActiveNav();
    if (e.detail.boosted) {
      var main = $("#main");
      if (main) main.focus({ preventScroll: true });
      if (shell) shell.dataset.mobileNav = "closed";
    }
  });
  doc.addEventListener("htmx:historyRestore", function () { markActiveNav(); init(doc); });
  init(doc);
  markActiveNav();
  syncOnline();
  portal.readJson = readJson;
  portal.init = init;
})();
