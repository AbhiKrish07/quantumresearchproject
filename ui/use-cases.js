(() => {
  const screen = document.getElementById('case-workspace-screen');
  document.querySelectorAll('[data-case-screen]').forEach(button => {
    button.addEventListener('click', () => {
      const name = button.dataset.caseScreen;
      if (!screen || !['workspace','review'].includes(name)) return;
      screen.src = '/static/screenshots/' + name + '.jpg';
      screen.alt = name === 'review' ? 'Qubit paper review interface' : 'Qubit research workspace';
      document.querySelectorAll('[data-case-screen]').forEach(b => b.setAttribute('aria-pressed', String(b === button)));
    });
  });
  if (matchMedia('(pointer: fine)').matches && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.querySelectorAll('.use-card').forEach(card => {
      card.addEventListener('pointermove', e => {
        const rect = card.getBoundingClientRect();
        card.style.setProperty('--case-x', ((e.clientX-rect.left)/rect.width-.5)*-18 + 'px');
        card.style.setProperty('--case-y', ((e.clientY-rect.top)/rect.height-.5)*-9 + 'px');
      }, {passive:true});
      card.addEventListener('pointerleave', () => {
        card.style.removeProperty('--case-x'); card.style.removeProperty('--case-y');
      });
    });
  }
})();
