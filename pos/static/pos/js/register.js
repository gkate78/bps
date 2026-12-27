(() => {
    const $ = (id) => document.getElementById(id);
    const notice = $("notice");
    const cart = [];

    function say(message, kind = "success", html = false) {
        notice.className = `alert alert-${kind}`;
        if (html) notice.innerHTML = message;
        else notice.textContent = message;
        notice.hidden = false;
        if (kind === "error") notice.scrollIntoView({ block: "nearest" });
    }

    function hush() {
        notice.hidden = true;
    }

    // The last sale saved, beside Park and Save & Print (BPS-336); cleared when the next sale starts.
    function saleDone(html) {
        const box = $("saleDone");
        if (!box) return say(html, "success", true);
        box.innerHTML = html;
        box.hidden = false;
        hush();
    }

    function escapeHtml(text) {
        return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    }

    function debounce(fn, ms = 200) {
        let timer;
        return (...args) => {
            clearTimeout(timer);
            timer = setTimeout(() => fn(...args), ms);
        };
    }

    // One screen: the shop sale (the GCash/Maya and Bills payment tabs were removed; their items are in the sale).
    function showTab() {}

    // ---------- Shop sale ----------
    let currentService = null;

    // Admin's own sale: "" (no), "paid" or "shop" (from shop funds). Loads have no fee; no job order.
    const personal = () => document.querySelector('input[name="personal"]:checked')?.value || "";

    function showEditor(which) {
        $("serviceEditor").hidden = which !== "service";
        $("loadEditor").hidden = which !== "load";
        $("cashInEditor").hidden = which !== "cash_in";
        $("cashOutEditor").hidden = which !== "cash_out";
        if (which === "bill") window.registerBills?.openInShop($("shopBillSlot"));
        else window.registerBills?.hideInShop();
        document.querySelectorAll(".svc-btn").forEach((b) => b.classList.remove("on"));
    }

    // Editing an item not saved yet (✎): it stays in the sale, highlighted, until Update replaces it.
    let editingIndex = null;
    function setEditing(index) {
        editingIndex = index;
        const editing = index !== null;
        $("svcSubmit").textContent = editing ? "Update line" : "Add line";
        $("loadSubmit").textContent = editing ? "Update load" : "Add load";
        $("ciSubmit").textContent = editing ? "Update cash-in" : "Add cash-in";
        $("coSubmit").textContent = editing ? "Update cash-out" : "Add cash-out";
        $("svcCancel").hidden = $("loadCancel").hidden = $("ciCancel").hidden = $("coCancel").hidden = !editing;
    }
    function resetServiceForm() {
        $("svcDesc").value = "";
        $("svcQty").value = "1";
        $("svcPrice").value = "";
    }
    function resetLoadForm() {
        ["loadMobile", "loadAmount", "loadDesc", "loadRef", "loadDeducted"].forEach((id) => ($(id).value = ""));
        $("loadDeducted").placeholder = "";
        $("loadPromo").checked = false;
        $("loadQuote").textContent = "Enter the load amount.";
        networkByHand = false;
        $("loadNetworkHint").textContent = "";
    }
    function resetCashInForm() {
        $("ciMobile").value = "";
        $("ciAmount").value = "";
        $("ciQuote").textContent = "Enter the cash-in amount.";
    }
    function resetCashOutForm() {
        ["coMobile", "coAmount", "coRef"].forEach((id) => ($(id).value = ""));
        setRadio("cashout_fee", "deducted");
        $("coRefWarn").hidden = true;
        $("coQuote").textContent = "Enter the amount received.";
    }
    function cancelEdit() {
        if (editingIndex === null) return;
        setEditing(null);
        resetServiceForm();
        resetLoadForm();
        resetCashInForm();
        resetCashOutForm();
        renderCart();
    }
    // Put the item back in its form; Add becomes Update.
    function editLine(index) {
        const line = cart[index];
        hush();
        setEditing(index);
        if (line.kind === "service") {
            currentService = { id: line.service_id, name: line.name };
            showEditor("service");
            document.querySelector(`.svc-btn[data-service-id="${line.service_id}"]`)?.classList.add("on");
            $("serviceEditorTitle").textContent = line.name;
            $("svcDesc").value = line.description || "";
            $("svcQty").value = String(line.qty);
            $("svcPrice").value = line.unit_price;
            $("svcPrice").focus();
        } else if (line.kind === "bill") {
            showEditor(null);
            document.querySelector(".svc-btn[data-bill]")?.classList.add("on");
            window.registerBills.openInShop($("shopBillSlot"), { ...line.bill, amount: line.bill.bill_amt }, index);
        } else if (line.kind === "cash_out") {
            showEditor("cash_out");
            document.querySelector(".svc-btn[data-cashout]")?.classList.add("on");
            setRadio("cashout_wallet", String(line.wallet_id));
            setRadio("cashout_fee", line.fee_mode);
            $("coMobile").value = line.mobile_no || "";
            $("coAmount").value = line.amount || "";
            $("coRef").value = line.reference || "";
            fetchCashOutQuote();
            $("coAmount").focus();
        } else if (line.kind === "cash_in") {
            showEditor("cash_in");
            document.querySelector(".svc-btn[data-cashin]")?.classList.add("on");
            setRadio("cashin_wallet", String(line.wallet_id));
            $("ciMobile").value = line.mobile_no || "";
            $("ciAmount").value = line.amount || "";
            fetchCashInQuote();
            $("ciAmount").focus();
        } else {
            showEditor("load");
            document.querySelector(".svc-btn[data-load]")?.classList.add("on");
            setRadio("network", String(line.network_id));
            networkByHand = true; // keep the network the line was saved with
            setRadio("load_wallet", String(line.wallet_id));
            $("loadMobile").value = line.mobile_no || "";
            $("loadAmount").value = line.amount || "";
            $("loadPromo").checked = !!line.is_promo;
            $("loadDesc").value = line.description || "";
            $("loadDeducted").value = line.deducted || "";
            $("loadRef").value = line.reference || "";
            fetchLoadQuote();
            $("loadAmount").focus();
        }
        renderCart();
    }
    $("svcCancel").addEventListener("click", cancelEdit);
    $("loadCancel").addEventListener("click", cancelEdit);
    $("ciCancel").addEventListener("click", cancelEdit);
    $("coCancel").addEventListener("click", cancelEdit);
    window.addEventListener("pos:bill-cancel", cancelEdit);

    document.querySelectorAll(".svc-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            hush();
            cancelEdit();
            if (btn.dataset.load) {
                showEditor("load");
                btn.classList.add("on");
                $("loadMobile").focus(); // the network follows the number
                return;
            }
            if (btn.dataset.bill) {
                showEditor("bill");
                btn.classList.add("on");
                return;
            }
            if (btn.dataset.cashout) {
                showEditor("cash_out");
                btn.classList.add("on");
                if (!$("coMobile").value && /^09\d{9}$/.test($("custPhone").value)) $("coMobile").value = $("custPhone").value;
                ($("coMobile").value ? $("coAmount") : $("coMobile")).focus();
                return;
            }
            if (btn.dataset.cashin) {
                showEditor("cash_in");
                btn.classList.add("on");
                // Usually the same number as the customer's phone.
                if (!$("ciMobile").value && /^09\d{9}$/.test($("custPhone").value)) $("ciMobile").value = $("custPhone").value;
                ($("ciMobile").value ? $("ciAmount") : $("ciMobile")).focus();
                return;
            }
            currentService = { id: Number(btn.dataset.serviceId), name: btn.dataset.name };
            showEditor("service");
            btn.classList.add("on");
            $("serviceEditorTitle").textContent = currentService.name;
            $("svcDesc").value = "";
            $("svcQty").value = "1";
            $("svcPrice").value = "";
            $("svcDesc").focus();
        });
    });

    $("serviceEditor").addEventListener("submit", (event) => {
        event.preventDefault();
        if (!currentService) return;
        const qty = Number($("svcQty").value);
        const price = toCents($("svcPrice").value);
        if (!Number.isInteger(qty) || qty < 1 || qty > 10000) return say("Quantity must be a whole number from 1 to 10,000", "error");
        if (price === null || (!price && !personal())) return say("Enter the price", "error");
        hush();
        const line = {
            kind: "service",
            service_id: currentService.id,
            name: currentService.name,
            description: $("svcDesc").value.trim(),
            qty,
            unit_price: $("svcPrice").value,
            total_cents: price * qty,
        };
        if (editingIndex !== null) cart.splice(editingIndex, 1, line);
        else cart.push(line);
        setEditing(null);
        renderCart();
        resetServiceForm();
        $("svcDesc").focus();
    });

    async function fetchLoadQuote() {
        const amount = $("loadAmount").value.trim();
        if (!amount) {
            $("loadQuote").textContent = "Enter the load amount.";
            return null;
        }
        try {
            const promo = $("loadPromo").checked;
            const wallet = document.querySelector('input[name="load_wallet"]:checked');
            const q = await getJson(
                `/pos/api/quote/load?amount=${encodeURIComponent(amount)}&promo=${promo}&personal=${!!personal()}` +
                    (wallet ? `&wallet_id=${wallet.value}` : ""),
            );
            const base = q.priced_cents !== q.load_cents ? `${peso(q.load_cents)} promo → ${peso(q.priced_cents)}` : peso(q.load_cents);
            const deducts = wallet && q.cost_cents !== q.load_cents ? ` · ${wallet.dataset.name} deducts about ${peso(q.cost_cents)}` : "";
            $("loadQuote").innerHTML =
                `${escapeHtml(base)} + ${escapeHtml(peso(q.fee_cents))} fee = <strong>${escapeHtml(peso(q.total_cents))}</strong>` +
                `<span class="muted">${escapeHtml(deducts)}</span>`;
            $("loadDeducted").placeholder = (q.cost_cents / 100).toFixed(2);
            return q;
        } catch (err) {
            $("loadQuote").textContent = err.message;
            return null;
        }
    }
    // ---------- Network from the mobile number ----------
    // The prefix tells the network the number started on. A number loaded here before uses the network it
    // was loaded on last time (ported numbers, TM vs Globe, TNT vs Smart). A network the cashier picks stays.
    const NETWORK_PREFIXES = {
        GLOBE: "0817 0904 0905 0906 0915 0916 0917 0926 0927 0935 0936 0937 0945 0953 0954 0955 0956 0965 0966 0967 0975 0976 0977 0978 0979 0995 0996 0997",
        SMART: "0813 0907 0908 0909 0910 0911 0912 0913 0914 0918 0919 0920 0921 0922 0923 0924 0925 0928 0929 0930 0931 0932 0933 0934 0938 0939 0940 0941 0942 0943 0944 0946 0947 0948 0949 0950 0951 0968 0969 0970 0981 0989 0998 0999",
        DITO: "0895 0896 0897 0898 0991 0992 0993 0994",
    };
    const NETWORK_FAMILY = { GLOBE: "Globe / TM / GOMO", SMART: "Smart / TNT / Sun", DITO: "DITO" };
    const prefixNetwork = {};
    Object.entries(NETWORK_PREFIXES).forEach(([name, list]) => list.split(" ").forEach((p) => (prefixNetwork[p] = name)));
    let networkByHand = false;
    const networkInput = (pick) =>
        Array.from(document.querySelectorAll('input[name="network"]')).find((el) => pick(el));
    function chooseNetwork(el, hint) {
        if (!el || networkByHand) return;
        el.checked = true;
        $("loadNetworkHint").textContent = hint;
    }
    document.querySelectorAll('input[name="network"]').forEach((el) =>
        el.addEventListener("change", () => {
            networkByHand = true;
            $("loadNetworkHint").textContent = "";
        })
    );
    $("loadMobile").addEventListener("input", async () => {
        const mobile = $("loadMobile").value.replace(/\D/g, "");
        if (!mobile) {
            networkByHand = false;
            $("loadNetworkHint").textContent = "";
            return;
        }
        if (networkByHand) return;
        const guess = prefixNetwork[mobile.slice(0, 4)];
        if (mobile.length >= 4) {
            const el = guess && networkInput((n) => n.dataset.name.toUpperCase() === guess);
            if (el) chooseNetwork(el, `${NETWORK_FAMILY[guess]} number: change it if the customer says otherwise.`);
            else {
                document.querySelectorAll('input[name="network"]').forEach((n) => (n.checked = false));
                $("loadNetworkHint").textContent = "Couldn't tell the network from the number: choose it.";
            }
        }
        if (!/^09\d{9}$/.test(mobile)) return;
        try {
            const match = (await getJson(`/pos/api/suggest/mobile?q=${encodeURIComponent(mobile)}`)).find((m) => m.mobile === mobile);
            if (match?.network_id && $("loadMobile").value.replace(/\D/g, "") === mobile) {
                const el = networkInput((n) => n.value === String(match.network_id));
                chooseNetwork(el, `${el?.dataset.name} as on this number's last load.`);
            }
        } catch (err) {
            /* the prefix guess stays */
        }
    });

    const updateLoadQuote = debounce(fetchLoadQuote);
    $("loadAmount").addEventListener("input", updateLoadQuote);
    $("loadPromo").addEventListener("change", updateLoadQuote);
    document.querySelectorAll('input[name="load_wallet"]').forEach((el) => el.addEventListener("change", updateLoadQuote));

    $("loadEditor").addEventListener("submit", async (event) => {
        event.preventDefault();
        const network = document.querySelector('input[name="network"]:checked');
        const wallet = document.querySelector('input[name="load_wallet"]:checked');
        const mobile = $("loadMobile").value;
        if (!network) return say("Choose the network", "error");
        if (!wallet) return say("Choose where the load is sent from", "error");
        if (!/^09\d{9}$/.test(mobile)) return say("Mobile no. must be 11 digits starting with 09", "error");
        const q = await fetchLoadQuote();
        if (!q) return say($("loadQuote").textContent || "Check the load amount", "error");
        const deducted = $("loadDeducted").value.trim() ? toCents($("loadDeducted").value) : null;
        if ($("loadDeducted").value.trim() && (!deducted || deducted > q.max_deducted_cents)) {
            return say(
                `Amount ${wallet.dataset.name} deducted must be more than zero and at most ${peso(q.max_deducted_cents)} (the load plus 10%)`,
                "error",
            );
        }
        hush();
        const line = {
            kind: "load",
            name: `LOAD ${network.dataset.name}`,
            description: $("loadDesc").value.trim(),
            qty: 1,
            network_id: Number(network.value),
            wallet_id: Number(wallet.value),
            wallet_name: wallet.dataset.name,
            mobile_no: mobile,
            amount: $("loadAmount").value,
            is_promo: $("loadPromo").checked,
            deducted: $("loadDeducted").value.trim(),
            reference: $("loadRef").value.trim(),
            total_cents: q.total_cents,
            load_cents: q.load_cents,
            cost_cents: deducted ?? q.cost_cents,
        };
        if (editingIndex !== null) cart.splice(editingIndex, 1, line);
        else cart.push(line);
        setEditing(null);
        renderCart();
        resetLoadForm();
        $("loadMobile").focus();
    });

    // ---------- Cash-in paid with the sale (saved as its own GCash/Maya transaction) ----------
    async function fetchCashInQuote() {
        const amount = $("ciAmount").value.trim();
        if (!amount) {
            $("ciQuote").textContent = "Enter the cash-in amount.";
            return null;
        }
        try {
            const q = await getJson(`/pos/api/quote/wallet?kind=cash_in&amount=${encodeURIComponent(amount)}&fee_mode=deducted&personal=`);
            $("ciQuote").innerHTML =
                `${escapeHtml(peso(q.amount_cents))} + ${escapeHtml(peso(q.fee_cents))} fee = <strong>${escapeHtml(peso(q.collect_cents))}</strong>`;
            return q;
        } catch (err) {
            $("ciQuote").textContent = err.message;
            return null;
        }
    }
    $("ciAmount").addEventListener("input", debounce(fetchCashInQuote));

    $("cashInEditor").addEventListener("submit", async (event) => {
        event.preventDefault();
        const wallet = document.querySelector('input[name="cashin_wallet"]:checked');
        const mobile = $("ciMobile").value;
        if (!wallet) return say("Choose where the cash-in is sent from", "error");
        if (!/^09\d{9}$/.test(mobile)) return say("Mobile no. must be 11 digits starting with 09", "error");
        const q = await fetchCashInQuote();
        if (!q) return say($("ciQuote").textContent || "Check the cash-in amount", "error");
        hush();
        const before = editingIndex !== null ? cart[editingIndex] : null;
        const line = {
            kind: "cash_in",
            name: `${wallet.dataset.name} CASH-IN`,
            qty: 1,
            wallet_id: Number(wallet.value),
            wallet_name: wallet.dataset.name,
            mobile_no: mobile,
            amount: $("ciAmount").value,
            reference: before?.kind === "cash_in" ? before.reference : "",
            total_cents: q.collect_cents,
            amount_cents: q.amount_cents,
            fee_cents: q.fee_cents,
        };
        if (editingIndex !== null) cart.splice(editingIndex, 1, line);
        else cart.push(line);
        setEditing(null);
        renderCart();
        resetCashInForm();
        showEditor(null);
        $("cashIn").focus();
    });

    // ---------- Cash-out paid toward the sale (saved as its own GCash/Maya transaction) ----------
    const cashOutFee = () => document.querySelector('input[name="cashout_fee"]:checked')?.value || "deducted";
    async function fetchCashOutQuote() {
        const amount = $("coAmount").value.trim();
        if (!amount) {
            $("coQuote").textContent = "Enter the amount received.";
            return null;
        }
        try {
            const q = await getJson(`/pos/api/quote/wallet?kind=cash_out&amount=${encodeURIComponent(amount)}&fee_mode=${cashOutFee()}&personal=`);
            const how =
                cashOutFee() === "paid_in_cash"
                    ? `${peso(q.fee_cents)} fee paid in cash`
                    : cashOutFee() === "included"
                      ? `${peso(q.fee_cents)} fee included`
                      : `${peso(q.fee_cents)} fee deducted`;
            $("coQuote").innerHTML = `${escapeHtml(peso(q.amount_cents))} received, ${escapeHtml(how)}: <strong>pays ${escapeHtml(peso(q.give_cents - q.collect_cents))}</strong> toward the sale`;
            return q;
        } catch (err) {
            $("coQuote").textContent = err.message;
            return null;
        }
    }
    $("coAmount").addEventListener("input", debounce(fetchCashOutQuote));
    document.querySelectorAll('input[name="cashout_fee"]').forEach((el) => el.addEventListener("change", fetchCashOutQuote));
    warnIfReferenceUsed(
        $("coRef"),
        (message) => {
            $("coRefWarn").textContent = message;
            $("coRefWarn").hidden = false;
        },
        () => ($("coRefWarn").hidden = true),
    );

    $("cashOutEditor").addEventListener("submit", async (event) => {
        event.preventDefault();
        const wallet = document.querySelector('input[name="cashout_wallet"]:checked');
        const mobile = $("coMobile").value;
        if (!wallet) return say("Choose where the cash-out was received", "error");
        if (!/^09\d{9}$/.test(mobile)) return say("Mobile no. must be 11 digits starting with 09", "error");
        if (!$("coRef").value.trim()) return say("Enter the reference no. of what the customer sent", "error");
        if (!$("coRefWarn").hidden) return say($("coRefWarn").textContent, "error");
        const q = await fetchCashOutQuote();
        if (!q) return say($("coQuote").textContent || "Check the amount", "error");
        hush();
        const line = {
            kind: "cash_out",
            name: `${wallet.dataset.name} CASH-OUT`,
            qty: 1,
            wallet_id: Number(wallet.value),
            wallet_name: wallet.dataset.name,
            mobile_no: mobile,
            amount: $("coAmount").value,
            fee_mode: cashOutFee(),
            reference: $("coRef").value.trim(),
            total_cents: -(q.give_cents - q.collect_cents), // pays toward the sale
            amount_cents: q.amount_cents,
            fee_cents: q.fee_cents,
        };
        if (editingIndex !== null) cart.splice(editingIndex, 1, line);
        else cart.push(line);
        setEditing(null);
        renderCart();
        resetCashOutForm();
        showEditor(null);
    });

    // ---------- Bill paid with the sale (the Bills tab's form, moved here; bills.js checks and quotes it) ----------
    window.addEventListener("pos:bill-ready", (event) => {
        const { bill, index } = event.detail;
        const amount = toCents(bill.amount);
        const twice = bill.statement_amt ? -1 : cart.findIndex((l, i) => i !== index && l.kind === "bill" && !l.bill.statement_amt && l.bill.account === bill.account && toCents(l.bill.bill_amt) === amount);
        if (twice >= 0) {
            event.preventDefault();
            return say(`Duplicate: account ${bill.account} for ${peso(amount)} is already in the sale`, "error");
        }
        const line = {
            kind: "bill",
            name: `BILL ${bill.biller}`,
            qty: 1,
            bill: {
                account: bill.account,
                biller: bill.biller,
                customer_name: bill.customer_name,
                cp_number: bill.cp_number,
                due_date: bill.due_date,
                bill_amt: bill.amount,
                statement_amt: bill.statement_amt || null,
                payment_reference: bill.payment_reference,
                payment_reference_confirmed: !!bill.payment_reference_confirmed,
                late_charge: bill.late_charge,
            },
            quote: bill.quote,
            total_cents: bill.quote.total_cents,
        };
        if (index !== null && index !== undefined) cart.splice(index, 1, line);
        else cart.push(line);
        // The bill's customer is usually the sale's customer.
        if (!$("custName").value.trim()) $("custName").value = bill.customer_name;
        if (!$("custPhone").value.trim() && bill.cp_number) $("custPhone").value = $("payMobile").value = bill.cp_number;
        setEditing(null);
        renderCart();
    });

    // ---------- A double payment paid back (from the bill form's reminder: what's left of it, or a part) ----------
    window.registerPaybacks = () => cart.filter((l) => l.kind === "payback").map((l) => l.reference);
    window.addEventListener("pos:payback", (event) => {
        const r = event.detail;
        if (!r?.reference) return;
        if (cart.some((l) => l.kind === "payback" && l.reference === r.reference)) return say("It's already in this sale", "error");
        const left = r.left_cents ?? Math.round(r.bill_amt * 100);
        cart.push({
            kind: "payback",
            name: "DOUBLE PAYMENT PAID BACK",
            description: `${r.biller} ${r.account} (${r.reference})`,
            reference: r.reference,
            qty: 1,
            total_cents: left,
            left_cents: left, // the most this sale can pay back
        });
        if (!$("custName").value.trim()) $("custName").value = r.customer_name || "";
        renderCart();
        say(`Added ${peso(left)} paid back for ${r.reference}. Paying only a part? Type it in the line's amount.`, "success");
    });

    function billDetail(line) {
        const q = line.quote || {};
        const charges = [q.late_charge_cents ? `late ${peso(q.late_charge_cents)}` : "", q.charge_cents ? `service ${peso(q.charge_cents)}` : ""].filter(Boolean);
        return `${line.bill.account} · ${line.bill.customer_name} · bill ${peso(q.bill_cents || 0)}${charges.length ? ` + ${charges.join(" + ")}` : ""}`;
    }

    // Personal changes the service charge on the sale's bills.
    async function requoteBills() {
        for (const line of cart.filter((l) => l.kind === "bill")) {
            const params = new URLSearchParams({
                biller: line.bill.biller,
                account: line.bill.account,
                amount: line.bill.bill_amt,
                personal: String(!!personal()),
            });
            if (line.bill.due_date) params.set("due_date", line.bill.due_date);
            if (line.bill.late_charge) params.set("late_charge", line.bill.late_charge);
            try {
                line.quote = await getJson(`/pos/api/quote/bill?${params}`);
                line.total_cents = line.quote.total_cents;
            } catch (err) {
                say(`${line.bill.biller} ${line.bill.account}: ${err.message}`, "error");
            }
        }
        renderCart();
    }

    const hasCashIn = () => cart.some((line) => line.kind === "cash_in");
    const hasWalletItems = () => cart.some((line) => line.kind === "cash_in" || line.kind === "cash_out");
    const hasExtras = () => cart.some((line) => ["cash_in", "cash_out", "bill"].includes(line.kind));

    // The reference no. of each cash-in, entered once it's sent (just before saving).
    function renderCashInRefs() {
        const box = $("cashInRefs");
        const items = cart.map((line, i) => [line, i]).filter(([line]) => line.kind === "cash_in");
        box.hidden = !items.length;
        box.innerHTML = items
            .map(
                ([line, i]) => `<label>${escapeHtml(line.wallet_name)} cash-in reference no. <span class="muted">(${escapeHtml(peso(line.amount_cents))} to ${escapeHtml(line.mobile_no)})</span>
                    <input type="text" maxlength="60" data-cashin-ref="${i}" value="${escapeHtml(line.reference || "")}"></label>
                    <p class="alert alert-error small" data-cashin-warn="${i}" hidden></p>`,
            )
            .join("");
        box.querySelectorAll("[data-cashin-ref]").forEach((input) => {
            const index = Number(input.dataset.cashinRef);
            const warning = box.querySelector(`[data-cashin-warn="${index}"]`);
            input.addEventListener("input", () => (cart[index].reference = input.value));
            warnIfReferenceUsed(
                input,
                (message) => {
                    warning.textContent = message;
                    warning.hidden = false;
                },
                () => (warning.hidden = true),
            );
            if (input.value.trim()) input.dispatchEvent(new Event("change"));
        });
    }

    // A personal sale's load costs only the load amount; the server prices it the same way.
    // So is the admin's own cash-in (the amount; nothing from shop funds) and cash-out (the amount, no fee).
    function lineTotal(line) {
        if (line.kind === "load" && personal() && line.load_cents) return line.load_cents;
        if (line.kind === "cash_in" && personal()) return personal() === "shop" ? 0 : line.amount_cents;
        if (line.kind === "cash_out" && personal()) return -line.amount_cents;
        return line.total_cents;
    }

    function cashOutDetail(line) {
        if (personal()) return `${line.mobile_no} · ${peso(line.amount_cents)} received in ${line.wallet_name}, no fee`;
        const fee = line.fee_mode === "paid_in_cash" ? `${peso(line.fee_cents)} fee in cash` : `${peso(line.fee_cents)} fee`;
        return `${line.mobile_no} · ${peso(line.amount_cents)} received in ${line.wallet_name}, ${fee}`;
    }

    function cashInDetail(line) {
        if (personal()) return `${line.mobile_no} · ${peso(line.amount_cents)} from ${line.wallet_name}, no fee${personal() === "shop" ? ", from shop funds" : ""}`;
        return `${line.mobile_no} · ${peso(line.amount_cents)} + ${peso(line.fee_cents)} fee from ${line.wallet_name}`;
    }

    function loadDetail(line) {
        if (!line.load_cents) return line.detail || ""; // parked before personal sales existed
        const fee = lineTotal(line) - line.load_cents;
        const promo = line.is_promo && !personal() ? " promo" : "";
        return (
            `${line.mobile_no} · ${peso(line.load_cents)}${promo}${fee ? ` + ${peso(fee)} fee` : personal() ? ", no fee" : ""}` +
            ` via ${line.wallet_name} (deducts ${peso(line.cost_cents)})`
        );
    }

    function cartTotal() {
        return cart.reduce((sum, line) => sum + lineTotal(line), 0);
    }

    const DESIGN_SERVICES = ["TARPAULIN", "ID PICTURE"];  // these go to the designer (Design jobs)
    const hasTarp = () => cart.some((line) => line.kind === "service" && DESIGN_SERVICES.includes((line.name || "").toUpperCase()));

    // ---------- Phones: the sale's count and total at the bottom of the screen ----------
    let saleInView = false;
    function updateSaleBar() {
        const count = cart.reduce((n, line) => n + (line.kind === "service" ? Number(line.qty) || 1 : 1), 0);
        $("saleBarCount").textContent = `${count} item${count === 1 ? "" : "s"}`;
        $("saleBarTotal").textContent = peso(cartTotal());
        $("saleBar").hidden = !cart.length || saleInView;
    }
    $("saleBarPay").addEventListener("click", () => {
        $("checkoutForm").scrollIntoView({ behavior: "smooth", block: "start" });
        setTimeout(() => (!$("cashIn").closest("[hidden]") ? $("cashIn") : $("saveSale")).focus({ preventScroll: true }), 400);
    });
    // Wide screens: the sale panel is never taller than the space left below it on the screen, so Park and
    // Save & Print (pinned at its bottom in pos.css) show without scrolling the page.
    const cartPanel = document.querySelector(".register .cart");
    if (cartPanel) {
        let queued = false;
        const fitCart = () => {
            queued = false;
            if (!window.matchMedia("(min-width: 901px)").matches) return (cartPanel.style.maxHeight = "");
            const top = Math.max(cartPanel.getBoundingClientRect().top, 0);
            cartPanel.style.maxHeight = `${Math.max(window.innerHeight - top - 12, 320)}px`;
        };
        const queueFit = () => { if (!queued) { queued = true; requestAnimationFrame(fitCart); } };
        window.addEventListener("scroll", queueFit, { passive: true });
        window.addEventListener("resize", queueFit);
        new MutationObserver(queueFit).observe(document.querySelector("main") || document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
        fitCart();
    }

    if ("IntersectionObserver" in window) {
        // Hidden while the sale's own total and payment are on the screen.
        new IntersectionObserver((entries) => {
            saleInView = entries.some((entry) => entry.isIntersecting);
            updateSaleBar();
        }).observe($("checkoutForm"));
    }

    function renderCart() {
        const body = $("cartBody");
        if (cart.length && $("saleDone")) $("saleDone").hidden = true; // the next sale has started
        if (!cart.length) {
            body.innerHTML = '<tr class="empty"><td colspan="4">No items yet. Tap a service, LOAD, CASH-IN, CASH-OUT or BILL.</td></tr>';
        } else {
            body.innerHTML = cart
                .map((line, i) => {
                    const sub =
                        line.kind === "load"
                            ? loadDetail(line)
                            : line.kind === "cash_in"
                              ? cashInDetail(line)
                              : line.kind === "cash_out"
                                ? cashOutDetail(line)
                                : line.kind === "bill"
                                  ? billDetail(line)
                                : line.kind === "payback" && line.left_cents && line.total_cents < line.left_cents
                                  ? `part: ${peso(line.left_cents - line.total_cents)} left to pay back after this`
                              : line.qty > 1
                                ? `${peso(toCents(line.unit_price))} each`
                                : "";
                    const desc = line.description ? ` · ${line.description}` : "";
                    const editing = i === editingIndex;
                    const editBtn = line.kind === "payback" ? "" : `<button type="button" class="btn btn-ghost btn-small" data-edit="${i}" aria-label="Edit ${escapeHtml(line.name)}" title="Edit">✎</button>`;
                    return `<tr class="${editing ? "editing" : ""}">
                        <td><strong>${escapeHtml(line.name)}</strong>${escapeHtml(desc)}${sub ? `<div class="muted small">${escapeHtml(sub)}</div>` : ""}${editing ? '<div class="muted small">Editing…</div>' : ""}</td>
                        <td class="num">${line.kind === "service" ? qtyEditor(line, i) : line.qty}</td>
                        <td class="num">${line.kind === "payback" ? paybackEditor(line, i) : escapeHtml(peso(lineTotal(line)))}</td>
                        <td class="line-actions">${editBtn}<button type="button" class="btn btn-ghost btn-small" data-remove="${i}" aria-label="Remove ${escapeHtml(line.name)}" title="Remove">✕</button></td>
                    </tr>`;
                })
                .join("");
        }
        $("cartTotal").textContent = peso(cartTotal());
        updateSaleBar();
        window.dispatchEvent(new Event("pos:cart-changed"));
        renderCashInRefs();
        updateJob();
        // A tarpaulin or ID picture in the cart: ask what the customer wants, for the designer (Design jobs).
        $("tarpField").hidden = !hasTarp();
        updateChange();
        updatePayment();
    }

    // A shop item's quantity is changed right in the sale: type it, or tap − and +.
    function qtyEditor(line, i) {
        return `<span class="qty-edit">
            <button type="button" class="qty-step" data-qty-step="-1" data-qty-line="${i}" aria-label="One less ${escapeHtml(line.name)}" ${line.qty <= 1 ? "disabled" : ""}>−</button>
            <input type="text" inputmode="numeric" class="qty-input" data-qty-line="${i}" value="${line.qty}" aria-label="Quantity of ${escapeHtml(line.name)}">
            <button type="button" class="qty-step" data-qty-step="1" data-qty-line="${i}" aria-label="One more ${escapeHtml(line.name)}">+</button>
        </span>`;
    }
    // A double payment can be paid back a part at a time: the amount is typed in the line (up to what's left).
    function paybackEditor(line, i) {
        return `<input type="text" inputmode="decimal" class="qty-input pay-amount" data-pay-line="${i}" value="${(line.total_cents / 100).toFixed(2)}" aria-label="Amount paid back">`;
    }
    function setPayback(index, text) {
        const line = cart[index];
        if (!line || line.kind !== "payback") return;
        const cents = toCents(text);
        const most = line.left_cents || line.total_cents;
        if (!cents || cents <= 0 || cents > most) {
            say(`Paid back must be more than zero and at most ${peso(most)}`, "error");
            return renderCart();
        }
        line.total_cents = cents;
        renderCart();
    }
    function setLineQty(index, qty) {
        const line = cart[index];
        if (!line || line.kind !== "service") return;
        if (!Number.isInteger(qty) || qty < 1 || qty > 10000) {
            say("Quantity must be a whole number from 1 to 10,000", "error");
            return renderCart();
        }
        line.qty = qty;
        line.total_cents = toCents(line.unit_price) * qty;
        if (index === editingIndex) $("svcQty").value = String(qty); // the item is also open in its form
        renderCart();
    }
    $("cartBody").addEventListener("change", (event) => {
        const input = event.target.closest(".qty-input");
        if (input?.dataset.payLine) return setPayback(Number(input.dataset.payLine), input.value.trim());
        if (input) setLineQty(Number(input.dataset.qtyLine), Number(input.value.trim()));
    });
    $("cartBody").addEventListener("keydown", (event) => {
        const input = event.target.closest(".qty-input");
        if (input && event.key === "Enter") {
            event.preventDefault(); // not the sale's Save & Print
            input.blur();
        }
    });
    $("cartBody").addEventListener("focusin", (event) => event.target.closest(".qty-input")?.select());

    $("cartBody").addEventListener("click", (event) => {
        const step = event.target.closest("[data-qty-step]");
        if (step) {
            const index = Number(step.dataset.qtyLine);
            setLineQty(index, (cart[index]?.qty || 0) + Number(step.dataset.qtyStep));
            return document.querySelector(`.qty-input[data-qty-line="${index}"]`)?.focus({ preventScroll: true });
        }
        const edit = event.target.closest("[data-edit]");
        if (edit) return editLine(Number(edit.dataset.edit));
        const btn = event.target.closest("[data-remove]");
        if (!btn) return;
        const index = Number(btn.dataset.remove);
        if (index === editingIndex) cancelEdit();
        else if (editingIndex !== null && index < editingIndex) editingIndex -= 1;
        cart.splice(index, 1);
        // The last item gone means the sale is dropped: start the next one clean (customer, payment, job order).
        if (!cart.length) return clearSale();
        renderCart();
    });

    // What the customer pays now: the total, or only the down payment for a job order.
    const isJob = () => $("isJob").checked;
    function dueNow() {
        if (!isJob()) return cartTotal();
        return toCents($("downPayment").value) || 0;
    }

    function updateJob() {
        $("jobBlock").hidden = !isJob();
        const down = toCents($("downPayment").value) || 0;
        $("jobBalance").textContent = peso(Math.max(cartTotal() - down, 0));
    }
    $("isJob").addEventListener("change", () => {
        updateJob();
        renderCart();
        if (isJob()) {
            document.querySelector("#checkoutForm details").open = true;
            ($("custName").value ? $("downPayment") : $("custName")).focus();
        }
    });
    $("downPayment").addEventListener("input", () => {
        updateJob();
        updateChange();
        updatePayment();
    });

    // Cash to collect: each part as it would be on its own (the shop items and each bill to the whole
    // peso, cash-ins with their fee); a cash-out pays toward it, so it can be negative (the shop gives cash).
    function cashToCollect() {
        if (isJob()) return cashDue(dueNow());
        const sum = (kinds, f) => cart.filter((l) => kinds.includes(l.kind)).reduce((total, l) => total + f(l), 0);
        // The whole total is rounded to the peso once (₱1,938.46 + ₱843.16 = ₱2,781.62 → ₱2,782), not each part.
        // A double payment paid back is collected like a shop item (the server counts it the same way).
        return cashDue(sum(["service", "load", "payback"], lineTotal) + sum(["bill"], (l) => l.total_cents) + sum(["cash_in", "cash_out"], lineTotal));
    }

    // Split payment: part sent to the shop's GCash/Maya (whole pesos), the rest in cash.
    const splitOn = () => $("splitPay").checked && !$("splitField").hidden;
    const splitWallet = () => document.querySelector('input[name="split_wallet"]:checked');
    const splitCents = () => (splitOn() ? toCents($("splitAmount").value) || 0 : 0);

    function updateChange() {
        const cash = toCents($("cashIn").value);
        const total = cashToCollect() - splitCents();
        $("splitCash").textContent = peso(Math.max(total, 0));
        const el = $("cartChange");
        el.classList.remove("short");
        if (total < 0 && !cash) {
            el.textContent = `Give ${peso(-total)} cash`;
            return;
        }
        if (cash === null || !total) {
            el.textContent = "₱0.00";
            return;
        }
        el.textContent = cash >= total ? peso(cash - total) : `Short ${peso(total - cash)}`;
        el.classList.toggle("short", cash < total);
    }
    $("cashIn").addEventListener("input", updateChange);
    $("splitPay").addEventListener("change", () => {
        updatePayment();
        updateChange();
        if (splitOn()) $("splitAmount").focus();
    });
    $("splitAmount").addEventListener("input", updateChange);
    warnIfReferenceUsed(
        $("splitRef"),
        (message) => {
            $("splitRefWarn").textContent = message;
            $("splitRefWarn").hidden = false;
        },
        () => ($("splitRefWarn").hidden = true),
    );

    // Paid with: cash (cash received/change) or the shop's GCash/Maya (reference no., no change).
    const payChoice = () => document.querySelector('input[name="pay"]:checked');

    const isBank = (choice) => String(choice?.value || "").startsWith("bank:");
    function updatePayment() {
        // A cash-in or cash-out is settled in cash at the counter.
        const cashOnly = hasWalletItems();
        document.querySelectorAll('input[name="pay"]').forEach((el) => {
            el.disabled = cashOnly && el.value !== "cash";
            if (cashOnly && el.value === "cash") el.checked = true;
        });
        $("jobField").hidden = hasExtras() || !!personal();
        if (hasExtras()) $("isJob").checked = false;
        // Split: not with a cash-in or cash-out (settled in cash) or a job order's down payment.
        $("splitField").hidden = cashOnly || isJob() || personal() === "shop";
        $("splitBlock").hidden = !splitOn();
        updateChange(); // the split may have just turned off
        const choice = payChoice();
        const byWallet = choice.value !== "cash";
        const bank = isBank(choice);
        $("paySentField").hidden = bank || !(window.POS_RIGHTS || []).includes("cash_out");
        $("payRefOptional").hidden = !bank;
        if (bank) {
            $("paySent").value = "";
            $("payCashOut").hidden = true;
        }
        const fromShop = personal() === "shop";
        $("payField").hidden = fromShop;
        $("shopFundsNote").hidden = !fromShop;
        $("cashBlock").hidden = byWallet || fromShop;
        $("walletPayBlock").hidden = !byWallet || fromShop;
        if (byWallet) {
            const sent = toCents($("paySent").value);
            const expected = sent !== null && sent > dueNow() ? sent : dueNow();
            $("walletPayHint").innerHTML =
                `Check that <strong>${escapeHtml(peso(expected))}</strong> arrived in ${escapeHtml(choice.dataset.name)}` +
                (bank ? ". Enter its reference no. if there is one." : ", then enter its reference no.");
        }
        updateSaleCashOut();
    }

    // Paid by GCash/Maya with more sent than the sale (e.g. a load plus a payout and its fee): the extra is a cash-out,
    // its fee included (e.g. ₱1,025 = ₱1,000 + its fee, give ₱1,000).
    // Function declarations and var: updatePayment can run (from renderCart) before this point in the file.
    var saleCashOutSeq = 0;
    var saleCashOutTimer;
    function updateSaleCashOut() {
        clearTimeout(saleCashOutTimer);
        saleCashOutTimer = setTimeout(fetchSaleCashOut, 300);
    }
    async function fetchSaleCashOut() {
        const box = $("payCashOut");
        const mine = ++saleCashOutSeq;
        const sentText = $("paySent").value.trim();
        $("payMobileField").hidden = !hasSaleCashOut();
        if (!sentText || payChoice().value === "cash" || isBank(payChoice()) || personal()) {
            box.hidden = true;
            return;
        }
        box.hidden = false;
        try {
            const q = await getJson(
                `/pos/api/quote/sale-cash-out?due=${(dueNow() / 100).toFixed(2)}&sent=${encodeURIComponent(sentText)}`,
            );
            if (mine !== saleCashOutSeq) return;
            box.classList.remove("error");
            box.innerHTML = q.amount_cents
                ? `Cash-out ${escapeHtml(peso(q.amount_cents))} (${escapeHtml(peso(q.fee_cents))} fee included): <strong>give ${escapeHtml(peso(q.give_cents))} cash</strong>`
                : "No cash-out: the amount sent matches the sale.";
        } catch (err) {
            if (mine !== saleCashOutSeq) return;
            box.classList.add("error");
            box.textContent = err.message;
        }
    }
    // The customer sent more than the sale by GCash/Maya, so part of it is a cash-out.
    function hasSaleCashOut() {
        return payChoice().value !== "cash" && !isBank(payChoice()) && !personal() && (toCents($("paySent").value) || 0) > dueNow();
    }
    $("paySent").addEventListener("input", updatePayment);
    // One number: the cash-out field and the "Customer phone" field under Customer stay the same.
    $("payMobile").addEventListener("input", () => ($("custPhone").value = $("payMobile").value));
    $("custPhone").addEventListener("input", () => ($("payMobile").value = $("custPhone").value));
    document.querySelectorAll('input[name="pay"]').forEach((el) =>
        el.addEventListener("change", () => {
            updatePayment();
            (payChoice().value === "cash" ? $("cashIn") : $("payRef")).focus();
        }),
    );

    function updatePersonal() {
        if (personal()) $("isJob").checked = false;
        $("jobField").hidden = !!personal();
        renderCart();
        if (cart.some((l) => l.kind === "bill")) requoteBills();
        if ($("loadAmount").value.trim()) updateLoadQuote();
    }
    document.querySelectorAll('input[name="personal"]').forEach((el) => el.addEventListener("change", updatePersonal));

    function clearSale() {
        setEditing(null);
        resetServiceForm();
        resetLoadForm();
        resetCashInForm();
        resetCashOutForm();
        window.registerBills?.clearInShop();
        $("splitPay").checked = false;
        ["splitAmount", "splitRef"].forEach((id) => ($(id).value = ""));
        $("splitRefWarn").hidden = true;
        cart.length = 0;
        setRadio("personal", "");
        // The next customer's load goes out from the default account again (Maya).
        const loadDefault = document.querySelector('input[name="load_wallet"][data-default]');
        if (loadDefault) loadDefault.checked = true;
        if ($("jobField")) $("jobField").hidden = false;
        ["cashIn", "payRef", "paySent", "payMobile", "custName", "custPhone", "birNo", "downPayment", "promisedDate", "tarpSpecs"].forEach((id) => ($(id).value = ""));
        $("payCashOut").hidden = true;
        $("payMobileField").hidden = true;
        document.querySelector('input[name="pay"][value="cash"]').checked = true;
        $("isJob").checked = false;
        renderCart();
    }

    // What the server needs for each item (the rest is for the screen).
    function linePayload(line) {
        if (line.kind === "bill") return { kind: "bill", bill: line.bill };
        if (line.kind === "payback") return { kind: "payback", reference: line.reference, amount: (line.total_cents / 100).toFixed(2) };
        if (line.kind === "cash_in" || line.kind === "cash_out") {
            const { kind, wallet_id, mobile_no, amount, reference, fee_mode } = line;
            return { kind, wallet_id, mobile_no, amount, reference, fee_mode: fee_mode || "deducted" };
        }
        const { total_cents, name, detail, wallet_name, load_cents, cost_cents, ...rest } = line;
        return rest;
    }

    let saving = false;
    $("checkoutForm").addEventListener("submit", async (event) => {
        event.preventDefault();
        if (saving) return;
        if (!cart.length) return say("Add at least one item", "error");
        if (editingIndex !== null) return say("Finish editing the item first (Update or Cancel edit)", "error");
        if (personal() === "shop" && cart.some((line) => line.kind === "cash_out"))
            return say("A cash-out can't be from shop funds. To take cash from the drawer, record it in End of day.", "error");
        if (hasCashIn()) {
            const missing = cart.findIndex((line) => line.kind === "cash_in" && !String(line.reference || "").trim());
            if (missing >= 0) {
                $("cashInRefs").querySelector(`[data-cashin-ref="${missing}"]`)?.focus();
                return say(`Send the cash-in, then enter its ${cart[missing].wallet_name} reference no.`, "error");
            }
        }
        const pay = payChoice();
        const fromShop = personal() === "shop";
        const bank = !fromShop && isBank(pay);
        const byWallet = pay.value !== "cash" && !fromShop && !bank;
        if (isJob()) {
            if (cart.some((line) => line.kind === "load")) return say("Load can't be in a job order. Ring it up as a separate sale.", "error");
            if (!$("custName").value.trim()) return say("Enter the customer's name for a job order", "error");
            const down = toCents($("downPayment").value);
            if (!down || down >= cartTotal()) return say("Down payment must be more than zero and less than the total", "error");
        }
        if (fromShop || bank) {
            // Nothing to collect (bank: the reference no. is optional).
        } else if (byWallet) {
            if (!$("payRef").value.trim()) return say(`Enter the ${pay.dataset.name} reference no.`, "error");
            if (hasSaleCashOut() && !/^09\d{9}$/.test($("payMobile").value.trim())) {
                $("payMobile").focus();
                return say("Enter the customer's mobile no. (09XXXXXXXXX) for the cash-out", "error");
            }
        } else {
            if (splitOn()) {
                const sent = toCents($("splitAmount").value);
                const name = splitWallet()?.dataset.name || "GCash/Maya";
                if (!splitWallet()) return say("Choose the GCash/Maya account the customer sent to", "error");
                if (!sent || sent % 100) return say(`Enter the amount sent by ${name} in whole pesos (the rest is collected in cash)`, "error");
                if (sent > cashToCollect()) return say(`Amount sent by ${name} is more than the total (${peso(cashToCollect())})`, "error");
                if (!$("splitRef").value.trim()) return say(`Enter the ${name} reference no.`, "error");
                if (!$("splitRefWarn").hidden) return say($("splitRefWarn").textContent, "error");
            }
            const cash = toCents($("cashIn").value);
            const need = cashToCollect() - splitCents();
            if (need > 0 && cash === null) return say("Enter the cash received", "error");
            if ((cash || 0) < need) return say(`Cash received is less than ${isJob() ? "the down payment" : "the total"} (${peso(need)})`, "error");
        }
        saving = true;
        $("saveSale").disabled = true;
        const win = openReceiptWindow();
        try {
            const result = await postJson("/pos/api/sales", {
                lines: cart.map(linePayload),
                payment_method: bank ? "bank" : byWallet ? "wallet" : "cash",
                pay_wallet_id: byWallet ? Number(pay.value) : null,
                bank: bank ? pay.dataset.name : null,
                payment_reference: byWallet || bank ? $("payRef").value : null,
                amount_sent: byWallet && $("paySent").value.trim() ? $("paySent").value : null,
                cash: byWallet || bank || fromShop ? null : $("cashIn").value,
                split_wallet_id: splitOn() && !byWallet && !bank && !fromShop ? Number(splitWallet().value) : null,
                split_amount: splitOn() && !byWallet && !bank && !fromShop ? $("splitAmount").value : null,
                split_reference: splitOn() && !byWallet && !bank && !fromShop ? $("splitRef").value : null,
                personal: personal() || null,
                customer_name: $("custName").value,
                customer_phone: $("custPhone").value,
                bir_invoice_no: $("birNo").value,
                tarp_specs: hasTarp() ? $("tarpSpecs").value : null,
                is_job_order: isJob(),
                down_payment: isJob() ? $("downPayment").value : null,
                promised_date: isJob() && $("promisedDate").value ? $("promisedDate").value : null,
            });
            const url = `/pos/receipt/sale/${result.id}?autoprint=1`;
            const opened = showReceipt(win, url);
            saleDone(
                `Saved ${escapeHtml(result.sale_no)}${result.balance_cents ? ` (job order, balance ${escapeHtml(peso(result.balance_cents))})` : ""}. ` +
                    (fromShop
                        ? "Personal, from shop funds."
                        : byWallet
                          ? `Paid via ${escapeHtml(pay.dataset.name)}.` +
                            (result.cash_out
                                ? ` Cash-out ${escapeHtml(result.cash_out.txn_no)}: <strong>give ${escapeHtml(peso(result.cash_out.give_cents))} cash</strong>`
                                : "")
                          : bank
                            ? `Paid via ${escapeHtml(pay.dataset.name)}.`
                            : toCents($("cashIn").value)
                              ? `Change: <strong>${escapeHtml(peso(result.change_cents))}</strong>`
                              : `<strong>Give ${escapeHtml(peso(result.change_cents))} cash</strong>`) +
                    (result.bill_references.length ? ` Bills: ${escapeHtml(result.bill_references.join(", "))}.` : "") +
                    (opened ? "" : ` · <a href="${url}" target="receipt">Print receipt</a>`),
            );
            clearSale();
            showEditor(null);
        } catch (err) {
            if (win) win.close();
            say(err.message, "error");
        } finally {
            saving = false;
            $("saveSale").disabled = false;
        }
    });


    // ---------- Parked: on hold, not paid, while another customer is served ----------
    const SALE_FIELDS = ["custName", "custPhone", "birNo", "downPayment", "promisedDate", "tarpSpecs", "cashIn", "payRef", "paySent", "splitAmount", "splitRef"];
    const radio = (name) => document.querySelector(`input[name="${name}"]:checked`)?.value ?? null;
    const setRadio = (name, value) => {
        const el = value !== null && document.querySelector(`input[name="${name}"][value="${CSS.escape(String(value))}"]`);
        if (el) el.checked = true;
    };
    const readFields = (ids) => Object.fromEntries(ids.map((id) => [id, $(id).value]));
    const fillFields = (values) => Object.entries(values || {}).forEach(([id, value]) => $(id) && ($(id).value = value ?? ""));

    const saleInProgress = () => cart.length > 0;

    function saleParking() {
        const names = {};
        cart.forEach((line) => (names[line.name] = (names[line.name] || 0) + line.qty));
        return {
            kind: "sale",
            label: $("custName").value.trim(),
            summary: Object.entries(names).map(([name, qty]) => (qty > 1 ? `${name} ×${qty}` : name)).join(", "),
            total_cents: cartTotal(),
            data: {
                cart: cart.slice(),
                fields: readFields(SALE_FIELDS),
                isJob: isJob(),
                pay: radio("pay"),
                personal: personal(),
                split: $("splitPay").checked,
                splitWallet: radio("split_wallet"),
            },
        };
    }

    const OLD_TAB_MESSAGE = "This was put on hold on a tab that no longer exists. Ring it up again in the shop sale, then discard it.";
    function restore(item) {
        const data = item.data || {};
        if (item.kind !== "sale") {
            // Parked or kept on the GCash/Maya or Bills payment tab, which were removed.
            throw new Error(OLD_TAB_MESSAGE);
        }
        clearSale();
        showEditor(null);
        cart.push(...(data.cart || []));
        fillFields(data.fields);
        $("payMobile").value = $("custPhone").value;
        $("isJob").checked = !!data.isJob;
        setRadio("pay", data.pay);
        $("splitPay").checked = !!data.split;
        if (data.splitWallet) setRadio("split_wallet", data.splitWallet);
        if ($("splitRef").value) $("splitRef").dispatchEvent(new Event("change"));
        if (data.personal) {
            setRadio("personal", data.personal);
            $("jobField").hidden = true;
        }
        if (data.fields?.custName || data.fields?.custPhone || data.fields?.birNo || data.isJob) {
            document.querySelector("#checkoutForm details").open = true;
        }
        renderCart();
        showTab("shop");
    }

    function parkedTime(iso) {
        const at = new Date(iso);
        const time = at.toLocaleTimeString("en-PH", { hour: "numeric", minute: "2-digit" });
        return at.toDateString() === new Date().toDateString() ? time : `${at.toLocaleDateString("en-PH", { month: "short", day: "numeric" })} ${time}`;
    }

    async function loadParked() {
        let items;
        try {
            items = await getJson("/pos/api/parked");
        } catch (_) {
            return;
        }
        $("parkedBar").hidden = !items.length;
        $("parkedList").innerHTML = items
            .map(
                (p) => `<li>
                    <span class="who"><strong>${escapeHtml(p.label)}</strong><span class="muted small">${escapeHtml(p.summary)} · ${escapeHtml(parkedTime(p.parked_at))}</span></span>
                    <span class="amt">${escapeHtml(peso(p.total_cents))}</span>
                    <button type="button" class="btn btn-primary btn-small" data-resume="${p.id}" data-kind="${p.kind}">Resume</button>
                    <button type="button" class="btn btn-ghost btn-small" data-discard="${p.id}" data-label="${escapeHtml(p.label)}" aria-label="Discard">✕</button>
                </li>`,
            )
            .join("");
    }

    async function park(which) {
        const result = await postJson("/pos/api/parked", saleParking());
        clearSale();
        showEditor(null);
        return result;
    }

    // What the buttons show for this user: text, icon, both, or the shop's setting (BPS-332). Saved with their sign-in.
    $("myButtonLabels")?.addEventListener("change", async (event) => {
        try {
            const result = await postJson("/pos/api/me/button-labels", { labels: event.target.value });
            const register = $("tab-shop");
            register.classList.remove("labels-both", "labels-text", "labels-icon");
            register.classList.add(`labels-${result.labels}`);
        } catch (err) {
            say(err.message, "error");
        }
    });

    $("parkSale").addEventListener("click", async () => {
        if (!saleInProgress()) return say("Nothing to park yet. Add an item first.", "error");
        try {
            const result = await park("sale");
            say(`Parked ${result.label}. Ready for the next customer.`);
        } catch (err) {
            say(err.message, "error");
        }
        loadParked();
    });

    $("parkedList").addEventListener("click", async (event) => {
        const resume = event.target.closest("[data-resume]");
        const discard = event.target.closest("[data-discard]");
        if (discard) {
            if (!confirm(`Discard the parked transaction for ${discard.dataset.label}? It was not paid.`)) return;
            await postJson(`/pos/api/parked/${discard.dataset.discard}/discard`, {}).catch((err) => say(err.message, "error"));
            return loadParked();
        }
        if (!resume) return;
        resume.disabled = true;
        try {
            // Whatever is on the screen of the same kind goes on hold in its place.
            const { resume: id, kind } = resume.dataset;
            if (kind !== "sale") throw new Error(OLD_TAB_MESSAGE); // before resuming, so it stays on hold
            let swapped = null;
            if (kind === "sale" && saleInProgress()) swapped = await park("sale");
            const item = await postJson(`/pos/api/parked/${id}/resume`, {});
            restore(item);
            say(`Resumed ${item.label}.${swapped ? ` ${swapped.label} was parked.` : ""}`);
        } catch (err) {
            say(err.message, "error");
        }
        loadParked();
    });

    // ---------- Unsaved work kept on the server (a brownout or a closed browser doesn't lose it) ----------
    // What's being rung up (the same data as parking) is sent to the server a moment after each change,
    // one copy per cashier for the shop sale, and filled back in
    // when the register opens again. The server removes a copy when its transaction is saved or parked;
    // clearing the screen removes it too. A copy also stays in this browser, for when the server can't
    // be reached.
    const DRAFT_KEY = `pos-draft:${document.body.dataset.user || ""}`;
    const DRAFT_KINDS = ["sale"];
    const sent = {}; // kind -> what the server has (JSON text), or null for nothing
    let draftQueue = Promise.resolve(); // one request at a time, in order: a late copy never overwrites a removal
    let draftsReady = false; // nothing is sent until the saved copies have been put back on the screen
    function currentDrafts() {
        return {
            sale: saleInProgress() ? saleParking() : null,
        };
    }
    function keepDraft() {
        if (!draftsReady) return;
        const drafts = currentDrafts();
        const local = Object.fromEntries(Object.entries(drafts).filter(([, d]) => d));
        try {
            if (Object.keys(local).length) localStorage.setItem(DRAFT_KEY, JSON.stringify({ at: new Date().toISOString(), drafts: local }));
            else localStorage.removeItem(DRAFT_KEY);
        } catch {
            // storage blocked or full: the server copy still works
        }
        for (const kind of DRAFT_KINDS) {
            const text = drafts[kind] ? JSON.stringify(drafts[kind]) : null;
            if (text === (sent[kind] ?? null)) continue;
            sent[kind] = text;
            draftQueue = draftQueue
                .then(() =>
                    fetch(text ? "/pos/api/drafts" : `/pos/api/drafts/${kind}`, {
                        method: text ? "PUT" : "DELETE",
                        headers: { "Content-Type": "application/json" },
                        body: text || undefined,
                        keepalive: true, // still sent when the page is closing
                    }),
                )
                .then((response) => {
                    if (!response.ok) throw new Error(String(response.status));
                })
                .catch(() => {
                    if (sent[kind] === text) delete sent[kind]; // try again on the next check
                });
        }
    }
    async function savedDrafts() {
        try {
            const rows = await getJson("/pos/api/drafts");
            const at = rows.map((row) => row.at).sort().pop();
            return { at, drafts: Object.fromEntries(rows.map((row) => [row.kind, row])) };
        } catch {
            // server not reachable: what this browser kept
            try {
                return JSON.parse(localStorage.getItem(DRAFT_KEY) || "null") || { drafts: {} };
            } catch {
                return { drafts: {} };
            }
        }
    }
    async function restoreDraft() {
        const saved = await savedDrafts();
        const drafts = saved.drafts || {};
        // Only the shop sale: copies kept by the GCash/Maya and Bills payment tabs (removed) aren't put back.
        const kinds = ["sale"].filter((kind) => drafts[kind]);
        for (const kind of kinds) {
            sent[kind] = JSON.stringify(drafts[kind]);
            try {
                await restore(drafts[kind]);
            } catch (err) {
                console.error(`Couldn't restore the unsaved ${kind}`, err);
            }
        }
        draftsReady = true;
        if (!kinds.length) return keepDraft();
        const names = { sale: "shop sale" };
        say(
            `Restored the unsaved ${kinds.map((kind) => names[kind]).join(" and ")}` +
                (saved.at ? ` from ${parkedTime(saved.at)}` : "") +
                ". If the register lost power or the tab closed while saving, check Sales first so it isn't saved twice.",
            "warn",
        );
        keepDraft();
    }
    ["input", "change", "click"].forEach((type) => document.addEventListener(type, () => setTimeout(keepDraft, 0)));
    setInterval(keepDraft, 2000); // also catches changes made by code (quotes, a resumed transaction)
    window.addEventListener("pagehide", keepDraft);
    restoreDraft();

    loadParked();
    window.addEventListener("focus", loadParked);
    setInterval(loadParked, 30000);

    // A shop sale for a bills customer (link after saving bills, or "Next: Shop sale" on the online
    // entry form): fill in the customer, nothing else.
    function shopSaleFor(name, phone) {
        if (saleInProgress()) {
            say("Finish or park the current shop sale first.", "error");
            showTab("shop");
            return;
        }
        $("custName").value = String(name || "").toUpperCase();
        $("custPhone").value = $("payMobile").value = String(phone || "").replace(/\D/g, "").slice(0, 11);
        document.querySelector("#checkoutForm details").open = true;
        showTab("shop");
        hush();
    }
    window.addEventListener("pos:shop-sale-for", (event) => shopSaleFor(event.detail.name, event.detail.phone));
    const fromUrl = new URLSearchParams(window.location.search);
    if (fromUrl.get("customer_name") || fromUrl.get("customer_phone")) {
        shopSaleFor(fromUrl.get("customer_name"), fromUrl.get("customer_phone"));
        history.replaceState(null, "", "/pos");
    } else if (fromUrl.get("tab") === "bills") {
        // Old links to the Bills payment tab (removed): bills are added with BILL in the shop sale.
        if (document.querySelector(".svc-btn[data-bill]")) document.querySelector(".svc-btn[data-bill]").click();
        history.replaceState(null, "", "/pos");
    }

    // ---------- Suggestions from past transactions ----------
    const pesoInput = (cents) => (cents % 100 ? (cents / 100).toFixed(2) : String(cents / 100));
    const networkNames = {};
    document.querySelectorAll('input[name="network"]').forEach((el) => (networkNames[el.value] = el.dataset.name));

    attachSuggest($("svcDesc"), {
        fetchItems: (q) => getJson(`/pos/api/suggest/service?service_id=${currentService.id}&q=${encodeURIComponent(q)}`),
        render: (s) =>
            `<strong>${escapeHtml(s.description)}</strong><span class="muted">${escapeHtml(peso(s.price_cents))}${s.preset ? "" : " · past sale"}</span>`,
        onPick: (s) => {
            $("svcDesc").value = s.description;
            $("svcPrice").value = pesoInput(s.price_cents);
            $("svcQty").focus();
            $("svcQty").select();
        },
    });

    const mobileFetch = (q) => getJson(`/pos/api/suggest/mobile?q=${encodeURIComponent(q)}`);
    const mobileRender = (m) => {
        const extra = [m.name, networkNames[m.network_id]].filter(Boolean).join(" · ");
        return `<strong>${escapeHtml(m.mobile)}</strong><span class="muted">${escapeHtml(extra)}</span>`;
    };

    attachSuggest($("loadMobile"), {
        minChars: 3,
        fetchItems: mobileFetch,
        render: mobileRender,
        onPick: (m) => {
            $("loadMobile").value = m.mobile;
            const network = m.network_id && document.querySelector(`input[name="network"][value="${m.network_id}"]`);
            if (network) chooseNetwork(network, `${network.dataset.name} as on this number's last load.`);
            $("loadAmount").focus();
        },
    });

    // Warn as soon as a reference no. has been used before, before any cash is handed over.
    warnIfReferenceUsed($("payRef"), (message) => say(message, "error"));

    attachSuggest($("custPhone"), {
        minChars: 3,
        fetchItems: mobileFetch,
        render: mobileRender,
        onPick: (m) => {
            $("custPhone").value = $("payMobile").value = m.mobile;
            if (m.name && !$("custName").value) $("custName").value = m.name;
        },
    });
    attachSuggest($("payMobile"), {
        minChars: 3,
        fetchItems: mobileFetch,
        render: mobileRender,
        onPick: (m) => {
            $("payMobile").value = $("custPhone").value = m.mobile;
            if (m.name && !$("custName").value) $("custName").value = m.name;
        },
    });
})();
