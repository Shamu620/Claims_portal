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

function formatDate(dateString) {
  // to be used in displaying intimation_date, date_of_loss, date_fully_documented
  if (!dateString) return "";
  const date = new Date(dateString);
  if (isNaN(date)) return "";
  return new Intl.DateTimeFormat("en-GB").format(date); // en-GB locale outputs DD/MM/YYYY
}

// Helper: Formats a raw number string with commas (e.g., "1000000" -> "1,000,000")
function formatNumberWithCommas(value) {
  if (value === null || value === undefined || value === "") return "";

  // Strip out any non-digit characters except decimals
  const rawValue = value.toString().replace(/[^0-9.]/g, "");
  if (!rawValue) return "";

  // Split integer and decimal parts
  const parts = rawValue.split(".");
  parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");

  // Allow typing one decimal point
  return parts.length > 1 ? `${parts[0]}.${parts[1].slice(0, 2)}` : parts[0];
}

// Escape server text before DataTables writes it with innerHTML.
function escapeCellHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value).replace(/[&<>"']/g, function (ch) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
  });
}

// Map stored category values to display text; unknown values fall back to the raw value.
function changeCategoriesToUserFriendly(category) {
  if (category === "Non_Motor") return "Non-Motor";
  if (category === "Motor") return "Motor";
  if (category === "Credit_Life") return "Credit Life";
  if (category === "Legal") return "Legal";
  return category === null || category === undefined ? "" : String(category);
}

function initTable() {
  if ($.fn.DataTable.isDataTable("#major-table")) {
    $("#major-table").DataTable().clear().destroy();
  }

  const textRender = DataTable.render.text();

  const table = $("#major-table").DataTable({
    serverSide: true,
    processing: true,
    ajax: {
      url: "/Home/api/all-pending-claims/",
      type: "POST",
      data: function (d) {
        // `d` already contains draw, start, length, search.value, order[], columns[]
        d.handler = $("#handler").val();
        d.sub_status = $("#sub-status").val();
        d.branch = $("#branch").val();

        return d;
      },

      dataSrc: function (json) {
        // json here is your full response: { draw, recordsTotal, recordsFiltered, data }
        $("#total-pending-claims").text(json.recordsTotal);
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

      error: function (xhr) {
        console.error("Claim fetch failed (HTTP " + xhr.status + ").");
        alert("Could not load claims. Please Try Again");
      },
    }, //end of ajax

    columns: [
      { data: "name_of_insured", title: "Client", render: textRender },
      {
        data: "category",
        title: "Category",
        render: (data) => escapeCellHtml(changeCategoriesToUserFriendly(data)),
      },
      { data: "underwriter", title: "Underwriter", render: textRender },
      { data: "intimation_date", title: "Intimation Date", render: (data) => formatDate(data) },
      { data: "date_of_loss", title: "Date of Loss", render: (data) => formatDate(data) },
      { data: "days_pending", title: "Days pending", render: textRender },
      { data: "documented", title: "Documented?", render: textRender },
      { data: "date_fully_documented", title: "Date Documented", render: (data) => formatDate(data) },
      { data: "handler", title: "Handler", render: textRender },
      { data: "sub_status", title: "Sub-status", render: textRender },
      { data: "branch", title: "Branch", render: textRender },
      { data: "sum_insured", title: "Sum Insured", render: (data) => formatNumberWithCommas(data) },
    ],

    // Fixed percentage widths so header/body tables never drift apart on zoom.
    // Column indices map 1:1 to the `columns` array above (0 = Client ... 11 = Details).
    autoWidth: false,
    columnDefs: [
      { targets: 0, width: "15%" }, // Client
      { targets: 1, width: "8%" }, // Category
      { targets: 2, width: "9%" }, // Underwriter
      { targets: 3, width: "9%" }, // Intimation Date
      { targets: 4, width: "9%" }, // Date of Loss
      { targets: 5, width: "7%" }, // Days pending
      { targets: 6, width: "5%" }, // Documented?
      { targets: 7, width: "9%" }, // Date Documented
      { targets: 8, width: "7%" }, // Handler
      { targets: 9, width: "8%" }, // Sub-status
      { targets: 10, width: "7%" }, // Branch
      { targets: 11, width: "7%" }, // Details
    ],

    searchDelay: 200,
    pageLength: 100,
    lengthMenu: [100, 120, 140],
    order: [[5, "desc"]],
    scrollCollapse: true,
    scrollX: true,
    paging: true,
    layout: {
      topStart: "pageLength",
      topEnd: null,
      bottomStart: "info",
      bottomEnd: "paging",
    },

    // Row colours: more than 10 days pending -> "old" (amber);
    // more than 15 days pending -> "older" (red). Keep the legend in
    // all_pending_claims.html in sync with these thresholds.
    createdRow(row, data) {
      const days = Number(data.days_pending); // guards against string values
      if (data.days_pending !== null && !isNaN(days) && days > 10) {
        $(row).addClass("old-claim");
      }

      if (data.days_pending !== null && !isNaN(days) && days > 15) {
        $(row).addClass("older-claim");
      }
    },

    initComplete: function () {
      $("#major-table tbody").removeClass("is-skeleton");
      this.api().columns.adjust();
    },
  });

  // Debounced search: one request ~350ms after the user stops typing.
  let searchTimer;
  $("#searching").off("input.pendingSearch").on("input.pendingSearch", function () {
    const value = this.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(function () {
      if (table.search() !== value) {
        table.search(value).draw();
      }
    }, 350);
  });

  $("#handler, #sub-status, #branch").off("change.pendingFilter").on("change.pendingFilter", function () {
    table.draw();
  });

  return table;
}

$(document).ready(function () {
  // Show 6-8 skeleton placeholder rows before the very first AJAX response arrives
  $("#major-table tbody").addClass("is-skeleton");
  initTable();
});

// Category-card navigation is bound once in master_template.js.

let resizeTimer;
$(window).on("resize", function () {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(function () {
    if ($.fn.DataTable.isDataTable("#major-table")) {
      $("#major-table").DataTable().columns.adjust();
    }
  }, 150); // debounce so it's not firing on every pixel of a drag-resize
});
