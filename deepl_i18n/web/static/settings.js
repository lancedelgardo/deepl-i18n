// Einstellungen-Seite: dynamische Felder (Sprach-Chips, Formality pro Sprache,
// Dateinamen-Overrides, Targets) und das Speichern gegen /api/settings.
//
// Statische Felder haengen direkt am DOM und werden beim Speichern ausgelesen.
// Nur die listen-artigen Felder brauchen einen State — der lebt hier.

(function () {
  'use strict';

  const boot = JSON.parse(document.getElementById('settings-state').textContent);
  const cfg = boot.config;
  const LANGUAGES = boot.languages;
  const FORMALITIES = boot.formalities;

  const state = {
    output_languages: (cfg.output_languages || []).slice(),
    formalityMode: cfg.formality && typeof cfg.formality === 'object' ? 'perLang' : 'global',
    perLangFormality: cfg.formality && typeof cfg.formality === 'object' ? Object.assign({}, cfg.formality) : {},
    overrides: Object.entries(cfg.filename_overrides || {}).map(function (e) {
      return { code: e[0], name: e[1] };
    }),
    targets: Object.entries(cfg.targets || {}).map(function (e) {
      return { name: e[0], input_path: e[1].input_path || '', output_dir: e[1].output_dir || '' };
    }),
  };

  const $ = function (sel) {
    return document.querySelector(sel);
  };

  // --- Zielsprachen ---------------------------------------------------------
  function renderChips() {
    const box = $('#lang-chips');
    box.innerHTML = '';

    state.output_languages.forEach(function (code) {
      const chip = document.createElement('span');
      chip.className = 'lchip';
      chip.textContent = code;
      const x = document.createElement('button');
      x.type = 'button';
      x.textContent = '×';
      x.title = 'Remove ' + code;
      x.addEventListener('click', function () {
        state.output_languages = state.output_languages.filter(function (c) {
          return c !== code;
        });
        delete state.perLangFormality[code];
        renderChips();
        renderPerLangFormality();
      });
      chip.appendChild(x);
      box.appendChild(chip);
    });

    const add = document.createElement('select');
    add.className = 'select langadd';
    add.setAttribute('aria-label', 'Add target language');
    add.innerHTML = '<option value="">+ Language …</option>';
    LANGUAGES.filter(function (l) {
      return state.output_languages.indexOf(l) === -1;
    }).forEach(function (l) {
      const opt = document.createElement('option');
      opt.value = l;
      opt.textContent = l;
      add.appendChild(opt);
    });
    add.addEventListener('change', function () {
      const value = add.value;
      if (!value) return;
      state.output_languages.push(value);
      renderChips();
      renderPerLangFormality();
    });
    box.appendChild(add);
  }

  // --- Formality ------------------------------------------------------------
  function renderFormalityMode() {
    document.querySelectorAll('#formality-mode button').forEach(function (b) {
      b.classList.toggle('on', b.dataset.mode === state.formalityMode);
    });
    $('#formality-global').hidden = state.formalityMode !== 'global';
    $('#formality-perlang').hidden = state.formalityMode !== 'perLang';
  }

  function renderPerLangFormality() {
    const box = $('#formality-perlang');
    box.innerHTML = '';
    state.output_languages.forEach(function (code) {
      const row = document.createElement('div');
      row.className = 'perlang-row';
      const label = document.createElement('span');
      label.textContent = code;
      const select = document.createElement('select');
      select.className = 'select';
      select.setAttribute('aria-label', 'Formality for ' + code);
      FORMALITIES.forEach(function (f) {
        const opt = document.createElement('option');
        opt.value = f;
        opt.textContent = f;
        select.appendChild(opt);
      });
      select.value = state.perLangFormality[code] || 'default';
      select.addEventListener('change', function () {
        if (select.value === 'default') delete state.perLangFormality[code];
        else state.perLangFormality[code] = select.value;
      });
      row.appendChild(label);
      row.appendChild(select);
      box.appendChild(row);
    });
    if (!state.output_languages.length) {
      box.innerHTML = '<span class="muted" style="font-size:12.5px">Pick target languages first.</span>';
    }
  }

  document.querySelectorAll('#formality-mode button').forEach(function (b) {
    b.addEventListener('click', function () {
      state.formalityMode = b.dataset.mode;
      renderFormalityMode();
    });
  });

  // --- Dateinamen-Overrides -------------------------------------------------
  function renderOverrides() {
    const box = $('#override-rows');
    box.innerHTML = '';
    state.overrides.forEach(function (row, i) {
      const el = document.createElement('div');
      el.className = 'perlang-row';
      el.style.gridTemplateColumns = '110px 1fr auto';

      const code = document.createElement('input');
      code.className = 'input';
      code.value = row.code;
      code.placeholder = 'PT-BR';
      code.setAttribute('aria-label', 'Language code of the override');
      code.addEventListener('input', function () {
        state.overrides[i].code = code.value;
      });

      const name = document.createElement('input');
      name.className = 'input';
      name.value = row.name;
      name.placeholder = 'pt_br';
      name.setAttribute('aria-label', 'Filename of the override');
      name.addEventListener('input', function () {
        state.overrides[i].name = name.value;
      });

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'tbtn del';
      del.textContent = 'Delete';
      del.addEventListener('click', function () {
        state.overrides.splice(i, 1);
        renderOverrides();
      });

      el.appendChild(code);
      el.appendChild(name);
      el.appendChild(del);
      box.appendChild(el);
    });
    if (!state.overrides.length) {
      box.innerHTML = '<span class="muted" style="font-size:12.5px">None — the filename is the lower-cased language code.</span>';
    }
  }

  $('#btn-add-override').addEventListener('click', function () {
    state.overrides.push({ code: '', name: '' });
    renderOverrides();
  });

  // --- Targets --------------------------------------------------------------
  function renderTargets() {
    const box = $('#target-rows');
    box.innerHTML = '';
    state.targets.forEach(function (t, i) {
      const card = document.createElement('div');
      card.className = 'frow';

      const left = document.createElement('div');
      left.className = 'fk';
      const nameInput = document.createElement('input');
      nameInput.className = 'input';
      nameInput.value = t.name;
      nameInput.placeholder = 'Name';
      nameInput.setAttribute('aria-label', 'Target name');
      nameInput.addEventListener('input', function () {
        state.targets[i].name = nameInput.value;
      });
      left.appendChild(nameInput);

      const right = document.createElement('div');
      right.className = 'perlang';

      [
        ['input_path', 'input_path — master file', 'locales/en.json'],
        ['output_dir', 'output_dir — output directory', 'locales/'],
      ].forEach(function (spec) {
        const row = document.createElement('div');
        row.className = 'perlang-row';
        row.style.gridTemplateColumns = '1fr';
        const inputId = 'target-' + i + '-' + spec[0];
        const label = document.createElement('label');
        label.className = 'lbl';
        label.textContent = spec[1];
        label.htmlFor = inputId;
        const input = document.createElement('input');
        input.className = 'input';
        input.id = inputId;
        input.value = t[spec[0]];
        input.placeholder = spec[2];
        input.addEventListener('input', function () {
          state.targets[i][spec[0]] = input.value;
        });
        row.appendChild(label);
        row.appendChild(input);
        right.appendChild(row);
      });

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'tbtn del mt10';
      del.textContent = 'Delete target';
      del.addEventListener('click', function () {
        state.targets.splice(i, 1);
        renderTargets();
      });
      right.appendChild(del);

      card.appendChild(left);
      card.appendChild(right);
      box.appendChild(card);
    });
    if (!state.targets.length) {
      box.innerHTML = '<span class="muted" style="font-size:12.5px">No target yet. Without one, the dashboard has nothing to translate.</span>';
    }
  }

  $('#btn-add-target').addEventListener('click', function () {
    state.targets.push({ name: '', input_path: '', output_dir: '' });
    renderTargets();
  });

  // --- Platzhalter-Test -----------------------------------------------------
  // Bewusst serverseitig: Pythons re-Syntax ist nicht die des Browsers, ein
  // JS-Test wuerde ein falsches Bild vom echten Verhalten geben.
  let phTimer = null;

  async function runPlaceholderTest() {
    const pattern = $('#f-placeholder').value;
    const text = $('#f-ph-test').value;
    const data = await window.dl.post('/api/placeholder-test', { pattern: pattern, text: text });
    const err = $('#ph-error');
    const tags = $('#ph-tags');

    err.hidden = !data.error;
    err.textContent = data.error || '';
    tags.innerHTML = '';

    if (!data.ok) return;
    if (!data.matches.length) {
      tags.innerHTML = '<span class="muted" style="font-size:12.5px">none detected</span>';
      return;
    }
    data.matches.forEach(function (m) {
      const tag = document.createElement('span');
      tag.className = 'ph-tag';
      tag.textContent = m;
      tags.appendChild(tag);
    });
  }

  function schedulePlaceholderTest() {
    clearTimeout(phTimer);
    phTimer = setTimeout(runPlaceholderTest, 250);
  }

  $('#f-placeholder').addEventListener('input', schedulePlaceholderTest);
  $('#f-ph-test').addEventListener('input', schedulePlaceholderTest);

  // --- Kontingent -----------------------------------------------------------
  const quotaBtn = $('#btn-quota');
  quotaBtn.addEventListener('click', async function () {
    const done = window.dl.busy(quotaBtn, 'Querying …');
    const data = await window.dl.post('/api/usage', {});
    done();

    const updated = $('#quota-updated');
    if (!data.ok) {
      updated.textContent = data.error || 'Query failed.';
      $('#quota-detail').hidden = true;
      return;
    }
    $('#quota-detail').hidden = false;
    $('#quota-fill').style.width = Math.min(data.percent, 100) + '%';
    $('#quota-used').textContent = window.dl.fmt(data.used) + ' characters used';
    $('#quota-rest').textContent =
      window.dl.fmt(data.remaining) + ' remaining · limit ' + window.dl.fmt(data.limit);
    updated.textContent = 'last: ' + new Date().toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' });
  });

  // --- API-Key --------------------------------------------------------------
  const keyBtn = $('#btn-save-key');
  keyBtn.addEventListener('click', async function () {
    const input = $('#f-api-key');
    const msg = $('#key-msg');
    if (!input.value.trim()) {
      msg.hidden = false;
      msg.className = 'fielderr';
      msg.textContent = 'Please enter a key.';
      return;
    }
    const done = window.dl.busy(keyBtn, 'Saving …');
    const data = await window.dl.post('/api/apikey', { key: input.value });
    done();

    msg.hidden = false;
    msg.className = data.ok ? 'fieldwarn' : 'fielderr';
    if (data.ok) {
      // Status sofort aktualisieren — kein Reload noetig.
      $('#key-status').innerHTML =
        '<span class="badge badge-ok"><span class="d"></span>found</span> ' +
        '<span class="muted">Source: ' + (data.source || '.env') + '</span>';
      if (data.masked) {
        $('#key-masked-val').textContent = data.masked;
        $('#key-masked').hidden = false;
      }
      input.value = '';
      input.placeholder = 'Set a new key (overwrites the .env)';
      quotaBtn.disabled = false;
      const qu = $('#quota-updated');
      if (qu) qu.textContent = 'not queried yet';
      // Header-Badge auf jeder Seite konsistent halten.
      const kb = document.getElementById('keybadge');
      if (kb) kb.innerHTML = '<span class="dot-accent"></span>API key active';
      msg.style.color = 'var(--ok)';
      msg.textContent = 'Saved to .env.';
    } else {
      msg.style.color = '';
      msg.textContent = data.error || 'Saving failed.';
    }
  });

  // --- Speichern ------------------------------------------------------------
  function collect() {
    const emptyToNull = function (v) {
      return v.trim() ? v.trim() : null;
    };

    let formality;
    if (state.formalityMode === 'perLang') {
      formality = Object.keys(state.perLangFormality).length ? state.perLangFormality : null;
    } else {
      const value = $('#f-formality').value;
      formality = value && value !== 'default' ? value : null;
    }

    const overrides = {};
    state.overrides.forEach(function (row) {
      if (row.code.trim() && row.name.trim()) overrides[row.code.trim().toUpperCase()] = row.name.trim();
    });

    const targets = {};
    state.targets.forEach(function (t) {
      if (!t.name.trim()) return;
      targets[t.name.trim()] = { input_path: t.input_path.trim(), output_dir: t.output_dir.trim() };
    });

    return {
      source_lang: $('#f-source-lang').value.trim().toUpperCase() || 'EN',
      output_languages: state.output_languages,
      formality: formality,
      model_type: emptyToNull($('#f-model-type').value),
      file_format: emptyToNull($('#f-file-format').value),
      context: $('#f-context').value,
      placeholder_pattern: emptyToNull($('#f-placeholder').value),
      glossary: emptyToNull($('#f-glossary').value),
      filename_overrides: overrides,
      targets: targets,
    };
  }

  const saveBtn = $('#btn-save');
  saveBtn.addEventListener('click', async function () {
    const msg = $('#save-msg');
    msg.className = 'savemsg';
    msg.textContent = '';

    const payload = collect();
    const done = window.dl.busy(saveBtn, 'Saving …');
    const data = await window.dl.post('/api/settings', { config: payload });
    done();

    if (!data.ok) {
      msg.className = 'savemsg err';
      msg.textContent = data.error || 'Saving failed.';
      return;
    }
    baseline = JSON.stringify(payload);
    msg.className = 'savemsg ok';
    msg.textContent = data.warnings && data.warnings.length
      ? 'Saved — with ' + data.warnings.length + ' note(s).'
      : 'Saved.';

    if (data.warnings && data.warnings.length) {
      alert('Saved, but:\n\n' + data.warnings.join('\n'));
    }
  });

  $('#btn-reset').addEventListener('click', function () {
    if (isDirty() && !confirm(LEAVE_MSG + '\n\nDiscard them?')) return;
    leaving = true;
    location.reload();
  });

  // --- Ungespeicherte Aenderungen -------------------------------------------
  // Der Vergleich laeuft ueber collect(), also genau ueber das, was auch
  // gespeichert wuerde — kosmetische Aenderungen (Leerzeichen, Reihenfolge der
  // Formality-Modi ohne Wirkung) zaehlen damit nicht als "dirty".
  const LEAVE_MSG = 'You have unsaved changes. If you continue, they will be lost.';
  let baseline = null;
  let leaving = false;

  function isDirty() {
    return baseline !== null && JSON.stringify(collect()) !== baseline;
  }

  function refreshDirtyHint() {
    const msg = $('#save-msg');
    if (isDirty()) {
      msg.className = 'savemsg warn';
      msg.textContent = 'Unsaved changes';
    } else if (msg.classList.contains('warn')) {
      msg.className = 'savemsg';
      msg.textContent = '';
    }
  }

  document.addEventListener('input', refreshDirtyHint);
  document.addEventListener('change', refreshDirtyHint);
  document.addEventListener('click', refreshDirtyHint, true);

  // Klick auf einen Navigationslink: eigener Dialog, weil er sagen kann, worum
  // es geht. beforeunload bleibt als Netz fuer Reload, Zurueck und Tab-Schliessen.
  document.addEventListener('click', function (e) {
    if (leaving) return;
    const link = e.target.closest('a[href]');
    if (!link || link.target === '_blank' || link.hasAttribute('download')) return;

    const href = link.getAttribute('href');
    if (!href || href.charAt(0) === '#' || /^(mailto|tel):/i.test(href)) return;
    if (!isDirty()) return;

    if (!confirm(LEAVE_MSG + '\n\nLeave this page anyway?')) {
      e.preventDefault();
      return;
    }
    leaving = true; // sonst fragt beforeunload gleich noch einmal
  });

  window.addEventListener('beforeunload', function (e) {
    if (leaving || !isDirty()) return;
    e.preventDefault();
    e.returnValue = '';
  });

  // --- Start ----------------------------------------------------------------
  $('#f-formality').value = typeof cfg.formality === 'string' ? cfg.formality : 'default';
  $('#f-model-type').value = cfg.model_type || '';
  $('#f-file-format').value = cfg.file_format || '';

  renderChips();
  renderFormalityMode();
  renderPerLangFormality();
  renderOverrides();
  renderTargets();
  runPlaceholderTest();

  baseline = JSON.stringify(collect());
})();
