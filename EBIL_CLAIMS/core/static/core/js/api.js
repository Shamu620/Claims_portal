/* One fetch client. Every JSON request in the app goes through it:
 *  - CSRF header on writes
 *  - 15 s timeout, one retry on network errors for GET
 *  - parses JSON *or* HTML error bodies
 *  - DRF errors -> per-field messages
 *  - a global "You've been signed out" handler on 401/403-with-redirect
 */
(function () {
  "use strict";

  var TIMEOUT_MS = 15000;

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (match) return decodeURIComponent(match[1]);
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : "";
  }

  function humanize(key) {
    var text = String(key).replace(/_/g, " ").trim();
    return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
  }

  var UNPREFIXED = ["error", "detail", "non_field_errors", "success", "message"];

  /* Flatten any error payload into plain-text lines. */
  function flattenErrors(payload, prefix) {
    var lines = [];
    if (payload === null || payload === undefined || payload === "") return lines;
    if (typeof payload !== "object") {
      lines.push(prefix ? prefix + ": " + payload : String(payload));
      return lines;
    }
    if (Array.isArray(payload)) {
      payload.forEach(function (item) { lines.push.apply(lines, flattenErrors(item, prefix)); });
      return lines;
    }
    Object.keys(payload).forEach(function (key) {
      if (key === "redirect") return;
      var value = payload[key];
      var child = UNPREFIXED.indexOf(key) !== -1 || (value && typeof value === "object" && !Array.isArray(value))
        ? prefix : humanize(key);
      lines.push.apply(lines, flattenErrors(value, child));
    });
    return lines;
  }

  /* {"motor_details": {"registration_number": ["x"]}, "branch": ["y"]} -> {registration_number: "x", branch: "y"} */
  function fieldErrors(payload) {
    var out = {};
    (function walk(obj) {
      if (!obj || typeof obj !== "object" || Array.isArray(obj)) return;
      Object.keys(obj).forEach(function (key) {
        var value = obj[key];
        if (value && typeof value === "object" && !Array.isArray(value)) return walk(value);
        if (UNPREFIXED.indexOf(key) !== -1) return;
        out[key] = Array.isArray(value) ? value.join(" ") : String(value);
      });
    })(payload);
    return out;
  }

  function ApiError(status, message, payload) {
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
    this.lines = flattenErrors(payload);
    this.fields = fieldErrors(payload);
    this.message = message || this.lines[0] || "Something went wrong. Please try again.";
  }
  ApiError.prototype = Object.create(Error.prototype);

  function signedOut(redirect) {
    if (window.portal && window.portal.signedOut) window.portal.signedOut(redirect);
    else window.location.href = redirect || "/login/";
  }

  async function parseBody(response) {
    var type = (response.headers.get("Content-Type") || "").toLowerCase();
    if (type.indexOf("application/json") !== -1) {
      try { return await response.json(); } catch (e) { return null; }
    }
    var text = await response.text();
    if (type.indexOf("text/html") !== -1) {
      // An HTML error page (proxy, 500 page): show its heading, never the markup.
      var doc = new DOMParser().parseFromString(text, "text/html");
      var heading = doc.querySelector("h1, h2, title");
      return { error: heading ? heading.textContent.trim() : "Unexpected server response." };
    }
    return text ? { error: text.slice(0, 300) } : null;
  }

  async function request(method, url, options) {
    options = options || {};
    method = method.toUpperCase();
    var headers = Object.assign({ "Accept": "application/json", "X-Requested-With": "fetch" }, options.headers || {});
    var body = options.body;
    if (options.json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.json);
    }
    if (method !== "GET" && method !== "HEAD") {
      headers["X-CSRFToken"] = csrfToken();
      if (!navigator.onLine) throw new ApiError(0, "You are offline. Changes are disabled until the connection returns.");
    }
    // Show the loading bar (ui.js) unless this is a quiet background call.
    var busy = { elt: options.busyElement || null, done: null };
    if (!options.background) document.dispatchEvent(new CustomEvent("portal:request", { detail: busy }));
    try {
      return await send(method, url, options, headers, body);
    } finally {
      if (busy.done) busy.done();
    }
  }

  async function send(method, url, options, headers, body) {
    var attempts = method === "GET" ? 2 : 1;
    var lastError;
    for (var attempt = 1; attempt <= attempts; attempt++) {
      var controller = new AbortController();
      var timer = setTimeout(function () { controller.abort(); }, options.timeout || TIMEOUT_MS);
      try {
        var response = await fetch(url, { method: method, headers: headers, body: body, credentials: "same-origin",
          signal: controller.signal });
        clearTimeout(timer);
        document.dispatchEvent(new CustomEvent("portal:server-contact"));
        if (response.ok) {
          if (options.raw) return response;
          if (response.status === 204) return null;
          return await parseBody(response);
        }
        var payload = await parseBody(response);
        if ((response.status === 401 || response.status === 403) && payload && payload.redirect) {
          signedOut(payload.redirect);
        }
        throw new ApiError(response.status, null, payload || { error: "Request failed (" + response.status + ")." });
      } catch (err) {
        clearTimeout(timer);
        if (err instanceof ApiError) throw err;
        lastError = err.name === "AbortError"
          ? new ApiError(0, "The server took too long to respond. Please try again.")
          : new ApiError(0, "Network error. Check your connection and try again.");
        if (attempt === attempts) throw lastError;
      }
    }
    throw lastError;
  }

  window.api = {
    request: request,
    get: function (url, o) { return request("GET", url, o); },
    post: function (url, json, o) { return request("POST", url, Object.assign({ json: json }, o)); },
    patch: function (url, json, o) { return request("PATCH", url, Object.assign({ json: json }, o)); },
    del: function (url, o) { return request("DELETE", url, o); },
    csrfToken: csrfToken,
    flattenErrors: flattenErrors,
    fieldErrors: fieldErrors,
    ApiError: ApiError,
  };

  /* Safe text rendering helper (never build HTML from data). */
  window.escapeHtml = function (value) {
    if (value === null || value === undefined) return "";
    return String(value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  };
})();
