# 06 · Limitations and next steps

The BPS numbers refer to [BACKLOG.md](../BACKLOG.md), which holds each item's full "done when".

## A. Data limitations

- **Payment references are typed by people.** A bill is Pending until someone enters its reference, so pending counts, Card balances and End of day are only as current as that typing. Get Sheet References and Get SMWD References help, but only one water district has a lookup.
- **Imported history is uneven.** Rows from the spreadsheet years may have no time of day (they show at midnight in Busiest times), no due date (left out of the late-payment rate), or amounts that differ from the rules (flagged, not corrected).
- **A customer is an account number.** One person with several accounts counts as several customers in Insights.
- **Late means the customer paid after the due date.** BPS doesn't measure whether the shop paid the biller on time.
- **Stock depends on the pick list.** Free-text services use no materials, so their cost and profit are unknown.
- **Personal data in the Google Sheet.** The backup includes customer names and phone numbers. What it should carry is still to be decided (BPS-294).

## B. Technical limitations

- **Every copy is on one disk.** The live database and all its `.db` backups are on the shop computer. A disk failure loses them all, leaving only the Google Sheet, which is for reading, not restoring (BPS-328).
- **Some rules live only in the code.** Bills find their biller rule by name and their channel by code. Most user and wallet ids are plain integers, and the duplicate and reference-used-once rules are checked by the server, not by database constraints. A direct database edit or a bug could break them (BPS-293).
- **Balances are worked out, not kept as a ledger.** End of day, Card balances and reconciliation recompute money movements from each bill's current state. A correction changes history rather than adding an entry (BPS-291).
- **One computer, one writer.** SQLite and one shop computer suit one shop. There is no remote access from outside the shop (BPS-226).
- **The register's JavaScript has no tests of its own.** The server checks every save, and the tests cover the server, but screen behaviour is checked by hand.
- **The container runs as root, with no health check** (BPS-321). Demo data is not yet identical between builds (BPS-322).
- **Old columns remain** from before stabilisation (BPS-212).
- **Reconciliation snapshots aren't frozen.** A closed day can't yet be finalised as an immutable record to review later (BPS-210, in progress).

## C. Next steps

In backlog order:

1. **Daily reconciliation snapshots** (BPS-210, now): finalise a day, keep its totals and over/short unchanged, and review past days.
2. **A backup away from the shop computer** (BPS-328): a scheduled copy to a USB drive or a cloud folder, encrypted if it leaves the shop, with a rehearsed restore.
3. **A safer container** (BPS-321): a non-root user and a health check, tested on Dokploy.
4. **Rules in the database** (BPS-293): bills linked to their rule and channel by id, fixed status lists, unique indexes for references and part payments.
5. **An append-only money ledger** (BPS-291): payments, replenishments and corrections as entries that add up to the balances.
6. **A decision on personal data in the Google Sheet** (BPS-294).
7. **Customer confirmations by SMS or Viber** (BPS-209), once there's a provider. The code is in place but switched off ([DEC-096](../DECISIONS.md#stock-and-costs)).
8. **Import review and replay by batch** (BPS-211).

Later: remote monitoring for the owner through Cloudflare Tunnel and Access (BPS-226), a UPS for the counter (BPS-248), a separate read-only app for the 2020–2025 yearly history (BPS-223), and a demo video once the app is final (BPS-228).

## D. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| The shop computer's disk fails | All data and backups lost | Google Sheet copy for re-entering by hand; off-site backups planned (BPS-328); [runbook](../recovery_runbook.md#the-shop-computer-is-lost) |
| A bill collected but never paid out | A customer's service is cut; the shop owes it | Pending status, due-date filters, Payment Sheet; End of day doesn't count it as paid out until its reference is entered |
| A cashier's mistake or dishonesty | Cash short, wrong records | Blind counts, server-checked rights, admin-only voids with PIN, audit logs, drawer handovers per shift |
| An update breaks the app at the counter | The counter stops | CI on every push, a copy saved before each migration, [rollback steps](../recovery_runbook.md#an-update-went-wrong); security updates in their own PR |
| A brownout mid-sale | Lost work, a half-saved sale | Drafts saved on the server as typed; a UPS recommended (BPS-248) |
| Shop data or numbers leak through the public repo | Privacy and business exposure | Business details in a private repo, never committed data, made-up demo data, uploads for logos |
| The water district or bank changes its pages or files | Lookups or reconciliation stop | Both are read-only helpers with a preview; references can always be typed by hand |
