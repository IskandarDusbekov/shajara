/* «Install e-Shajara as an app».
   - Registers the service worker (it caches nothing; see shajara/pwa.py).
   - Android / Chrome / Edge: keeps the browser's install prompt and offers it
     in a small card a few seconds after a page opens; «O'rnatish» installs in one tap.
   - iPhone / iPad Safari: there is no prompt, so the card shows the two taps to do.
   - «✕» = later (asked again in 3 days), «Kerak emas» = never again; the menu item
     «Ilovani o'rnatish» stays for anyone who changes their mind.
   - Nothing is shown once the app is installed or opened as an app. */
(function () {
  "use strict";

  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () { /* not essential */ });
    });
  }

  var STORE = "shajara_install";
  var LATER_DAYS = 3;
  var DELAY_MS = 4000;

  var standalone = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  var ua = navigator.userAgent;
  var isIOS = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  // Only Safari can add to the home screen on iOS; in-app browsers (Telegram, Instagram…) cannot.
  var iosSafari = isIOS && /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS|Telegram|Instagram|FBAN|FBAV/.test(ua);

  var card = document.getElementById("install-card");
  var menuItem = document.getElementById("install-menu");
  var deferred = null;

  function readState() {
    try { return JSON.parse(localStorage.getItem(STORE) || "null") || {}; } catch (e) { return {}; }
  }
  function saveState(s) {
    try { localStorage.setItem(STORE, JSON.stringify(s)); } catch (e) { /* ignore */ }
  }
  function mayAsk() {
    var s = readState();
    if (s.never || s.installed) return false;
    return !s.later || Date.now() - s.later > LATER_DAYS * 864e5;
  }

  function mode(which) {
    if (!card) return;
    card.querySelectorAll("[data-install-for]").forEach(function (el) {
      el.hidden = el.getAttribute("data-install-for") !== which;
    });
  }
  function show(which) {
    if (!card) return;
    mode(which);
    card.hidden = false;
    requestAnimationFrame(function () { card.classList.add("is-in"); });
  }
  function hide() {
    if (!card || card.hidden) return;
    card.classList.remove("is-in");
    setTimeout(function () { card.hidden = true; }, 220);
  }

  // Don't talk over the guided tour, a welcome dialog or a half-filled form.
  function busy() {
    return document.documentElement.classList.contains("tour-on")
      || document.getElementById("joined-welcome")
      || document.querySelector(".pf-formpage, .qa-backdrop:not([hidden])");
  }
  function offerSoon(which) {
    if (!card || !mayAsk()) return;
    setTimeout(function tryShow() {
      if (busy()) { setTimeout(tryShow, 5000); return; }
      show(which);
    }, DELAY_MS);
  }

  function install() {
    if (deferred) {
      var p = deferred;
      deferred = null;
      p.prompt();
      p.userChoice.then(function (choice) {
        if (choice && choice.outcome === "accepted") {
          saveState({ installed: true });
          if (menuItem) menuItem.hidden = true;
        } else {
          saveState({ later: Date.now() });
        }
      });
      hide();
    } else if (iosSafari) {
      show("ios");
    }
  }

  if (standalone) return;

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferred = e;
    if (menuItem) menuItem.hidden = false;
    offerSoon("prompt");
  });
  window.addEventListener("appinstalled", function () {
    saveState({ installed: true });
    hide();
    if (menuItem) menuItem.hidden = true;
  });

  if (iosSafari) {
    if (menuItem) menuItem.hidden = false;
    offerSoon("ios");
  }

  if (menuItem) menuItem.addEventListener("click", function (e) {
    e.preventDefault();
    var nav = document.getElementById("header-nav");
    if (nav && nav.classList.contains("open")) document.getElementById("header-menu-btn").click();
    install();
  });

  if (card) {
    document.getElementById("install-go").addEventListener("click", install);
    document.getElementById("install-ok").addEventListener("click", function () {
      saveState({ later: Date.now() });
      hide();
    });
    document.getElementById("install-x").addEventListener("click", function () {
      saveState({ later: Date.now() });
      hide();
    });
    document.getElementById("install-no").addEventListener("click", function () {
      saveState({ never: true });
      hide();
    });
  }
})();
