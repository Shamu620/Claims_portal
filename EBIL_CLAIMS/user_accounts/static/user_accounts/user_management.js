const usersTable = $("#users-table");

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

      // ---------- Safe rendering helpers ----------

      function escapeHtml(value) {
        return String(value).replace(/[&<>"'`]/g, function (c) {
          return {
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;",
            "`": "&#96;",
          }[c];
        });
      }

      // DataTables column renderer: shows "-" for empty values and HTML-escapes
      // everything that ends up in the DOM (DataTables writes cells with innerHTML).
      function safeTextRender(data, type) {
        const value = data === null || data === undefined || data === "" ? "-" : data;
        if (type === "display") {
          return escapeHtml(value);
        }
        return value; // raw value for sort / filter / type detection
      }

      // ---------- Error helpers ----------

      const FIELD_LABELS = {
        pf: "PF",
        email: "Email",
        first_name: "First name",
        last_name: "Last name",
        password: "Password",
        role: "Role",
        username: "Username",
      };

      // Keys whose messages are shown without a "Field:" prefix, or which only
      // wrap other field errors (e.g. more_user_details: {pf: [...]})
      const UNPREFIXED_KEYS = ["non_field_errors", "detail", "error", "message", "more_user_details"];

      function humanizeKey(key) {
        if (FIELD_LABELS[key]) return FIELD_LABELS[key];
        const text = String(key).replace(/_/g, " ");
        return text.charAt(0).toUpperCase() + text.slice(1);
      }

      // Flattens {"error": "..."} and DRF validation shapes (including nested
      // objects) into a list of plain-text lines.
      function flattenErrors(data, prefix) {
        const lines = [];
        if (data === null || data === undefined) return lines;

        if (Array.isArray(data)) {
          data.forEach(function (item) {
            lines.push.apply(lines, flattenErrors(item, prefix));
          });
        } else if (typeof data === "object") {
          Object.keys(data).forEach(function (key) {
            const childPrefix = UNPREFIXED_KEYS.includes(key) ? prefix : humanizeKey(key);
            lines.push.apply(lines, flattenErrors(data[key], childPrefix));
          });
        } else {
          const text = String(data).trim();
          if (text) lines.push(prefix ? `${prefix}: ${text}` : text);
        }
        return lines;
      }

      function getXhrErrorLines(xhr, fallback) {
        if (!xhr || xhr.status === 0) {
          return ["Could not reach the server. Check your connection and try again."];
        }
        let data = xhr.responseJSON;
        if (data === undefined) {
          try {
            data = JSON.parse(xhr.responseText);
          } catch (e) {
            data = null; // HTML error page or empty body
          }
        }
        const lines = data && typeof data === "object" ? flattenErrors(data) : [];
        return lines.length ? lines : [fallback];
      }

      function showErrorAlert(title, lines) {
        Swal.fire({
          title: title,
          icon: "error",
          text: lines.join("\n"),
          didOpen: function () {
            const container = Swal.getHtmlContainer();
            if (container) container.style.whiteSpace = "pre-line";
          },
        });
      }

      // ---------- Table ----------

      let resizeTimeout;
      $(window).on("resize", function () {
        clearTimeout(resizeTimeout);
        resizeTimeout = setTimeout(function () {
          if ($.fn.DataTable.isDataTable(usersTable)) {
            usersTable.DataTable().columns.adjust().draw(false);
          }
        }, 150);
      });

      async function initUsersTable() {
        try {
          const response = await fetch("/api/fetch-all-users/");

          if (!response.ok) {
            throw new Error(`Failed to fetch users (status ${response.status}).`);
          }

          let res;
          try {
            res = await response.json();
          } catch (e) {
            throw new Error("The server returned an unexpected response.");
          }

          const data = res.data || [];
          const count_info = res.count_info || {};

          $("#count-total-users").text(count_info.total_users ?? "-");
          $("#count-admins").text(count_info.admins_count ?? "-");
          $("#count-subadmins").text(count_info.sub_admins_count ?? "-");

          if ($.fn.DataTable.isDataTable(usersTable)) {
            $("#users-table").DataTable().destroy();
            $("#users-table").empty();
          }

          const table = usersTable.DataTable({
            serverSide: false,
            processing: true,
            layout: {
              topStart: "pageLength",
              topEnd: null,
              bottomStart: "info",
              bottomEnd: "paging",
            },
            scrollY: "46dvh",
            autoWidth: false,
            paging: true,
            pageLength: 20,
            lengthMenu: [20, 20, 50, 100],
            data: data,
            columns: [
              { data: "user_id", title: "User Id", render: safeTextRender },
              { data: "name", title: "Name", render: safeTextRender },
              { data: "pf", title: "PF", render: safeTextRender },
              { data: "username", title: "Username", render: safeTextRender },
              { data: "email", title: "Email", render: safeTextRender },
              { data: "role", title: "Role", render: safeTextRender },
              { data: "date_joined", title: "Date Joined", render: safeTextRender },
              { data: "last_login", title: "Last Login", render: safeTextRender },
              {
                data: null,
                title: "Action",
                orderable: false,
                searchable: false,
                // Static markup only: the row's ids are read from the DataTables
                // row data when the button is clicked.
                render: function () {
                  return '<button type="button" class="btn-edit">Remove</button>';
                },
              },
            ],
            columnDefs: [
              { width: "5%", targets: 0 }, //User Id
              { width: "10%", targets: 1 }, //Name
              { width: "5%", targets: 2 }, //PF
              { width: "5%", targets: 3 }, //Username
              { width: "15%", targets: 4 }, //Email
              { width: "5%", targets: 5 }, //Role
              { width: "7%", targets: 6 }, //Date Joined
              { width: "10%", targets: 7 }, //Last Login
              { width: "7%", targets: 8 }, //Action
            ],
          });

          // Re-apply the current search box / role filter after a reload
          const searchTerm = $("#search-users").val();
          if (searchTerm) table.search(searchTerm);
          const selectedRole = $("#role-filter").val();
          if (selectedRole) table.column(5).search("^" + selectedRole + "$", true, false);

          requestAnimationFrame(() => {
            table.columns.adjust().draw();
          });
          return table;
        } catch (err) {
          Swal.fire({
            title: "Oops...!",
            icon: "error",
            text: `Error fetching users: ${err.message}`,
          });
        }
      }

      // ---------- Add user ----------

      function confirmUserSubmission(nameOfUser, role, userDataPayload, username) {
        $("#confirm-add-dialog")[0].showModal();
        $("#confirm-name").text(nameOfUser);
        $("#confirm-role").text(role);

        $("#confirm-add-user")
          .off("click")
          .on("click", function () {
            const confirmBtn = $(this);
            confirmBtn.prop("disabled", true);

            $.ajax({
              url: "/api/create-user/",
              method: "POST",
              headers: {
                "X-CSRFToken": getCookie("csrftoken"),
              },
              data: JSON.stringify(userDataPayload),
              contentType: "application/json",
              beforeSend: function () {
                $("#loading-dialog")[0].showModal();
              },
              success: function () {
                Swal.fire({
                  title: "Success!",
                  icon: "success",
                  text: `Successfully added ${nameOfUser} as ${username}!`,
                });

                // Only clear the form once the user was actually created
                $("#add-user-form")[0].reset();
                $("#add_user_dialog")[0].close();

                initUsersTable();
              },
              error: function (xhr) {
                // Keep the add-user form (and its dialog) as-is so the admin can fix and retry
                showErrorAlert(
                  "Oops...!",
                  [`Failed to add ${nameOfUser}.`].concat(
                    getXhrErrorLines(xhr, "Something went wrong on the server. Please try again.")
                  )
                );
              },
              complete: function () {
                confirmBtn.prop("disabled", false);
                $("#confirm-add-dialog")[0].close();
                $("#loading-dialog")[0].close();
              },
            });
          });
      }

      const confirmAddDialog = $("#confirm-add-dialog")[0]; //cache this element to avoid DOM search every time the button is clicked
      const addUserDialog = $("#add_user_dialog")[0]; //cache this element to avoid DOM search every time the button is clicked

      $("#cancel-add-user, #dlg-cancel-btn, #dlg-x-close-btn, #cancel-x-add-user")
        .off("click")
        .on("click", function () {
          if (confirmAddDialog.open) {
            confirmAddDialog.close();
            $("#add-user-form")[0].reset();
          }
          if (addUserDialog.open) {
            addUserDialog.close();
            $("#add-user-form")[0].reset();
          }
        });

      function addUser() {
        const inputElements = [
          $("#anu-first-name"),
          $("#anu-last-name"),
          $("#anu-email-address"),
          $("#anu-password"),
          $("#anu-role"),
          $("#anu-pf"),
        ];

        $("#add-user-form").on("submit", function (e) {
          e.preventDefault();

          const form = $("#add-user-form")[0];

          if (!form.checkValidity()) {
            form.reportValidity();
            return;
          }
          const firstName = $("#anu-first-name").val().trim();
          const lastName = $("#anu-last-name").val().trim();

          const userDataPayload = {
            more_user_details: {},
          };
          const nameOfUser = `${firstName} ${lastName}`;
          const role = $("#anu-role").val();
          const username = firstName.charAt(0) + lastName.charAt(0) + $("#anu-pf").val();

          inputElements.forEach((input) => {
            if (input.attr("name")) {
              userDataPayload.more_user_details[input.attr("data-correct-db-name")] = input.val();
            } else {
              userDataPayload[input.attr("data-correct-db-name")] = input.val();
            }
          });

          confirmUserSubmission(nameOfUser, role, userDataPayload, username);
        });
      }

      $(document).ready(function () {
        initUsersTable();
        addUser();

        let searchTimeout;
        $("#search-users").on("input", function () {
          const searchTerm = $(this).val();
          clearTimeout(searchTimeout);
          searchTimeout = setTimeout(function () {
            if ($.fn.DataTable.isDataTable(usersTable)) {
              usersTable.DataTable().search(searchTerm).draw();
            }
          }, 350);
        });

        $("#role-filter").on("change", function () {
          if (!$.fn.DataTable.isDataTable(usersTable)) return;
          const selectedRole = $(this).val();
          if (selectedRole) {
            usersTable
              .DataTable()
              .column(5)
              .search("^" + selectedRole + "$", true, false)
              .draw(); //^-start of the word, $- end of the word //regex (true) //fuzzing/smart (false) - exact name
          } else {
            usersTable.DataTable().column(5).search("").draw();
          }
        });

        // ---------- Delete user ----------
        $("#users-table").on("click", "tbody tr button.btn-edit", function () {
          const table = $("#users-table").DataTable();
          const rowData = table.row($(this).closest("tr")).data();
          if (!rowData) return;

          const displayName = rowData.name && rowData.name.trim() ? rowData.name : rowData.username || "this user";
          const displayRole = rowData.role || "-";

          Swal.fire({
            title: "Confirm:",
            icon: "warning",
            text: `Are you sure you want to PERMANENTLY delete ${displayName} as ${displayRole}?`,
            showCancelButton: true,
            confirmButtonText: "Yes",
            cancelButtonText: "No",
          }).then((result) => {
            if (!result.isConfirmed) return;

            $.ajax({
              url: `/api/delete-user/${encodeURIComponent(rowData.user_id)}/`,
              method: "DELETE",
              headers: {
                "X-CSRFToken": getCookie("csrftoken"),
              },
              beforeSend: function () {
                $("#loading-dialog")[0].showModal();
              },
              error: function (xhr) {
                showErrorAlert(
                  "Oops...!",
                  [`Failed to delete ${displayName}.`].concat(
                    getXhrErrorLines(xhr, "Something went wrong on the server. Please try again.")
                  )
                );
              },
              success: function (response) {
                Swal.fire({
                  title: "Success",
                  icon: "success",
                  text: (response && response.success) || `Successfully deleted ${displayName}`,
                });

                initUsersTable();
              },
              complete: function () {
                $("#loading-dialog")[0].close();
              },
            });
          });
        });

        $("#anu-view-password").on("click", function () {
          const passwordInput = $("#anu-password");

          if (passwordInput.prop("type") === "password") {
            passwordInput.prop("type", "text");
            $(this).text("🙈").attr("aria-label", "Hide temporary password"); // Switch icon to hidden state
          } else {
            passwordInput.prop("type", "password");
            $(this).text("👁️").attr("aria-label", "Show temporary password"); // Switch back to visible state
          }
        });

        // ---------- Avatar popup ----------
        const avatar = $("#header-avatar");
        const avatarPopup = $("#avatar-popup");
        let hideTimeout;

        avatar.on("click", function () {
          clearTimeout(hideTimeout);
          avatarPopup.stop(true, true).fadeIn(150);
        });

        avatarPopup.on("mouseleave", function () {
          hideTimeout = setTimeout(function () {
            avatarPopup.fadeOut(150);
          }, 200); // small delay to let user move cursor into the popup
        });

        // Also close on a click/tap outside the avatar or popup, and on Escape
        $(document).on("click", function (e) {
          if (!avatarPopup.is(":visible")) return;
          if ($(e.target).closest("#header-avatar, #avatar-popup").length) return;
          clearTimeout(hideTimeout);
          avatarPopup.fadeOut(150);
        });

        $(document).on("keydown", function (e) {
          if (e.key === "Escape" && avatarPopup.is(":visible")) {
            clearTimeout(hideTimeout);
            avatarPopup.fadeOut(150);
          }
        });
      });
