(() => {
  const screens = {
    chat: {file:'workspace', label:'Chat', alt:'Qubit Research chat workspace'},
    circuit: {file:'simulator', label:'Circuit Simulator', alt:'Qubit circuit simulator with a Bell circuit'},
    communication: {file:'communication', label:'Communication Simulator', alt:'Qubit communication simulator and protocol controls'},
    library: {file:'library', label:'Library', alt:'Qubit library with quantum concepts and research papers'}
  };
  const image = document.getElementById('journey-screen-img');
  const link = document.getElementById('journey-screen-link');
  const label = document.getElementById('journey-screen-label');
  const buttons = [...document.querySelectorAll('[data-journey]')];
  if (!image || !link || !label) return;
  let selection = 0;
  const asset = file => '/static/screenshots/' + file + '.jpg?preview=2';
  // Decode before replacing the visible image, so a failed request never leaves
  // a broken image in the preview. Ignore stale requests after rapid selection.
  function selectScreen(screen, button) {
    const current = ++selection;
    const src = asset(screen.file);
    const preload = new Image();
    preload.onload = () => {
      if (current !== selection) return;
      image.loading = 'eager';
      image.src = src;
      image.alt = screen.alt;
      link.href = src;
      link.setAttribute('aria-label', 'Open full-size ' + screen.label + ' preview');
      label.textContent = screen.label;
      buttons.forEach(item => item.setAttribute('aria-pressed', String(item === button)));
    };
    preload.onerror = () => {
      if (current === selection) label.textContent = 'Preview unavailable — try again';
    };
    preload.src = src;
  }
  buttons.forEach(button => button.addEventListener('click', () => {
    const screen = screens[button.dataset.journey];
    if (!screen) return;
    selectScreen(screen, button);
  }));
})();
