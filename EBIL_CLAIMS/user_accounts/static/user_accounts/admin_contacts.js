const btn = document.getElementById("copy-btn");
      const email = document.getElementById("admin-email").textContent.trim();

      function done() {
        btn.textContent = "Copied!";
        btn.classList.add("copied");
        setTimeout(function () {
          btn.textContent = "Copy";
          btn.classList.remove("copied");
        }, 700);
      }

      // Copying failed (permission denied, insecure context, old browser):
      // select the address so the user can copy it manually.
      function failed() {
        const emailEl = document.getElementById("admin-email");
        const range = document.createRange();
        range.selectNodeContents(emailEl);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);

        btn.textContent = "Press Ctrl+C";
        setTimeout(function () {
          btn.textContent = "Copy";
        }, 2500);
      }

      function legacyCopy() {
        const t = document.createElement("textarea");
        t.value = email;
        t.setAttribute("readonly", "");
        t.style.position = "fixed";
        t.style.opacity = "0";
        document.body.appendChild(t);
        t.select();
        let ok = false;
        try {
          ok = document.execCommand("copy");
        } catch (e) {
          ok = false;
        }
        document.body.removeChild(t);
        if (ok) {
          done();
        } else {
          failed();
        }
      }

      btn.addEventListener("click", function () {
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(email).then(done).catch(legacyCopy); //.then(done) means “once the copy has finished, run done()” (the Copied! message).
        } else {
          legacyCopy();
        }
      });
