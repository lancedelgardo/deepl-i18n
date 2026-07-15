// Gemeinsame UI-Bausteine: Theme-Umschalter und Busy-Zustand fuer Formulare.

(function () {
  'use strict';

  // --- Theme ---------------------------------------------------------------
  const toggle = document.getElementById('theme-toggle');

  function paintTheme() {
    const current = document.documentElement.dataset.theme;
    if (!toggle) return;
    toggle.querySelectorAll('button').forEach(function (b) {
      b.classList.toggle('on', b.dataset.themeSet === current);
    });
  }

  if (toggle) {
    toggle.addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-theme-set]');
      if (!btn) return;
      document.documentElement.dataset.theme = btn.dataset.themeSet;
      localStorage.setItem('deepl-i18n-theme', btn.dataset.themeSet);
      paintTheme();
    });
    paintTheme();
  }

  // --- Busy-Zustand --------------------------------------------------------
  // Ein Uebersetzungslauf dauert mehrere Sekunden. Ohne Rueckmeldung wirkt die Seite
  // eingefroren und wird ein zweites Mal abgeschickt — das kostet echtes Kontingent.
  // Nur der GEKLICKTE Button bekommt den Spinner (eine Karte hat mehrere: Preview/Check/
  // Translate teilen sich ein Formular, damit override/lang fuer alle drei gelten).
  document.querySelectorAll('form.js-busy').forEach(function (form) {
    form.addEventListener('submit', function (e) {
      const btn = e.submitter;
      if (!btn || btn.disabled) return;
      const label = btn.dataset.busyLabel || 'Working …';
      btn.disabled = true;
      btn.innerHTML = '<span class="spin"></span>' + label;
    });
  });

  // --- Header-Pille: laufenden Job live aktualisieren ----------------------
  // Erscheint auf jeder Seite (base.html), solange ein Uebersetzungs-Job laeuft.
  var pill = document.getElementById('jobpill');
  if (pill && pill.dataset.token) {
    var text = document.getElementById('jobpill-text');
    var pollPill = function () {
      fetch('/upload/status/' + pill.dataset.token, { headers: { 'Accept': 'application/json' } })
        .then(function (r) { return r.json(); })
        .then(function (s) {
          if (s.status === 'running') {
            text.textContent = 'Translating ' + (s.done || 0) + ' / ' + (s.total || 0);
            setTimeout(pollPill, 1200);
          } else if (s.status === 'done') {
            pill.classList.add('done');
            var sp = pill.querySelector('.spin');
            if (sp) sp.style.display = 'none';
            text.textContent = 'Translation ready →';
            pill.href = '/upload/result/' + pill.dataset.token;
          } else if (s.status === 'error') {
            pill.classList.add('done');
            var sp = pill.querySelector('.spin');
            if (sp) sp.style.display = 'none';
            text.textContent = 'Translation failed →';
            pill.href = '/upload/result/' + pill.dataset.token;
          } else {
            pill.hidden = true;
          }
        })
        .catch(function () { setTimeout(pollPill, 2000); });
    };
    pollPill();
  }
})();

// Hilfen fuer settings.js / mcp.js
window.dl = {
  fmt: function (n) {
    return Number(n).toLocaleString('en-US');
  },
  post: async function (url, body) {
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try {
      data = await res.json();
    } catch (e) {
      return { ok: false, error: 'Unexpected response from the server (' + res.status + ').' };
    }
    return data;
  },
  busy: function (btn, label) {
    const original = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="spin"></span>' + label;
    return function () {
      btn.disabled = false;
      btn.innerHTML = original;
    };
  },
};
