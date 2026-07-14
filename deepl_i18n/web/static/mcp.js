// MCP-Seite: Selbsttest ausloesen und Snippet kopieren.

(function () {
  'use strict';

  const testBtn = document.getElementById('btn-mcp-test');
  const result = document.getElementById('mcp-result');

  testBtn.addEventListener('click', async function () {
    result.innerHTML = '<div class="testbox pending"><span class="spin"></span> Starting the server, running initialize …</div>';
    const done = window.dl.busy(testBtn, 'Running …');
    const data = await window.dl.post('/api/mcp/selftest', {});
    done();

    const box = document.createElement('div');
    box.className = 'testbox' + (data.ok ? '' : ' bad');

    const head = document.createElement('strong');
    head.textContent = data.ok ? '✓ Connection successful' : '✗ Self-test failed';
    box.appendChild(head);

    (data.steps || []).forEach(function (step) {
      const line = document.createElement('div');
      line.className = 'tl';
      line.textContent = '→ ' + step.text;
      box.appendChild(line);
    });

    if (data.error) {
      const line = document.createElement('div');
      line.className = 'tl';
      line.textContent = data.error;
      box.appendChild(line);
    }

    result.innerHTML = '';
    result.appendChild(box);
  });

  const copyBtn = document.getElementById('btn-copy-snippet');
  copyBtn.addEventListener('click', async function () {
    const text = document.querySelector(copyBtn.dataset.copy).textContent;
    try {
      await navigator.clipboard.writeText(text);
      copyBtn.textContent = 'Copied!';
    } catch (e) {
      copyBtn.textContent = 'Copy failed';
    }
    setTimeout(function () {
      copyBtn.textContent = 'Copy';
    }, 1600);
  });
})();
