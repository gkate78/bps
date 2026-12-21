// The bill form of the shop sale (BILL): checks and prices each bill with the server's rules, looks up the
// customer and earlier part payments, and hands each bill to register.js, which pays it with the sale.
// Each bill is saved to the bills records like one from the entry form and prints its own receipt.
// The form's home is a hidden part of the register page; register.js moves it into the sale (openInShop).
(() => {
    const $ = (id) => document.getElementById(id);
    if (!$("billEditor")) return;
    const notice = $("notice");
    // The bill form also adds bills to a shop sale (BILL in the Shop sale tab): it's moved there and
    // hands each bill to register.js instead of this tab's list.
    let inShop = false;
    let shopIndex = null; // the sale item being edited, or null for a new one

    function say(message, kind = "success", html = false) {
        notice.className = `alert alert-${kind}`;
        if (html) notice.innerHTML = message;
        else notice.textContent = message;
        notice.hidden = false;
        if (kind === "error") notice.scrollIntoView({ block: "nearest" });
    }
    const hush = () => (notice.hidden = true);
    const escapeHtml = (text) =>
        String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    const upper = (value) => String(value || "").trim().toUpperCase();
    const radio = (name) => document.querySelector(`input[name="${name}"]:checked`)?.value ?? "";
    const setRadio = (name, value) => {
        const el = document.querySelector(`input[name="${name}"][value="${CSS.escape(String(value ?? ""))}"]`);
        if (el) el.checked = true;
    };

    // Admin's own bills: "" (no), "paid" (no service charge) or "shop" (from shop funds, nothing collected).
    const personal = () => radio("personal"); // the shop sale's Personal

    // ---------- One bill: charges from the server (same rules as the entry form) ----------
    let quoteSeq = 0;
    async function fetchQuote(bill, { openRule = false } = {}) {
        const params = new URLSearchParams({
            biller: bill.biller,
            account: bill.account,
            amount: bill.amount,
            personal: String(!!personal()),
        });
        if (bill.due_date) params.set("due_date", bill.due_date);
        if (bill.late_charge) params.set("late_charge", bill.late_charge);
        if (bill.statement_amt) params.set("statement", bill.statement_amt);
        const q = await getJson(`/pos/api/quote/bill?${params}`);
        if (q.needs_rule) {
            if (openRule) openRuleDialog(q.biller);
            throw new Error(`${q.biller} has no biller rule yet. Add its charges to continue.`);
        }
        return q;
    }

    function quoteText(q) {
        const parts = [q.part ? `Paying now ${peso(q.bill_cents)}` : `Bill ${peso(q.bill_cents)}`];
        if (q.late_charge_cents) parts.push(`late charge ${peso(q.late_charge_cents)}${q.late_charge_cents !== q.rule_late_charge_cents ? " (from the bill)" : ""}`);
        parts.push(q.charge_cents ? `service charge ${peso(q.charge_cents)}` : "no service charge");
        const line = `${escapeHtml(parts.join(" + "))} = <strong>${escapeHtml(peso(q.total_cents))}</strong>`;
        if (!q.part) return line;
        const p = q.part;
        const before = p.paid_before_cents ? `, ${peso(p.paid_before_cents)} paid before` : "";
        const left = p.left_after_cents > 0 ? `<strong>${escapeHtml(peso(p.left_after_cents))}</strong> left after this` : "<strong>fully paid</strong> with this";
        return `${line}<div class="small">Part payment of a ${escapeHtml(peso(p.statement_cents))} statement${escapeHtml(before)}: ${left}.</div>`;
    }

    // ---------- Already paid to the biller: its reference marks the bill processed (BPS-334) ----------
    function showPayRefField() {
        $("bPayRefField").hidden = !$("bPaidNow").checked;
    }
    $("bPaidNow").addEventListener("change", () => {
        showPayRefField();
        if ($("bPaidNow").checked) $("bPayRef").focus();
        else $("bPayRef").value = "";
        scheduleQuote();
    });
    // What a typed reference reads as when it looks like an amount (1000, 1,000.00, ₱965.05), in cents; else null.
    function amountLikeCents(text) {
        const m = String(text || "").trim().match(/^(?:₱|P|PHP)?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$/i);
        return m ? Number(m[1].replace(/,/g, "")) * 100 + Number((m[2] || "0").padEnd(2, "0")) : null;
    }
    const processedNote = (reference) =>
        reference ? `<div class="small"><strong>Will be marked PROCESSED:</strong> paid to the biller with reference ${escapeHtml(reference)}.</div>` : "";

    // ---------- Part payment: only part of the statement is paid now ----------
    const isPart = () => $("bPart").checked && !!$("bPartAmt").value.trim();
    function showPartField() {
        $("bPartField").hidden = !$("bPart").checked;
    }
    $("bPart").addEventListener("change", () => {
        showPartField();
        if ($("bPart").checked) $("bPartAmt").focus();
        scheduleQuote();
    });
    // Fill the form from a bill (editing it): the bill amount box holds the whole statement for a part payment.
    function fillAmounts(bill) {
        const part = !!bill.statement_amt;
        $("bPart").checked = part;
        $("bAmount").value = part ? bill.statement_amt : bill.amount;
        $("bPartAmt").value = part ? bill.amount : "";
        showPartField();
    }
    // A statement of this account paid a part at a time, with something left: shown with its payments.
    let statementSeq = 0;
    let openStatement = null;
    async function checkStatement() {
        const box = $("bStatement");
        const biller = upper($("bBiller").value);
        const account = upper($("bAccount").value);
        const mine = ++statementSeq;
        if (!biller || !account) {
            openStatement = null;
            box.hidden = true;
            return;
        }
        try {
            const s = await getJson(`/pos/api/bills/statement?${new URLSearchParams({ biller, account })}`);
            if (mine !== statementSeq) return;
            openStatement = s;
            if (!s) return (box.hidden = true);
            const paid = s.payments.map((p) => `${peso(p.cents)} on ${p.date}`).join(", ");
            box.innerHTML = `<div>Part payments on a <strong>${escapeHtml(peso(s.statement_cents))}</strong> statement${s.due_date ? ` (due ${escapeHtml(s.due_date)})` : ""}:
                ${escapeHtml(paid)}. <strong>${escapeHtml(peso(s.left_cents))} left.</strong></div>
                <button type="button" class="btn btn-secondary btn-small" id="bUseStatement">Pay part of this statement</button>`;
            box.hidden = false;
        } catch (err) {
            /* a reminder only */
        }
    }
    $("bStatement").addEventListener("click", (event) => {
        if (!event.target.closest("#bUseStatement") || !openStatement) return;
        const s = openStatement;
        $("bAmount").value = (s.statement_cents / 100).toFixed(2);
        if (s.due_date && !$("bDue").value) $("bDue").value = s.due_date;
        $("bPart").checked = true;
        $("bPartAmt").value = (s.left_cents / 100).toFixed(2);
        showPartField();
        updateQuote();
        $("bPartAmt").select();
    });
    let statementTimer;
    const scheduleStatement = () => {
        clearTimeout(statementTimer);
        statementTimer = setTimeout(checkStatement, 300);
    };

    function editorBill() {
        return {
            account: upper($("bAccount").value),
            biller: upper($("bBiller").value),
            customer_name: upper($("bName").value),
            cp_number: $("bPhone").value.trim(),
            due_date: $("bDue").value,
            // Part payment: what's paid now is the bill's amount; the whole statement is kept with it.
            amount: isPart() ? $("bPartAmt").value.trim() : $("bAmount").value.trim(),
            statement_amt: isPart() ? $("bAmount").value.trim() : "",
            payment_reference: $("bPaidNow").checked ? upper($("bPayRef").value) : "",
            late_charge: $("bLate").value.trim(),
        };
    }

    // Overdue: the late charge can be typed from the printed bill (a water district's penalty isn't
    // exactly its percent of the amount entered); empty uses the biller rule's.
    function isOverdue() {
        const due = $("bDue").value;
        if (!due) return false;
        return due < shopToday();
    }
    function showLateField(q) {
        const ruleCents = q?.rule_late_charge_cents || 0;
        // Any overdue bill: the penalty printed on it can be typed, whatever the biller rule says.
        $("bLateField").hidden = !isOverdue() && !$("bLate").value.trim();
        $("bLateRule").textContent = ruleCents ? `the rule's ${peso(ruleCents)}` : "none";
        $("bLate").placeholder = ruleCents ? (ruleCents / 100).toFixed(2) : "";
    }

    async function updateQuote() {
        const bill = editorBill();
        const box = $("billQuote");
        if (!bill.biller || !bill.amount) {
            box.classList.remove("error");
            box.textContent = "Enter the biller and bill amount.";
            showLateField(null);
            return;
        }
        const mine = ++quoteSeq;
        try {
            const q = await fetchQuote(bill);
            if (mine !== quoteSeq) return;
            showLateField(q);
            box.classList.remove("error");
            box.innerHTML = quoteText(q) + processedNote(bill.payment_reference);
        } catch (err) {
            if (mine !== quoteSeq) return;
            box.classList.add("error");
            box.textContent = err.message;
        }
    }
    let quoteTimer;
    const scheduleQuote = () => {
        clearTimeout(quoteTimer);
        quoteTimer = setTimeout(updateQuote, 250);
    };
    ["bBiller", "bAmount", "bDue", "bAccount", "bLate", "bPartAmt", "bPayRef"].forEach((id) => {
        $(id).addEventListener("input", scheduleQuote);
        $(id).addEventListener("change", scheduleQuote);
    });

    // ---------- Customer lookup (same as the entry form) ----------
    let accountsAbort = null;
    async function fetchKnownAccounts() {
        const biller = upper($("bBiller").value);
        const list = $("billAccountOptions");
        if (!biller) return list.replaceChildren();
        if (accountsAbort) accountsAbort.abort();
        accountsAbort = new AbortController();
        const params = new URLSearchParams({ biller, limit: "50" });
        if ($("bAccount").value.trim()) params.set("query", $("bAccount").value.trim());
        try {
            const response = await fetch(`/api/customers?${params}`, { signal: accountsAbort.signal });
            if (!response.ok) return;
            const data = await response.json();
            list.replaceChildren(
                ...(data.items || []).map((item) => {
                    const option = document.createElement("option");
                    option.value = item.account || "";
                    option.label = [item.customer_name, item.phone].filter(Boolean).join(" | ");
                    return option;
                }),
            );
        } catch (err) {
            /* suggestions only */
        }
    }
    let accountsTimer;
    ["bAccount", "bBiller"].forEach((id) =>
        $(id).addEventListener("input", () => {
            clearTimeout(accountsTimer);
            accountsTimer = setTimeout(fetchKnownAccounts, 250);
        }),
    );

    // Leaving the account field: a known account fills in its biller, name and phone.
    let lookedUp = "";
    $("bAccount").addEventListener("blur", async () => {
        const account = upper($("bAccount").value);
        if (!account || account === lookedUp) return;
        lookedUp = account;
        try {
            const response = await fetch(`/api/customers/lookup?${new URLSearchParams({ account })}`);
            if (!response.ok || upper($("bAccount").value) !== account) return;
            const data = await response.json();
            if (data.biller) $("bBiller").value = upper(data.biller);
            if (data.customer_name) $("bName").value = upper(data.customer_name);
            if (data.phone) $("bPhone").value = String(data.phone).replace(/\D/g, "").slice(0, 11);
            scheduleReminders();
            scheduleStatement();
            fetchKnownAccounts();
            updateQuote();
            if (!$("bDue").value) $("bDue").focus();
        } catch (err) {
            /* the cashier types the details */
        }
    });

    // ---------- Reminder: an earlier bill of this account or CP number was paid twice to the biller ----------
    // (noted "DOUBLE PAYMENT ..." in Bills records). Shown until the account's next bill is saved.
    let reminderSeq = 0;
    let reminders = [];
    // In the shop sale the customer pays it back with this sale (all that's left, or a part); the Bills tab only reminds.
    function renderReminders() {
        const box = $("billReminder");
        const added = window.registerPaybacks?.() || [];
        box.innerHTML = reminders
            .map((r, i) => {
                const amount = peso(Math.round(r.bill_amt * 100));
                const left = r.left_cents ?? Math.round(r.bill_amt * 100);
                const sofar = r.paid_back_cents ? ` ${peso(r.paid_back_cents)} paid back so far, ${peso(left)} left.` : "";
                const action = !inShop
                    ? `<div class="small">To collect it, ring up this customer in the Sale tab and add it there.</div>`
                    : added.includes(r.reference)
                      ? `<div class="small"><strong>✓ Paid back is in this sale.</strong></div>`
                      : `<button type="button" class="btn btn-secondary btn-small" data-payback="${i}">Add ${escapeHtml(peso(left))} paid back to this sale</button>
                         <div class="small muted">Paying only a part? Type it in the line's amount in the sale.</div>`;
                return `<div>⚠ <strong>Paid twice before:</strong> ${escapeHtml(r.biller)} ${escapeHtml(r.account)} (${escapeHtml(r.customer_name)}),
                    bill of ${escapeHtml(amount)} on ${escapeHtml(r.txn_date || "")} (${escapeHtml(r.reference || "")}).
                    Note: ${escapeHtml(r.notes || "")}. Collect it back from the customer.${escapeHtml(sofar)}${action}</div>`;
            })
            .join("");
        box.hidden = !reminders.length;
    }
    $("billReminder").addEventListener("click", (event) => {
        const btn = event.target.closest("[data-payback]");
        if (!btn) return;
        window.dispatchEvent(new CustomEvent("pos:payback", { detail: reminders[Number(btn.dataset.payback)] }));
        renderReminders();
    });
    window.addEventListener("pos:cart-changed", () => reminders.length && renderReminders());
    async function checkReminders() {
        const account = upper($("bAccount").value);
        const phone = $("bPhone").value.replace(/\D/g, "");
        const box = $("billReminder");
        const mine = ++reminderSeq;
        if (!account && phone.length !== 11) {
            reminders = [];
            box.hidden = true;
            return;
        }
        try {
            const items = await getJson(`/pos/api/bills/reminders?${new URLSearchParams({ account, phone })}`);
            if (mine !== reminderSeq) return;
            reminders = items;
            renderReminders();
        } catch (err) {
            /* a reminder only */
        }
    }
    let reminderTimer;
    const scheduleReminders = () => {
        clearTimeout(reminderTimer);
        reminderTimer = setTimeout(checkReminders, 300);
    };
    $("bAccount").addEventListener("blur", scheduleReminders);
    ["bAccount", "bBiller"].forEach((id) => {
        $(id).addEventListener("blur", scheduleStatement);
        $(id).addEventListener("change", scheduleStatement);
    });
    $("bPhone").addEventListener("input", scheduleReminders);
    $("bAccount").addEventListener("change", scheduleReminders);


    function resetEditor() {
        ["bAccount", "bBiller", "bName", "bPhone", "bDue", "bAmount", "bPayRef", "bLate", "bPartAmt"].forEach((id) => ($(id).value = ""));
        $("bPart").checked = false;
        showPartField();
        $("bPaidNow").checked = false;
        showPayRefField();
        $("bStatement").hidden = true;
        openStatement = null;
        statementSeq++;
        $("billReminder").hidden = true;
        reminders = [];
        reminderSeq++; // a lookup still under way doesn't show it again
        showLateField(null);
        lookedUp = "";
        $("billQuote").classList.remove("error");
        $("billQuote").textContent = "Enter the biller and bill amount.";
    }

    $("billEditor").addEventListener("submit", (event) => {
        event.preventDefault();
        addToSale();
    });

    // ---------- Bills in a shop sale ----------
    async function addToSale() {
        const bill = editorBill();
        if (!bill.account || !bill.biller || !bill.customer_name) return say("Enter the account, biller and customer name", "error");
        if (bill.cp_number && !/^\d{11}$/.test(bill.cp_number)) return say("CP number must be exactly 11 digits", "error");
        if (!bill.due_date) return say("Enter the due date", "error");
        if (!toCents(bill.amount)) return say("Enter the bill amount", "error");
        if ($("bPaidNow").checked && !bill.payment_reference) {
            return say("Type the biller's payment reference, or untick Already paid to the biller", "error");
        }
        $("billSubmit").disabled = true;
        try {
            bill.quote = await fetchQuote(bill, { openRule: true });
        } catch (err) {
            $("billQuote").classList.add("error");
            $("billQuote").textContent = err.message;
            return say(err.message, "error");
        } finally {
            $("billSubmit").disabled = false;
        }
        // A reference that reads as this bill's amount or total is an amount typed in the wrong box (the server also
        // refuses the sale's cash received); a very short one is asked about once.
        const ref = bill.payment_reference;
        if (ref) {
            const asAmount = amountLikeCents(ref);
            const amounts = [toCents(bill.amount), toCents(bill.statement_amt), bill.quote.total_cents];
            if (asAmount !== null && amounts.includes(asAmount)) {
                return say(`Payment reference ${ref} is the bill's amount. Type the biller's reference only if it's already paid to the biller.`, "error");
            }
            if (ref.length <= 5 && !confirm(`Payment reference "${ref}" is very short.\n\nIs it the biller's reference for a bill already paid to the biller (not the cash or an amount)? The bill will be saved as processed.`)) return;
            bill.payment_reference_confirmed = ref.length <= 5;
        }
        // register.js checks for the same account and amount in the sale, then adds or updates it.
        const event = new CustomEvent("pos:bill-ready", { detail: { bill, index: shopIndex }, cancelable: true });
        if (!window.dispatchEvent(event)) return; // refused (a duplicate); the message is shown
        hush();
        shopIndex = null;
        $("billSubmit").textContent = "Add bill";
        $("billCancel").hidden = true;
        resetEditor();
        $("bAccount").focus();
    }

    const billHeading = () => $("billEditor").querySelector("h2, h3");
    function openInShop(slot, bill = null, index = null) {
        const form = $("billEditor");
        if (!inShop) {
            slot.appendChild(form);
            form.classList.remove("panel");
            form.classList.add("editor");
            billHeading().textContent = "Bill (paid with this sale)";
            inShop = true;
            resetEditor();
        }
        form.hidden = false;
        shopIndex = index;
        $("billSubmit").textContent = index === null ? "Add bill" : "Update bill";
        $("billCancel").hidden = index === null;
        if (bill) {
            $("bAccount").value = bill.account;
            $("bBiller").value = bill.biller;
            $("bName").value = bill.customer_name;
            $("bPhone").value = bill.cp_number;
            $("bDue").value = bill.due_date;
            fillAmounts(bill);
            $("bPayRef").value = bill.payment_reference || "";
            $("bPaidNow").checked = !!bill.payment_reference;
            showPayRefField();
            $("bLate").value = bill.late_charge || "";
            lookedUp = bill.account;
            scheduleReminders();
            updateQuote();
            $("bAmount").focus();
        } else {
            $("bAccount").focus();
        }
    }
    function closeInShop() {
        if (!inShop) return;
        const form = $("billEditor");
        form.hidden = false;
        form.classList.add("panel");
        form.classList.remove("editor");
        billHeading().textContent = "Add bill";
        $("billFormHome").prepend(form);
        inShop = false;
        shopIndex = null;
        $("billSubmit").textContent = "Add bill";
        $("billCancel").hidden = true;
        resetEditor();
    }
    function hideInShop() {
        if (!inShop) return;
        $("billEditor").hidden = true;
        shopIndex = null;
        $("billSubmit").textContent = "Add bill";
        $("billCancel").hidden = true;
    }


    $("billCancel").addEventListener("click", () => {
        if (inShop) {
            window.dispatchEvent(new CustomEvent("pos:bill-cancel"));
            shopIndex = null;
            $("billSubmit").textContent = "Add bill";
            $("billCancel").hidden = true;
            resetEditor();
        }
    });

    const EDITOR_ORDER = ["bAccount", "bBiller", "bName", "bPhone", "bDue", "bAmount", "bPartAmt", "bLate", "bPayRef"];
    EDITOR_ORDER.forEach((id, i) =>
        $(id).addEventListener("keydown", (event) => {
            if (event.key !== "Enter" || i === EDITOR_ORDER.length - 1) return;
            event.preventDefault();
            const next = EDITOR_ORDER.slice(i + 1).find((n) => !$(n).closest("[hidden]"));
            $(next || EDITOR_ORDER[EDITOR_ORDER.length - 1]).focus();
        }),
    );


    document.querySelectorAll('input[name="personal"]').forEach((el) => el.addEventListener("change", () => inShop && updateQuote()));

    // ---------- New biller: add its rule without leaving the register ----------
    const ruleDialog = $("billerRuleDialog");
    let dismissedRule = "";
    function openRuleDialog(biller) {
        if (ruleDialog.open || biller === dismissedRule) return;
        $("ruleBiller").value = biller;
        $("ruleServiceCharge").value = "15";
        $("ruleLateCharge").value = "0";
        $("ruleAccountDigits").value = "";
        const typed = upper($("bAccount").value);
        $("ruleAccountFormat").value = /[A-Z]/.test(typed) ? "ALPHANUMERIC" : "NUMERIC";
        $("ruleAccountDigits").placeholder = typed ? `e.g. ${typed.length}` : "";
        $("billerRuleIntro").textContent = `${biller} has no rule yet. Add its charges to continue.`;
        $("billerRuleStatus").textContent = "";
        ruleDialog.showModal();
        $("ruleServiceCharge").select();
    }
    function closeRuleDialog() {
        dismissedRule = upper($("ruleBiller").value);
        ruleDialog.close();
    }
    $("billerRuleCancel").addEventListener("click", closeRuleDialog);
    ruleDialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        closeRuleDialog();
    });
    // Offer the rule as soon as an unknown biller is entered.
    $("bBiller").addEventListener("change", async () => {
        const biller = upper($("bBiller").value);
        if (!biller) return;
        try {
            const q = await getJson(`/pos/api/quote/bill?${new URLSearchParams({ biller, amount: "1" })}`);
            if (q.needs_rule && upper($("bBiller").value) === biller) openRuleDialog(biller);
        } catch (err) {
            /* shown by the quote */
        }
    });
    $("billerRuleForm").addEventListener("submit", async (event) => {
        event.preventDefault();
        const biller = upper($("ruleBiller").value);
        const service = toCents($("ruleServiceCharge").value);
        const late = $("ruleLateCharge").value.trim() ? toCents($("ruleLateCharge").value) : 0;
        const digits = $("ruleAccountDigits").value.trim();
        if (!biller) return ($("billerRuleStatus").textContent = "Enter the biller name.");
        if (service === null || late === null) return ($("billerRuleStatus").textContent = "Charges must be zero or more.");
        if (digits && !/^[1-9]\d*$/.test(digits)) return ($("billerRuleStatus").textContent = "Account length must be a whole number above zero.");
        $("billerRuleSave").disabled = true;
        $("billerRuleStatus").textContent = "Saving…";
        try {
            const rule = await postJson("/api/biller-rules", {
                biller,
                service_charge: service / 100,
                late_charge: late / 100,
                account_digits: digits ? Number(digits) : null,
                account_format: $("ruleAccountFormat").value,
            });
            const list = $("billerOptions");
            if (![...list.options].some((o) => o.value === rule.biller)) {
                const option = document.createElement("option");
                option.value = rule.biller;
                list.appendChild(option);
            }
            $("bBiller").value = rule.biller;
            dismissedRule = "";
            ruleDialog.close();
            say(`Rule for ${rule.biller} saved.`);
            updateQuote();
            ($("bName").value ? $("bDue") : $("bName")).focus();
        } catch (err) {
            $("billerRuleStatus").textContent = err.message;
        } finally {
            $("billerRuleSave").disabled = false;
        }
    });

    window.registerBills = {
        focus: () => $("bAccount").focus(),
        openInShop,
        hideInShop,
        // The sale was saved or cleared: nothing of it stays in the bill form for the next customer.
        clearInShop() {
            if (inShop) resetEditor();
        },
        closeInShop,
        quote: fetchQuote, // charges for a bill (uses the sale's Personal)
    };
})();
