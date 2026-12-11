/* Claims list + drawer behaviour (one module for every category). */
(function () {
  "use strict";
  var doc = document;
  function $(s, c) { return (c || doc).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || doc).querySelectorAll(s)); }
  function portal() { return window.portal || {}; }

  /* Row click -> open the claim in the drawer (one delegated handler, no per-row attributes).
     Without JS the insured name is a normal link to the claim page. */
  function openClaim(id, tab) {
    var url = "/Home/claim/" + encodeURIComponent(id) + "/" + (tab === "history" ? "history/" : "");
    if (!window.htmx) { window.location.href = url; return; }
    if (portal().openDrawer) portal().openDrawer();
    window.htmx.ajax("GET", url, { target: "#drawer-content", select: "#drawer-content", swap: "outerHTML" });
  }
  portal().openClaim = openClaim;
  var rowMenu = null, rowMenuId = null;
  function closeRowMenu() { if (rowMenu) rowMenu.hidden = true; rowMenuId = null; }
  doc.addEventListener("click", function (e) {
    var kebab = e.target.closest("[data-row-menu]");
    rowMenu = $("#row-menu");
    if (kebab && rowMenu) {
      e.preventDefault();
      var tr = kebab.closest("tr");
      if (rowMenuId === tr.dataset.id && !rowMenu.hidden) { closeRowMenu(); return; }
      rowMenuId = tr.dataset.id;
      var region = $("#table-region").getBoundingClientRect();
      var r = kebab.getBoundingClientRect();
      rowMenu.style.top = (r.bottom - region.top + 4) + "px";
      rowMenu.style.right = (region.right - r.right) + "px";
      $("[data-row-action=tab]", rowMenu).href = "/Home/claim/" + rowMenuId + "/";
      rowMenu.hidden = false;
      return;
    }
    var action = e.target.closest("[data-row-action]");
    if (action && rowMenuId) {
      var id = rowMenuId;
      if (action.dataset.rowAction === "copy") {
        (navigator.clipboard ? navigator.clipboard.writeText(id) : Promise.reject()).then(function () {
          portal().toast({ type: "success", message: "Copied claim ID " + id });
        }).catch(function () { portal().toast({ type: "warning", message: "Could not copy to the clipboard." }); });
      } else if (action.dataset.rowAction === "history") {
        openClaim(id, "history");
      }
      closeRowMenu();
      return;
    }
    if (!e.target.closest("#row-menu")) closeRowMenu();
    if (e.target.closest(".no-row-click")) return;
    var row = e.target.closest("#claims-table tbody tr[data-id]");
    if (!row || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    openClaim(row.dataset.id);
  });

  /* Highlight the open row. */
  function markOpenRow() {
    var content = $("#drawer-content");
    var id = content && content.dataset.claimId;
    $$("#claims-table tbody tr").forEach(function (tr) { tr.classList.toggle("is-open", !!id && tr.dataset.id === id && $("#drawer").open); });
  }
  doc.addEventListener("portal:drawer-closed", markOpenRow);

  /* J / K: next / previous claim without closing the drawer. Ctrl+S saves. */
  doc.addEventListener("keydown", function (e) {
    var drawer = $("#drawer");
    if (!drawer || !drawer.open) return;
    if ((e.ctrlKey || e.metaKey) && (e.key === "s" || e.key === "S")) {
      var form = $("#claim-form, #new-claim-form", drawer);
      if (form) { e.preventDefault(); form.requestSubmit(); }
      return;
    }
    var t = e.target.tagName;
    if (e.ctrlKey || e.metaKey || e.altKey || t === "INPUT" || t === "TEXTAREA" || t === "SELECT") return;
    if (e.key !== "j" && e.key !== "k" && e.key !== "J" && e.key !== "K") return;
    if (portal().drawerDirty && portal().drawerDirty()) return;
    var current = ($("#drawer-content") || {}).dataset || {};
    var rows = $$("#claims-table tbody tr[data-id]");
    var idx = rows.findIndex(function (r) { return r.dataset.id === current.claimId; });
    var next = rows[idx + ((e.key === "j" || e.key === "J") ? 1 : -1)];
    if (next) { e.preventDefault(); openClaim(next.dataset.id); next.scrollIntoView({ block: "nearest" }); }
  });

  /* ---- Edit / new form: change tracking, sub-status sync, inline validation ---- */
  function fieldValue(input) {
    if (input.type === "checkbox") return input.checked ? "on" : "off";
    return (input.value || "").trim();
  }
  function trackChanges(form) {
    if (!form || form.hasAttribute("data-new-claim")) return;
    var changed = 0;
    $$("[data-initial]", form).forEach(function (input) {
      var field = input.closest(".field");
      var initial = input.dataset.initial || "";
      var now = fieldValue(input);
      if (input.dataset.money !== undefined) { initial = initial.replace(/,/g, ""); now = now.replace(/,/g, ""); if (initial && now) { initial = String(parseFloat(initial)); now = String(parseFloat(now)); } }
      var isChanged = now !== initial;
      if (field) field.classList.toggle("is-changed", isChanged);
      if (isChanged) changed++;
    });
    var label = $("#save-label");
    var summary = $("#change-summary");
    var btn = $("#save-btn");
    if (label) label.textContent = changed ? "Save " + changed + " change" + (changed === 1 ? "" : "s") : "Save changes";
    if (summary) summary.textContent = changed ? changed + " field" + (changed === 1 ? "" : "s") + " changed" : "No changes yet";
    if (btn) btn.disabled = changed === 0;
    form.dataset.dirty = changed ? "true" : "false";
  }

  function syncSubStatus(form, keep) {
    var map = portal().readJson ? portal().readJson("sub-status-map") : null;
    var status = $("[name=status]", form);
    var sub = $("[name=sub_status]", form);
    if (!map || !status || !sub) return;
    var allowed = map[status.value] || [];
    var current = sub.value;
    sub.replaceChildren();
    var placeholder = new Option("Select…", "");
    placeholder.disabled = true;
    sub.appendChild(placeholder);
    allowed.forEach(function (v) { sub.appendChild(new Option(v, v)); });
    sub.value = keep && allowed.indexOf(current) !== -1 ? current : "";
    var closure = $("[data-field=closure_date] label", form);
    if (closure) closure.classList.toggle("required-now", status.value === "Closed");
    var reopen = $("[data-show-when-reopening]", form);
    if (reopen) reopen.hidden = !(form.dataset.originalStatus === "Closed" && status.value === "Pending");
  }

  function showError(input, message) {
    var field = input.closest(".field");
    if (!field) return;
    var box = $(".error", field);
    field.classList.toggle("has-error", !!message);
    input.toggleAttribute("aria-invalid", !!message);
    if (box) { box.hidden = !message; var span = $("span", box) || box; span.textContent = message || ""; }
  }

  /* Mirrors the server rules for quick feedback; the server stays the authority. */
  function validateField(input, form) {
    var name = input.name;
    var v = (input.value || "").trim();
    var msg = "";
    if (input.required && !v) msg = "This field is required.";
    else if (input.dataset.money !== undefined && v) {
      var n = parseFloat(v.replace(/,/g, ""));
      if (isNaN(n)) msg = "Enter a number."; else if (n < 0) msg = "The amount cannot be negative.";
    } else if (input.type === "date" && v) {
      var today = new Date().toISOString().slice(0, 10);
      var get = function (n) { var el = $("[name=" + n + "]", form); return el ? el.value : ""; };
      if (v > today) msg = "The date cannot be in the future.";
      else if (name === "date_of_loss" && get("intimation_date") && v > get("intimation_date")) msg = "The date of loss cannot be after the intimation date.";
      else if (name === "closure_date" && get("intimation_date") && v < get("intimation_date")) msg = "The closure date cannot be before the intimation date.";
      else if (name === "date_dv_returned" && get("date_dv_issued") && v < get("date_dv_issued")) msg = "The DV return date cannot be before the DV issue date.";
    } else if (input.dataset.allowedList && v) {
      var list = doc.getElementById(input.dataset.allowedList);
      var ok = list && Array.prototype.some.call(list.options, function (o) { return o.value.toLowerCase() === v.toLowerCase(); });
      if (!ok) msg = "Choose a value from the list.";
    }
    showError(input, msg);
    return !msg;
  }

  function initForm(form) {
    if (!form || form.dataset.ready) return;
    form.dataset.ready = "1";
    syncSubStatus(form, true);
    trackChanges(form);
    form.addEventListener("change", function (e) {
      if (e.target.name === "status") syncSubStatus(form, false);
      trackChanges(form);
    });
    form.addEventListener("input", function () { trackChanges(form); });
    form.addEventListener("focusout", function (e) { if (e.target.name) validateField(e.target, form); });
    form.addEventListener("htmx:beforeRequest", function (e) {
      if (e.detail.elt !== form) return;
      var ok = true, first = null;
      $$("input[name], select[name], textarea[name]", form).forEach(function (input) {
        if (input.type === "hidden" || input.type === "radio") return;
        if (!validateField(input, form)) { ok = false; first = first || input; }
      });
      if (!ok) { e.preventDefault(); first.focus(); }
    });
    var first = $("input:not([type=hidden]):not([type=radio]), select, textarea", form);
    if (form.hasAttribute("data-new-claim") && first) first.focus();
  }

  /* ---- Column chooser (saved per user and list) ---- */
  doc.addEventListener("change", function (e) {
    var chooser = e.target.closest("#column-chooser");
    if (chooser) {
      var cols = $$("input:checked", chooser).map(function (i) { return i.value; });
      var data = { columns: {} };
      data.columns[chooser.dataset.list] = cols;
      window.api.post("/preferences/", data).then(function () {
        if (window.htmx) window.htmx.trigger(doc.body, "claims:refresh");
      }).catch(function (err) { portal().toast({ type: "error", message: err.message }); });
      return;
    }
    /* Page-size select lives outside the filter form */
    if (e.target.getAttribute("form") === "filters") {
      var f = $("#filters");
      if (f) { var hidden = $("input[name=page_size]", f); if (hidden) hidden.value = e.target.value; f.requestSubmit ? f.requestSubmit() : f.submit(); }
    }
    /* Bulk selection */
    if (e.target.id === "select-all") {
      $$("#claims-table tbody input[name=ids]").forEach(function (c) { c.checked = e.target.checked; });
    }
    if (e.target.name === "ids" || e.target.id === "select-all") syncBulk();
    if (e.target.id === "bulk-action") {
      $$("[data-bulk-for]").forEach(function (s) { s.hidden = s.dataset.bulkFor !== e.target.value; });
    }
  });
  function syncBulk() {
    var checked = $$("#claims-table tbody input[name=ids]:checked");
    var bar = $("#bulk-bar");
    if (!bar) return;
    bar.hidden = checked.length === 0;
    $("#bulk-count").textContent = String(checked.length);
    $$("#claims-table tbody tr").forEach(function (tr) {
      var box = $("input[name=ids]", tr);
      tr.classList.toggle("is-selected", !!(box && box.checked));
    });
  }
  doc.addEventListener("claims:clearSelection", function () { $$("input[name=ids]").forEach(function (c) { c.checked = false; }); syncBulk(); });
  doc.addEventListener("click", function (e) {
    if (e.target.id === "bulk-clear") { doc.dispatchEvent(new CustomEvent("claims:clearSelection")); }
  });
  doc.addEventListener("submit", function (e) {
    var form = e.target;
    if (form.id !== "bulk-form") return;
    var action = $("#bulk-action", form).value;
    var picker = $("[data-bulk-for='" + action + "']", form);
    $("#bulk-value", form).value = picker ? picker.value : "";
    if (action === "export") return; // normal submit -> file download
    e.preventDefault();
    var count = $$("input[name=ids]:checked", form).length;
    portal().confirmDialog({ title: "Update " + count + " claim" + (count === 1 ? "" : "s") + "?",
      message: action === "assign" ? "Assign the selected claims to " + picker.value + "." : "Change the sub-status of the selected claims to " + picker.value + ".",
      confirmLabel: "Apply" }).then(function (answer) {
      if (!answer.ok) return;
      window.htmx.ajax("POST", form.action, { source: form, swap: "none" });
    });
  });

  /* ---- Save view (current filters) ---- */
  doc.addEventListener("click", function (e) {
    if (!e.target.closest("[data-save-view]")) return;
    var name = window.prompt("Name this view (it will appear in the sidebar):");
    if (!name) return;
    var body = new URLSearchParams({ name: name, path: window.location.pathname, query: window.location.search.replace(/^\?/, "") });
    window.api.request("POST", "/saved-views/", { body: body, headers: { "Content-Type": "application/x-www-form-urlencoded" } })
      .then(function () { portal().toast({ type: "success", message: 'Saved view "' + name + '" added. It appears in the sidebar after the next page load.' }); })
      .catch(function (err) { portal().toast({ type: "error", message: err.message }); });
  });

  /* ---- Export: small files download now; large ones become a background job ---- */
  doc.addEventListener("click", function (e) {
    var link = e.target.closest("[data-export]");
    if (!link || e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    var qs = link.dataset.exportQuery !== undefined ? link.dataset.exportQuery : window.location.search.replace(/^\?/, "");
    var base = link.dataset.export + "?list=" + encodeURIComponent(link.dataset.exportList) + (qs ? "&" + qs : "");
    window.api.get(base + "&probe=1", { busyElement: link }).then(function (probe) {
      if (!probe.async) { window.location.href = base; return; }
      var body = new URLSearchParams(base.split("?")[1]);
      return window.api.request("POST", link.dataset.export, { body: body, headers: { "Content-Type": "application/x-www-form-urlencoded" } })
        .then(function (job) {
          var note = portal().toast({ type: "info", title: "We're preparing your file…", message: probe.count.toLocaleString() + " rows. You can keep working.", timeout: 0 });
          var tries = 0;
          (function poll() {
            setTimeout(function () {
              window.api.get(job.status_url, { background: true }).then(function (s) {
                if (s.state === "done") {
                  note.dismiss();
                  portal().toast({ type: "success", title: "Your export is ready", message: s.file_name, timeout: 0, actions: [{ label: "Download", href: s.download_url }] });
                } else if (s.state === "failed") {
                  note.dismiss();
                  portal().toast({ type: "error", message: s.error || "The export failed." });
                } else if (++tries < 150) poll();
              }).catch(function () { if (++tries < 150) poll(); });
            }, 2000);
          })();
        });
    }).catch(function (err) { portal().toast({ type: "error", message: err.message }); });
  });

  /* ---- After save: pulse the saved row ---- */
  var lastSaved = null;
  doc.addEventListener("claimSaved", function (e) { lastSaved = e.detail && e.detail.id; });

  function init(scope) {
    $$("form[data-claim-form]", scope).forEach(initForm);
    markOpenRow();
    syncBulk();
    if (lastSaved) {
      var row = $('#claims-table tbody tr[data-id="' + lastSaved + '"]');
      if (row) { row.classList.remove("row-saved"); void row.offsetWidth; row.classList.add("row-saved"); lastSaved = null; }
    }
  }
  doc.addEventListener("htmx:afterSettle", function (e) { init(doc); });
  doc.addEventListener("portal:drawer-open", markOpenRow);
  if (doc.readyState !== "loading") init(doc); else doc.addEventListener("DOMContentLoaded", function () { init(doc); });
})();
