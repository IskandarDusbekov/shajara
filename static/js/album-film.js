/* «O'shanda → Hozir»: the class one face at a time, made to be screen-recorded
   for Reels / Stories. Pictures load before it starts so nothing pops in late.
   Order: the year, the years gone by, the class gallery («Esingizdami?»),
   then every classmate then → now, and a closing word. Soft music is played
   by the page itself (no file to download), so a screen recording keeps it. */
(function () {
  "use strict";
  var data = JSON.parse(document.getElementById("af-data").textContent);
  var stage = document.getElementById("af-stage");
  var intro = document.getElementById("af-intro");
  var end = document.getElementById("af-end");
  var musicBtn = document.getElementById("af-music");
  var mark = document.getElementById("af-mark");
  var timers = [], running = false;
  var memories = data.memories || [];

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
      requestAnimationFrame(function () { requestAnimationFrame(function () { node.classList.add("is-in"); }); });
      later(function () { node.classList.add("is-out"); }, ms - 450);
      later(next, ms);
    };
  }

  /* ------------------------------------------------------------ music --
     A gentle piano-like arpeggio over a warm pad: Am – F – C – G. */
  var music = { on: localStorage.getItem("af_music") !== "0", ctx: null, master: null, loop: null };

  function paintMusic() {
    if (!musicBtn) return;
    musicBtn.textContent = music.on ? "♪ Musiqa bilan" : "♪ Musiqasiz";
    musicBtn.setAttribute("aria-pressed", music.on ? "true" : "false");
  }
  if (musicBtn) {
    paintMusic();
    musicBtn.addEventListener("click", function (e) {
      e.stopPropagation();
      music.on = !music.on;
      localStorage.setItem("af_music", music.on ? "1" : "0");
      paintMusic();
    });
  }

  function hz(m) { return 440 * Math.pow(2, (m - 69) / 12); }

  function reverb(ctx) {
    var len = ctx.sampleRate * 2.6, buf = ctx.createBuffer(2, len, ctx.sampleRate);
    for (var ch = 0; ch < 2; ch++) {
      var d = buf.getChannelData(ch);
      for (var i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.6);
    }
    var c = ctx.createConvolver(); c.buffer = buf; return c;
  }

  function startMusic() {
    if (!music.on) return;
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    try { music.ctx = new AC(); } catch (e) { return; }
    var ctx = music.ctx;
    var master = ctx.createGain();
    master.gain.setValueAtTime(0.0001, ctx.currentTime);
    master.gain.exponentialRampToValueAtTime(0.55, ctx.currentTime + 2.5);
    var wet = ctx.createGain(); wet.gain.value = 0.45;
    var verb = reverb(ctx);
    master.connect(ctx.destination);
    master.connect(verb); verb.connect(wet); wet.connect(ctx.destination);
    music.master = master;

    var chords = [  // bass, pad, arpeggio
      [45, [57, 60, 64], [69, 72, 76, 81]],   // Am
      [41, [53, 57, 60], [65, 69, 72, 77]],   // F
      [48, [55, 60, 64], [67, 72, 76, 79]],   // C
      [43, [55, 59, 62], [67, 71, 74, 79]]    // G
    ];
    var beat = 60 / 74, bar = beat * 4, eighth = beat / 2;
    var pattern = [0, 1, 2, 3, 2, 1, 2, 1];

    function note(freq, t, dur, vol, type) {
      var o = ctx.createOscillator(), g = ctx.createGain();
      o.type = type; o.frequency.value = freq;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(vol, t + 0.015);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      o.connect(g); g.connect(master);
      o.start(t); o.stop(t + dur + 0.05);
    }
    function pad(freq, t, dur, vol) {
      var o = ctx.createOscillator(), f = ctx.createBiquadFilter(), g = ctx.createGain();
      o.type = "sawtooth"; o.frequency.value = freq; o.detune.value = (Math.random() - 0.5) * 10;
      f.type = "lowpass"; f.frequency.value = 700;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(vol, t + 1.2);
      g.gain.setValueAtTime(vol, t + dur - 0.6);
      g.gain.linearRampToValueAtTime(0.0001, t + dur + 0.4);
      o.connect(f); f.connect(g); g.connect(master);
      o.start(t); o.stop(t + dur + 0.5);
    }

    var nextBar = ctx.currentTime + 0.2, n = 0;
    function schedule() {
      while (nextBar < ctx.currentTime + 1.5) {
        var c = chords[n % chords.length];
        note(hz(c[0]), nextBar, bar * 0.95, 0.10, "sine");
        c[1].forEach(function (m) { pad(hz(m), nextBar, bar, 0.018); });
        for (var k = 0; k < 8; k++) {
          var m = c[2][pattern[k]];
          note(hz(m), nextBar + k * eighth, 1.6, k === 0 ? 0.075 : 0.05, "triangle");
          note(hz(m) * 2, nextBar + k * eighth, 0.6, 0.008, "sine");  // a little shine
        }
        nextBar += bar; n++;
      }
    }
    schedule();
    music.loop = setInterval(schedule, 300);
  }

  function stopMusic(fade) {
    if (!music.ctx) return;
    var ctx = music.ctx, loop = music.loop;
    music.ctx = null; music.loop = null;
    try {
      music.master.gain.cancelScheduledValues(ctx.currentTime);
      music.master.gain.setValueAtTime(music.master.gain.value, ctx.currentTime);
      music.master.gain.linearRampToValueAtTime(0.0001, ctx.currentTime + fade);
    } catch (e) { /* closed already */ }
    setTimeout(function () { clearInterval(loop); ctx.close && ctx.close(); }, fade * 1000 + 200);
  }

  /* ----------------------------------------------------------- scenes -- */
  function titleScene() {
    var n = el("div", "af-scene af-title");
    if (data.cover) {
      var img = el("img", "af-cover"); img.src = data.cover; img.alt = "";
      n.appendChild(img);
    }
    n.appendChild(el("div", "af-shade"));
    var t = el("div", "af-title-text");
    t.appendChild(el("div", "af-kicker", "Sinfdoshlar albomi"));
    t.appendChild(el("div", "af-year", String(data.year)));
    t.appendChild(el("div", "af-school", data.school + " · " + data.class_name));
    if (data.city) t.appendChild(el("div", "af-city", data.city));
    n.appendChild(t);
    return scene(n, 4600);
  }

  function gapScene() {
    var n = el("div", "af-scene af-gap");
    var big = el("div", "af-gap-num", "0");
    n.appendChild(big);
    n.appendChild(el("div", "af-gap-text", "yil o'tdi..."));
    var go = scene(n, 3200);
    return function (next) {
      go(next);
      var target = data.years || 0, t0 = performance.now();
      (function tick(now) {
        var k = Math.min(1, (now - t0) / 1600);
        big.textContent = Math.round(target * (1 - Math.pow(1 - k, 3)));
        if (k < 1 && running) requestAnimationFrame(tick);
      })(t0);
    };
  }

  function chapterScene(big, small) {
    var n = el("div", "af-scene af-chapter");
    n.appendChild(el("div", "af-chapter-big", big));
    if (small) n.appendChild(el("div", "af-chapter-small", small));
    return scene(n, 2600);
  }

  function memoryScene(m, i) {
    var n = el("div", "af-scene af-memory" + (i % 2 ? " is-alt" : ""));
    var bg = el("img", "af-mem-bg"); bg.src = m.url; bg.alt = "";
    var ph = el("img", "af-mem-photo"); ph.src = m.url; ph.alt = "";
    n.appendChild(bg);
    var frame = el("div", "af-mem-frame");
    frame.appendChild(ph);
    n.appendChild(frame);
    if (m.caption || m.when) {
      var cap = el("div", "af-mem-cap");
      if (m.caption) cap.appendChild(el("div", "af-mem-text", m.caption));
      if (m.when) cap.appendChild(el("div", "af-mem-when", m.when));
      n.appendChild(cap);
    }
    return scene(n, m.caption ? 3400 : 2700);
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
    n.appendChild(el("div", "af-name", s.name));
    if (s.teacher) n.appendChild(el("div", "af-role", "Ustoz" + (s.about ? " · " + s.about : "")));
    n.appendChild(el("div", "af-about", s.teacher ? "" : (s.about || "")));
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
    if (data.cover) { var bg = el("img", "af-end-bg"); bg.src = data.cover; bg.alt = ""; n.appendChild(bg); }
    n.appendChild(el("div", "af-end-shade"));
    var faces = data.slides.map(function (s) { return s.now || s.then; });
    if (faces.length < 8) faces = faces.concat(memories.map(function (m) { return m.url; }));
    var grid = el("div", "af-grid");
    faces.slice(0, 20).forEach(function (u, i) {
      var img = el("img"); img.src = u; img.alt = "";
      img.style.animationDelay = (i * 70) + "ms";
      grid.appendChild(img);
    });
    if (faces.length) n.appendChild(grid);
    var t = el("div", "af-end-text");
    var words = el("div", "af-closing");
    data.closing.split(" ").forEach(function (w, i) {
      var s = el("span", null, w);
      s.style.animationDelay = (1200 + i * 260) + "ms";
      words.appendChild(s);
    });
    t.appendChild(words);
    var nums = [];
    if (data.classmates) nums.push(data.classmates + " sinfdosh");
    if (data.memory_count) nums.push(data.memory_count + " xotira");
    t.appendChild(el("div", "af-end-small", data.school + " · " + data.class_name + " · " + data.year));
    if (nums.length) t.appendChild(el("div", "af-end-nums", nums.join(" · ")));
    n.appendChild(t);
    var made = el("div", "af-made");
    made.appendChild(el("b", null, "e-Shajara"));
    made.appendChild(document.createTextNode("’da yaratildi · " + data.made));
    n.appendChild(made);
    return function () {
      stage.innerHTML = "";
      stage.appendChild(n);
      if (mark) mark.hidden = true;
      requestAnimationFrame(function () { requestAnimationFrame(function () { n.classList.add("is-in"); }); });
      try { localStorage.setItem("al_film_seen_" + data.key, "1"); } catch (e) { /* private mode */ }
      later(function () { stopMusic(3.5); }, 5000);
      later(finish, 8200);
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
    startMusic();
    stage.innerHTML = '<div class="af-loading">Suratlar yuklanmoqda…</div>';
    var urls = [data.cover];
    data.slides.forEach(function (s) { urls.push(s.then, s.now); });
    memories.forEach(function (m) { urls.push(m.url); });
    preload(urls).then(function () {
      if (!running) return;
      if (mark) mark.hidden = false;
      var list = [titleScene()];
      if (data.years) list.push(gapScene());
      if (memories.length) {
        list.push(chapterScene("Esingizdami?", "sinf suratxonasidan"));
        memories.forEach(function (m, i) { list.push(memoryScene(m, i)); });
      }
      if (data.slides.length) {
        list.push(chapterScene("O'shanda → Hozir", data.slides.length + " ta yuz"));
        data.slides.forEach(function (s, i) { list.push(personScene(s, i)); });
      }
      list.push(endScene());
      run(list);
    });
  }

  function finish() {
    running = false;
    clear();
    stopMusic(1.2);
    if (mark) mark.hidden = true;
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
