/* «Avlodlar tarixi»: the family corrects its chapter where it stands. The
   page keeps its look; texts become editable in place, every block gets a
   small × to remove it, and «Saqlash» sends only what changed. */
(function () {
  "use strict";
  var cfg = window.AV_EDIT;
  var start = document.getElementById("av-edit-start");
  var bar = document.getElementById("av-editbar");
  if (!cfg || !start || !bar) return;
  var page = document.querySelector(".av-page");
  var saveBtn = document.getElementById("av-edit-save");
  var cancelBtn = document.getElementById("av-edit-cancel");
  var editing = false, before = new Map();

  function blocks() { return page.querySelectorAll(".av-chapter:not(.is-locked) [data-bid]"); }
  function titles() { return page.querySelectorAll("[data-edit-title]"); }

  function textOf(el) {
    if (!el) return "";
    var x = el.querySelector(":scope > .av-x");
    var text = el.innerText || "";
    if (x) text = text.replace(x.innerText, "");
    return text.replace(/\s+/g, " ").trim();
  }

  function valueOf(el) {
    var t = el.getAttribute("data-t");
    if (t === "fact") {
      return { title: textOf(el.querySelector("[data-part=title]")), text: textOf(el.querySelector("[data-part=text]")) };
    }
    if (t === "list") {
      return Array.prototype.map.call(el.querySelectorAll("li"), textOf).filter(Boolean);
    }
    return textOf(el);
  }

  function editableParts(el) {
    var t = el.getAttribute("data-t");
    if (t === "img" || t === "table") return [];
    if (t === "fact") return Array.prototype.slice.call(el.querySelectorAll("[data-part]"));
    if (t === "list") return Array.prototype.slice.call(el.querySelectorAll("li"));
    return [el];
  }

  function plainPaste(e) {
    e.preventDefault();
    var text = (e.clipboardData || window.clipboardData).getData("text");
    document.execCommand("insertText", false, text.replace(/\s+/g, " "));
  }

  function noEnter(e) { if (e.key === "Enter") e.preventDefault(); }

  function enter() {
    editing = true;
    before.clear();
    document.body.classList.add("av-editing");
    bar.hidden = false;
    blocks().forEach(function (el) {
      before.set(el, JSON.stringify(valueOf(el)));
      editableParts(el).forEach(function (part) {
        part.contentEditable = "true";
        part.spellcheck = false;
        part.addEventListener("paste", plainPaste);
        part.addEventListener("keydown", noEnter);
      });
      var x = document.createElement("button");
      x.type = "button";
      x.className = "av-x";
      x.title = "O'chirish";
      x.setAttribute("aria-label", "Bu qismni o'chirish");
      x.textContent = "×";
      x.contentEditable = "false";
      x.addEventListener("click", function (e) {
        e.preventDefault();
        var off = el.classList.toggle("is-removed");
        x.textContent = off ? "↺" : "×";
        x.title = off ? "Qaytarish" : "O'chirish";
      });
      el.appendChild(x);
    });
    titles().forEach(function (el) {
      before.set(el, textOf(el));
      el.contentEditable = "true";
      el.addEventListener("paste", plainPaste);
      el.addEventListener("keydown", noEnter);
    });
  }

  function leave(restore) {
    editing = false;
    document.body.classList.remove("av-editing");
    bar.hidden = true;
    page.querySelectorAll(".av-x").forEach(function (x) { x.remove(); });
    page.querySelectorAll("[contenteditable]").forEach(function (el) { el.removeAttribute("contenteditable"); });
    if (restore) location.reload();
  }

  function changes() {
    var out = {}, n = 0;
    blocks().forEach(function (el) {
      var bid = el.getAttribute("data-bid");
      if (el.classList.contains("is-removed")) { out[bid] = null; n++; return; }
      var now = valueOf(el);
      if (JSON.stringify(now) !== before.get(el)) { out[bid] = now; n++; }
    });
    titles().forEach(function (el) {
      var now = textOf(el);
      if (now && now !== before.get(el)) { out["title:" + el.getAttribute("data-edit-title")] = now; n++; }
    });
    return n ? out : null;
  }

  start.addEventListener("click", function () {
    if (!editing) enter();
    var first = page.querySelector(".av-chapter:not(.is-locked)");
    if (first) first.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  cancelBtn.addEventListener("click", function () { leave(!!changes()); });
  saveBtn.addEventListener("click", function () {
    var edits = changes();
    if (!edits) { leave(false); return; }
    saveBtn.disabled = true;
    saveBtn.textContent = "Saqlanmoqda…";
    fetch(cfg.url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": cfg.csrf },
      body: JSON.stringify({ edits: edits }),
    }).then(function (r) { return r.json().then(function (d) { return [r.ok, d]; }); })
      .then(function (res) {
        if (!res[0] || !res[1].ok) throw new Error(res[1].error || "Saqlanmadi");
        editing = false;
        location.reload();
      })
      .catch(function (err) {
        saveBtn.disabled = false;
        saveBtn.textContent = "Saqlash";
        alert((err && err.message) || "Saqlanmadi. Internetni tekshirib, qayta urinib ko'ring.");
      });
  });
  window.addEventListener("beforeunload", function (e) {
    if (editing && changes()) { e.preventDefault(); e.returnValue = ""; }
  });
})();
