/* «Animatsiya» — the tree comes alive, made to be screen-recorded.

   1. Every button and bar hides; the board goes dark and frames the whole tree.
   2. A light starts at the top generation and runs along the branches: across
      a marriage to the spouse, down from the couple to each child. Each card
      lights up the moment the light reaches it.
   3. Then a brighter light runs the one line from the eldest ancestor down to
      «Siz» (or the tree's root person), and the camera settles on that card.
   4. A closing card: the tree's name, how many people and generations.
   Tap anywhere (or Esc) to stop. Needs tree-board.js (window.TreeBoard). */
(function () {
  "use strict";

  var B = window.TreeBoard;
  var btn = document.getElementById("film-btn");
  var intro = document.getElementById("film-intro");
  var endCard = document.getElementById("film-end");
  if (!B || !btn || !intro || !endCard) return;

  var NS = "http://www.w3.org/2000/svg";
  var W_MARRY = 0.45;          // relative length of half a marriage line
  var W_BRANCH = 1;            // … and of a parent→child branch
  var MS_PER_STEP = 1150;      // one branch, before the whole film is fitted to its length
  var MIN_MS = 4000, MAX_MS = 14000;
  var PATH_STEP_MS = 650;      // each step of the final «down to you» line

  var running = false, raf = 0, timers = [], layer = null, stopListener = null;

  // ------------------------------------------------------------ geometry --

  function nums(d) { return (d.match(/-?\d+(?:\.\d+)?(?:e-?\d+)?/gi) || []).map(Number); }
  function lineD(x1, y1, x2, y2) { return "M " + x1 + " " + y1 + " L " + x2 + " " + y2; }
  function reverseD(d) {
    var n = nums(d);
    if (n.length === 8) return "M " + n[6] + " " + n[7] + " C " + n[4] + " " + n[5] + ", " + n[2] + " " + n[3] + ", " + n[0] + " " + n[1];
    if (n.length === 4) return lineD(n[2], n[3], n[0], n[1]);
    return d;
  }

  /* People ("p12") and family hubs ("h5") joined by the lines actually drawn
     on the board; each edge knows its shape in both directions. */
  function buildGraph() {
    var adj = {};
    function add(u, v, w, d) {
      (adj[u] = adj[u] || []).push({ to: v, w: w, d: d });
      (adj[v] = adj[v] || []).push({ to: u, w: w, d: d ? reverseD(d) : null });
    }
    B.families.forEach(function (f) {
      var hub = "h" + f.id;
      var fa = f.father_id && B.nodeById[f.father_id];
      var mo = f.mother_id && B.nodeById[f.mother_id];
      var link = B.svg.querySelector('.marriage-link[data-fam="' + f.id + '"]');
      if (fa && mo && link) {
        var x1 = +link.getAttribute("x1"), y1 = +link.getAttribute("y1");
        var x2 = +link.getAttribute("x2"), y2 = +link.getAttribute("y2");
        var mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
        add("p" + f.father_id, hub, W_MARRY, lineD(x1, y1, mx, my));
        add("p" + f.mother_id, hub, W_MARRY, lineD(x2, y2, mx, my));
      } else if (fa || mo) {
        add("p" + (fa ? f.father_id : f.mother_id), hub, 0, null);
      } else {
        return;
      }
      f.child_ids.forEach(function (cid) {
        var path = B.svg.querySelector('.branch-line[data-fam="' + f.id + '"][data-child="' + cid + '"]');
        if (path && B.nodeById[cid]) add(hub, "p" + cid, W_BRANCH, path.getAttribute("d"));
      });
    });
    return adj;
  }

  function shortestFrom(adj, starts) {
    var dist = {}, prev = {}, done = {};
    starts.forEach(function (s) { dist[s] = 0; });
    for (;;) {
      var u = null;
      Object.keys(dist).forEach(function (k) { if (!done[k] && (u === null || dist[k] < dist[u])) u = k; });
      if (u === null) break;
      done[u] = true;
      (adj[u] || []).forEach(function (e) {
        var t = dist[u] + e.w;
        if (dist[e.to] === undefined || t < dist[e.to] - 1e-9) { dist[e.to] = t; prev[e.to] = { from: u, edge: e }; }
      });
    }
    return { dist: dist, prev: prev };
  }

  function targetNode() {
    var me = B.content.querySelector(".leaf-me");
    return (me && me.closest(".leaf-node")) || B.rootNode;
  }

  /* The one line from the eldest ancestor down to the target. */
  function lineageTo(target) {
    var chain = [String(target.dataset.person)];
    var seen = {};
    for (;;) {
      var id = Number(chain[0]);
      var fam = B.families.find(function (f) { return f.child_ids.indexOf(id) !== -1; });
      if (!fam || seen[fam.id]) break;
      seen[fam.id] = true;
      var parent = fam.father_id && B.nodeById[fam.father_id] ? fam.father_id : fam.mother_id;
      if (!parent || !B.nodeById[parent]) break;
      chain.unshift("h" + fam.id);
      chain.unshift(String(parent));
    }
    return chain.map(function (x) { return x.charAt(0) === "h" ? x : "p" + x; });
  }

  // ------------------------------------------------------------- drawing --

  function el(name, attrs, parent) {
    var e = document.createElementNS(NS, name);
    Object.keys(attrs).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (parent) parent.appendChild(e);
    return e;
  }

  /* One light running along one line: a trail drawn behind a bright dot. */
  function makeRun(d, start, dur, gold) {
    var trail = el("path", { d: d, "class": "film-trail" + (gold ? " film-trail-gold" : "") }, layer);
    var len = trail.getTotalLength() || 1;
    trail.style.strokeDasharray = len + " " + len;
    trail.style.strokeDashoffset = len;
    var halo = el("circle", { r: gold ? 11 : 8, "class": "film-halo" }, layer);
    var dot = el("circle", { r: gold ? 5 : 3.8, "class": "film-dot" }, layer);
    halo.style.opacity = dot.style.opacity = 0;
    return { trail: trail, dot: dot, halo: halo, len: len, start: start, dur: Math.max(dur, 1), done: false };
  }

  function stepRun(r, now) {
    if (r.done || now < r.start) return;
    var f = Math.min(1, (now - r.start) / r.dur);
    var eased = f < 0.5 ? 2 * f * f : 1 - Math.pow(-2 * f + 2, 2) / 2;
    r.trail.style.strokeDashoffset = r.len * (1 - eased);
    var p = r.trail.getPointAtLength(r.len * eased);
    [r.dot, r.halo].forEach(function (c) { c.setAttribute("cx", p.x); c.setAttribute("cy", p.y); c.style.opacity = 1; });
    if (f >= 1) {
      r.done = true;
      r.dot.style.opacity = r.halo.style.opacity = 0;
    }
  }

  // --------------------------------------------------------------- camera --

  function viewCentre() {
    var r = B.viewport.getBoundingClientRect();
    return B.map.toWorld(r.left + r.width / 2, r.top + r.height / 2);
  }

  function glideTo(node, scale, ms) {
    var r = node.getBoundingClientRect();
    glideToPoint(B.map.toWorld(r.left + r.width / 2, r.top + r.height / 2), scale, ms);
  }

  function glideToPoint(to, scale, ms) {
    var from = viewCentre(), s0 = B.map.getScale(), t0 = performance.now();
    (function frame(now) {
      if (!running) return;
      var f = Math.min(1, (now - t0) / ms), e = 1 - Math.pow(1 - f, 3);
      B.map.centreOnPoint(from.x + (to.x - from.x) * e, from.y + (to.y - from.y) * e, s0 + (scale - s0) * e);
      if (f < 1) requestAnimationFrame(frame);
    })(t0);
  }

  // ------------------------------------------------------------ the film --

  function later(fn, ms) { timers.push(setTimeout(fn, ms)); }

  function play() {
    var adj = buildGraph();
    var firstRow = B.content.querySelector(".row");
    var starts = firstRow ? Array.prototype.map.call(firstRow.querySelectorAll(".leaf-node"), function (n) { return "p" + n.dataset.person; }) : [];
    if (!starts.length) starts = ["p" + B.rootNode.dataset.person];
    var sp = shortestFrom(adj, starts);

    var maxT = 0;
    Object.keys(sp.dist).forEach(function (k) { maxT = Math.max(maxT, sp.dist[k]); });
    var total = Math.min(MAX_MS, Math.max(MIN_MS, maxT * MS_PER_STEP));
    var k = maxT ? total / maxT : 1;

    var runs = [], lights = [];
    Object.keys(sp.prev).forEach(function (v) {
      var p = sp.prev[v];
      if (p.edge.d) runs.push(makeRun(p.edge.d, sp.dist[p.from] * k, p.edge.w * k, false));
    });
    Object.keys(sp.dist).forEach(function (v) {
      if (v.charAt(0) === "p" && B.nodeById[v.slice(1)]) lights.push({ node: B.nodeById[v.slice(1)], at: sp.dist[v] * k });
    });
    // anyone the light could not reach still lights up at the end
    B.nodes.forEach(function (n) {
      if (sp.dist["p" + n.dataset.person] === undefined) lights.push({ node: n, at: total });
    });

    // the final line, down to «Siz»
    var target = targetNode();
    var chain = lineageTo(target);
    var pathStart = total + 900, pathRuns = [], pathLights = [];
    var wide = B.map.getFitScale() < 0.7;
    if (wide) pathStart = total + 2600;   // first a look at the whole lit tree
    var t = pathStart;
    for (var i = 0; i + 1 < chain.length; i++) {
      var edge = (adj[chain[i]] || []).find(function (e) { return e.to === chain[i + 1]; });
      if (!edge) continue;
      var dur = edge.w ? PATH_STEP_MS * (edge.w / W_BRANCH) : 0;
      if (edge.d) pathRuns.push(makeRun(edge.d, t, dur, true));
      t += dur;
      if (chain[i + 1].charAt(0) === "p") pathLights.push({ node: B.nodeById[chain[i + 1].slice(1)], at: t });
    }
    if (chain.length) pathLights.unshift({ node: B.nodeById[chain[0].slice(1)], at: pathStart });
    var pathEnd = t;

    /* A wide tree framed whole on an upright phone is tiny, so the camera
       comes closer and drifts after the light: towards the cards lit in the
       last moment. A tree that already fits large enough stays framed whole. */
    var worldOf = {};
    B.nodes.forEach(function (n) {
      var r = n.getBoundingClientRect();
      worldOf[n.dataset.person] = B.map.toWorld(r.left + r.width / 2, r.top + r.height / 2);
    });
    var follow = B.map.getFitScale() < 0.7;
    var camScale = Math.min(0.9, B.map.getFitScale() * 1.8);
    var cam = null;
    if (follow) {
      var c0 = { x: 0, y: 0 }, n0 = 0;
      lights.forEach(function (l) { if (l.at === 0) { var w = worldOf[l.node.dataset.person]; c0.x += w.x; c0.y += w.y; n0++; } });
      cam = n0 ? { x: c0.x / n0, y: c0.y / n0 } : viewCentre();
      B.map.centreOnPoint(cam.x, cam.y, camScale);
    }

    var t0 = performance.now();
    (function frame(now) {
      if (!running) return;
      var e = now - t0;
      if (follow && e < total + 600) {
        var sx = 0, sy = 0, sn = 0;
        lights.forEach(function (l) {
          if (l.on && e - l.at < 1400) { var w = worldOf[l.node.dataset.person]; sx += w.x; sy += w.y; sn++; }
        });
        if (sn) {
          cam.x += (sx / sn - cam.x) * 0.035;
          cam.y += (sy / sn - cam.y) * 0.035;
          B.map.centreOnPoint(cam.x, cam.y, camScale);
        }
      }
      runs.forEach(function (r) { stepRun(r, e); });
      pathRuns.forEach(function (r) { stepRun(r, e); });
      lights.forEach(function (l) {
        if (!l.on && e >= l.at) { l.on = true; l.node.classList.add("film-lit"); }
      });
      pathLights.forEach(function (l) {
        if (l.node && !l.on && e >= l.at) { l.on = true; l.node.classList.add("film-path"); }
      });
      if (e < pathEnd + 100) raf = requestAnimationFrame(frame);
    })(t0);

    if (follow) later(function () {
      var xs = [], ys = [];
      Object.keys(worldOf).forEach(function (id) { xs.push(worldOf[id].x); ys.push(worldOf[id].y); });
      glideToPoint({ x: (Math.min.apply(null, xs) + Math.max.apply(null, xs)) / 2,
                     y: (Math.min.apply(null, ys) + Math.max.apply(null, ys)) / 2 }, B.map.getFitScale(), 1500);
    }, total + 700);
    later(function () {
      target.classList.add("film-target");
      // settle a little above the middle: the closing title covers the bottom
      var endScale = Math.min(1.1, Math.max(B.map.getFitScale() * 1.6, 0.7));
      var r = target.getBoundingClientRect();
      var w = B.map.toWorld(r.left + r.width / 2, r.top + r.height / 2);
      glideToPoint({ x: w.x, y: w.y + B.viewport.clientHeight * 0.16 / endScale }, endScale, 1800);
    }, pathEnd + 150);
    later(showEnd, pathEnd + 2300);
  }

  function showEnd() {
    var people = B.nodes.length;
    var gens = B.content.querySelectorAll(".row").length;
    document.getElementById("film-end-stats").textContent = people + " kishi · " + gens + " avlod";
    document.getElementById("film-end-host").textContent = location.host;
    endCard.hidden = false;
    requestAnimationFrame(function () { endCard.classList.add("is-in"); });
    later(function () { document.getElementById("film-end-actions").hidden = false; }, 3500);
  }

  function start() {
    intro.hidden = true;
    if (B.deselect) B.deselect();
    running = true;
    document.body.classList.add("film-on");
    B.shell.classList.add("film-dark");
    layer = el("svg", { "class": "lines-svg film-svg" });
    B.svg.parentNode.insertBefore(layer, B.svg.nextSibling);
    // let the bars disappear and the board grow (the map re-frames itself on
    // resize) before framing the whole tree; then a short dark pause
    later(function () { B.map.fit(); }, 120);
    later(function () { B.map.fit(); }, 450);
    later(play, 1100);
    later(function () {
      stopListener = function (e) {
        if (e.target.closest && e.target.closest(".film-end-actions")) return;
        stop();
      };
      document.addEventListener("pointerdown", stopListener, true);
    }, 300);
  }

  function stop() {
    running = false;
    cancelAnimationFrame(raf);
    timers.forEach(clearTimeout);
    timers = [];
    if (stopListener) document.removeEventListener("pointerdown", stopListener, true);
    stopListener = null;
    if (layer) layer.remove();
    layer = null;
    B.nodes.forEach(function (n) { n.classList.remove("film-lit", "film-path", "film-target"); });
    B.shell.classList.remove("film-dark");
    document.body.classList.remove("film-on");
    endCard.classList.remove("is-in");
    endCard.hidden = true;
    document.getElementById("film-end-actions").hidden = true;
    requestAnimationFrame(function () { B.map.fit(); });
  }

  btn.addEventListener("click", function () { intro.hidden = false; });
  document.getElementById("film-go").addEventListener("click", start);
  document.getElementById("film-cancel").addEventListener("click", function () { intro.hidden = true; });
  intro.addEventListener("click", function (e) { if (e.target === intro) intro.hidden = true; });
  document.getElementById("film-exit").addEventListener("click", stop);
  document.getElementById("film-again").addEventListener("click", function () {
    stop();
    setTimeout(start, 350);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    if (running) stop();
    else if (!intro.hidden) intro.hidden = true;
  });
})();
