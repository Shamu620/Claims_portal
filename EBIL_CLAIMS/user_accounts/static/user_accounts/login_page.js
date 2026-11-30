const form = document.querySelector("form");
      const signInBtn = document.querySelector(".sign-in-btn");
      const viewPasswordBtn = document.querySelector("#view-password-btn");
      const passwordInput = document.querySelector("#password");

      // Remember the button's original look so it can be restored
      const signInBtnHtml = signInBtn ? signInBtn.innerHTML : "";
      const signInBtnFontSize = signInBtn ? signInBtn.style.fontSize : "";

      function resetSignInButton() {
        if (!signInBtn) return;
        signInBtn.innerHTML = signInBtnHtml;
        signInBtn.style.fontSize = signInBtnFontSize;
        signInBtn.disabled = false;
      }

      if (form && signInBtn) {
        form.addEventListener("submit", function () {
          signInBtn.style.fontSize = "0.875rem";
          signInBtn.textContent = "Hold on a second... ↻";
          // Optional: disable the button to prevent double-submitting
          signInBtn.disabled = true;
        });
      }

      // When the page is restored from the back/forward cache (e.g. the user
      // presses Back after signing in), the button would otherwise stay disabled.
      window.addEventListener("pageshow", function (event) {
        if (event.persisted) {
          resetSignInButton();
        }
      });

      setTimeout(function () {
        const errorAlert = document.getElementById("error-alert");
        if (errorAlert) {
          errorAlert.style.transition = "opacity 0.5s ease";
          errorAlert.style.opacity = "0";
          setTimeout(() => errorAlert.remove(), 500);
        }
      }, 3000); // 3000 milliseconds = 3 seconds

      if (viewPasswordBtn && passwordInput) {
        viewPasswordBtn.addEventListener("click", function () {
          if (passwordInput.type === "password") {
            passwordInput.type = "text";
            viewPasswordBtn.textContent = "🙈";
            viewPasswordBtn.setAttribute("aria-label", "Hide password");
          } else {
            passwordInput.type = "password";
            viewPasswordBtn.textContent = "👁️";
            viewPasswordBtn.setAttribute("aria-label", "Show password");
          }
        });
      }
