/* «O'shanda → Hozir»: the class one face at a time, made to be screen-recorded
   for Reels / Stories. Pictures load before it starts so nothing pops in late. */
(function () {
  "use strict";
  var data = JSON.parse(document.getElementById("af-data").textContent);
  var stage = document.getElementById("af-stage");
  var intro = document.getElementById("af-intro");
  var end = document.getElementById("af-end");
  var timers = [], running = false;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function later(fn, ms) { timers.push(setTimeout(fn, ms)); }
  function clear() { timers.forEach(clearTimeout); timers = []; }

  function preload(urls) {
    return Promise.all(urls.filter(Boolean).map(function (u) {
      return new Promise(function (ok) { var i = new Image(); i.onload = i.onerror = ok; i.src = u; });
    }));
  }

  function scene(node, ms) {
    return function (next) {
      stage.innerHTML = "";
      stage.appendChild(node);
      requestAnimationFrame(function () { node.classList.add("is-in"); });
      later(function () { node.classList.add("is-out"); }, ms - 450);
      later(next, ms);
    };
  }

  function titleScene() {
    var n = el("div", "af-scene af-title");
    if (data.cover) {
      var img = el("img", "af-cover"); img.src = data.cover; img.alt = "";
      n.appendChild(img);
    }
    n.appendChild(el("div", "af-shade"));
    var t = el("div", "af-title-text");
    t.appendChild(el("div", "af-year", String(data.year)));
    t.appendChild(el("div", "af-school", data.school + " · " + data.class_name));
    if (data.city) t.appendChild(el("div", "af-city", data.city));
    n.appendChild(t);
    return scene(n, 4200);
  }

  function gapScene() {
    var n = el("div", "af-scene af-gap");
    var big = el("div", "af-gap-num", "0");
    n.appendChild(big);
    n.appendChild(el("div", "af-gap-text", "yil o'tdi..."));
    var go = scene(n, 3000);
    return function (next) {
      go(next);
      var target = data.years || 0, t0 = performance.now();
      (function tick(now) {
        var k = Math.min(1, (now - t0) / 1500);
        big.textContent = Math.round(target * (1 - Math.pow(1 - k, 3)));
        if (k < 1 && running) requestAnimationFrame(tick);
      })(t0);
    };
  }

  function personScene(s, i) {
    var both = s.then && s.now;
    var n = el("div", "af-scene af-person" + (i % 2 ? " is-right" : ""));
    var card = el("div", "af-polaroid" + (both ? " can-flip" : ""));
    var face = el("div", "af-faces");
    if (s.then) { var a = el("img", "af-then"); a.src = s.then; a.alt = ""; face.appendChild(a); }
    if (s.now) { var b = el("img", "af-now" + (s.then ? "" : " is-only")); b.src = s.now; b.alt = ""; face.appendChild(b); }
    card.appendChild(face);
    var label = el("div", "af-label", s.then ? String(data.year) : "Hozir");
    card.appendChild(label);
    n.appendChild(card);
    var name = el("div", "af-name", s.name);
    n.appendChild(name);
    if (s.teacher) n.appendChild(el("div", "af-role", "Ustoz" + (s.about ? " · " + s.about : "")));
    var about = el("div", "af-about", s.teacher ? "" : (s.about || ""));
    n.appendChild(about);
    var ms = both ? 4200 : 2600;
    var go = scene(n, ms);
    return function (next) {
      go(next);
      if (both) later(function () { card.classList.add("is-flipped"); label.textContent = "Hozir"; n.classList.add("is-now"); }, 1900);
      else n.classList.add("is-now");
    };
  }

  function endScene() {
    var n = el("div", "af-scene af-end");
    var grid = el("div", "af-grid");
    data.slides.slice(0, 24).forEach(function (s, i) {
      var img = el("img"); img.src = s.now || s.then; img.alt = "";
      img.style.animationDelay = (i * 60) + "ms";
      grid.appendChild(img);
    });
    n.appendChild(grid);
    var t = el("div", "af-end-text");
    t.appendChild(el("div", "af-end-big", "Bir sinf — bir umr"));
    t.appendChild(el("div", "af-end-small", data.school + " · " + data.class_name + " · " + data.year));
    t.appendChild(el("div", "af-brand", "e-Shajara · Sinfdoshlar albomi"));
    n.appendChild(t);
    return function () {
      stage.innerHTML = "";
      stage.appendChild(n);
      requestAnimationFrame(function () { n.classList.add("is-in"); });
      later(finish, 4500);
    };
  }

  function run(list) {
    var i = 0;
    (function next() {
      if (!running) return;
      var f = list[i++];
      if (f) f(next);
    })();
  }

  function start() {
    intro.hidden = true;
    end.hidden = true;
    document.body.classList.add("af-playing");
    running = true;
    stage.innerHTML = '<div class="af-loading">Suratlar yuklanmoqda…</div>';
    var urls = [data.cover];
    data.slides.forEach(function (s) { urls.push(s.then, s.now); });
    preload(urls).then(function () {
      if (!running) return;
      var list = [titleScene()];
      if (data.years) list.push(gapScene());
      data.slides.forEach(function (s, i) { list.push(personScene(s, i)); });
      list.push(endScene());
      run(list);
    });
  }

  function finish() {
    running = false;
    clear();
    document.body.classList.remove("af-playing");
    end.hidden = false;
  }

  function stop() {
    if (!running) return;
    finish();
  }

  document.getElementById("af-go").addEventListener("click", function (e) { e.stopPropagation(); start(); });
  document.getElementById("af-again").addEventListener("click", function (e) { e.stopPropagation(); start(); });
  stage.addEventListener("click", stop);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") stop(); });
})();
