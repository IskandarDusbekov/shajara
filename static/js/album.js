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

    var pic = e.target.closest(".al-face-pic[data-href]");
    if (pic) { location.href = pic.dataset.href; return; }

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

/* The class picture: names on faces, and putting them there. */
(function () {
  "use strict";
  var box = document.getElementById("al-photo");
  var dataEl = document.getElementById("al-face-data");
  if (!box || !dataEl) return;
  var data = JSON.parse(dataEl.textContent);
  var dots = box.querySelector(".al-photo-dots");
  var pick = box.querySelector(".al-photo-pick");
  var select = pick.querySelector("select");
  var modeBtn = document.getElementById("al-photo-mode");
  var namesBox = document.getElementById("al-photo-names");
  var countEls = document.querySelectorAll(".al-tagcount");
  var tabCount = document.querySelector('.al-tabs a[href="#sinf-surati"] small');
  var editing = false, spot = null;

  function csrf() {
    var el = document.querySelector("[name=csrfmiddlewaretoken]");
    return el ? el.value : "";
  }

  function render() {
    dots.innerHTML = "";
    data.tags.forEach(function (t) {
      var d = document.createElement("button");
      d.type = "button";
      d.className = "al-dot";
      d.style.left = (t.x * 100) + "%";
      d.style.top = (t.y * 100) + "%";
      d.dataset.id = t.id;
      d.dataset.short = t.short || t.name;
      d.innerHTML = '<i></i><span></span>';
      d.querySelector("span").textContent = t.short || t.name;
      d.title = t.name;
      d.setAttribute("aria-label", t.name);
      dots.appendChild(d);
    });
    countEls.forEach(function (el) { el.textContent = data.tags.length; });
    if (tabCount) tabCount.textContent = data.tags.length;
  }

  function fillSelect(current) {
    var tagged = {};
    data.tags.forEach(function (t) { tagged[t.id] = true; });
    select.innerHTML = '<option value="">— ismni tanlang —</option>';
    data.cards.forEach(function (c) {
      var o = document.createElement("option");
      o.value = c.id;
      o.textContent = c.name + (c.teacher ? " (ustoz)" : "") + (tagged[c.id] && c.id !== current ? " ✓" : "");
      if (c.id === current) o.selected = true;
      select.appendChild(o);
    });
  }

  function send(params) {
    var body = new URLSearchParams(params);
    return fetch(data.url, { method: "POST", body: body, credentials: "same-origin",
                             headers: { "X-CSRFToken": csrf() } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.tags) { data.tags = d.tags; render(); }
        else if (d.error) alert(d.error);
      });
  }

  function openPick(x, y, current) {
    spot = { x: x, y: y, current: current || null };
    fillSelect(current || null);
    pick.hidden = false;
    pick.style.left = Math.min(Math.max(x * 100, 18), 82) + "%";
    pick.style.top = (y > 0.55 ? y * 100 - 4 : y * 100 + 6) + "%";
    pick.classList.toggle("is-up", y > 0.55);
    var rm = pick.querySelector('[data-act="remove"]');
    if (current && !rm) {
      rm = document.createElement("button");
      rm.type = "button"; rm.className = "pf-btn"; rm.dataset.act = "remove"; rm.textContent = "Olib tashlash";
      pick.querySelector(".al-photo-pick-btns").appendChild(rm);
    } else if (!current && rm) rm.remove();
    setTimeout(function () { select.focus(); }, 30);
  }
  function closePick() { pick.hidden = true; spot = null; box.querySelector(".al-ghost") && box.querySelector(".al-ghost").remove(); }

  modeBtn.addEventListener("click", function () {
    editing = !editing;
    box.classList.toggle("is-editing", editing);
    modeBtn.classList.toggle("pf-btn-primary", editing);
    modeBtn.querySelector("span").textContent = editing ? "Tayyor" : "Yuzlarni belgilash";
    if (!editing) closePick();
  });
  namesBox.addEventListener("change", function () { box.classList.toggle("hide-names", !namesBox.checked); });

  box.addEventListener("click", function (e) {
    if (e.target.closest(".al-photo-pick")) return;
    var dot = e.target.closest(".al-dot");
    if (dot) {
      if (editing) {
        var t = data.tags.filter(function (t) { return String(t.id) === dot.dataset.id; })[0];
        openPick(t.x, t.y, t.id);
      } else {
        var open = !dot.classList.contains("is-open");
        dots.querySelectorAll(".al-dot.is-open").forEach(function (o) { o.classList.remove("is-open"); o.querySelector("span").textContent = o.dataset.short; });
        if (open) { dot.classList.add("is-open"); dot.querySelector("span").textContent = dot.title; }
      }
      return;
    }
    if (!editing) {
      // a tap on the picture: show every name for a moment
      box.classList.add("flash-names");
      setTimeout(function () { box.classList.remove("flash-names"); }, 1800);
      return;
    }
    var img = box.querySelector("img").getBoundingClientRect();
    var x = (e.clientX - img.left) / img.width, y = (e.clientY - img.top) / img.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    closePick();
    var g = document.createElement("span");
    g.className = "al-ghost"; g.style.left = (x * 100) + "%"; g.style.top = (y * 100) + "%";
    dots.appendChild(g);
    openPick(x, y);
  });

  pick.addEventListener("click", function (e) {
    var act = e.target.closest("[data-act]");
    if (!act || !spot) return;
    if (act.dataset.act === "cancel") return closePick();
    if (act.dataset.act === "remove") {
      send({ card: spot.current, remove: 1 }).then(closePick);
      return;
    }
    if (!select.value) { select.focus(); return; }
    var s = spot, card = select.value;
    var first = (s.current && String(s.current) !== card) ? send({ card: s.current, remove: 1 }) : Promise.resolve();
    first.then(function () { return send({ card: card, x: s.x.toFixed(4), y: s.y.toFixed(4) }); }).then(closePick);
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closePick(); });

  render();
})();

/* «Qayerda yashaymiz»: Uzbekistan's regions drawn from GeoJSON, shaded by how many live there. */
(function () {
  "use strict";
  var wrap = document.querySelector(".al-map");
  var dataEl = document.getElementById("al-map-data");
  if (!wrap || !dataEl) return;
  var data = JSON.parse(dataEl.textContent);
  var svg = wrap.querySelector("svg");
  var info = wrap.querySelector(".al-map-info");
  var NS = "http://www.w3.org/2000/svg";
  var W = 1000, H = 620, PAD = 14;

  fetch(wrap.dataset.geo).then(function (r) { return r.json(); }).then(function (geo) {
    var minX = 180, maxX = -180, minY = 90, maxY = -90;
    function each(coords, fn) {
      if (typeof coords[0] === "number") return fn(coords);
      coords.forEach(function (c) { each(c, fn); });
    }
    geo.features.forEach(function (f) {
      each(f.geometry.coordinates, function (p) {
        minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]);
        minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
      });
    });
    var k = Math.cos((minY + maxY) / 2 * Math.PI / 180);
    var sx = (W - 2 * PAD) / ((maxX - minX) * k), sy = (H - 2 * PAD) / (maxY - minY);
    var s = Math.min(sx, sy);
    H = Math.ceil((maxY - minY) * s + 2 * PAD);            // as tall as the country, no empty band
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    var offX = (W - (maxX - minX) * k * s) / 2, offY = PAD;
    function pt(p) { return [offX + (p[0] - minX) * k * s, offY + (maxY - p[1]) * s]; }
    function ring(r) { return "M" + r.map(function (p) { var q = pt(p); return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join("L") + "Z"; }

    var top = 0;
    Object.keys(data.regions).forEach(function (r) { top = Math.max(top, data.regions[r].length); });
    var gShapes = document.createElementNS(NS, "g"), gPins = document.createElementNS(NS, "g");
    svg.appendChild(gShapes); svg.appendChild(gPins);

    geo.features.forEach(function (f) {
      var name = f.properties.name, people = data.regions[name] || [];
      var d = "", g = f.geometry;
      (g.type === "Polygon" ? [g.coordinates] : g.coordinates).forEach(function (poly) {
        poly.forEach(function (r) { d += ring(r); });
      });
      var path = document.createElementNS(NS, "path");
      path.setAttribute("d", d);
      path.setAttribute("class", "al-region" + (people.length ? " has-people" : ""));
      if (people.length) path.style.setProperty("--heat", (0.35 + 0.65 * people.length / top).toFixed(2));
      var title = document.createElementNS(NS, "title");
      title.textContent = name + (people.length ? " — " + people.length + " kishi" : "");
      path.appendChild(title);
      path.addEventListener("click", function () { show(name, people, path); });
      gShapes.appendChild(path);

      if (people.length) {
        var c = pt([f.properties.center[1], f.properties.center[0]]);
        var pin = document.createElementNS(NS, "g");
        pin.setAttribute("class", "al-pin");
        pin.setAttribute("transform", "translate(" + c[0].toFixed(1) + "," + c[1].toFixed(1) + ")");
        var r = 24 + Math.min(people.length, 10) * 2.5;
        pin.innerHTML = '<circle class="al-pin-pulse" r="' + r + '"></circle><circle r="' + r + '"></circle>' +
          '<text dy="0.35em">' + people.length + "</text>";
        pin.addEventListener("click", function () { show(name, people, path); });
        gPins.appendChild(pin);
      }
    });

    function show(name, people, path) {
      svg.querySelectorAll(".al-region.is-on").forEach(function (p) { p.classList.remove("is-on"); });
      path.classList.add("is-on");
      info.innerHTML = "";
      var b = document.createElement("b");
      b.textContent = name + (people.length ? " — " + people.length + " kishi" : "");
      info.appendChild(b);
      if (!people.length) { info.appendChild(document.createTextNode(": hali hech kim yo'q.")); return; }
      var ul = document.createElement("div");
      ul.className = "al-map-names";
      people.forEach(function (p) {
        var sp = document.createElement("span");
        sp.textContent = p.name + (p.place ? " (" + p.place + ")" : "");
        ul.appendChild(sp);
      });
      info.appendChild(ul);
    }
  });
})();

/* One section at a time: the page was a very long scroll on a phone. */
(function () {
  "use strict";
  var nav = document.querySelector(".al-tabs[data-paged]");
  if (!nav) return;
  var shell = document.querySelector(".al-shell");
  var links = Array.prototype.slice.call(nav.querySelectorAll('a[href^="#"]'));
  var sections = links.map(function (a) { return document.getElementById(a.getAttribute("href").slice(1)); })
    .filter(Boolean);
  if (!sections.length) return;
  shell.classList.add("al-paged");

  function sectionFor(id) {
    var el = id && document.getElementById(id);
    if (!el) return null;
    return sections.filter(function (s) { return s === el || s.contains(el); })[0] || null;
  }
  function show(sec, scroll) {
    sections.forEach(function (s) { s.classList.toggle("is-active", s === sec); });
    links.forEach(function (a) { a.classList.toggle("is-current", a.getAttribute("href") === "#" + sec.id); });
    var cur = nav.querySelector(".is-current");
    if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: "nearest", inline: "center" });
    if (scroll) {
      var top = nav.getBoundingClientRect().top + window.pageYOffset - 52;
      if (window.pageYOffset > top) window.scrollTo(0, top);
    }
  }
  links.forEach(function (a) {
    a.addEventListener("click", function (e) {
      e.preventDefault();
      var sec = sectionFor(a.getAttribute("href").slice(1));
      show(sec, true);
      history.replaceState(null, "", "#" + sec.id);
    });
  });
  // any other in-page link (#karta-5 on a memory's name, #uchrashuv on the countdown) opens its section
  document.addEventListener("click", function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a || nav.contains(a)) return;
    var sec = sectionFor(a.getAttribute("href").slice(1));
    if (sec) show(sec, false);
  });
  var first = sectionFor(location.hash.slice(1)) || sections[0];
  show(first, false);
  if (location.hash && first !== sections[0]) {
    var target = document.getElementById(location.hash.slice(1));
    if (target) setTimeout(function () { target.scrollIntoView({ block: "start" }); }, 0);
  }
})();

/* A card's own page: tap «O'shanda» or «Hozir» to put a picture there; it uploads at once. */
(function () {
  "use strict";
  var form = document.getElementById("al-photo-form");
  if (!form) return;
  form.querySelectorAll('input[type="file"]').forEach(function (input) {
    input.addEventListener("change", function () {
      if (!input.files || !input.files.length) return;
      var slot = input.closest(".al-slot");
      slot.classList.add("is-busy");
      form.querySelectorAll('input[type="file"]').forEach(function (other) { if (other !== input) other.disabled = true; });
      form.submit();
    });
  });
  form.addEventListener("click", function (e) {
    var b = e.target.closest("[data-pick]");
    if (!b) return;
    form.querySelector('input[name="' + b.dataset.pick + '"]').click();
  });
})();

/* «Tezkor qo'shish»: many pictures at once. Each is shrunk on the phone first
   (big camera files upload slowly) and sent on its own, so one bad file or a
   size limit never loses the rest. */
(function () {
  "use strict";
  var box = document.getElementById("al-quick");
  var input = document.getElementById("al-quick-input");
  if (!box || !input) return;
  var bar = box.querySelector(".al-quick-progress");
  var fill = bar.querySelector("i");
  var label = bar.querySelector("span");
  var when = document.getElementById("al-quick-when");

  function csrf() {
    var el = document.querySelector("[name=csrfmiddlewaretoken]");
    return el ? el.value : "";
  }

  function shrink(file) {
    return new Promise(function (resolve) {
      if (file.size < 900 * 1024 && /jpe?g$/i.test(file.type)) return resolve(file);
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        var max = 2000, w = img.naturalWidth, h = img.naturalHeight, k = Math.min(1, max / Math.max(w, h));
        var c = document.createElement("canvas");
        c.width = Math.round(w * k); c.height = Math.round(h * k);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        c.toBlob(function (b) { resolve(b || file); }, "image/jpeg", 0.86);
      };
      img.onerror = function () { URL.revokeObjectURL(url); resolve(file); };
      img.src = url;
    });
  }

  input.addEventListener("change", function () {
    var files = Array.prototype.slice.call(input.files || []);
    if (!files.length) return;
    var done = 0, bad = 0, i = 0;
    box.classList.add("is-busy");
    bar.hidden = false;
    function step() {
      fill.style.width = Math.round(100 * (done + bad) / files.length) + "%";
      label.textContent = (done + bad) + " / " + files.length + " yuklandi" + (bad ? " · " + bad + " tasi rasm emas" : "");
      if (i >= files.length) {
        label.textContent = done + " ta surat qo'shildi" + (bad ? " · " + bad + " tasi o'tmadi" : "") + " ✓";
        setTimeout(function () { location.hash = "#xotiralar"; location.reload(); }, 700);
        return;
      }
      var f = files[i++];
      shrink(f).then(function (blob) {
        var fd = new FormData();
        fd.append("photo", blob, (f.name || "surat").replace(/\.[^.]+$/, "") + ".jpg");
        fd.append("when", when ? when.value : "");
        if (i === files.length) fd.append("last", "1");
        return fetch(box.dataset.url, { method: "POST", body: fd, credentials: "same-origin", headers: { "X-CSRFToken": csrf() } });
      }).then(function (r) { if (r.ok) done++; else bad++; })
        .catch(function () { bad++; })
        .then(step);
    }
    step();
  });
})();

/* The gallery's big view: swipe or arrows, «Esimda!», delete for whoever may. */
(function () {
  "use strict";
  var lb = document.getElementById("al-lightbox");
  var dataEl = document.getElementById("al-gallery-data");
  if (!lb || !dataEl) return;
  var items = JSON.parse(dataEl.textContent);
  if (!items.length) return;
  var img = lb.querySelector("img"), cap = lb.querySelector(".al-lb-cap"), meta = lb.querySelector(".al-lb-meta");
  var count = lb.querySelector(".al-lb-count"), rem = lb.querySelector(".al-remember"), del = lb.querySelector(".al-lb-del");
  var at = 0, startX = null;

  function csrf() {
    var el = document.querySelector("[name=csrfmiddlewaretoken]");
    return el ? el.value : "";
  }
  function paint() {
    var it = items[at];
    img.src = it.url;
    cap.textContent = it.caption || "";
    meta.textContent = [it.author, it.when !== it.caption && it.when].filter(Boolean).join(" · ");
    count.textContent = (at + 1) + " / " + items.length;
    rem.classList.toggle("is-on", it.mine);
    rem.querySelector("b").textContent = it.n;
    del.hidden = !it.delete;
    if (it.delete) del.action = it.delete;
  }
  function open(i) { at = i; paint(); lb.hidden = false; document.body.style.overflow = "hidden"; }
  function close() { lb.hidden = true; document.body.style.overflow = ""; }
  function go(d) { at = (at + d + items.length) % items.length; paint(); }

  document.addEventListener("click", function (e) {
    var it = e.target.closest(".al-gal-item");
    if (it) open(+it.dataset.i);
  });
  lb.querySelector(".al-lb-close").addEventListener("click", close);
  lb.querySelector(".is-prev").addEventListener("click", function () { go(-1); });
  lb.querySelector(".is-next").addEventListener("click", function () { go(1); });
  lb.addEventListener("click", function (e) { if (e.target === lb) close(); });
  document.addEventListener("keydown", function (e) {
    if (lb.hidden) return;
    if (e.key === "Escape") close();
    if (e.key === "ArrowLeft") go(-1);
    if (e.key === "ArrowRight") go(1);
  });
  lb.addEventListener("touchstart", function (e) { startX = e.touches[0].clientX; }, { passive: true });
  lb.addEventListener("touchend", function (e) {
    if (startX === null) return;
    var dx = e.changedTouches[0].clientX - startX;
    if (Math.abs(dx) > 50) go(dx < 0 ? 1 : -1);
    startX = null;
  });
  rem.addEventListener("click", function (e) {
    e.stopPropagation();
    var it = items[at];
    fetch(it.remember, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf() } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        it.mine = d.on; it.n = d.count; paint();
        if (d.on) { rem.classList.remove("is-pop"); void rem.offsetWidth; rem.classList.add("is-pop"); }
      });
  });
})();

/* The first-steps guide: hide it for good, and tick «film» once it has been watched. */
(function () {
  "use strict";
  var box = document.getElementById("al-steps");
  if (!box) return;
  var key = box.dataset.key;
  try {
    if (localStorage.getItem("al_steps_hidden_" + key)) { box.remove(); return; }
    if (localStorage.getItem("al_film_seen_" + key)) {
      var li = box.querySelector('[data-step="film"]');
      if (li && !li.classList.contains("is-done")) {
        li.classList.add("is-done"); li.classList.remove("is-next");
        li.querySelector(".al-step-ic").textContent = "✓";
        var link = li.querySelector(".al-step-link"); if (link) link.remove();
        var n = box.querySelector(".al-steps-done");
        n.textContent = +n.textContent + 1;
        if (!box.querySelector(".al-step:not(.is-done)")) box.remove();
      }
    }
  } catch (e) { /* private mode: the guide just stays */ }
  box.querySelector(".al-steps-close").addEventListener("click", function () {
    try { localStorage.setItem("al_steps_hidden_" + key, "1"); } catch (e) {}
    box.remove();
  });
})();
