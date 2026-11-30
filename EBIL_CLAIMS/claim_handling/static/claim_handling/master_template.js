function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== "") {
    const cookies = document.cookie.split(";");
    for (let i = 0; i < cookies.length; i++) {
      const cookie = cookies[i].trim();
      if (cookie.substring(0, name.length + 1) === name + "=") {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}

// ---------------------------------------------------------------------------
// Shared helpers (master_template.js loads, deferred, before every page script
// on pages that extend master_template.html). Exposed on `window` so page
// scripts can use them without redeclaring.
// ---------------------------------------------------------------------------
(function () {
  // Escape a value so it can be safely inserted as HTML (e.g. DataTables render).
  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  // "registration_number" -> "Registration number"
  function humanizeFieldName(key) {
    const text = String(key).replace(/_/g, " ").trim();
    return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
  }

  const UNPREFIXED_KEYS = ["error", "detail", "non_field_errors", "success", "message"];

  // Flatten any backend error shape into a list of plain-text lines:
  //   {"error": "msg"}                                  -> ["msg"]
  //   {"field": ["msg"], "non_field_errors": ["msg"]}  -> ["Field: msg", "msg"]
  //   {"motor_details": {"registration_number": [...]}} -> ["Registration number: ..."]
  function flattenApiErrors(payload, prefix) {
    const lines = [];
    if (payload === null || payload === undefined || payload === "") return lines;

    if (typeof payload === "string" || typeof payload === "number" || typeof payload === "boolean") {
      lines.push(prefix ? prefix + ": " + payload : String(payload));
      return lines;
    }

    if (Array.isArray(payload)) {
      payload.forEach(function (item) {
        lines.push.apply(lines, flattenApiErrors(item, prefix));
      });
      return lines;
    }

    if (typeof payload === "object") {
      Object.keys(payload).forEach(function (key) {
        const value = payload[key];
        let childPrefix;
        if (UNPREFIXED_KEYS.indexOf(key) !== -1) {
          childPrefix = prefix;
        } else if (value && typeof value === "object" && !Array.isArray(value)) {
          // Nested serializer (e.g. motor_details): use the inner field names.
          childPrefix = prefix;
        } else {
          childPrefix = humanizeFieldName(key);
        }
        lines.push.apply(lines, flattenApiErrors(value, childPrefix));
      });
    }
    return lines;
  }

  // Read a fetch() Response that failed and return plain-text error lines.
  // Never assumes the body is JSON (proxy / server errors can be HTML).
  async function readErrorLines(response, fallbackMessage) {
    const fallback = fallbackMessage || "Something went wrong. Please try again.";
    try {
      const contentType = (response.headers && response.headers.get("Content-Type")) || "";
      if (contentType.indexOf("application/json") !== -1) {
        const body = await response.json();
        const lines = flattenApiErrors(body);
        if (lines.length) return lines;
      }
    } catch (e) {
      // Ignore parse errors and use the fallback below.
    }
    return [fallback];
  }

  // Same as readErrorLines but for jQuery's jqXHR (uses responseJSON / parses safely).
  function xhrErrorLines(xhr, fallbackMessage) {
    const fallback = fallbackMessage || "Something went wrong. Please try again.";
    if (!xhr) return [fallback];
    let body = xhr.responseJSON;
    if (body === undefined) {
      try {
        const contentType = (xhr.getResponseHeader && xhr.getResponseHeader("Content-Type")) || "";
        if (contentType.indexOf("application/json") !== -1 && typeof xhr.responseText === "string") {
          body = JSON.parse(xhr.responseText);
        }
      } catch (e) {
        body = undefined;
      }
    }
    const lines = body !== undefined ? flattenApiErrors(body) : [];
    return lines.length ? lines : [fallback];
  }

  window.escapeHtml = escapeHtml;
  window.flattenApiErrors = function (payload) { return flattenApiErrors(payload); };
  window.readErrorLines = readErrorLines;
  window.xhrErrorLines = xhrErrorLines;
})();

// Only block a click that would reload the exact page you're already on.
// Reports&Analysis is active on all three report pages, so it must stay
// clickable to jump back to Underwriter Performance from Claims Data/Trends.
document.querySelectorAll('#main-nav-bar a').forEach((navLink) => {
  navLink.addEventListener('click', (e) => {
    const rawHref = navLink.getAttribute('href');
    if (!rawHref || rawHref === '#') return;

    const target = new URL(navLink.href, window.location.origin);
    if (target.pathname === window.location.pathname) {
      e.preventDefault();
    }
  });
});

// ---- Avatar popup: open on click, close on mouseleave / outside click / Escape ----
const avatar = $('#user-avatar');
const avatarPopup = $('#avatar-popup');
let hideTimeout;

function closeAvatarPopup() {
  clearTimeout(hideTimeout);
  if (avatarPopup.is(':visible')) {
    avatarPopup.fadeOut(150);
  }
}

avatar.on('click', function (e) {
  e.stopPropagation(); // don't let the outside-click handler close it immediately
  clearTimeout(hideTimeout);
  avatarPopup.fadeIn(150);
});

avatarPopup.on('mouseleave', function () {
  hideTimeout = setTimeout(function () {
    avatarPopup.fadeOut(150);
  }, 200); // small delay to let user move cursor back into the popup
});

avatarPopup.on('mouseenter', function () {
  clearTimeout(hideTimeout);
});

$.ajax({
  url: '/api/get-user-name-initials/',
  method: 'POST',
  headers: {
    "X-CSRFToken": getCookie('csrftoken')
  },
  success: function (response) {
    $('#user-name-initials').text(response.name_initials);
    $('#user-role').text(response.role);
  },
  error: function (xhr) {
    // Keep the "-" placeholders; don't dump the response body.
    console.warn("Could not load user initials (HTTP " + xhr.status + ").");
  }
});

// ---- Settings panel (toggle, out of flow, no layout shift) ----
const settingsLink = document.getElementById('settings');
let settingsPanel = null;

function openSettingsPanel() {
  settingsPanel = document.createElement('div');
  settingsPanel.className = 'settings-panel';
  settingsPanel.id = 'settings-panel';

  const changePwdBtn = document.createElement('button');
  changePwdBtn.className = 'settings-panel-btn';
  changePwdBtn.textContent = 'Change Password';
  changePwdBtn.id = 'change-pwd-btn';
  settingsPanel.append(changePwdBtn);

  settingsLink.after(settingsPanel);
  settingsLink.setAttribute('aria-expanded', 'true');

  // listen to the change-password button
  changePwdBtn.addEventListener('click', function () {
    window.location.href = '/change-password/';
  });
}

function closeSettingsPanel() {
  if (!settingsPanel) return;
  settingsPanel.remove();
  settingsPanel = null;
  settingsLink.setAttribute('aria-expanded', 'false');
}

if (settingsLink) {
  settingsLink.addEventListener('click', function (e) {
    e.preventDefault(); // stop href="#" from changing the URL
    e.stopPropagation(); // don't let the outside-click handler close it immediately
    if (settingsPanel) {
      closeSettingsPanel();
    } else {
      openSettingsPanel();
    }
  });
}

// Click outside closes the settings panel and the avatar popup
document.addEventListener('click', function (e) {
  if (settingsPanel && !settingsPanel.contains(e.target)) {
    closeSettingsPanel();
  }
  if (avatarPopup.length && !avatarPopup[0].contains(e.target) &&
      !(avatar.length && avatar[0].contains(e.target))) {
    closeAvatarPopup();
  }
});

// Escape closes the settings panel and the avatar popup
document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape') {
    closeSettingsPanel();
    closeAvatarPopup();
  }
});

// ---- Category navigation (left panel) ----
// Bound once here for every page that extends master_template.html.
document.querySelectorAll(".left [data-url]").forEach(function (card) {
  card.addEventListener("click", function () {
    if (card.classList.contains("active-category")) {
      return; // already on this page
    }
    window.location.href = card.dataset.url;
  });
});
