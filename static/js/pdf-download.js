/* PDF books are made on the server and take a while. Instead of leaving the
   person to click again and again, every «.pdf» link shows a progress window:
   while the book is being made, then while it downloads, and saves the file
   at the end. A second click while one is under way does nothing. */
(function () {
  "use strict";

  var busy = false;
  var STAGES = [
    [0, "Shajara ma'lumotlari o'qilmoqda…"],
    [4, "Boblar yozilmoqda…"],
    [9, "Suratlar joylanmoqda…"],
    [16, "Sahifalar terilmoqda…"],
    [28, "Kitob deyarli tayyor, oz qoldi…"],
    [60, "Katta kitob — yana biroz kuting…"],
  ];

  function isPdfLink(a) {
    if (!a || !a.href || a.target === "_blank") return false;
    var url;
    try { url = new URL(a.href, location.href); } catch (e) { return false; }
    if (url.origin !== location.origin || !/\.pdf$/i.test(url.pathname)) return false;
    return !url.searchParams.get("korish");
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  }

  function dialog(title) {
    var wrap = el("div", "pdfp");
    wrap.setAttribute("role", "dialog");
    wrap.setAttribute("aria-modal", "true");
    wrap.setAttribute("aria-live", "polite");
    var box = el("div", "pdfp-box");
    var icon = el("div", "pdfp-icon", "📖");
    var head = el("p", "pdfp-title", title);
    var stage = el("p", "pdfp-stage", STAGES[0][1]);
    var bar = el("div", "pdfp-bar");
    var fill = el("span", "pdfp-fill");
    bar.appendChild(fill);
    var foot = el("p", "pdfp-foot", "0%");
    var actions = el("div", "pdfp-actions");
    box.appendChild(icon); box.appendChild(head); box.appendChild(stage);
    box.appendChild(bar); box.appendChild(foot); box.appendChild(actions);
    wrap.appendChild(box);
    document.body.appendChild(wrap);
    return {
      wrap: wrap, stage: stage, fill: fill, foot: foot, actions: actions, head: head,
      set: function (pct, text) {
        pct = Math.max(0, Math.min(100, pct));
        fill.style.width = pct.toFixed(1) + "%";
        foot.textContent = Math.round(pct) + "%";
        if (text) stage.textContent = text;
      },
      close: function () { if (wrap.parentNode) wrap.parentNode.removeChild(wrap); },
    };
  }

  function fileName(res, fallback) {
    var cd = res.headers.get("Content-Disposition") || "";
    var m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    return m ? decodeURIComponent(m[1]) : fallback;
  }

  function save(blob, name) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }

  function readBody(res, ui) {
    var total = +res.headers.get("Content-Length") || 0;
    if (!res.body || !res.body.getReader || !total) return res.blob();
    var reader = res.body.getReader(), got = 0, parts = [];
    function pump() {
      return reader.read().then(function (r) {
        if (r.done) return new Blob(parts, { type: "application/pdf" });
        parts.push(r.value);
        got += r.value.length;
        ui.set(90 + 10 * got / total, "Yuklanmoqda… " + (got / 1048576).toFixed(1) + " / " + (total / 1048576).toFixed(1) + " MB");
        return pump();
      });
    }
    return pump();
  }

  function start(link) {
    busy = true;
    var title = link.getAttribute("data-pdf-title") || "Kitob tayyorlanmoqda";
    var ui = dialog(title);
    var t0 = Date.now();
    // the server does not say how far it is: an even, slowing climb to 90%
    var timer = setInterval(function () {
      var s = (Date.now() - t0) / 1000;
      var text = STAGES[0][1];
      STAGES.forEach(function (st) { if (s >= st[0]) text = st[1]; });
      ui.set(90 * (1 - Math.exp(-s / 12)), text + "  ·  " + Math.floor(s) + " s");
    }, 250);

    function done() {
      clearInterval(timer);
      busy = false;
    }

    function fail(text) {
      done();
      ui.head.textContent = "Kitob yuklanmadi";
      ui.stage.textContent = text;
      ui.fill.parentNode.style.display = "none";
      ui.foot.textContent = "";
      var again = el("button", "pf-btn pf-btn-primary", "Qayta urinish");
      again.type = "button";
      again.onclick = function () { ui.close(); start(link); };
      var close = el("button", "pf-btn", "Yopish");
      close.type = "button";
      close.onclick = ui.close;
      ui.actions.appendChild(again);
      ui.actions.appendChild(close);
    }

    fetch(link.href, { credentials: "same-origin" }).then(function (res) {
      if (res.status === 429) throw new Error("busy");
      var type = res.headers.get("Content-Type") || "";
      if (!res.ok || type.indexOf("application/pdf") === -1) {
        // a redirect to a page (signed out, not paid): go there as a normal link would
        if (res.redirected && res.url) { done(); ui.close(); location.href = res.url; return null; }
        throw new Error("http " + res.status);
      }
      clearInterval(timer);
      ui.set(90, "Kitob tayyor — yuklanmoqda…");
      var name = fileName(res, "kitob.pdf");
      return readBody(res, ui).then(function (blob) {
        ui.set(100, "Tayyor! Fayl saqlanmoqda.");
        save(blob, name);
        done();
        setTimeout(ui.close, 1400);
      });
    }).catch(function (err) {
      if (err && err.message === "busy") {
        fail("Shu kitob boshqa oynada hali tayyorlanmoqda. Bir daqiqadan keyin qayta urinib ko'ring.");
      } else {
        fail("Internet uzilgan bo'lishi mumkin. Qayta urinib ko'ring.");
      }
    });
  }

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var link = e.target.closest && e.target.closest("a[href]");
    if (!isPdfLink(link) || !window.fetch || !window.Blob) return;
    e.preventDefault();
    if (!busy) start(link);
  });
})();
