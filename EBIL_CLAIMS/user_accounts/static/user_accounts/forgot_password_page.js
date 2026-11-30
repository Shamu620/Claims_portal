let emailInput = null;

const RESEND_COOLDOWN_SECONDS = 30;
const NETWORK_ERROR_MSG = "Could not reach the server. Check your connection and try again.";
const GENERIC_ERROR_MSG = "Something went wrong. Please try again in a moment.";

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

// Returns the `error` (or `success`) message from a JSON response, or null.
// Never returns raw response text (it may be an HTML error page).
function getServerMessage(xhr, key) {
  let data = xhr && xhr.responseJSON;
  if (data === undefined && xhr && xhr.responseText) {
    try {
      data = JSON.parse(xhr.responseText);
    } catch (e) {
      data = null;
    }
  }
  if (data && typeof data === "object" && typeof data[key] === "string" && data[key].trim()) {
    return data[key].trim();
  }
  return null;
}

function setMessage(selector, text) {
  $(selector).text(text || "");
}

function showCard(id) {
  ["#card-email", "#card-code", "#card-success", "#card-failure"].forEach(function (card) {
    $(card).prop("hidden", card !== id);
  });
}

// ---------- Resend cooldown ----------
const resendLink = $("#link-resend");
const resendLabel = resendLink.text();
let resendTimer = null;

function startResendCooldown() {
  let remaining = RESEND_COOLDOWN_SECONDS;
  clearInterval(resendTimer);
  resendLink.attr("aria-disabled", "true").addClass("is-disabled");
  resendLink.text(`${resendLabel} (${remaining}s)`);

  resendTimer = setInterval(function () {
    remaining -= 1;
    if (remaining <= 0) {
      clearInterval(resendTimer);
      resendTimer = null;
      resendLink.removeAttr("aria-disabled").removeClass("is-disabled").text(resendLabel);
    } else {
      resendLink.text(`${resendLabel} (${remaining}s)`);
    }
  }, 1000);
}

// ---------- Send code ----------
function sendCode(email, callbacks) {
  $.ajax({
    url: "/recover-password/",
    method: "POST",
    headers: { "X-CSRFToken": getCookie("csrftoken") },
    data: JSON.stringify({ email: email }),
    contentType: "application/json",
    beforeSend: function () {
      $("#loading-dialog")[0].showModal();
    },
    success: function (data) {
      startResendCooldown();
      callbacks.success(data && typeof data.success === "string" ? data.success : null);
    },
    error: function (xhr) {
      let message;
      if (xhr.status === 0) {
        message = NETWORK_ERROR_MSG;
      } else if (xhr.status === 429) {
        message =
          getServerMessage(xhr, "error") ||
          "Too many requests. Please wait a few minutes before requesting another code.";
      } else if (xhr.status === 400) {
        message = getServerMessage(xhr, "error") || "Please enter a valid email address.";
      } else {
        message = getServerMessage(xhr, "error") || GENERIC_ERROR_MSG;
      }
      callbacks.error(message);
    },
    complete: function () {
      $("#loading-dialog")[0].close();
    },
  });
}

$("#form-email").on("submit", function (e) {
  e.preventDefault();
  const email = $("#input-email").val().trim();
  if (!email) return;
  setMessage("#email-message", "");

  sendCode(email, {
    success: function () {
      emailInput = email;
      $("#display-email").text(emailInput);
      $("#verification-code").val("");
      setMessage("#code-message", "");
      showCard("#card-code");
      $("#verification-code").trigger("focus");
    },
    error: function (message) {
      // The email field is left as typed so the user can retry
      Swal.fire({ title: "Oops...!", icon: "error", text: message });
    },
  });
});

resendLink.on("click", function (e) {
  e.preventDefault();
  if (resendLink.attr("aria-disabled") === "true" || !emailInput) return;
  setMessage("#code-message", "");

  sendCode(emailInput, {
    success: function (serverMessage) {
      Swal.fire({
        title: "Code sent",
        icon: "success",
        text: serverMessage || "A new verification code has been sent if the account exists.",
      });
    },
    error: function (message) {
      setMessage("#code-message", message);
    },
  });
});

// ---------- Confirm code ----------
$("#form-code").on("submit", function (e) {
  e.preventDefault();

  const verificationCode = String($("#verification-code").val()).trim();
  if (!verificationCode) {
    setMessage("#code-message", "Please enter the verification code from your email.");
    return;
  }
  if (!emailInput) {
    showCard("#card-email");
    return;
  }
  setMessage("#code-message", "");
  const verifyBtn = $("#btn-verify-code");

  $.ajax({
    url: "/api/confirm-otp/",
    method: "POST",
    headers: { "X-CSRFToken": getCookie("csrftoken") },
    data: JSON.stringify({
      verification_code: verificationCode,
      email: emailInput,
    }),
    contentType: "application/json",
    beforeSend: function () {
      verifyBtn.prop("disabled", true);
      $("#loading-dialog")[0].showModal();
    },
    error: function (xhr) {
      if (xhr.status === 400) {
        // Invalid or expired code
        showCard("#card-failure");
      } else if (xhr.status === 429) {
        setMessage(
          "#code-message",
          getServerMessage(xhr, "error") ||
            "Too many attempts. Please wait a few minutes and request a new code."
        );
      } else if (xhr.status === 0) {
        setMessage("#code-message", NETWORK_ERROR_MSG);
      } else {
        setMessage("#code-message", getServerMessage(xhr, "error") || GENERIC_ERROR_MSG);
      }
    },
    success: function () {
      emailInput = null;
      showCard("#card-success");
    },
    complete: function () {
      verifyBtn.prop("disabled", false);
      $("#loading-dialog")[0].close();
    },
  });
});

// "Try Again" goes back to the code step with the same email instead of reloading
$("#btn-try-again").on("click", function (e) {
  if (!emailInput) return; // no email kept: follow the link and start over
  e.preventDefault();
  $("#verification-code").val("");
  setMessage("#code-message", "");
  showCard("#card-code");
  $("#verification-code").trigger("focus");
});
