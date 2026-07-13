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
      x.title = code + ' entfernen';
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
    add.setAttribute('aria-label', 'Zielsprache hinzufügen');
    add.innerHTML = '<option value="">+ Sprache …</option>';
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
      select.setAttribute('aria-label', 'Formality für ' + code);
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
      box.innerHTML = '<span class="muted" style="font-size:12.5px">Erst Zielsprachen wählen.</span>';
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
      code.setAttribute('aria-label', 'Sprachcode des Overrides');
      code.addEventListener('input', function () {
        state.overrides[i].code = code.value;
      });

      const name = document.createElement('input');
      name.className = 'input';
      name.value = row.name;
      name.placeholder = 'pt_br';
      name.setAttribute('aria-label', 'Dateiname des Overrides');
      name.addEventListener('input', function () {
        state.overrides[i].name = name.value;
      });

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'tbtn del';
      del.textContent = 'Löschen';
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
      box.innerHTML = '<span class="muted" style="font-size:12.5px">Keine — Dateiname ist der kleingeschriebene Sprachcode.</span>';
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
      nameInput.setAttribute('aria-label', 'Target-Name');
      nameInput.addEventListener('input', function () {
        state.targets[i].name = nameInput.value;
      });
      left.appendChild(nameInput);

      const right = document.createElement('div');
      right.className = 'perlang';

      [
        ['input_path', 'input_path — Master-Datei', 'locales/en.json'],
        ['output_dir', 'output_dir — Zielverzeichnis', 'locales/'],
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
      del.textContent = 'Target löschen';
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
      box.innerHTML = '<span class="muted" style="font-size:12.5px">Noch kein Target. Ohne Target kann das Dashboard nichts übersetzen.</span>';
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
      tags.innerHTML = '<span class="muted" style="font-size:12.5px">keine erkannt</span>';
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
    const done = window.dl.busy(quotaBtn, 'Wird abgefragt …');
    const data = await window.dl.post('/api/usage', {});
    done();

    const updated = $('#quota-updated');
    if (!data.ok) {
      updated.textContent = data.error || 'Abfrage fehlgeschlagen.';
      $('#quota-detail').hidden = true;
      return;
    }
    $('#quota-detail').hidden = false;
    $('#quota-fill').style.width = Math.min(data.percent, 100) + '%';
    $('#quota-used').textContent = window.dl.fmt(data.used) + ' Zeichen verbraucht';
    $('#quota-rest').textContent =
      window.dl.fmt(data.remaining) + ' verbleibend · Limit ' + window.dl.fmt(data.limit);
    updated.textContent = 'zuletzt: ' + new Date().toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
  });

  // --- API-Key --------------------------------------------------------------
  const keyBtn = $('#btn-save-key');
  keyBtn.addEventListener('click', async function () {
    const input = $('#f-api-key');
    const msg = $('#key-msg');
    if (!input.value.trim()) {
      msg.hidden = false;
      msg.className = 'fielderr';
      msg.textContent = 'Bitte einen Key eingeben.';
      return;
    }
    const done = window.dl.busy(keyBtn, 'Speichert …');
    const data = await window.dl.post('/api/apikey', { key: input.value });
    done();

    msg.hidden = false;
    msg.className = data.ok ? 'fieldwarn' : 'fielderr';
    if (data.ok) {
      msg.style.color = 'var(--ok)';
      msg.textContent = 'In die .env geschrieben. Seite neu laden für den Status.';
      input.value = '';
      quotaBtn.disabled = false;
    } else {
      msg.style.color = '';
      msg.textContent = data.error || 'Speichern fehlgeschlagen.';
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

    const done = window.dl.busy(saveBtn, 'Speichert …');
    const data = await window.dl.post('/api/settings', { config: collect() });
    done();

    if (!data.ok) {
      msg.className = 'savemsg err';
      msg.textContent = data.error || 'Speichern fehlgeschlagen.';
      return;
    }
    msg.className = 'savemsg ok';
    msg.textContent = data.warnings && data.warnings.length
      ? 'Gespeichert — mit ' + data.warnings.length + ' Hinweis(en).'
      : 'Gespeichert.';

    if (data.warnings && data.warnings.length) {
      alert('Gespeichert, aber:\n\n' + data.warnings.join('\n'));
    }
  });

  $('#btn-reset').addEventListener('click', function () {
    location.reload();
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
})();
