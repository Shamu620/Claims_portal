 const dialog = document.getElementById("claim-details-dialog");
  const form = document.getElementById("details-form");
  const inputs = form.querySelectorAll("input, select, textarea");
  const editBtn = document.getElementById("edit-btn");
  const cancelEditing = document.getElementById("cancel-editing-btn");
  const closeDialogBtn = document.getElementById("close-dialog-btn");
  const saveBtn = document.getElementById("save-btn");
  const container = document.getElementById("confirm-dialog-items");
  const cancelConfirmBtn = document.getElementById("cancel-confirm-btn");
  const confirmChangesBtn = document.getElementById("confirm-changes-btn");
  const confirmDialog = document.getElementById("confirm-dialog");
  const addNewClaimBtn = document.getElementById('add-new-claim-btn');
  const submitNewClaimBtn = document.getElementById('submit-new-claim-btn');
  const addNewClaimStatus = document.getElementById('add-new-claim-status');
  const addNewClaimSubStatus = document.getElementById('add-new-claim-sub-status');
  const ancDialog = document.getElementById('add-new-claim-dialog');
  const ancForm = document.getElementById('add-new-claim-form');
  const ancCancelDialogBtn = document.getElementById('add-new-claim-close-btn');
  const addNewClaimDocumented = document.getElementById('add-new-claim-documented');
  const addNewClaimDateFullyDocumented = document.getElementById('add-new-claim-date-fully-documented');
  const addNewClaimClosureDate = document.getElementById('add-new-claim-closure-date');
  const addNewClaimDvAmount = document.getElementById('add-new-claim-dv-amount');
  const addNewClaimDateDvIssued = document.getElementById('add-new-claim-date-dv-issued');
  const addNewClaimDateDvReturned = document.getElementById('add-new-claim-date-dv-returned');
  const addNewClaimAmountPaid = document.getElementById('add-new-claim-amount-paid');
  const elementIds = [
    "claim-id",
    "number-plate",
    "name-of-insured",
    "registration-number",
    "days-pending",
    "category",
    "motor-class",
    "circumstance",
    "intimation-date",
    "date-of-loss",
    "documented",
    "date-fully-documented",
    "doc-link-1",
    "doc-link-2",
    "underwriter",
    "branch",
    "handler",
    "status",
    "sub-status",
    "assessor",
    "notes",
    "sum-insured",
    "dv-amount",
    "date-dv-issued",
    "date-dv-returned",
    "closure-date",
    "last-updated",
    "amount-paid",
  ];

  const elements = {};
  elementIds.forEach((id) => {
    const camelCaseKey = id.replace(/-([a-z0-9])/g, (_, letter) =>
      letter.toUpperCase(),
    );
    elements[camelCaseKey] = document.getElementById(id);
  });
  let originalValues = {};
  let claimIdInt = null;
  let currentRowData = null;
  let currentClaimDetails = null;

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

  // Parses "YYYY-MM-DD" as a LOCAL calendar date (new Date("YYYY-MM-DD") parses as UTC and can shift the day)
  function parseLocalDate(dateString) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dateString).trim());
    if (match) {
      return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
    }
    return new Date(dateString);
  }

  function formatDate(dateString) {
    // to be used in displaying intimation_date, date_of_loss, date_fully_documented
    if (!dateString) return "";
    const date = parseLocalDate(dateString);
    if (isNaN(date)) return "";
    return new Intl.DateTimeFormat("en-GB").format(date); // en-GB locale outputs DD/MM/YYYY
  }

  function formatDateTime(dateString) {
    // to be used in displaying last_upadeted_at
    if (!dateString) return "";
    const date = new Date(dateString);
    if (isNaN(date)) return "";

    const day = String(date.getDate()).padStart(2, "0");
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const year = date.getFullYear();

    const time = date.toLocaleTimeString("en-US", {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    });

    return `${day}/${month}/${year}, ${time}`;
  }

function changeBooleanToYesOrNo(bool) {
  // Accept real booleans, the strings "true"/"false", 1/0, etc, converting 'Documented?' column to "Yes"/"No" for display in the table.
  if (bool === true || bool === "true" || bool === 1 || bool === "1") {
    return "Yes";
  }
  return "No";
}

// Returns the topmost currently open <dialog>, or "body" if none
function swalTarget() {
  const openDialogs = document.querySelectorAll("dialog[open]");
  return openDialogs.length ? openDialogs[openDialogs.length - 1] : "body";
}

// Use this everywhere instead of Swal.fire (inside or outside dialogs)
function showSwal(...args) {
  // Accept both showSwal({ ...options }) and the Swal.fire("Title", "html", "icon") shorthand
  let options;
  if (typeof args[0] === "string") {
    const [title, html, icon] = args;
    options = { title };
    if (html !== undefined) options.html = html;
    if (icon) options.icon = icon;
  } else {
    options = args[0] || {};
  }

  return Swal.fire({
    target: swalTarget(),    // dialog if one is open, otherwise body
    scrollbarPadding: false, // stops the layout shifting when Swal opens on <body>
    heightAuto: false,       // stops Swal forcing height:auto on html/body
    ...options,              // last, so any call can override the defaults above
  });
}

// Escapes server text before it is written into the DOM as HTML (DataTables render functions)
function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);
}

// "registration_number" -> "Registration number"
function humanizeFieldName(key) {
  const text = String(key).replace(/_/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

// Flattens {"error": "..."}, DRF {"field": ["msg"], "motor_details": {...}, "non_field_errors": [...]}
// (or plain strings/arrays) into a list of plain-text lines.
function flattenErrors(data, label) {
  if (data === null || data === undefined || data === "") return [];
  if (Array.isArray(data)) {
    return data.flatMap((item) => flattenErrors(item, label));
  }
  if (typeof data === "object") {
    return Object.keys(data).flatMap((key) => {
      const isGeneric = key === "error" || key === "detail" || key === "non_field_errors" || key === "success";
      return flattenErrors(data[key], isGeneric ? label : humanizeFieldName(key));
    });
  }
  const message = String(data);
  return [label ? `${label}: ${message}` : message];
}

// Never assumes the body is JSON (proxies/500s can return HTML pages)
async function readErrorLines(response, fallbackMessage) {
  let data = null;
  try {
    data = await response.json();
  } catch (e) {
    data = null;
  }
  const lines = flattenErrors(data);
  return lines.length ? lines : [fallbackMessage];
}

// Shows a list of plain-text lines safely (textContent, never innerHTML)
function showErrorLines(title, lines, icon = "error") {
  const wrapper = document.createElement("div");
  wrapper.style.whiteSpace = "pre-line";
  wrapper.textContent = lines.join("\n");
  return showSwal({ title, icon, html: wrapper });
}

  function initTable() {
    if ($.fn.DataTable.isDataTable("#major-table")) {
      $("#major-table").DataTable().clear().destroy();
    }

    const table = $("#major-table").DataTable({
      serverSide: true,
      processing: true,
      ajax: {
        url: "/Home/api/pending-motor-claims/",
        type: "POST",
        data: function (d) {
          // `d` already contains draw, start, length, search.value, order[], columns[]
          d.handler = $("#handler-filter").val();
          d.sub_status = $("#sub-status-filter").val();
          d.branch = $("#branch-filter").val();

          return d;
        },

        dataSrc: function (json) {
          // json here is your full response: { draw, recordsTotal, recordsFiltered, data }
          $("#total-pending-motor-claims").text(json.recordsTotal);
          return json.data; // must still return the array DataTables actually renders
        },

        beforeSend: function (xhr) {
          xhr.setRequestHeader("X-CSRFToken", getCookie("csrftoken"));
          $("#major-table tbody").addClass("is-loading");
        },

        complete: function () {
          $("#major-table tbody").removeClass("is-loading");
          if ($.fn.DataTable.isDataTable("#major-table")) {
            $("#major-table").DataTable().columns.adjust();
          }
        },

        error: function () {
          showSwal({
            title: 'Oops...!',
            icon: 'error',
            text: 'Could not load claims. Please Try Again'
          });
          //alert("Could not load claims. Please Try Again");
        },
      }, //end of ajax

      columns: [
        { data: "id", title: "claim_id", visible: false, render: DataTable.render.text() },
        { data: "name_of_insured", title: "Client", render: DataTable.render.text() },
        { data: "registration_number", title: "Reg.No", render: DataTable.render.text() },
        { data: "motor_class", title: "Class", render: DataTable.render.text() },
        { data: "circumstance", title: "Circumstance", render: DataTable.render.text() },
        {
          data: "intimation_date",
          title: "Intimation Date",
          render: (data) => escapeHtml(formatDate(data)),
        },
        {
          data: "date_of_loss",
          title: "Date of Loss",
          render: (data) => escapeHtml(formatDate(data)),
        },
        { data: "handler", title: "Handler", render: DataTable.render.text() },
        { data: "days_pending", title: "Days Pending", render: DataTable.render.text() },
        { data: "underwriter", title: "Underwriter", render: DataTable.render.text() },
        {
          data: "documented",
          title: "Documented?",
          render: (data) => escapeHtml(changeBooleanToYesOrNo(data)),
        },
        {
          data: "date_fully_documented",
          title: "Date Documented",
          render: (data) => escapeHtml(formatDate(data)),
        },
        { data: "sub_status", title: "Sub-status", render: DataTable.render.text() },
        { data: "branch", title: "Branch", render: DataTable.render.text() },
      ],
      // Fixed percentage widths so header/body tables never drift apart on zoom.
      // Column indices map 1:1 to the `columns` array above (0 = Client ... 11 = Details).
      autoWidth: false,
      columnDefs: [
        { targets: 1, width: "15%" }, // Client
        { targets: 2, width: "5%" }, // Reg.No
        { targets: 3, width: "8%" }, // Class
        { targets: 4, width: "9%" }, // Circumstance
        { targets: 5, width: "9%" }, // Intimation Date
        { targets: 6, width: "7%" }, // Date of Loss
        { targets: 7, width: "5%" }, // Handler
        { targets: 8, width: "6%" }, // Days Pending
        { targets: 9, width: "7%" }, // Underwriter
        { targets: 10, width: "6%" }, // Documented?
        { targets: 11, width: "9%" }, // Date Documented
        { targets: 12, width: "7%" }, // Sub-status
        { targets: 13, width: "7%" }, // Branch  ← fixed
      ],

      searchDelay: 200,
      pageLength: 100,
      lengthMenu: [100, 120, 140],
      order: [[8, "desc"]],
      scrollCollapse: true,
      scrollX: true,
      //autoWidth: true,
      paging: true,
      layout: {
        topStart: "pageLength",
        topEnd: null,
        bottomStart: "info",
        bottomEnd: "paging",
      },

      createdRow(row, data) {
        const days = Number(data.days_pending); // guards against string values
        if (!isNaN(days) && days > 10) {
          // match your actual "old" threshold
          $(row).addClass("old-claim");
        }
        if (!isNaN(days) && days > 15) {
          $(row).addClass("older-claim");
        }
      },

      initComplete: function () {
        $("#major-table tbody").removeClass("is-skeleton");
        this.api().columns.adjust();
      },
    });

    // Debounced: one request after the user pauses typing, and none if the text didn't change
    let searchTimer = null;
    $("#searching").off("input.claimSearch").on("input.claimSearch", function () {
      const value = this.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(function () {
        if (value === table.search()) return;
        table.search(value).draw();
      }, 350);
    });

    $("#handler-filter, #sub-status-filter, #branch-filter").off("change.claimFilter").on(
      "change.claimFilter",
      function () {
        table.draw();
      },
    );

    return table;
  }

  $(document).ready(function () {
    // Show 6-8 skeleton placeholder rows before the very first AJAX response arrives
    $("#major-table tbody").addClass("is-skeleton");
    initTable();
  });

  // Helper: Formats a raw number string with commas (e.g., "1000000" -> "1,000,000")
  function formatNumberWithCommas(value) {
    if (value === null || value === undefined || value === "") return "";

    // Keep a leading minus sign, then strip out any non-digit characters except decimals
    const text = value.toString().trim();
    const sign = text.startsWith("-") ? "-" : "";
    const rawValue = text.replace(/[^0-9.]/g, "");
    if (!rawValue) return sign;

    // Split integer and decimal parts
    const parts = rawValue.split(".");
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");

    // Allow typing one decimal point
    return sign + (parts.length > 1 ? `${parts[0]}.${parts[1].slice(0, 2)}` : parts[0]);
  }

  //For formating numbers as the user types
  const currencyInputs = document.querySelectorAll("#sum-insured, #dv-amount, #amount-paid, #add-new-claim-sum-insured, #add-new-claim-dv-amount, #add-new-claim-amount-paid");

  currencyInputs.forEach((input) => {
    input.addEventListener("input", (e) => {
      // Preserve cursor position for smooth typing
      const cursorPosition = e.target.selectionStart;
      const originalLength = e.target.value.length;

      // Apply formatting
      e.target.value = formatNumberWithCommas(e.target.value);

      // Adjust cursor position after commas are inserted
      const newLength = e.target.value.length;
      const adjustedPosition = cursorPosition + (newLength - originalLength);
      e.target.setSelectionRange(adjustedPosition, adjustedPosition);
    });
  });

  // Helper: Strips commas to get raw number for Django backend (e.g., "1,000,000" -> 1000000)
  function getRawNumericValue(formattedValue) {
    if (!formattedValue) return "";
    return formattedValue.toString().replace(/,/g, "");
  }

  // Category-card navigation (.left [data-url]) is bound once in master_template.js

  let resizeTimer;
  $(window).on("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if ($.fn.DataTable.isDataTable("#major-table")) {
        $("#major-table").DataTable().columns.adjust();
      }
    }, 150); // debounce so it's not firing on every pixel of a drag-resize
  });

  // Fills the claim-details form. The details endpoint is the source of truth; the list row is only a fallback.
  // Used when opening the dialog, after Cancel and after a 409 reload, so all three show identical values.
  function populateClaimForm() {
    const row = currentRowData || {};
    const details = currentClaimDetails || {};
    const pick = (key) => (details[key] !== undefined && details[key] !== null ? details[key] : row[key]);

    // ----- Populate header -----
    elements.claimId.textContent = `Claim ${claimIdInt}`;
    elements.numberPlate.textContent = pick("registration_number") || "";
    // ----- Populate form fields -----
    elements.nameOfInsured.value = pick("name_of_insured") || "";
    elements.registrationNumber.value = pick("registration_number") || "";
    elements.daysPending.value = pick("days_pending") ?? "";
    elements.category.value = "Motor";
    elements.motorClass.value = pick("motor_class") || "";
    elements.circumstance.value = pick("circumstance") || "";
    elements.intimationDate.value = pick("intimation_date") || "";
    elements.dateOfLoss.value = pick("date_of_loss") || "";
    const documented = pick("documented");
    const isDocumented = documented === true ||
                     documented === "true" ||
                     documented === 1 ||
                     documented === "1";

    elements.documented.value = isDocumented ? "true" : "false";
    elements.dateFullyDocumented.value = pick("date_fully_documented") || "";
    elements.underwriter.value = pick("underwriter") || "";
    elements.branch.value = pick("branch") || "";
    elements.handler.value = pick("handler") || "";
    elements.status.value = details.status || "Pending";
    // Rebuild the option list for the current status, then select the stored sub-status
    syncElementsSubStatusOptions(pick("sub_status") || "");
    elements.assessor.value = details.assessor || "";
    elements.notes.value = details.notes || "";
    elements.sumInsured.value =
      formatNumberWithCommas(details.sum_insured) || "0.00";
    elements.dvAmount.value =
      formatNumberWithCommas(details.dv_amount) || "0.00";
    elements.dateDvIssued.value = details.date_dv_issued || "";
    elements.dateDvReturned.value = details.date_dv_returned || "";
    elements.closureDate.value = details.closure_date || "";
    elements.amountPaid.value = formatNumberWithCommas(details.amount_paid) || "0.00";
    elements.lastUpdated.textContent = `🛈 Last updated at ${formatDateTime(details.last_updated_at)}`;
  }

  // Fetches the claim details, fills the form, snapshots the original values and opens the dialog (locked).
  async function loadClaimDetails(rowData) {
    const claim_id = rowData.id;

    try {
      const response = await fetch(
        `/Home/api/motor-claim-details-one/${encodeURIComponent(claim_id)}/`,
       { method: "GET",
        headers: {
          "X-CSRFToken": getCookie('csrftoken')
        }
      });

      if (!response.ok) {
        const lines = await readErrorLines(
          response,
          `Failed to process claim details for claim ${claim_id}`,
        );
        showErrorLines('Oops...!', lines);
        return false;
      }

      const data = await response.json();
      currentRowData = rowData;
      currentClaimDetails = data;
      claimIdInt = rowData.id; //I'm making it global, since we shall use this id a lot

      populateClaimForm();
      clearChangeIndicators();

      if (!dialog.open) {
        dialog.showModal();
      }

      originalValuesSnapshot();
      // Lock form again when opening
      inputs.forEach((input) => (input.disabled = true));
      saveBtn.disabled = true;
      return true;
    } catch (error) {
      showSwal({
            title: 'Oops...!',
            icon: 'error',
            text: `Failed to process claim details for claim ${claim_id}`
          });
      //alert(`Failed to process claim details for claim ${claim_id}`);
      return false;
    }
  }

  $("#major-table tbody").on("dblclick", "tr", async function () {
    const table = $("#major-table").DataTable();
    const rowData = table.row(this).data();
    // Guard clause
    if (!rowData) return;
    await loadClaimDetails(rowData);
  });

  // Helper: converts 'subStatus' -> 'sub_status', 'dateFullyDocumented' -> 'date_fully_documented'
  function camelToSnake(str) {
    return str.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`);
  }

  function changeStringBooleansToRealBooleans(Bool) {
    const value = Bool.trim();
    if (!value || value === "") {
      return;
    } else {
      if (value.toLowerCase() === "true") {
        return true;
      }
      if (value.toLowerCase() === "false") {
        return false;
      }
    }
  }

  function createPatchPayload() {
    const payload = {};
    const allChanges = collectChanges();
    const amounts = new Set(["sumInsured", "dvAmount", "amountPaid"]);

    allChanges.forEach((change) => {
      const inputName = camelToSnake(change.field);
      const element = form.querySelector(`[name="${inputName}"]`);
      if (!element) {
        return;
      }

      if (!element.name || element.name === "") {
        return;
      }
      const parentKey = element.dataset ? element.dataset.parent : null;

      let value = element.value;
      if (element.type === "date") {
        // A cleared date must be sent as null ("" is rejected by the server)
        value = value.trim() ? value : null;
      } else if (amounts.has(change.field)) {
        const rawAmount = getRawNumericValue(value).trim();
        value = rawAmount ? rawAmount : null;
      }

      if (parentKey) {
        if (!payload[parentKey]) {
          payload[parentKey] = {};
        }
        payload[parentKey][element.name] = value;
        
      } else {
        if (change.field === "documented") {
          payload[element.name] = changeStringBooleansToRealBooleans(
            element.value,
          );
        } else {
          payload[element.name] = value;
        }
      }
    });

    payload["category"] = "Motor"; // Ensure category is always included in the payload
    // Optimistic concurrency: the server answers 409 if someone else saved this claim since we loaded it
    if (currentClaimDetails && currentClaimDetails.last_updated_at) {
      payload["expected_updated_at"] = currentClaimDetails.last_updated_at;
    }

    return payload;
  }

  function reloadClaimsTable() {
    if ($.fn.DataTable.isDataTable("#major-table")) {
      $("#major-table").DataTable().ajax.reload(null, false);
    }
  }

  confirmChangesBtn.addEventListener("click", async () => {
  if (confirmChangesBtn.disabled) return; // a request is already in flight
  const payload_final = createPatchPayload();
  const claimId = encodeURIComponent(claimIdInt);
  const url = `/Home/api/update-claim/${claimId}/`;

  confirmChangesBtn.disabled = true;
  try {
    const response = await fetch(url, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCookie("csrftoken"),
      },
      body: JSON.stringify(payload_final),
    });

    if (response.ok) {
      // 1. Close modals first so Swal targets the main <body> safely
      confirmDialog.close();
      dialog.close();

      // 2. Reload table
      reloadClaimsTable();

      // 3. Fire Swal (now safely targeting body since dialogs are closed)
      await showSwal({
        title: 'Success🎉',
        icon: 'success',
        text: 'Claim updated Successfully🎉'
      });

      // 4. Reset form states after user dismisses Swal
      clearChangeIndicators();
      form.reset();
      syncElementsSubStatusOptions("");
      form.scrollTop = 0;
      resetAncForm();

    } else if (response.status === 409) {
      // Someone else saved this claim after we loaded it: show the message and reload the latest details
      const lines = await readErrorLines(
        response,
        "This claim was changed by another user. The latest details will be reloaded.",
      );
      confirmDialog.close();
      await showErrorLines('Claim was changed', lines, 'warning');
      reloadClaimsTable();
      if (currentRowData) {
        await loadClaimDetails(currentRowData);
      }
    } else {
      const lines = await readErrorLines(
        response,
        `Failed to update claim ${claimIdInt}. Please try again.`,
      );
      confirmDialog.close();
      showErrorLines(`Failed to update claim ${claimIdInt}`, lines);
    }
  } catch (error) {
    confirmDialog.close();
    showSwal({
      title: 'Oops...!',
      icon: 'error',
      text: 'Network or Server Error. Please check your connection and try again.'
    });
  } finally {
    confirmChangesBtn.disabled = false;
  }
});

  cancelConfirmBtn.addEventListener("click", function () {
    confirmDialog.close();
  });

  saveBtn.addEventListener("click", async () => {
    if(elements.status.value === 'Closed' && !elements.closureDate.value.trim()){
      showSwal({
            title: 'Warning...!',
            icon: 'warning',
            text: 'Status cannot be "Closed" while there is no Closure Date! Kindly enter the Closure Date!'
          });
    //alert('Status cannot be "Closed" while there is no Closure Date! Kindly enter the Closure Date!');
    return;
    }
    if (elements.closureDate.value && elements.status.value.trim() !== 'Closed') {
      showSwal({
            title: 'Warning...!',
            icon: 'warning',
            text: 'You cannot have a Closure Date and the status is still pending! Kindly change status to "Closed"'
          });
      //alert('You cannot have a Closure Date and the status is still pending! Kindly change status to "Closed"');
      return;
    }
    if (elements.documented.value === 'true' && !elements.dateFullyDocumented.value.trim()) {
      showSwal({
            title: 'Warning...!',
            icon: 'warning',
            text: 'Kindly enter the date the claim was fully documented!'
          });
      //alert('Kindly enter the date the claim was fully documented!');
      return;
    }

    if (elements.documented.value === 'false' && elements.dateFullyDocumented.value.trim() !== '') {
      showSwal({
            title: 'Warning...!',
            icon: 'warning',
            text: "You cannot provide a 'Date Fully Documented' while 'Documented?' is set to No. Change it to Yes."
          });
      //alert("You cannot provide a 'Date Fully Documented' while 'Documented?' is set to No. Change it to Yes.");
      return;
    }
    // if(elements.status.value.trim() === 'Closed' && elements.closureDate.value.trim() !== ''){
    //   elements.subStatus.value === ''; // Clear sub-status if claim is closed
    //   elements.subStatus.disabled = true;
    // }
    const targetDates = new Set([
      "dateFullyDocumented",
      "dateDvIssued",
      "dateDvReturned",
      "closureDate",
    ]);
    const targetAmounts = new Set(["sumInsured", "dvAmount", "amountPaid"]);
    const targetBooleans = new Set(["documented"]);
    const changes_variable = await collectChanges();
    if (!changes_variable || changes_variable.length === 0) {
      showSwal({
            title: 'Oops...!',
            icon: 'info',
            text: "No Changes Made!"
          });
      //alert("No Changes Made!");
      return;
    } else {
      confirmDialog.showModal();
      container.innerHTML = "";

      changes_variable.forEach((change) => {
        const item = document.createElement("div");
        let displayFrom = change.from;
        let displayTo = change.to;

        if (targetDates.has(change.field)) {
          displayFrom = formatDate(displayFrom);
          displayTo = formatDate(displayTo);
        } else if (targetAmounts.has(change.field)) {
          displayFrom = formatNumberWithCommas(displayFrom);
          displayTo = formatNumberWithCommas(displayTo);
        } else if (targetBooleans.has(change.field)) {
          displayFrom = changeBooleanToYesOrNo(displayFrom);
          displayTo = changeBooleanToYesOrNo(displayTo);
        }

        item.className = "item";
        // Built with textContent: these values come from the server/user and must never be parsed as HTML
        const header = document.createElement("div");
        header.className = "item-header";
        header.textContent = change.label;

        const changesBox = document.createElement("div");
        changesBox.className = "item-changes";

        const fromSpan = document.createElement("span");
        fromSpan.className = "value from";
        fromSpan.textContent = displayFrom || "Was Empty";

        const arrowSpan = document.createElement("span");
        arrowSpan.className = "arrow";
        arrowSpan.textContent = "→";

        const toSpan = document.createElement("span");
        toSpan.className = "value to";
        toSpan.textContent = displayTo || "To Empty";

        changesBox.append(fromSpan, " ", arrowSpan, " ", toSpan);
        item.append(header, changesBox);

        container.appendChild(item);
      });
    }
  });

  cancelEditing.addEventListener("click", function () {
    inputs.forEach((input) => {
      input.disabled = true;
    });
    clearChangeIndicators();
    saveBtn.disabled = true;

    // Restore every field (including Closure Date and the sub-status option list) from the loaded details
    populateClaimForm();
    
    clearChangeIndicators();
  });

  // if(dialog.open){
  //   const listeners = [
  //     elements.motorClass,
  //     elements.circumstance,
  //     elements.documented,
  //     elements.dateFullyDocumented,
  //     elements.status,
  //     elements.subStatus,
  //     elements.assessor,
  //     elements.notes,
  //     elements.sumInsured,
  //     elements.dvAmount,
  //     elements.dateDvIssued,
  //     elements.dateDvReturned,
  //     elements.closureDate,
  //   ];

  //   listeners.forEach((element) => {
  //     // Guard clause: skip if element doesn't exist on page
  //     if (!element) return;

  //     // Track the initial value loaded from DB
  //     const initialValue = element.value;

  //     // Use 'input' for text fields and 'change' for selects/dates
  //     ["input", "change"].forEach((eventType) => {
  //       element.addEventListener(eventType, function () {
  //         // Look for an existing indicator right after this field
  //         let indicator = this.nextElementSibling;
  //         const isModified = this.value !== initialValue;

  //         // Check if indicator already exists
  //         const hasIndicator =
  //           indicator && indicator.classList.contains("change-indicator");

  //         if (isModified) {
  //           // If not created yet, build and insert it
  //           if (!hasIndicator) {
  //             indicator = document.createElement("p");
  //             indicator.className = "change-indicator";
  //             indicator.style.color = "#dc2626"; /* Clean red shade */
  //             indicator.style.fontSize =
  //               "0.55rem"; /* 0.5rem is extremely tiny/unreadable */
  //             indicator.style.marginTop = "0.1rem";

  //             // Insert right after the input/select element
  //             this.after(indicator);
  //           }
  //           indicator.textContent = "ⓘ NB: You have changed this one";
  //         } else {
  //           // If user changed value back to original, remove the indicator
  //           if (hasIndicator) {
  //             indicator.remove();
  //           }
  //         }
  //       });
  //     });
  //   });
  //   }

  //Helper to read, normalize, and sanitize input values

  // After the `elements` object is created

  const editableFields = [
    elements.motorClass,
    elements.circumstance,
    elements.documented,
    elements.dateFullyDocumented,
    elements.status,
    elements.subStatus,
    elements.assessor,
    elements.notes,
    elements.dvAmount,
    elements.dateDvIssued,
    elements.dateDvReturned,
    elements.closureDate,
    elements.amountPaid,
  ];

  function clearChangeIndicators() {
    form.querySelectorAll(".change-indicator").forEach((el) => el.remove());
  }

  function updateChangeIndicator(el) {
    // Remove existing indicator (if any)
    let indicator = el.nextElementSibling;
    if (indicator?.classList.contains("change-indicator")) {
      indicator.remove();
    }

    // Map the DOM element back to the key used in originalValues
    const idToKey = {
      "motor-class": "motorClass",
      "circumstance": "circumstance",
      "documented": "documented",
      "date-fully-documented": "dateFullyDocumented",
      "status": "status",
      "sub-status": "subStatus",
      "assessor": "assessor",
      "notes": "notes",
      "dv-amount": "dvAmount",
      "date-dv-issued": "dateDvIssued",
      "date-dv-returned": "dateDvReturned",
      "closure-date": "closureDate",
      "amount-paid": "amountPaid",
    };

    const key = idToKey[el.id];
    if (!key || !originalValues) return;

    let current = el.value;
    if (key === "sumInsured" || key === "dvAmount" || key === "amountPaid") {
      current = getRawNumericValue(current);
    }
    current = (current ?? "").toString().trim();

    const original = originalValues[key] ?? "";

    if (current !== original) {
      indicator = document.createElement("p");
      indicator.className = "change-indicator";
      indicator.style.cssText =
        "color:#dc2626;font-size:0.55rem;margin-top:0.1rem;";
      indicator.textContent = "ⓘ NB: You have changed this value";
      el.after(indicator);
    }
  }

  // Attach ONCE
  editableFields.forEach((el) => {
    if (!el) return;
    ["input", "change"].forEach((evt) => {
      el.addEventListener(evt, () => updateChangeIndicator(el));
    });
  });

  function getFormValues() {
    const normalize = (val) => (val ?? "").toString().trim();

    return {
      motorClass: normalize(elements.motorClass.value),
      circumstance: normalize(elements.circumstance.value),
      documented: normalize(elements.documented.value),
      dateFullyDocumented: normalize(elements.dateFullyDocumented.value),
      status: normalize(elements.status.value),
      subStatus: normalize(elements.subStatus.value),
      assessor: normalize(elements.assessor.value),
      notes: normalize(elements.notes.value),
      sumInsured: normalize(getRawNumericValue(elements.sumInsured.value)),
      dvAmount: normalize(getRawNumericValue(elements.dvAmount.value)),
      dateDvIssued: normalize(elements.dateDvIssued.value),
      dateDvReturned: normalize(elements.dateDvReturned.value),
      closureDate: normalize(elements.closureDate.value),
      amountPaid: normalize(getRawNumericValue(elements.amountPaid.value)),
    };
  }

  // Human-readable labels
  const fieldLabels = {
    motorClass: "Class",
    circumstance: "Circumstance",
    documented: "Documented?",
    dateFullyDocumented: "Date Fully Documented",
    status: "Status",
    subStatus: "Sub-status",
    assessor: "Assessor",
    notes: "Notes",
    dvAmount: "DV Amount",
    dateDvIssued: "Date DV Issued",
    dateDvReturned: "Date DV Returned",
    closureDate: "Closure Date",
    amountPaid: "Amount Paid",
  };

  function originalValuesSnapshot() {
    //NB: Only for the editable parts in the claims-details-dialog
    originalValues = getFormValues();
  }

  function collectChanges() {
    let changes = [];
    const currentValues = getFormValues();

    for (const key of Object.keys(originalValues)) {
      const from = originalValues[key];
      const to = currentValues[key];
      const label = fieldLabels[key] ?? key; // or const name = fieldLabels[key]? fieldLabels[key] : key; /const name = fieldLabels[key] || key;

      if (from !== to) {
        changes.push({
          field: key,
          label: label,
          from: from,
          to: to,
        });
      }
    }
    return changes;
  }

  //=======CLAIM DETAILS DIALOG========

  form.addEventListener("submit", (e) => {
    e.preventDefault();
  });

  editBtn.addEventListener("click", function () {
    inputs.forEach((input) => {
      input.disabled = false;
    });
    if(elements.documented.value.trim() === 'false'){
    elements.dateFullyDocumented.disabled = true;
    elements.dateFullyDocumented.classList.add('add-new-claim-date-fully-documented-disabled');
    elements.dateFullyDocumented.value = "";
    } else{
      elements.dateFullyDocumented.disabled = false;
      elements.dateFullyDocumented.classList.remove('add-new-claim-date-fully-documented-disabled');
    }

    const uneditableParts = [
      elements.nameOfInsured,
      elements.registrationNumber,
      elements.daysPending,
      elements.category,
      elements.intimationDate,
      elements.dateOfLoss,
      elements.handler,
      elements.branch,
      elements.underwriter,
      elements.sumInsured,
    ];

    uneditableParts.forEach((uneditable) => {
      uneditable.disabled = true;
    });

    saveBtn.disabled = false;
  });

  closeDialogBtn.addEventListener("click", function () {
    if(confirmDialog.open){
      confirmDialog.close();
    }
    clearChangeIndicators();
    originalValues = {};
    form.reset();
    syncElementsSubStatusOptions(""); // keep the sub-status list in step with the reset status
    form.scrollTop = 0;
    dialog.close();
    
  // Optional but nice: put the form back into locked state
  inputs.forEach((input) => (input.disabled = true));
  saveBtn.disabled = true;
  });


  


// const addNewClaimSumInsured = document.getElementById('add-new-claim-sum-insured');
// const addNewClaimDvAmount = document.getElementById('add-new-claim-dv-amount');

// const addNewClaimCurrencyInputs = [addNewClaimSumInsured, addNewClaimDvAmount];

// addNewClaimCurrencyInputs.forEach((input) => {
//   input.addEventListener("input", (e) => {
//     const cursorPosition = e.target.selectionStart;
//     const originalLength = e.target.value.length;

//     e.target.value = formatNumberWithCommas(e.target.value);

//     const newLength = e.target.value.length;
//     const adjustedPosition = cursorPosition + (newLength - originalLength);
//     e.target.setSelectionRange(adjustedPosition, adjustedPosition);
//   });
// });


function resetAncDisabledFields() {
  // // Sub-status
  // addNewClaimSubStatus.disabled = true;
  // addNewClaimSubStatus.classList.add('add-new-claim-sub-status-disabled');
  // addNewClaimSubStatus.value = "";

  // Date Fully Documented
  addNewClaimDateFullyDocumented.disabled = true;
  addNewClaimDateFullyDocumented.classList.add('add-new-claim-date-fully-documented-disabled');
  addNewClaimDateFullyDocumented.value = "";
}

// Call it once on load
resetAncDisabledFields();

// When opening the dialog
addNewClaimBtn.addEventListener('click', function () {
  ancDialog.showModal();
  ancForm.scrollTop = 0;
  resetAncDisabledFields();   // safety
});


addNewClaimClosureDate.disabled = true;
addNewClaimClosureDate.classList.add('add-new-claim-closure-date-disabled');
// Status → Sub-status
addNewClaimStatus.addEventListener('change', function () {
  if (addNewClaimStatus.value.trim() === 'Pending') {
    // addNewClaimSubStatus.disabled = false;
    // addNewClaimSubStatus.classList.remove('add-new-claim-sub-status-disabled');
    addNewClaimClosureDate.disabled = true;
    addNewClaimClosureDate.classList.add('add-new-claim-closure-date-disabled');
    addNewClaimClosureDate.value = "";
  } else {
    // addNewClaimSubStatus.disabled = true;
    // addNewClaimSubStatus.classList.add('add-new-claim-sub-status-disabled');
    // addNewClaimSubStatus.value = "";
    addNewClaimClosureDate.disabled = false;
    addNewClaimClosureDate.classList.remove('add-new-claim-closure-date-disabled');
  }
});

// Documented? → Date Fully Documented
addNewClaimDocumented.addEventListener('change', function () {
  if (addNewClaimDocumented.value.trim() === 'true') {
    addNewClaimDateFullyDocumented.disabled = false;
    addNewClaimDateFullyDocumented.classList.remove('add-new-claim-date-fully-documented-disabled');
  } else {
    addNewClaimDateFullyDocumented.disabled = true;
    addNewClaimDateFullyDocumented.classList.add('add-new-claim-date-fully-documented-disabled');
    addNewClaimDateFullyDocumented.value = "";
  }
});


// Documented? → Date Fully Documented (claim-details-dialog)
elements.documented.addEventListener('change', function () {
  if (elements.documented.value.trim() === 'true') {
    elements.dateFullyDocumented.disabled = false;
    elements.dateFullyDocumented.classList.remove('add-new-claim-date-fully-documented-disabled');
  } else {
    elements.dateFullyDocumented.disabled = true;
    elements.dateFullyDocumented.classList.add('add-new-claim-date-fully-documented-disabled');
    elements.dateFullyDocumented.value = "";
  }
});


// // elements.subStatus.classList.add('add-new-claim-sub-status-disabled');
// elements.status.addEventListener('change', function(){
//   if(elements.status.value.trim() === 'Closed'){
//     elements.subStatus.disabled = true;
//     elements.subStatus.value = '';
//     elements.subStatus.classList.add('add-new-claim-sub-status-disabled');
//   } else{
//     elements.subStatus.disabled = false;
//     elements.subStatus.classList.remove('add-new-claim-sub-status-disabled');
//     elements.subStatus.value = currentRowData.sub_status || '';
//   }
// })


addNewClaimDateDvIssued.disabled = true;
addNewClaimDateDvIssued.classList.add('disabled-field');
addNewClaimDateDvReturned.disabled = true;
addNewClaimDateDvReturned.classList.add('disabled-field');
addNewClaimAmountPaid.disabled = true;
addNewClaimAmountPaid.classList.add('disabled-field');

addNewClaimDvAmount.addEventListener('input', function(){
  if(getRawNumericValue(addNewClaimDvAmount.value.trim()) !== '' && Number(getRawNumericValue(addNewClaimDvAmount.value.trim())) > 0){
    addNewClaimDateDvIssued.disabled = false;
    addNewClaimDateDvIssued.classList.remove('disabled-field');
    addNewClaimDateDvReturned.disabled = false;
    addNewClaimDateDvReturned.classList.remove('disabled-field');
    addNewClaimAmountPaid.disabled = false;
    addNewClaimAmountPaid.classList.remove('disabled-field');
  } else {
    addNewClaimDateDvIssued.disabled = true;
    addNewClaimDateDvIssued.classList.add('disabled-field');
    addNewClaimDateDvReturned.disabled = true;
    addNewClaimDateDvReturned.classList.add('disabled-field');
    addNewClaimAmountPaid.disabled = true;
    addNewClaimAmountPaid.classList.add('disabled-field');
  }
})

// addNewClaimStatus.addEventListener('change', function(){
//   if(addNewClaimStatus.value.trim() === 'Pending')){

//   }
// })


// if(elements.documented.value === 'false'){
//   elements.dateFullyDocumented.disabled = true;
//   elements.dateFullyDocumented.classList.add('add-new-claim-date-fully-documented-disabled');
//   elements.dateFullyDocumented.value = "";
// }
// // Documented? → Date Fully Documented
// elements.documented.addEventListener('change', function () {
//   if (elements.documented.value.trim() === 'true') {
//     elements.dateFullyDocumented.disabled = false;
//     elements.dateFullyDocumented.classList.remove('add-new-claim-date-fully-documented-disabled');
//   } else {
//     elements.dateFullyDocumented.disabled = true;
//     elements.dateFullyDocumented.classList.add('add-new-claim-date-fully-documented-disabled');
//     elements.dateFullyDocumented.value = "";
//   }
// });

const ancNames =['name_of_insured','category','circumstance','registration_number','motor_class','intimation_date','date_of_loss',
                  'documented','date_fully_documented','underwriter','branch',
                  'handler','status','sub_status','assessor','notes','sum_insured','dv_amount','date_dv_issued','date_dv_returned',
                  'closure_date', 'amount_paid'
]


function createPostPayload(){

  const postPayload = {};

  ancNames.forEach(name =>{
    const element = ancForm.querySelector(`[name=${name}]`);
    if(!element) return;
    if(!element.value || element.value === '' ){return;}
    if(!name || name === ''){return;}
     const parentKey = element.dataset ? element.dataset.parent : null;

     if(parentKey){
      if(!postPayload[parentKey]){
        postPayload[parentKey] = {};
      }
      postPayload[parentKey][name] = element.value;

     } else{
       if(name === 'documented'){
        postPayload[name] = changeStringBooleansToRealBooleans(element.value);
      } else if(name === 'sum_insured' || name === 'dv_amount' || name === 'amount_paid'){
        postPayload[name] = getRawNumericValue(element.value);
      } else{
        postPayload[name] = element.value
        }
     }

});
  return postPayload;
}

// Puts the add-new-claim form back to its initial state (values, disabled fields and sub-status options)
function resetAncForm() {
  ancForm.reset();
  ancForm.scrollTop = 0;
  resetAncDisabledFields();
  addNewClaimClosureDate.disabled = true;
  addNewClaimClosureDate.classList.add('add-new-claim-closure-date-disabled');
  [addNewClaimDateDvIssued, addNewClaimDateDvReturned, addNewClaimAmountPaid].forEach((field) => {
    field.disabled = true;
    field.classList.add('disabled-field');
  });
  syncAncSubStatusOptions();
}


ancForm.addEventListener('submit', (e) => {
  e.preventDefault();
  e.stopPropagation();
})


submitNewClaimBtn.addEventListener('click', async() => {
  if(submitNewClaimBtn.disabled) return; // a request is already in flight
  if(!ancForm.checkValidity()){
    ancForm.reportValidity();
    return;
  }
const finalPostPayload = createPostPayload();

submitNewClaimBtn.disabled = true;
try{
const response = await fetch('/Home/api/add-new-claim/', {
  method: 'POST',
  headers: {
    "Content-Type" : "application/json",
    "X-CSRFToken" : getCookie("csrftoken")
  },
  body : JSON.stringify(finalPostPayload)
  }
);

if(response.ok){
  let data = null;
  try {
    data = await response.json();
  } catch (e) {
    data = null;
  }

  // Reset, reload and close BEFORE showing the popup, so nothing can stop them from running
  resetAncForm();

  // addNewClaimSubStatus.disabled = true;
  // addNewClaimSubStatus.classList.add('add-new-claim-sub-status-disabled');
  // document.getElementById('add-new-claim-category').value = 'Motor';

  if($.fn.DataTable.isDataTable('#major-table')){
    $('#major-table').DataTable().ajax.reload(null, false);
  }
  ancDialog.close();

  showSwal({
            title: 'Success🎉',
            icon: 'success',
            text: data && data.id !== undefined
              ? `Claim Added Successfully🎉 and asigned number "${data.id}"`
              : 'Claim Added Successfully🎉'
          });
  //alert(`Claim Added Successfully🎉 and asigned number "${data.id}"`);
  
} else{
  const lines = await readErrorLines(response, "Failed to create the Claim. Kindly retry again");
  showErrorLines('Oops...!', lines);
}

} catch(err){
  showSwal({
            title: 'Oops...!',
            icon: 'error',
            text: "Failed to create the Claim. Kindly retry again"
          });
  //alert("Failed to create the Claim. Kindly retry again");
} finally {
  submitNewClaimBtn.disabled = false;
}

});

ancCancelDialogBtn.addEventListener('click', function(){
  ancDialog.close();
  resetAncForm();
  addNewClaimSubStatus.value = "";
});

// Define the option sets per status
const subStatusOptions = {
  default: [
    { value: '', label: 'Select sub-status…', disabled: true, selected: true },
    { value: 'Pending with underwriter', label: 'Pending with underwriter' },
    { value: 'Pending with client', label: 'Pending with client' },
  ],
  Closed: [
    { value: '', label: 'Select sub-status…', disabled: true, selected: true },
    { value: 'Paid', label: 'Paid' },
    { value: 'Rejected', label: 'Rejected' },
  ],
};

function populateAddNewClaimSubStatus(options) {
  addNewClaimSubStatus.innerHTML = ''; // clear existing options
  options.forEach(opt => {
    const el = document.createElement('option');
    el.value = opt.value;
    el.textContent = opt.label;
    if (opt.disabled) el.disabled = true;
    if (opt.selected) el.selected = true;
    addNewClaimSubStatus.appendChild(el);
  });
}

// Rebuilds the add-new-claim sub-status list for the current status (used after programmatic resets too)
function syncAncSubStatusOptions() {
  if (addNewClaimStatus.value === 'Closed') {
    populateAddNewClaimSubStatus(subStatusOptions.Closed);
  } else if (addNewClaimStatus.value === 'Pending') {
    populateAddNewClaimSubStatus(subStatusOptions.default);
  } else {
    // No status chosen yet: only the placeholder
    populateAddNewClaimSubStatus([subStatusOptions.default[0]]);
  }
}

addNewClaimStatus.addEventListener('change', function(){
  const options = addNewClaimStatus.value === 'Closed'
    ? subStatusOptions.Closed
    : subStatusOptions.default;
  populateAddNewClaimSubStatus(options);
})

function populateElementsSubStatus(options) {
  elements.subStatus.innerHTML = ''; // clear existing options
  options.forEach(opt => {
    const el = document.createElement('option');
    el.value = opt.value;
    el.textContent = opt.label;
    if (opt.disabled) el.disabled = true;
    if (opt.selected) el.selected = true;
    elements.subStatus.appendChild(el);
  });
}

// Rebuilds the details-dialog sub-status list for the current status, then selects `selectedValue`.
// Called after programmatic changes (populate, Cancel, form.reset) as well as on user `change` events.
function syncElementsSubStatusOptions(selectedValue) {
  populateElementsSubStatus(
    elements.status.value === 'Closed' ? subStatusOptions.Closed : subStatusOptions.default,
  );
  if (selectedValue) {
    const exists = Array.from(elements.subStatus.options).some((opt) => opt.value === selectedValue);
    if (!exists) {
      // Keep an unexpected stored value visible instead of showing a blank select
      const extra = document.createElement('option');
      extra.value = selectedValue;
      extra.textContent = selectedValue;
      elements.subStatus.appendChild(extra);
    }
    elements.subStatus.value = selectedValue;
  }
}

syncElementsSubStatusOptions("");

elements.status.addEventListener('change', function(){
  syncElementsSubStatusOptions("");
})
