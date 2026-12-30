function currency(value) {
    const num = Number(value || 0);
    return num.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Return current local date/time as YYYY-MM-DDTHH:mm:ss (no timezone) so server stores and returns same, and display matches. */
function toLocalISOString(d) {
    return shopNowISO(d);  // the shop's clock, not the device's zone (BPS-292)
}

function formatDateTime(value) {
    if (!value) {
        return "-";
    }
    const dt = new Date(value);
    if (Number.isNaN(dt.getTime())) {
        return value;
    }
    return dt.toLocaleString();
}

function valueOrEmpty(value) {
    return value == null ? "" : value;
}

function parseNum(value) {
    const num = Number(value);
    return Number.isFinite(num) ? num : 0;
}

function round2(value) {
    return Math.round((parseNum(value) + Number.EPSILON) * 100) / 100;
}

/** Cash is collected to the whole peso: under 50 centavos rounds down, 50 and up rounds up
 * (₱1,025.45 → ₱1,025, ₱1,025.50 → ₱1,026). GCash, Maya and bank payments stay exact. */
function cashToCollect(total, paymentMethod) {
    const method = String(paymentMethod || "").trim().toUpperCase();
    if (method && method !== "CASH") return round2(total);
    return Math.floor((Math.round(round2(total) * 100) + 50) / 100);
}

// Cash is collected to the whole peso (₱328.90 → ₱329). Bills saved before that rule (2026-11-08) hold the
// exact total as cash; editing one (e.g. adding the payment reference) keeps the exact total, with no change.
function cashExpected(total, cash, paymentMethod) {
    const wholePeso = cashToCollect(total, paymentMethod);
    const exact = round2(total);
    return dom.recordId.value && cash < wholePeso && cash >= exact ? exact : wholePeso;
}

function formatStatusPill(value) {
    const status = String(value || "").toLowerCase();
    const cls = status === "success" ? "status-success" : "status-failed";
    return `<span class="status-pill ${cls}">${status || "-"}</span>`;
}

function paymentStatePill(row) {
    const isProcessed = Boolean(row && row.payment_reference);
    if (!isProcessed && row && row.paid_to_biller) {
        const balance = round2(Number(row.biller_due || 0) - Number(row.paid_to_biller));
        return `<span class="status-pill status-warning" title="Paid ₱${currency(row.paid_to_biller)} to the biller so far">Pending · ₱${currency(balance)} left</span>`;
    }
    const label = isProcessed ? "Processed" : "Pending";
    const cls = isProcessed ? "status-success" : "status-warning";
    return `<span class="status-pill ${cls}">${label}</span>`;
}

function parseDate(value) {
    if (!value) {
        return null;
    }
    const normalized = `${String(value).slice(0, 10)}T00:00:00`;
    const dt = new Date(normalized);
    return Number.isNaN(dt.getTime()) ? null : dt;
}

let kpiAbortController = null;

function showMessage(message, title = "Notice") {
    const dialog = document.getElementById("appMessageDialog");
    const titleEl = document.getElementById("appMessageTitle");
    const textEl = document.getElementById("appMessageText");
    const okBtn = document.getElementById("appMessageOkBtn");
    const closeBtn = document.getElementById("appMessageCloseBtn");
    if (!dialog || !titleEl || !textEl || !okBtn || !closeBtn) {
        alert(message);
        return Promise.resolve();
    }

    titleEl.textContent = title;
    textEl.textContent = message;
    return new Promise((resolve) => {
        let settled = false;
        const done = () => {
            if (settled) return;
            settled = true;
            okBtn.removeEventListener("click", onOk);
            closeBtn.removeEventListener("click", onClose);
            dialog.removeEventListener("close", onClose);
            resolve();
        };
        const onOk = () => {
            dialog.close();
            done();
        };
        const onClose = () => done();

        okBtn.addEventListener("click", onOk);
        closeBtn.addEventListener("click", onClose);
        dialog.addEventListener("close", onClose);
        dialog.showModal();
    });
}

function showConfirm(message, title = "Please Confirm") {
    const dialog = document.getElementById("appConfirmDialog");
    const titleEl = document.getElementById("appConfirmTitle");
    const textEl = document.getElementById("appConfirmText");
    const okBtn = document.getElementById("appConfirmOkBtn");
    const cancelBtn = document.getElementById("appConfirmCancelBtn");
    const closeBtn = document.getElementById("appConfirmCloseBtn");
    if (!dialog || !titleEl || !textEl || !okBtn || !cancelBtn || !closeBtn) {
        return Promise.resolve(window.confirm(message));
    }

    titleEl.textContent = title;
    textEl.textContent = message;
    return new Promise((resolve) => {
        let settled = false;
        const done = (value) => {
            if (settled) return;
            settled = true;
            okBtn.removeEventListener("click", onOk);
            cancelBtn.removeEventListener("click", onCancel);
            closeBtn.removeEventListener("click", onCancel);
            dialog.removeEventListener("close", onCancel);
            resolve(value);
        };
        const onOk = () => {
            dialog.removeEventListener("close", onCancel);
            dialog.close();
            done(true);
        };
        const onCancel = () => {
            dialog.removeEventListener("close", onCancel);
            dialog.close();
            done(false);
        };

        okBtn.addEventListener("click", onOk);
        cancelBtn.addEventListener("click", onCancel);
        closeBtn.addEventListener("click", onCancel);
        dialog.addEventListener("close", onCancel);
        dialog.showModal();
    });
}

const BILLER_CHARGES = window.BILLER_CHARGES || {};
const BILLER_ACCOUNT_DIGITS = window.BILLER_ACCOUNT_DIGITS || {};

const dom = {
    dialog: document.getElementById("recordDialog"),
    form: document.getElementById("recordForm"),
    title: document.getElementById("dialogTitle"),
    recordId: document.getElementById("recordId"),
    currentDateTime: document.getElementById("currentDateTime"),
    txnDate: document.getElementById("txnDate"),
    account: document.getElementById("account"),
    biller: document.getElementById("biller"),
    customerName: document.getElementById("customerName"),
    cpNumber: document.getElementById("cpNumber"),
    billAmt: document.getElementById("billAmt"),
    ownerBill: document.getElementById("ownerBill"),
    ownerBillField: document.getElementById("ownerBillField"),
    lateCharge: document.getElementById("lateCharge"),
    charge: document.getElementById("charge"),
    total: document.getElementById("total"),
    cash: document.getElementById("cash"),
    changeAmt: document.getElementById("changeAmt"),
    dueDate: document.getElementById("dueDate"),
    notes: document.getElementById("notes"),
    reference: document.getElementById("reference"),
    paymentChannel: document.getElementById("paymentChannel"),
    paymentReference: document.getElementById("paymentReference"),
    confirmationReference: document.getElementById("confirmationReference"),
    paymentMethod: document.getElementById("paymentMethod"),
};

const filters = {
    biller: document.getElementById("billerFilter"),
    fromDate: document.getElementById("fromDateFilter"),
    toDate: document.getElementById("toDateFilter"),
    dueStatus: document.getElementById("dueStatusFilter"),
    dueFrom: document.getElementById("dueFromFilter"),
    dueTo: document.getElementById("dueToFilter"),
    status: document.getElementById("statusFilter"),
};
// Filter inputs sent as query parameters (the same for the table, the KPIs, Print, Payment Sheet and SMWD references).
const EXTRA_FILTER_PARAMS = { dueFrom: "due_from", dueTo: "due_to", status: "status" };

// Links from other pages can open Records already filtered, e.g. Reports' Pending: ?status=pending&from=…&to=…
(() => {
    const url = new URLSearchParams(window.location.search);
    if (filters.status && ["pending", "processed"].includes(url.get("status"))) filters.status.value = url.get("status");
    if (filters.fromDate && url.get("from")) filters.fromDate.value = url.get("from");
    if (filters.toDate && url.get("to")) filters.toDate.value = url.get("to");
    if (url.get("review") === "1") document.addEventListener("DOMContentLoaded", () => document.getElementById("openReviewBtn")?.click());
})();

const kpis = {
    visible: document.getElementById("kpiVisibleRecords"),
    processed: document.getElementById("kpiProcessedRecords"),
    pending: document.getElementById("kpiPendingRecords"),
    urgent: document.getElementById("kpiUrgentRecords"),
    scope: document.getElementById("kpiScopeLabel"),
};

function normalizedBillerKey(value) {
    return String(value || "").trim().toUpperCase();
}

function computeCharge(biller, billAmount, txnDate) {
    const amount = round2(billAmount);
    if (amount <= 0) {
        return 0;
    }

    const predefined = BILLER_CHARGES[normalizedBillerKey(biller)];
    if (predefined == null) {
        return 0;
    }

    // The shop's extra charge on every bill from its start date (Settings, BPS-343), on top of either rule.
    const extra = chargeExtraOn(txnDate);
    if (amount <= 3300) {
        return round2(Math.max(Number(predefined), 15) + extra);
    }

    return round2(Math.ceil((amount - 3300) / 1000) * 10 + 15 + extra);
}

function chargeExtraOn(txnDate) {
    const rule = window.BILL_CHARGE_EXTRA;
    if (!rule || !rule.from || !(Number(rule.amount) > 0)) {
        return 0;
    }
    const day = String(txnDate || shopToday()).slice(0, 10);
    return day >= rule.from ? Number(rule.amount) : 0;
}

// Editing a saved bill: its charges were set at entry, so they're kept (and can be typed), not computed
// again. The owner's own bill has no service or late charge.
let loadedPersonal = "";
const isEditing = () => !!dom.recordId.value;
const isOwnerBill = () => !!dom.ownerBill?.checked;

function syncOwnerBill() {
    const owner = isOwnerBill();
    if (owner) {
        dom.charge.value = "0.00";
        dom.lateCharge.value = "0";
    }
    dom.charge.readOnly = !isEditing() || owner;
    dom.lateCharge.readOnly = owner;
}

function recomputeFinancials() {
    const billAmt = round2(dom.billAmt.value);
    const owner = isOwnerBill();
    const lateCharge = owner ? 0 : round2(dom.lateCharge.value);
    const charge = owner ? 0 : isEditing() ? round2(dom.charge.value) : computeCharge(dom.biller.value, billAmt, dom.txnDate.value);
    const total = round2(billAmt + lateCharge + charge);
    const cash = round2(dom.cash.value);
    const change = round2(cash - cashExpected(total, cash, dom.paymentMethod?.value));

    dom.charge.value = charge.toFixed(2);
    dom.total.value = total.toFixed(2);
    dom.changeAmt.value = change.toFixed(2);
}

function updateCurrentDateTime() {
    const now = new Date();
    dom.currentDateTime.textContent = now.toLocaleString();
}

function setCurrentTxnDate() {
    dom.txnDate.value = shopToday();
}

function syncConfirmationReferenceState() {
    if (!dom.confirmationReference || !dom.paymentMethod) {
        return;
    }
    const isCash = String(dom.paymentMethod.value || "").trim().toUpperCase() === "CASH";
    dom.confirmationReference.disabled = isCash;
    if (isCash) {
        dom.confirmationReference.value = "";
    }
}

const table = new DataTable("#recordsTable", {
    processing: true,
    serverSide: true,
    pageLength: 10,
    ajax: {
        url: "/api/records/datatable",
        data: (d) => {
            if (filters.biller.value) {
                d.biller = filters.biller.value;
            } else {
                delete d.biller;
            }

            if (filters.fromDate.value) {
                d.from_date = filters.fromDate.value;
            } else {
                delete d.from_date;
            }

            if (filters.toDate.value) {
                d.to_date = filters.toDate.value;
            } else {
                delete d.to_date;
            }

            if (filters.dueStatus.value) {
                d.due_status = filters.dueStatus.value;
            } else {
                delete d.due_status;
            }
            Object.entries(EXTRA_FILTER_PARAMS).forEach(([key, param]) => {
                if (filters[key]?.value) d[param] = filters[key].value;
                else delete d[param];
            });
        },
    },
    columns: [
        { data: "id", className: "align-center" },
        { data: "txn_datetime", render: formatDateTime },
        { data: "account" },
        { data: "biller" },
        { data: "customer_name" },
        { data: "bill_amt", render: currency, className: "align-right" },
        { data: "due_date", render: (d) => d || "-", className: "align-center" },
        {
            data: null,
            className: "align-center",
            render: (row) => paymentStatePill(row),
        },
        { data: "reference", render: (d) => d || "" },
        {
            data: null,
            orderable: false,
            searchable: false,
            className: "align-center",
            render: (row) => `
                <div class="action-row">
                    <button type="button" class="btn btn-secondary" onclick="openEdit(${row.id})">Edit</button>
                    <button type="button" class="btn btn-danger" onclick="removeRecord(${row.id})">Delete</button>
                </div>
            `,
        },
    ],
    order: [[1, "desc"]],
});

// Sort: the same as clicking a column header (the two stay in step); Print and Payment Sheet follow it.
const sortSelect = document.getElementById("sortOrder");
function tableSort() {
    // DataTables gives [[column, dir], ...], or [column, dir] right after table.order([column, dir]).
    const order = table.order();
    const [column, dir] = (Array.isArray(order[0]) ? order[0] : order.length ? order : null) || [1, "desc"];
    return { sort: table.column(column).dataSrc(), dir };
}
function addSortParams(params) {
    const { sort, dir } = tableSort();
    if (typeof sort === "string") {
        params.set("sort", sort);
        params.set("sort_dir", dir === "desc" ? "desc" : "asc");
    }
    return params;
}
function syncSortSelect() {
    if (!sortSelect) return;
    const { sort, dir } = tableSort();
    const value = `${sort}:${dir}`;
    const known = Array.from(sortSelect.options).some((o) => o.value === value);
    const custom = sortSelect.querySelector('option[value="custom"]');
    custom.hidden = known;
    sortSelect.value = known ? value : "custom";
}
sortSelect?.addEventListener("change", () => {
    const [sort, dir] = sortSelect.value.split(":");
    const column = table.columns().dataSrc().toArray().indexOf(sort);
    if (column >= 0) table.order([column, dir]).draw();
});
table.on("order", syncSortSelect);
syncSortSelect();

// Totals of everything matching the filters and search (all pages), sent with each page of the table.
const recordsTotals = document.getElementById("recordsTotals");
table.on("xhr", (event, settings, json) => {
    const t = json?.totals;
    if (!recordsTotals || !t) return;
    recordsTotals.innerHTML =
        `<strong>Total of ${t.count.toLocaleString()} filtered bill${t.count === 1 ? "" : "s"}:</strong> ` +
        `bill amount ₱${currency(t.bill_amt)} · late charges ₱${currency(t.late_charge)} · ` +
        `service charges ₱${currency(t.charge)} · <strong>total ₱${currency(t.total)}</strong>`;
});

// SMWD references: look up the pending STA MARIA WATER bills on SMWD's Billing Inquiry, preview, then apply.
const smwd = {
    dialog: document.getElementById("smwdDialog"),
    body: document.getElementById("smwdBody"),
    status: document.getElementById("smwdStatus"),
    apply: document.getElementById("smwdApplyBtn"),
    channel: document.getElementById("smwdChannel"),
    items: [],
};
const escapeText = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
function renderSmwd() {
    smwd.body.innerHTML = smwd.items
        .map((item, i) => `<tr>
            <td>${item.smwd_reference ? `<input type="checkbox" data-smwd="${i}" ${item.matched ? "checked" : ""} aria-label="Apply ${escapeText(item.smwd_reference)}">` : ""}</td>
            <td>${escapeText(item.id_number)}</td>
            <td>${escapeText(item.customer_name)}<div class="status-text">${escapeText(item.reference)} · ${escapeText(item.txn_date)}</div></td>
            <td class="align-right">${currency(item.bill_amt)}</td>
            <td>${escapeText(item.smwd_reference || "")}</td>
            <td class="align-right">${item.amount_paid == null ? "" : currency(item.amount_paid)}</td>
            <td>${escapeText((item.date_paid || "").replace("T", " "))}</td>
            <td>${item.matched ? "<strong>✓ Matched</strong>" : escapeText(item.reason)}</td>
        </tr>`)
        .join("") || '<tr><td colspan="8">No pending STA MARIA WATER bills match the filters.</td></tr>';
    updateSmwdApply();
}
function smwdChecked() {
    return Array.from(smwd.body.querySelectorAll("[data-smwd]:checked")).map((el) => smwd.items[Number(el.dataset.smwd)]);
}
function updateSmwdApply() {
    const count = smwdChecked().length;
    smwd.apply.disabled = !count;
    smwd.apply.textContent = count ? `Apply ${count} reference${count === 1 ? "" : "s"}` : "Apply checked references";
}
smwd.body?.addEventListener("change", updateSmwdApply);
document.getElementById("smwdCloseBtn")?.addEventListener("click", () => smwd.dialog.close());
document.getElementById("smwdRefsBtn")?.addEventListener("click", async () => {
    if (!/STA MARIA WATER/i.test(filters.biller?.value || "")) {
        await showMessage("Choose the biller STA MARIA WATER in the filters first. Only its pending bills are looked up.", "SMWD References");
        return;
    }
    const params = buildFilterParams();
    params.delete("status"); // always the pending ones
    const search = table.search();
    if (search) params.set("search", search);
    smwd.items = [];
    smwd.body.innerHTML = "";
    smwd.apply.disabled = true;
    smwd.apply.textContent = "Checking SMWD…";
    smwd.status.textContent = "Checking the pending bills on SMWD's Billing Inquiry, 3 at a time… about a second per bill.";
    smwd.dialog.showModal();
    try {
        const response = await fetch(`/api/records/smwd/preview?${params}`, { method: "POST" });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || "Couldn't check SMWD");
        smwd.items = data.items || [];
        const matched = smwd.items.filter((i) => i.matched).length;
        smwd.status.textContent =
            `${matched} of ${smwd.items.length} pending bill${smwd.items.length === 1 ? "" : "s"} matched a payment at SMWD.` +
            (data.pending > data.checked ? ` Only the first ${data.checked} of ${data.pending} were checked; run it again after applying.` : "") +
            " Matched ones are checked; nothing is saved until you apply.";
        renderSmwd();
    } catch (err) {
        smwd.status.textContent = err.message;
        updateSmwdApply();
    }
});
smwd.apply?.addEventListener("click", async () => {
    const items = smwdChecked().map((item) => ({ id: item.id, reference: item.smwd_reference }));
    if (!items.length) return;
    smwd.apply.disabled = true;
    try {
        const response = await fetch("/api/records/smwd/apply", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ items, channel: smwd.channel.value }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || "Couldn't save the references");
        smwd.dialog.close();
        table.ajax.reload(null, false);
        await showMessage(
            `${data.applied} bill${data.applied === 1 ? "" : "s"} now processed with SMWD's reference.` +
                (data.skipped ? ` ${data.skipped} skipped (no longer pending).` : ""),
            "SMWD References",
        );
    } catch (err) {
        smwd.status.textContent = err.message;
        updateSmwdApply();
    }
});

// Sheet references: rows typed in the Google Sheet's PAYMENT REFERENCES tab (the backup never replaces it).
const sheetRefs = {
    dialog: document.getElementById("sheetRefsDialog"),
    body: document.getElementById("sheetRefsBody"),
    status: document.getElementById("sheetRefsStatus"),
    apply: document.getElementById("sheetRefsApplyBtn"),
    channel: document.getElementById("sheetRefsChannel"),
    items: [],
};
const SHEET_CHANNEL_NAMES = { CASH: "Cash", GCASH: "GCash", MAYA: "Maya", BAYAD: "Bayad", BPI_CC: "BPICC", BPI: "BPI" };
function renderSheetRefs() {
    sheetRefs.body.innerHTML = sheetRefs.items
        .map((item, i) => {
            const canApply = item.state === "ready" || item.state === "warn";
            const result = item.state === "ready" ? "<strong>✓ Ready</strong>" : escapeText(item.reason);
            const bill = item.id ? `${escapeText(item.customer_name)}<div class="status-text">${escapeText(item.biller)} · ${escapeText(item.account)} · ${escapeText(item.txn_date)}</div>` : "";
            return `<tr>
                <td>${canApply ? `<input type="checkbox" data-sheet-ref="${i}" ${item.state === "ready" ? "checked" : ""} aria-label="Apply row ${item.row}">` : ""}</td>
                <td>${item.row}</td>
                <td>${escapeText(item.bps_reference)}</td>
                <td>${bill}</td>
                <td class="align-right">${item.bill_amt == null ? "" : currency(item.bill_amt)}</td>
                <td>${escapeText(item.payment_reference)}</td>
                <td>${item.channel ? escapeText(SHEET_CHANNEL_NAMES[item.channel] || item.channel) : escapeText(item.channel_typed) || '<span class="status-text">(chosen below)</span>'}</td>
                <td>${result}</td>
            </tr>`;
        })
        .join("") || '<tr><td colspan="8">No new rows in the PAYMENT REFERENCES tab.</td></tr>';
    updateSheetRefsApply();
}
// Rows the sheet skipped because STATUS holds something BPS didn't write there (often the channel, one column too far).
function sheetRefsSkippedHtml(skipped) {
    if (!skipped.length) return "";
    const shown = skipped.slice(0, 5).map((s) => `row ${s.row} (${s.status})`).join(", ");
    const more = skipped.length > 5 ? ` and ${skipped.length - 5} more` : "";
    const n = skipped.length === 1 ? "1 row was" : `${skipped.length} rows were`;
    return `<strong>⚠ ${n} skipped: STATUS has something BPS didn't write there: ${escapeText(shown)}${more}. STATUS is for BPS's DONE; put the channel in CHANNEL, clear STATUS, then try again.</strong><br>`;
}
function sheetRefsChecked() {
    return Array.from(sheetRefs.body.querySelectorAll("[data-sheet-ref]:checked")).map((el) => sheetRefs.items[Number(el.dataset.sheetRef)]);
}
function updateSheetRefsApply() {
    const count = sheetRefsChecked().length;
    const done = sheetRefs.items.filter((i) => i.state === "done").length;
    sheetRefs.apply.disabled = !count && !done;
    sheetRefs.apply.textContent = count ? `Apply ${count} reference${count === 1 ? "" : "s"}` : done ? "Mark done rows in the sheet" : "Apply checked references";
}
sheetRefs.body?.addEventListener("change", updateSheetRefsApply);
document.getElementById("sheetRefsCloseBtn")?.addEventListener("click", () => sheetRefs.dialog.close());
document.getElementById("sheetRefsBtn")?.addEventListener("click", async () => {
    sheetRefs.items = [];
    sheetRefs.body.innerHTML = "";
    sheetRefs.apply.disabled = true;
    sheetRefs.apply.textContent = "Reading the sheet…";
    sheetRefs.status.textContent = "Reading the PAYMENT REFERENCES tab of your Google Sheet…";
    sheetRefs.dialog.showModal();
    try {
        const response = await fetch("/api/records/sheet-references/preview", { method: "POST" });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || "Couldn't read the Google Sheet");
        sheetRefs.items = data.items || [];
        const ready = sheetRefs.items.filter((i) => i.state === "ready").length;
        const found = sheetRefs.items.length
            ? `${ready} of ${sheetRefs.items.length} new row${sheetRefs.items.length === 1 ? "" : "s"} ready. Ready ones are checked; nothing is saved until you apply. Applied rows are marked DONE in the sheet.`
            : "No new references. In the Google Sheet's PAYMENT REFERENCES tab (it lists the pending bills after each backup), type the payment reference and channel beside each bill; rows marked DONE are skipped.";
        sheetRefs.status.innerHTML = sheetRefsSkippedHtml(data.skipped || []) + escapeText(found);
        renderSheetRefs();
    } catch (err) {
        sheetRefs.status.textContent = err.message;
        updateSheetRefsApply();
    }
});
sheetRefs.apply?.addEventListener("click", async () => {
    const items = sheetRefsChecked().map(({ row, bps_reference, payment_reference, channel }) => ({ row, bps_reference, payment_reference, channel }));
    const done_rows = sheetRefs.items.filter((i) => i.state === "done").map(({ row, bps_reference }) => ({ row, bps_reference }));
    if (!items.length && !done_rows.length) return;
    sheetRefs.apply.disabled = true;
    sheetRefs.status.textContent = "Saving…";
    try {
        const response = await fetch("/api/records/sheet-references/apply", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ items, done_rows, channel: sheetRefs.channel.value }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || "Couldn't save the references");
        sheetRefs.dialog.close();
        table.ajax.reload(null, false);
        await showMessage(
            `${data.applied} bill${data.applied === 1 ? "" : "s"} now processed with the sheet's reference.` +
                (data.skipped ? ` ${data.skipped} skipped (no longer pending).` : "") +
                (data.sheet_error ? ` The rows couldn't be marked DONE in the sheet (${data.sheet_error}); mark them by hand.` : ""),
            "Sheet References",
        );
    } catch (err) {
        sheetRefs.status.textContent = err.message;
        updateSheetRefsApply();
    }
});

// Payment sheet: the bills of one biller to pay at the biller in cash (choose the biller, usually Status: Pending).
document.getElementById("paymentSheetBtn")?.addEventListener("click", async () => {
    if (!filters.biller?.value) {
        await showMessage("Choose a biller first: a payment sheet is for one biller (e.g. STA MARIA WATER, Status: Pending).", "Payment Sheet");
        return;
    }
    const params = addSortParams(buildFilterParams());
    const search = table.search();
    if (search) params.set("search", search);
    window.open(`/admin/records/payment-sheet?${params}`, "_blank");
});

// Print: every bill matching the filters and search (not just this page), in the table's sort, with the totals.
document.getElementById("printRecordsBtn")?.addEventListener("click", () => {
    const params = addSortParams(buildFilterParams());
    const search = table.search();
    if (search) params.set("search", search);
    window.open(`/admin/records/print?${params}`, "_blank");
});

async function updateRecordsKpis() {
    if (kpiAbortController) {
        kpiAbortController.abort();
    }
    kpiAbortController = new AbortController();
    const params = new URLSearchParams();
    if (filters.biller?.value) params.set("biller", filters.biller.value);
    if (filters.fromDate?.value) params.set("from_date", filters.fromDate.value);
    if (filters.toDate?.value) params.set("to_date", filters.toDate.value);
    if (filters.dueStatus?.value) params.set("due_status", filters.dueStatus.value);
    Object.entries(EXTRA_FILTER_PARAMS).forEach(([key, param]) => filters[key]?.value && params.set(param, filters[key].value));
    const url = `/api/admin/records/kpis${params.toString() ? `?${params.toString()}` : ""}`;

    try {
        const response = await fetch(url, { signal: kpiAbortController.signal });
        if (!response.ok) {
            return;
        }
        const data = await response.json();
        if (kpis.visible) kpis.visible.textContent = String(data.visible_records ?? 0);
        if (kpis.processed) kpis.processed.textContent = String(data.processed_records ?? 0);
        if (kpis.pending) kpis.pending.textContent = String(data.pending_records ?? 0);
        if (kpis.urgent) kpis.urgent.textContent = String(data.urgent_records ?? 0);
        if (kpis.scope) kpis.scope.textContent = data.default_scope ? "Scope: Current month" : "Scope: Filtered";
    } catch (err) {
        if (err && err.name === "AbortError") {
            return;
        }
    }
}

table.on("draw", updateRecordsKpis);

const usersDialog = document.getElementById("usersDialog");
const openUsersBtn = document.getElementById("openUsersBtn");
const closeUsersBtn = document.getElementById("closeUsersBtn");
const openAddUserBtn = document.getElementById("openAddUserBtn");
const addUserDialog = document.getElementById("addUserDialog");
const closeAddUserBtn = document.getElementById("closeAddUserBtn");
const cancelAddUserBtn = document.getElementById("cancelAddUserBtn");
const addUserForm = document.getElementById("addUserForm");
const addUserFirstName = document.getElementById("addUserFirstName");
const addUserLastName = document.getElementById("addUserLastName");
const addUserPhone = document.getElementById("addUserPhone");
const addUserPin = document.getElementById("addUserPin");
const addUserRole = document.getElementById("addUserRole");
const usersList = document.getElementById("usersList");
const usersSearch = document.getElementById("usersSearch");
const usersSummary = document.getElementById("usersSummary");
const usersFilter = document.querySelector("#usersDialog .people-filter");
let allUsers = [];
let usersRole = "";

function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Names are saved in capitals; show them the way people write them.
function displayName(value) {
    return String(value || "").toLowerCase().replace(/(^|[\s'-])\p{L}/gu, (m) => m.toUpperCase());
}

function displayPhone(value) {
    const d = String(value || "");
    return /^\d{11}$/.test(d) ? `${d.slice(0, 4)} ${d.slice(4, 7)} ${d.slice(7)}` : d;
}

function joinedOn(value) {
    const dt = value ? new Date(value) : null;
    return dt && !Number.isNaN(dt.getTime())
        ? dt.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })
        : "";
}

function userRow(u) {
    const first = displayName(u.first_name);
    const last = displayName(u.last_name);
    const initials = `${first.charAt(0)}${last.charAt(0)}` || "?";
    const role = String(u.role || "").toLowerCase();
    let access = "";
    if (role === "encoder") {
        access = u.access && u.access.length
            ? u.access.map((a) => `<span class="people-chip">${esc(a)}</span>`).join("")
            : `<span class="people-muted">Shop sales only</span>`;
    }
    return `<li class="people-row">
        <span class="people-avatar people-avatar-${esc(role)}" aria-hidden="true">${esc(initials)}</span>
        <div class="people-main">
            <strong>${esc(`${first} ${last}`.trim())}</strong>
            <span class="people-phone">${esc(displayPhone(u.phone))}</span>
        </div>
        <div class="people-access">${access}</div>
        <div class="people-meta">
            <span class="people-role people-role-${esc(role)}">${esc(role ? role.charAt(0).toUpperCase() + role.slice(1) : "")}</span>
            <span class="people-muted">Since ${esc(joinedOn(u.created_at))}</span>
        </div>
    </li>`;
}

function renderUsers() {
    if (!usersList) return;
    const q = (usersSearch?.value || "").trim().toLowerCase();
    const digits = q.replace(/\D/g, "");
    const shown = allUsers.filter((u) => {
        if (usersRole && u.role !== usersRole) return false;
        if (!q) return true;
        const name = `${u.first_name} ${u.last_name}`.toLowerCase();
        return name.includes(q) || (digits && String(u.phone || "").includes(digits));
    });
    usersList.innerHTML = shown.length
        ? shown.map(userRow).join("")
        : `<li class="people-empty">${allUsers.length ? "No one matches." : "No users yet. Add an encoder to get started."}</li>`;
}

function updateUserCounts() {
    const encoders = allUsers.filter((u) => u.role === "encoder").length;
    const customers = allUsers.filter((u) => u.role === "customer").length;
    document.getElementById("usersCountAll").textContent = allUsers.length;
    document.getElementById("usersCountEncoder").textContent = encoders;
    document.getElementById("usersCountCustomer").textContent = customers;
    if (usersSummary) {
        usersSummary.textContent = `${encoders} encoder${encoders === 1 ? "" : "s"} · ${customers} customer${customers === 1 ? "" : "s"}`;
    }
}

async function loadUsers() {
    try {
        const response = await fetch("/api/admin/users");
        if (!response.ok) throw new Error();
        allUsers = (await response.json()).users || [];
        updateUserCounts();
        renderUsers();
    } catch {
        if (usersSummary) usersSummary.textContent = "Couldn't load the users. Try again.";
    }
}

if (usersDialog && openUsersBtn && closeUsersBtn) {
    openUsersBtn.addEventListener("click", () => {
        usersDialog.showModal();
        loadUsers();
    });
    closeUsersBtn.addEventListener("click", () => usersDialog.close());
    usersSearch?.addEventListener("input", renderUsers);
    usersFilter?.addEventListener("click", (event) => {
        const btn = event.target.closest("button[data-role]");
        if (!btn) return;
        usersRole = btn.dataset.role;
        usersFilter.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === btn));
        renderUsers();
    });
}

function chooseAddUserRole(role) {
    if (addUserRole) addUserRole.value = role;
    addUserDialog?.querySelectorAll(".people-roles button").forEach((b) => {
        const on = b.dataset.role === role;
        b.classList.toggle("on", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
    });
}

function resetAddUserForm() {
    if (!addUserForm) {
        return;
    }
    addUserForm.reset();
    chooseAddUserRole("encoder");
}

if (openAddUserBtn && addUserDialog && closeAddUserBtn) {
    openAddUserBtn.addEventListener("click", () => {
        resetAddUserForm();
        addUserDialog.showModal();
        addUserFirstName?.focus();
    });
    closeAddUserBtn.addEventListener("click", () => addUserDialog.close());
    cancelAddUserBtn?.addEventListener("click", () => addUserDialog.close());
    addUserDialog.querySelector(".people-roles")?.addEventListener("click", (event) => {
        const btn = event.target.closest("button[data-role]");
        if (btn) chooseAddUserRole(btn.dataset.role);
    });
}

async function saveUser(event) {
    event.preventDefault();
    const payload = {
        first_name: (addUserFirstName?.value || "").trim(),
        last_name: (addUserLastName?.value || "").trim(),
        phone: (addUserPhone?.value || "").trim(),
        pin: (addUserPin?.value || "").trim(),
        role: (addUserRole?.value || "").trim(),
    };

    if (!payload.first_name || !payload.last_name || !payload.phone || !payload.pin || !payload.role) {
        await showMessage("All fields are required.", "Validation");
        return;
    }

    const response = await fetch("/api/admin/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });
    if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        await showMessage(err.detail || "Unable to save user.", "Save Failed");
        return;
    }

    addUserDialog.close();
    await loadUsers();
    await showMessage("User saved.", "Saved");
}

if (addUserForm) {
    addUserForm.addEventListener("submit", saveUser);
}

function clearForm() {
    dom.form.reset();
    dom.recordId.value = "";
    setCurrentTxnDate();
    updateCurrentDateTime();
    dom.billAmt.value = "0";
    if (billerPay.section) billerPay.section.hidden = true;
    loadedPersonal = "";
    if (dom.ownerBill) dom.ownerBill.checked = false;
    if (dom.ownerBillField) dom.ownerBillField.hidden = true;
    syncOwnerBill();
    dom.lateCharge.value = "0";
    dom.cash.value = "0";
    dom.reference.value = "";
     if (dom.paymentReference) {
        dom.paymentReference.value = "";
    }
    if (dom.confirmationReference) {
        dom.confirmationReference.value = "";
    }
    if (dom.paymentMethod) {
        dom.paymentMethod.value = "";
    }
    if (dom.paymentChannel) {
        dom.paymentChannel.value = "";
    }
    syncConfirmationReferenceState();
    recomputeFinancials();
}

/** Lookup by account only; if found, fill biller, name, phone. If not, show message so user can enter details (saved to customer DB on save). */
async function lookupAccountDetails() {
    const account = dom.account.value.trim();
    if (!account) {
        return;
    }

    const params = new URLSearchParams({ account });
    const response = await fetch(`/api/customers/lookup?${params}`);
    if (!response.ok) {
        if (response.status === 404) {
            alert("Account does not exist. You may enter the details below.");
        }
        return;
    }

    const data = await response.json();
    dom.biller.value = valueOrEmpty(data.biller);
    dom.customerName.value = valueOrEmpty(data.customer_name);
    dom.cpNumber.value = valueOrEmpty(data.phone);
    recomputeFinancials();
}

function openCreate() {
    clearForm();
    dom.title.textContent = "Payment Entry";
    dom.dialog.showModal();
}

async function openEdit(id) {
    const response = await fetch(`/api/records/${id}`);
    if (!response.ok) {
        await showMessage("Unable to load record.", "Load Failed");
        return;
    }

    const data = await response.json();
    dom.title.textContent = "Edit Payment Entry";
    dom.recordId.value = data.id;
    dom.txnDate.value = valueOrEmpty(data.txn_date);
    dom.account.value = valueOrEmpty(data.account);
    dom.biller.value = valueOrEmpty(data.biller);
    dom.customerName.value = valueOrEmpty(data.customer_name);
    dom.cpNumber.value = valueOrEmpty(data.cp_number);
    dom.billAmt.value = valueOrEmpty(data.bill_amt);
    dom.lateCharge.value = valueOrEmpty(data.late_charge);
    dom.charge.value = round2(data.charge).toFixed(2);  // as set at entry; not computed again
    loadedPersonal = data.personal || "";
    if (dom.ownerBill) dom.ownerBill.checked = !!loadedPersonal;
    if (dom.ownerBillField) dom.ownerBillField.hidden = false;
    syncOwnerBill();
    dom.cash.value = valueOrEmpty(data.cash);
    dom.dueDate.value = valueOrEmpty(data.due_date);
    dom.notes.value = valueOrEmpty(data.notes);
    dom.reference.value = valueOrEmpty(data.reference);
    if (dom.paymentReference) {
        dom.paymentReference.value = valueOrEmpty(data.payment_reference);
    }
    if (dom.confirmationReference) {
        dom.confirmationReference.value = valueOrEmpty(data.confirmation_reference);
    }
    if (dom.paymentMethod) {
        dom.paymentMethod.value = valueOrEmpty(data.payment_method || "");
    }
    if (dom.paymentChannel) {
        dom.paymentChannel.value = valueOrEmpty(data.payment_channel || "");
    }
    syncConfirmationReferenceState();
    updateCurrentDateTime();
    recomputeFinancials();
    loadBillerPayments(data.id);
    showPaymentCorrection(data);

    dom.dialog.showModal();
}

async function removeRecord(id) {
    const confirmed = await showConfirm("Delete this record?", "Delete Record");
    if (!confirmed) {
        return;
    }

    const response = await fetch(`/api/records/${id}`, { method: "DELETE" });
    if (!response.ok) {
        await showMessage("Delete failed. Please try again.", "Delete Failed");
        return;
    }

    table.ajax.reload(null, false);
}

// ---------- Payments to the biller a part at a time (the bill stays Pending until fully paid) ----------
const billerPay = {
    section: document.getElementById("billerPayments"),
    summary: document.getElementById("billerPaymentsSummary"),
    body: document.getElementById("billerPaymentsBody"),
    amount: document.getElementById("bpAmount"),
    date: document.getElementById("bpDate"),
    referenceInput: document.getElementById("bpReference"),
    channel: document.getElementById("bpChannel"),
    add: document.getElementById("bpAdd"),
    recordId: null,
    inParts: false, // has payments: the payment reference follows them (set when fully paid)
    reference: "",
};

function renderBillerPayments(data) {
    billerPay.inParts = data.items.length > 0;
    if (billerPay.inParts && correction.section) correction.section.hidden = true; // paid in parts: change its payments
    billerPay.reference = data.payment_reference || "";
    billerPay.body.innerHTML = data.items.length
        ? data.items
              .map(
                  (p) => `<tr><td>${escapeText(p.paid_on)}</td><td class="align-right">${currency(p.amount)}</td>
                    <td>${escapeText(p.reference)}</td><td>${escapeText(p.channel)}</td>
                    <td><button type="button" class="btn btn-small" data-bp-delete="${p.id}">Remove</button></td></tr>`,
              )
              .join("")
        : '<tr><td colspan="5">None yet. Paying the biller a part at a time? Add each payment here.</td></tr>';
    const status = data.items.length && data.balance <= 0 ? "Fully paid: Processed." : data.items.length ? "Pending until the balance is zero." : "";
    billerPay.summary.textContent =
        `The biller is owed ₱${currency(data.due)} (the bill amount, without charges). Paid ₱${currency(data.paid)}, balance ₱${currency(data.balance)}. ${status}`;
    document.getElementById("billerPaymentForm").hidden = data.items.length > 0 && data.balance <= 0;
    if (dom.paymentReference) {
        // While it's paid in parts, the payment reference is set from the payments (when fully paid).
        if (billerPay.inParts) dom.paymentReference.value = billerPay.reference;
        dom.paymentReference.readOnly = billerPay.inParts;
    }
    if (billerPay.inParts && data.balance <= 0 && dom.paymentChannel && data.payment_channel) {
        dom.paymentChannel.value = data.payment_channel;  // set by the last payment
    }
    billerPay.amount.value = "";
    billerPay.amount.placeholder = data.balance > 0 ? `up to ${currency(data.balance)}` : "";
}

async function loadBillerPayments(recordId) {
    billerPay.recordId = recordId;
    billerPay.inParts = false;
    if (dom.paymentReference) dom.paymentReference.readOnly = false;
    if (!billerPay.section) return;
    billerPay.section.hidden = true;
    try {
        const response = await fetch(`/api/records/${recordId}/payments`);
        if (!response.ok || billerPay.recordId !== recordId) return;
        renderBillerPayments(await response.json());
        billerPay.date.value = shopToday();
        billerPay.referenceInput.value = "";
        billerPay.channel.value = dom.paymentChannel?.value || "";
        billerPay.section.hidden = false;
    } catch (err) {
        /* the rest of the edit still works */
    }
}

async function billerPaymentRequest(url, options) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        await showMessage(typeof data.detail === "string" ? data.detail : "Could not save the payment.", "Payments to the biller");
        return null;
    }
    renderBillerPayments(data);
    table.ajax.reload(null, false);
    return data;
}

if (billerPay.add) {
    billerPay.add.addEventListener("click", async () => {
        const amount = round2(billerPay.amount.value);
        if (amount <= 0) return showMessage("Enter the amount paid to the biller.", "Payments to the biller");
        billerPay.add.disabled = true;
        try {
            const ok = await billerPaymentRequest(`/api/records/${billerPay.recordId}/payments`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    amount,
                    paid_on: billerPay.date.value || null,
                    reference: billerPay.referenceInput.value.trim() || null,
                    channel: billerPay.channel.value || null,
                }),
            });
            if (ok) billerPay.referenceInput.value = "";
        } finally {
            billerPay.add.disabled = false;
        }
    });
    billerPay.body.addEventListener("click", async (event) => {
        const btn = event.target.closest("[data-bp-delete]");
        if (!btn) return;
        const confirmed = await showConfirm("Remove this payment to the biller?", "Payments to the biller");
        if (!confirmed) return;
        await billerPaymentRequest(`/api/records/${billerPay.recordId}/payments/${btn.dataset.bpDelete}`, { method: "DELETE" });
    });
}

// ---------- Correct payment to biller: when, from where and how much really left (BPS-335) ----------
const correction = {
    section: document.getElementById("paymentCorrection"),
    summary: document.getElementById("pcSummary"),
    paidAt: document.getElementById("pcPaidAt"),
    channel: document.getElementById("pcChannel"),
    payout: document.getElementById("pcPayout"),
    reason: document.getElementById("pcReason"),
    save: document.getElementById("pcSave"),
    recordId: null,
};
const toInputDateTime = (value) => String(value || "").replace(" ", "T").slice(0, 16);

function showPaymentCorrection(data) {
    if (!correction.section) return;
    correction.recordId = data.id;
    const processed = !!String(data.payment_reference || "").trim() && !!data.settled_at;
    correction.section.hidden = !processed;
    if (!processed) return;
    const when = toInputDateTime(data.settled_at).replace("T", " ");
    const payout = data.biller_payout == null ? "not recorded" : `₱${currency(data.biller_payout)}`;
    correction.summary.textContent = `Recorded as paid to the biller on ${when} from ${data.payment_channel || "(no channel)"}: ${payout} left the shop.`;
    correction.paidAt.value = toInputDateTime(shopNowISO());
    correction.channel.value = data.payment_channel || "";
    correction.payout.value = data.biller_payout == null ? "" : round2(data.biller_payout).toFixed(2);
    correction.reason.value = "";
}

if (correction.save) {
    correction.save.addEventListener("click", async () => {
        const payout = round2(correction.payout.value);
        if (!correction.paidAt.value) return showMessage("Enter the date and time it was paid to the biller.", "Correct payment");
        if (!correction.channel.value) return showMessage("Choose what it was paid from.", "Correct payment");
        if (payout <= 0) return showMessage("Enter the amount that left the shop for it.", "Correct payment");
        if (correction.reason.value.trim().length < 5) return showMessage("Say why it's corrected (kept in the audit log).", "Correct payment");
        const ok = await showConfirm(
            `Record it as paid on ${correction.paidAt.value.replace("T", " ")} from ${correction.channel.value}, ₱${currency(payout)}? End of day changes for the old and the new day.`,
            "Correct payment",
        );
        if (!ok) return;
        correction.save.disabled = true;
        try {
            const response = await fetch(`/api/records/${correction.recordId}/payment-correction`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    paid_at: correction.paidAt.value,
                    channel: correction.channel.value,
                    payout,
                    payment_reference: dom.paymentReference?.value.trim() || null,
                    reason: correction.reason.value.trim(),
                }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                return showMessage(typeof data.detail === "string" ? data.detail : "Could not save the correction.", "Correct payment");
            }
            // The edit form shows what's saved now, so its Save doesn't put the old values back.
            if (dom.paymentChannel) dom.paymentChannel.value = data.payment_channel || "";
            if (dom.paymentReference) dom.paymentReference.value = data.payment_reference || "";
            dom.notes.value = data.notes || "";
            showPaymentCorrection(data);
            table.ajax.reload(null, false);
            await showMessage("Payment to the biller corrected.", "Correct payment");
        } finally {
            correction.save.disabled = false;
        }
    });
}

function payloadFromForm() {
    syncConfirmationReferenceState();
    recomputeFinancials();
    return {
        txn_datetime: toLocalISOString(),
        txn_date: dom.txnDate.value,
        account: dom.account.value.trim(),
        biller: dom.biller.value.trim(),
        customer_name: dom.customerName.value.trim(),
        cp_number: dom.cpNumber.value.trim(),
        bill_amt: round2(dom.billAmt.value),
        // Editing: the owner's own bill ("shop" stays from shop funds) or a customer's ("").
        ...(isEditing() ? { personal: isOwnerBill() ? (loadedPersonal === "shop" ? "shop" : "paid") : "" } : {}),
        late_charge: round2(dom.lateCharge.value),
        charge: round2(dom.charge.value),
        total: round2(dom.total.value),
        cash: round2(dom.cash.value),
        change_amt: round2(dom.changeAmt.value),
        due_date: dom.dueDate.value || null,
        notes: dom.notes.value.trim() || null,
        reference: dom.reference.value.trim() || null,
        payment_channel: dom.paymentChannel ? (dom.paymentChannel.value || null) : null,
        payment_reference: dom.paymentReference ? dom.paymentReference.value.trim() || null : null,
        ...(billerPay.inParts ? { payment_reference: billerPay.reference || null } : {}),
        confirmation_reference: dom.confirmationReference ? dom.confirmationReference.value.trim() || null : null,
        payment_method: dom.paymentMethod ? (dom.paymentMethod.value || null) : null,
    };
}

function validatePayload(payload) {
    if (!payload.txn_date) {
        showMessage("Transaction date is required.", "Validation");
        return false;
    }

    if (payload.cp_number && !/^\d{11}$/.test(payload.cp_number)) {
        showMessage("CP number must be exactly 11 digits.", "Validation");
        return false;
    }

    if (!payload.account) {
        showMessage("Account is required.", "Validation");
        return false;
    }

    if (BILLER_CHARGES[normalizedBillerKey(payload.biller)] == null) {
        showMessage("Biller rule is not configured. Please update Settings.", "Validation");
        return false;
    }
    const requiredDigits = BILLER_ACCOUNT_DIGITS[normalizedBillerKey(payload.biller)];
    if (requiredDigits != null) {
        const accountDigits = String(payload.account || "").replace(/\D/g, "");
        if (accountDigits.length !== Number(requiredDigits)) {
            showMessage(
                `Account must be exactly ${requiredDigits} digits for ${payload.biller}.`,
                "Validation"
            );
            return false;
        }
    }

    if (!payload.due_date) {
        showMessage("Due date is required.", "Validation");
        return false;
    }

    if (payload.bill_amt <= 0) {
        showMessage("Bill amount is required.", "Validation");
        return false;
    }

    const toCollect = cashExpected(payload.total, payload.cash, payload.payment_method);
    if (payload.personal !== "shop" && payload.cash < toCollect) {
        showMessage(`Cash must be at least ${toCollect.toFixed(2)}.`, "Validation");
        return false;
    }

    return true;
}

async function saveRecord(event) {
    if (event) {
        event.preventDefault();
    }

    const id = dom.recordId.value;
    const method = id ? "PUT" : "POST";
    const endpoint = id ? `/api/records/${id}` : "/api/records";
    const payload = payloadFromForm();

    if (!validatePayload(payload)) {
        return;
    }

    const response = await fetch(endpoint, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });

    if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        if (Array.isArray(err.detail)) {
            const messages = err.detail
                .map((item) => item.msg)
                .filter(Boolean)
                .join("\n");
            await showMessage(messages || "Save failed.", "Save Failed");
        } else {
            await showMessage(err.detail || "Save failed.", "Save Failed");
        }
        return;
    }

    dom.dialog.close();
    table.ajax.reload(null, false);
}

async function importCsv(event) {
    if (event) {
        event.preventDefault();
    }

    const fileInput = document.getElementById("csvFile");
    const statusEl = document.getElementById("importStatus");
    const skippedEl = document.getElementById("importSkipped");

    if (!fileInput.files[0]) {
        return;
    }

    skippedEl.replaceChildren();
    skippedEl.hidden = true;

    const formData = new FormData();
    formData.append("file", fileInput.files[0]);

    statusEl.textContent = "Importing...";

    const response = await fetch("/api/records/import-csv", {
        method: "POST",
        body: formData,
    });

    if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        statusEl.textContent = error.detail ? `Import failed: ${error.detail}` : "Import failed";
        return;
    }

    const result = await response.json();
    const batchNote = result.import_batch_id ? `, batch ${result.import_batch_id}` : "";
    statusEl.textContent = `Imported ${result.created}, duplicates ${result.duplicates || 0}, skipped ${result.skipped}, raw logged ${result.raw_logged || 0}${batchNote}`;
    renderImportSkipped(skippedEl, result);
    table.ajax.reload();
    fileInput.value = "";
}

const IMPORT_SKIP_REASONS = {
    INVALID_OR_MISSING_DATE: "invalid or missing date",
    MISSING_ACCOUNT_OR_CUSTOMER_NAME: "missing account or customer name",
    BILLER_NOT_IN_ACTIVE_RULES: "biller not in active biller rules",
    MATCHING_DATE_ACCOUNT_BILLER_AMOUNT: "duplicate of an existing record",
};

function renderImportSkipped(listEl, result) {
    const rows = result.skipped_rows || [];
    rows.forEach((item) => {
        const li = document.createElement("li");
        const reason = IMPORT_SKIP_REASONS[item.reason] || item.reason || item.status;
        const biller = item.biller ? ` (${item.biller})` : "";
        li.textContent = `Row ${item.row}${biller}: ${reason}`;
        listEl.appendChild(li);
    });
    const shown = rows.length;
    const total = (result.skipped || 0) + (result.duplicates || 0);
    if (total > shown) {
        const li = document.createElement("li");
        li.textContent = `...and ${total - shown} more (see batch ${result.import_batch_id} in the Database view)`;
        listEl.appendChild(li);
    }
    (result.warnings || []).forEach((warning) => {
        const li = document.createElement("li");
        li.textContent = warning;
        listEl.appendChild(li);
    });
    if (result.flagged) {
        const li = document.createElement("li");
        li.append(`${result.flagged} imported row(s) kept file amounts that differ from your biller rules or don't add up. `);
        const link = document.createElement("a");
        link.href = "/admin/reports";
        link.textContent = "Review them in Reports";
        li.appendChild(link);
        listEl.appendChild(li);
    }
    listEl.hidden = listEl.children.length === 0;
}

function buildFilterParams() {
    const params = new URLSearchParams();
    if (filters.biller?.value) params.set("biller", filters.biller.value);
    if (filters.fromDate?.value) params.set("from_date", filters.fromDate.value);
    if (filters.toDate?.value) params.set("to_date", filters.toDate.value);
    if (filters.dueStatus?.value) params.set("due_status", filters.dueStatus.value);
    Object.entries(EXTRA_FILTER_PARAMS).forEach(([key, param]) => filters[key]?.value && params.set(param, filters[key].value));
    return params;
}

const openCreateBtn = document.getElementById("openCreateBtn");
if (openCreateBtn) {
    openCreateBtn.addEventListener("click", openCreate);
}
document.getElementById("closeDialogBtn").addEventListener("click", () => dom.dialog.close());
dom.form.addEventListener("submit", saveRecord);
document.getElementById("saveRecordBtn").addEventListener("click", saveRecord);

document.getElementById("importForm").addEventListener("submit", importCsv);
document.getElementById("importCsvBtn").addEventListener("click", importCsv);

document.getElementById("clearFiltersBtn").addEventListener("click", () => {
    filters.biller.value = "";
    filters.fromDate.value = "";
    filters.toDate.value = "";
    filters.dueStatus.value = "";
    Object.keys(EXTRA_FILTER_PARAMS).forEach((key) => filters[key] && (filters[key].value = ""));
    table.order([1, "desc"]);
    table.search("").draw();
});

Object.values(filters).forEach((el) => {
    el.addEventListener("change", () => table.ajax.reload());
});

if (dom.ownerBill) {
    dom.ownerBill.addEventListener("change", () => {
        syncOwnerBill();
        recomputeFinancials();
    });
}
[dom.biller, dom.billAmt, dom.lateCharge, dom.charge, dom.cash, dom.txnDate].filter(Boolean).forEach((el) => {
    el.addEventListener("input", recomputeFinancials);
    el.addEventListener("change", recomputeFinancials);
});
if (dom.paymentMethod) {
    dom.paymentMethod.addEventListener("input", syncConfirmationReferenceState);
    dom.paymentMethod.addEventListener("change", recomputeFinancials);
    dom.paymentMethod.addEventListener("change", syncConfirmationReferenceState);
}

dom.account.addEventListener("blur", lookupAccountDetails);

updateCurrentDateTime();
setInterval(updateCurrentDateTime, 1000);
recomputeFinancials();

window.openEdit = openEdit;
window.removeRecord = removeRecord;
