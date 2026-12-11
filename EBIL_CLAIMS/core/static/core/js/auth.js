/* Sign-in, password, two-factor and forgot-password pages.
 * Pages work without this file except the forgot-password flow (JSON API).
 * All text is set with textContent. */
(function () {
  "use strict";
  var doc = document;
  function $(s, c) { return (c || doc).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || doc).querySelectorAll(s)); }

  /* ---- Show / hide password -------------------------------------------- */
  doc.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-toggle-password]");
    if (!btn) return;
    var input = doc.getElementById(btn.dataset.togglePassword);
    if (!input) return;
    var show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.setAttribute("aria-pressed", String(show));
    btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
    var use = $("use", btn);
    if (use) use.setAttribute("href", use.getAttribute("href").replace(/#i-.*$/, show ? "#i-eye-off" : "#i-eye"));
    input.focus();
  });

  /* ---- Caps Lock warning ------------------------------------------------ */
  function capsCheck(e) {
    var input = e.target;
    if (!input.dataset || !input.dataset.capsCheck || !e.getModifierState) return;
    var warn = doc.getElementById(input.dataset.capsCheck);
    if (warn) warn.hidden = !e.getModifierState("CapsLock");
  }
  doc.addEventListener("keydown", capsCheck);
  doc.addEventListener("keyup", capsCheck);

  /* ---- Double-submit protection ---------------------------------------- */
  doc.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.hasAttribute("data-once") || e.defaultPrevented) return;
    if (form.dataset.submitted === "true") { e.preventDefault(); return; }
    form.dataset.submitted = "true";
    $$("button[type=submit]", form).forEach(function (b) { b.classList.add("is-loading"); b.setAttribute("aria-disabled", "true"); });
  });

  /* ---- Copy / print helpers --------------------------------------------- */
  doc.addEventListener("click", function (e) {
    var copy = e.target.closest("[data-copy-text]");
    if (copy) {
      var source = doc.getElementById(copy.dataset.copyText);
      var text = source ? (source.tagName === "UL" ? $$("li", source).map(function (li) { return li.textContent.trim(); }).join("\n") : source.textContent.trim()) : "";
      var label = copy.lastChild;
      var original = label.textContent;
      function done(msg) { label.textContent = " " + msg; setTimeout(function () { label.textContent = original; }, 1500); }
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { done("Copied"); }, function () { done("Press Ctrl+C"); });
      else done("Press Ctrl+C");
    }
    if (e.target.closest("[data-print-page]")) window.print();
  });

  /* ---- Live password checklist + strength meter ------------------------- */
  var COMMON = ["password", "passw0rd", "123456", "qwerty", "letmein", "welcome", "admin", "iloveyou", "monkey", "claims"];
  function score(pw) {
    if (!pw) return 0;
    var classes = [/[a-z]/, /[A-Z]/, /[0-9]/, /[^A-Za-z0-9]/].filter(function (r) { return r.test(pw); }).length;
    var s = 0;
    if (pw.length >= 8) s++;
    if (pw.length >= 12) s++;
    if (classes >= 3) s++;
    if (classes === 4 || pw.length >= 16) s++;
    if (COMMON.some(function (c) { return pw.toLowerCase().indexOf(c) !== -1; }) || /^\d+$/.test(pw)) s = Math.min(s, 1);
    return Math.max(pw.length ? 1 : 0, s);
  }
  var LABELS = ["too short", "weak", "fair", "good", "strong"];
  function initMeter(meter) {
    var form = meter.closest("form");
    var input = doc.getElementById(meter.dataset.passwordMeter);
    var confirm = form ? $("[name=confirm_password]", form) : null;
    if (!input) return;
    var personal = [meter.dataset.username, meter.dataset.firstName].filter(Boolean).map(function (v) { return v.toLowerCase(); });
    function update() {
      var pw = input.value;
      var rules = {
        "length": pw.length >= 8,
        "not-numeric": pw.length > 0 && !/^\d+$/.test(pw),
        "mixed": /[A-Za-z]/.test(pw) && /[^A-Za-z]/.test(pw),
        "not-personal": pw.length > 0 && !personal.some(function (p) { return p.length >= 3 && pw.toLowerCase().indexOf(p) !== -1; }),
        "match": !!confirm && pw.length > 0 && confirm.value === pw,
      };
      Object.keys(rules).forEach(function (k) {
        var li = $('[data-rule="' + k + '"]', meter);
        if (li) li.classList.toggle("ok", rules[k]);
      });
      var s = score(pw);
      $(".strength", meter).dataset.score = String(s);
      $("[data-strength-label]", meter).textContent = LABELS[s];
      if (confirm) confirm.setCustomValidity(confirm.value && confirm.value !== pw ? "The passwords do not match." : "");
    }
    input.addEventListener("input", update);
    if (confirm) confirm.addEventListener("input", update);
    update();
  }
  $$("[data-password-meter]").forEach(initMeter);

  /* ---- Forgot password: Email -> Code -> Done ---------------------------- */
  var box = $("[data-forgot]");
  if (box) initForgot(box);

  function initForgot(root) {
    var forms = { 1: $('[data-step="1"]', root), 2: $('[data-step="2"]', root), 3: $('[data-step="3"]', root) };
    var email = "";
    var timer = null;
    var RESEND_SECONDS = 60;

    function setStep(n) {
      [1, 2, 3].forEach(function (i) {
        forms[i].hidden = i !== n;
        var label = $('[data-step-label="' + i + '"]', root);
        label.classList.toggle("done", i < n);
        if (i === n) label.setAttribute("aria-current", "step"); else label.removeAttribute("aria-current");
      });
      var focus = n === 1 ? $("input", forms[1]) : n === 2 ? $(".otp input", forms[2]) : $("a", forms[3]);
      if (focus) focus.focus();
    }
    function setError(form, message) {
      var el = $("[data-error]", form);
      el.textContent = message || "";
      el.hidden = !message;
    }
    function busy(form, on) {
      var btn = $("button[type=submit]", form);
      btn.classList.toggle("is-loading", on);
      btn.disabled = on;
    }
    function errorMessage(err, fallback) {
      return (err && err.lines && err.lines[0]) || (err && err.message) || fallback;
    }
    function startCountdown() {
      var left = RESEND_SECONDS;
      var resend = $("[data-resend]", forms[2]);
      var text = $("[data-resend-text]", forms[2]);
      var counter = $("[data-countdown]", forms[2]);
      resend.disabled = true;
      text.hidden = false;
      counter.textContent = String(left);
      clearInterval(timer);
      timer = setInterval(function () {
        left -= 1;
        counter.textContent = String(left);
        if (left <= 0) { clearInterval(timer); resend.disabled = false; text.hidden = true; }
      }, 1000);
    }
    function send(form) {
      busy(form, true);
      setError(form, "");
      return window.api.post(root.dataset.sendUrl, { email: email })
        .then(function () { $("[data-email-echo]", root).textContent = email; setStep(2); clearOtp(); startCountdown(); })
        .catch(function (err) { setError(form, errorMessage(err, "We could not send the code. Please try again.")); })
        .then(function () { busy(form, false); });
    }

    forms[1].addEventListener("submit", function (e) {
      e.preventDefault();
      var input = $("input[name=email]", forms[1]);
      email = input.value.trim();
      if (!email || !input.checkValidity()) { setError(forms[1], "Please enter a valid email address."); input.focus(); return; }
      send(forms[1]);
    });

    /* 6-box OTP with paste support and auto-advance */
    var boxes = $$(".otp input", forms[2]);
    function clearOtp() { boxes.forEach(function (b) { b.value = ""; }); }
    function code() { return boxes.map(function (b) { return b.value; }).join(""); }
    function fill(digits, start) {
      digits = digits.replace(/\D/g, "").slice(0, 6 - start);
      digits.split("").forEach(function (d, i) { boxes[start + i].value = d; });
      var next = Math.min(start + digits.length, 5);
      boxes[next].focus();
      if (code().length === 6) forms[2].requestSubmit();
    }
    boxes.forEach(function (input, i) {
      input.addEventListener("input", function () {
        var v = input.value.replace(/\D/g, "");
        if (v.length > 1) { fill(v, i); return; }
        input.value = v;
        if (v && i < 5) boxes[i + 1].focus();
        if (code().length === 6) forms[2].requestSubmit();
      });
      input.addEventListener("keydown", function (e) {
        if (e.key === "Backspace" && !input.value && i > 0) { boxes[i - 1].focus(); boxes[i - 1].value = ""; e.preventDefault(); }
        if (e.key === "ArrowLeft" && i > 0) boxes[i - 1].focus();
        if (e.key === "ArrowRight" && i < 5) boxes[i + 1].focus();
      });
      input.addEventListener("paste", function (e) {
        var text = (e.clipboardData || window.clipboardData).getData("text");
        if (text) { e.preventDefault(); fill(text, i); }
      });
      input.addEventListener("focus", function () { input.select(); });
    });

    forms[2].addEventListener("submit", function (e) {
      e.preventDefault();
      if (forms[2].dataset.sending === "true") return;
      var value = code();
      if (value.length !== 6) { setError(forms[2], "Enter all 6 digits."); return; }
      forms[2].dataset.sending = "true";
      busy(forms[2], true);
      setError(forms[2], "");
      window.api.post(root.dataset.confirmUrl, { email: email, verification_code: value })
        .then(function (data) {
          clearInterval(timer);
          if (data && data.success) $("[data-done-message]", root).textContent = data.success;
          setStep(3);
        })
        .catch(function (err) { setError(forms[2], errorMessage(err, "The code could not be verified. Please try again.")); clearOtp(); boxes[0].focus(); })
        .then(function () { busy(forms[2], false); forms[2].dataset.sending = "false"; });
    });
    $("[data-resend]", forms[2]).addEventListener("click", function () { send(forms[2]); });
    $("[data-back]", forms[2]).addEventListener("click", function () { clearInterval(timer); setStep(1); });
  }
})();
