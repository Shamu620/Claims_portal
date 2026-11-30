const temporaryPassword = $("#old-password");
            const newPassword = $("#new-password");
            const confirmNewPassword = $("#confirm-password");
            const charNumber = $("#char_number");
            const notEntirelyNumbers = $("#not-numbers");
            const notCommonPwd = $("#not-common");
            const differTemporaryPwd = $("#differ-temporary-pwd");
            const newMatchConfirm = $("#new-confirm-match");
            const inputWrap = $(".input-wrap");
            const changePwdForm = $("#change-password-form");

            // A small sample of very common passwords (the server runs the full check)
            const COMMON_PASSWORDS = [
                "password", "password1", "password12", "password123", "passw0rd", "p@ssw0rd",
                "12345678", "123456789", "1234567890", "87654321", "11111111", "00000000",
                "qwerty", "qwerty123", "qwertyuiop", "1q2w3e4r", "1qaz2wsx", "asdfghjkl",
                "abc12345", "abcd1234", "iloveyou", "letmein", "letmein1", "welcome",
                "welcome1", "welcome123", "admin", "admin123", "administrator", "changeme",
                "football", "baseball", "sunshine", "princess", "trustno1", "monkey123",
                "123123123", "superman", "computer", "internet",
            ];

            function checkRules() {
                const temporary = temporaryPassword.val();
                const pwd = newPassword.val();
                const confirm = confirmNewPassword.val();

                const rules = {
                    length: pwd.length >= 8,
                    notNumeric: pwd.length > 0 && !/^\d+$/.test(pwd),
                    notCommon: pwd.length > 0 && !COMMON_PASSWORDS.includes(pwd.toLowerCase()),
                    differs: pwd.length > 0 && temporary.length > 0 && pwd !== temporary,
                    matches: pwd.length > 0 && confirm.length > 0 && pwd === confirm,
                };

                charNumber.toggleClass("green", rules.length);
                notEntirelyNumbers.toggleClass("green", rules.notNumeric);
                notCommonPwd.toggleClass("green", rules.notCommon);
                differTemporaryPwd.toggleClass("green", rules.differs);
                newMatchConfirm.toggleClass("green", rules.matches);

                return Object.values(rules).every(Boolean);
            }

            // `input` covers typing, paste and autofill; `change` is a fallback
            temporaryPassword.add(newPassword).add(confirmNewPassword).on("input change", checkRules);
            checkRules();

            inputWrap.on("click", "button", function () {
                const btn = $(this);
                const closestInput = btn.siblings("input");
                const label = btn.attr("aria-label") || "";
                if (closestInput.attr("type") === "password") {
                    closestInput.attr("type", "text");
                    btn.html("🙈");
                    btn.attr("aria-label", label.replace(/^Show/, "Hide"));
                } else {
                    closestInput.attr("type", "password");
                    btn.html(`
                        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#52607F" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>
                    `);
                    btn.attr("aria-label", label.replace(/^Hide/, "Show"));
                }
            });

            $(".rules-error-toast").fadeOut();

            changePwdForm.on("submit", function (event) {
                event.preventDefault();

                if (!checkRules()) {
                    $(".rules-error-toast").fadeIn();
                    setTimeout(function () {
                        $(".rules-error-toast").fadeOut();
                    }, 2500);
                } else {
                    // Hide error toast and submit natively without causing an infinite loop
                    $(".rules-error-toast").fadeOut();
                    changePwdForm.find(".btn-submit").prop("disabled", true);
                    changePwdForm[0].submit();
                }
            });

            // Re-enable the submit button if the page is restored from the back/forward cache
            window.addEventListener("pageshow", function (event) {
                if (event.persisted) {
                    changePwdForm.find(".btn-submit").prop("disabled", false);
                }
            });
