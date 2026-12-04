/* Sinfdoshlar albomi: then/now flip, copying invite links, «Esimda!». */
(function () {
  "use strict";
  var toastEl = document.querySelector(".al-toast");
  var toastTimer = 0;
  function toast(text) {
    if (!toastEl) return;
    toastEl.textContent = text;
    toastEl.hidden = false;
    toastEl.classList.add("is-on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toastEl.classList.remove("is-on");
      setTimeout(function () { toastEl.hidden = true; }, 250);
    }, 2200);
  }
  function csrf() {
    var el = document.querySelector("[name=csrfmiddlewaretoken]");
    return el ? el.value : "";
  }

  document.addEventListener("click", function (e) {
    var flip = e.target.closest(".al-face-pic.can-flip");
    if (flip) {
      flip.classList.toggle("is-flipped");
      var badge = flip.querySelector(".al-face-badge");
      if (badge) badge.textContent = flip.classList.contains("is-flipped") ? badge.dataset.now : badge.dataset.then;
      return;
    }

    var copy = e.target.closest("[data-copy]");
    if (copy) {
      var url = copy.getAttribute("data-copy");
      var done = function () { toast("Havola nusxalandi — sinfdoshingizga yuboring"); };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(url).then(done, function () { window.prompt("Havolani nusxalang:", url); });
      } else {
        window.prompt("Havolani nusxalang:", url);
      }
      return;
    }

    var rem = e.target.closest(".al-remember");
    if (rem && !rem.disabled) {
      rem.disabled = true;
      fetch(rem.dataset.url, { method: "POST", headers: { "X-CSRFToken": csrf() }, credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : Promise.reject(r); })
        .then(function (d) {
          rem.classList.toggle("is-on", d.on);
          rem.setAttribute("aria-pressed", d.on ? "true" : "false");
          rem.querySelector("b").textContent = d.count;
          if (d.on) {
            rem.classList.remove("is-pop");
            void rem.offsetWidth;
            rem.classList.add("is-pop");
          }
        })
        .catch(function () { toast("Ulanib bo'lmadi — qayta urinib ko'ring"); })
        .then(function () { rem.disabled = false; });
    }
  });

  // Arriving at #karta-12 or #xotira-5 after saving: make it glow once.
  var hit = location.hash && document.getElementById(location.hash.slice(1));
  if (hit && /^(karta|xotira)-/.test(hit.id)) hit.classList.add("is-hit");
})();
