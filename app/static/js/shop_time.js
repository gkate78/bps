// The shop's clock in the browser (BPS-292): today's date and the time as the shop's zone has them,
// whatever zone the phone or PC is set to. The zone comes from the server (meta shop-timezone).
(function () {
    const meta = document.querySelector('meta[name="shop-timezone"]');
    const zone = (meta && meta.content) || undefined;
    let format;
    try {
        format = new Intl.DateTimeFormat("en-CA", {
            timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
            hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
        });
    } catch (err) {
        format = new Intl.DateTimeFormat("en-CA", {
            year: "numeric", month: "2-digit", day: "2-digit",
            hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
        });
    }
    /** The shop's date and time as YYYY-MM-DDTHH:mm:ss (no zone), as the server stores it. */
    window.shopNowISO = function (d) {
        const parts = {};
        format.formatToParts(d || new Date()).forEach((p) => { parts[p.type] = p.value; });
        return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}`;
    };
    /** The shop's date today, YYYY-MM-DD. */
    window.shopToday = function () {
        return window.shopNowISO().slice(0, 10);
    };
})();
