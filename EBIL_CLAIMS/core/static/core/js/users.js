/* User management + admin tools: row click opens the drawer; small form toggles. */
(function () {
  "use strict";
  var doc = document;

  function openUser(id) {
    var url = "/user-management/" + encodeURIComponent(id) + "/";
    if (!window.htmx) { window.location.href = url; return; }
    if (window.portal && window.portal.openDrawer) window.portal.openDrawer();
    window.htmx.ajax("GET", url, { target: "#drawer-content", select: "#drawer-content", swap: "outerHTML" });
  }

  doc.addEventListener("click", function (e) {
    var row = e.target.closest("#users-table tbody tr[data-user-id]");
    if (!row || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    openUser(row.dataset.userId);
  });

  /* Checkbox that shows/hides another element (e.g. "generate password"). */
  function syncToggle(box) {
    var target = doc.getElementById(box.dataset.toggleHidden);
    if (target) target.hidden = box.checked;
  }
  doc.addEventListener("change", function (e) {
    if (e.target.matches("[data-toggle-hidden]")) syncToggle(e.target);
  });

  /* Reference-list rename: swap the name for an inline input. */
  doc.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-rename]");
    if (!btn) return;
    var row = btn.closest("tr");
    var form = row && row.querySelector("form[data-rename-form]");
    if (!form) return;
    form.hidden = !form.hidden;
    var label = row.querySelector("[data-name-label]");
    if (label) label.hidden = !form.hidden;
    if (!form.hidden) { var input = form.querySelector("input[name=name]"); input.focus(); input.select(); }
  });

  /* Import upload: show the chosen file name and block oversized files early. */
  doc.addEventListener("change", function (e) {
    if (e.target.id !== "import-file") return;
    var file = e.target.files && e.target.files[0];
    var label = doc.getElementById("import-file-name");
    if (label) label.textContent = file ? file.name : "No file chosen";
    if (file && file.size > 5 * 1024 * 1024 && window.portal) {
      window.portal.toast({ type: "error", message: "The file is larger than 5 MB. Split it into smaller files." });
      e.target.value = "";
    }
  });

  function init() { doc.querySelectorAll("[data-toggle-hidden]").forEach(syncToggle); }
  doc.addEventListener("htmx:afterSettle", init);
  if (doc.readyState !== "loading") init(); else doc.addEventListener("DOMContentLoaded", init);
})();
