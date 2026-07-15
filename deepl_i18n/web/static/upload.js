// Upload-Wizard: Zielsprachen als Chips (mit Freitext) + Engine-Umschalter.
(function () {
  'use strict';

  // --- Zielsprachen-Chips ---------------------------------------------------
  const hidden = document.getElementById('u-tgt-value');
  const chipBox = document.getElementById('u-tgt-chips');
  const addInput = document.getElementById('u-tgt-add');

  // Bekannte DeepL-Codes aus dem <datalist> — alles andere ist ein "custom" Code
  // (z.B. fuer ein lokales Modell) und wird als solcher markiert, nicht abgelehnt.
  const known = new Set(
    Array.from(document.querySelectorAll('#tgt-langs option')).map(function (o) {
      return o.value.toUpperCase();
    })
  );

  let langs = (hidden.value || '')
    .split(',')
    .map(function (s) { return s.trim(); })
    .filter(Boolean);

  function sync() {
    hidden.value = langs.join(', ');
  }

  function render() {
    chipBox.innerHTML = '';
    langs.forEach(function (code, i) {
      const chip = document.createElement('span');
      chip.className = 'lchip' + (known.has(code.toUpperCase()) ? '' : ' custom');
      chip.textContent = code;
      if (!known.has(code.toUpperCase())) chip.title = 'Custom code — needs a local model (DeepL may reject it)';
      const x = document.createElement('button');
      x.type = 'button';
      x.className = 'lchip-x';
      x.textContent = '×';
      x.setAttribute('aria-label', 'Remove ' + code);
      x.addEventListener('click', function () {
        langs.splice(i, 1);
        sync();
        render();
      });
      chip.appendChild(x);
      chipBox.appendChild(chip);
    });
    sync();
  }

  function add(raw) {
    // Die Vorschlaege zeigen "CODE — Name"; sollte der ganze String reinkommen (getippt
    // oder eingefuegt), nur den Code vor dem Gedankenstrich nehmen. "EN-US" nutzt einen
    // normalen Bindestrich, kein "—", und bleibt daher unangetastet.
    const code = raw.split('—')[0].trim().replace(/,/g, '');
    if (!code) return;
    // DeepL-Codes sind Grossbuchstaben; bekannte normalisieren, freie so lassen wie getippt.
    const norm = known.has(code.toUpperCase()) ? code.toUpperCase() : code;
    if (langs.some(function (l) { return l.toLowerCase() === norm.toLowerCase(); })) return;
    langs.push(norm);
    render();
  }

  if (addInput) {
    addInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ',') {
        e.preventDefault();
        add(addInput.value);
        addInput.value = '';
      }
    });
    // Auswahl aus der Vorschlagsliste (datalist) loest 'change' aus
    addInput.addEventListener('change', function () {
      if (addInput.value) {
        add(addInput.value);
        addInput.value = '';
      }
    });
    addInput.addEventListener('blur', function () {
      if (addInput.value) {
        add(addInput.value);
        addInput.value = '';
      }
    });
  }
  render();

  // --- Engine-Umschalter ----------------------------------------------------
  const engineValue = document.getElementById('u-engine-value');
  const localBox = document.getElementById('u-engine-local');
  const deeplNote = document.getElementById('u-engine-deepl-note');
  const segBtns = document.querySelectorAll('#u-engine .seg-btn');

  function paintEngine() {
    const eng = engineValue.value || 'deepl';
    segBtns.forEach(function (b) { b.classList.toggle('on', b.dataset.engine === eng); });
    localBox.hidden = eng !== 'local';
    deeplNote.hidden = eng === 'local';
  }
  segBtns.forEach(function (b) {
    b.addEventListener('click', function () {
      engineValue.value = b.dataset.engine;
      paintEngine();
    });
  });
  paintEngine();

  // Beim Absenden sicherstellen, dass ein halb getippter Sprachcode noch mitgeht
  const form = document.getElementById('wizard-form');
  if (form) {
    form.addEventListener('submit', function () {
      if (addInput && addInput.value) {
        add(addInput.value);
        addInput.value = '';
      }
    });
  }
})();
