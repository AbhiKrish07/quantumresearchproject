(() => {
  const question = document.getElementById('hero-question');
  const composer = document.querySelector('.hero-composer');
  question?.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      composer?.requestSubmit();
    }
  });
  composer?.addEventListener('submit', event => {
    question.value = question.value.trim();
    if (!question.value) { event.preventDefault(); question.focus(); }
  });
  document.querySelectorAll('[data-hero-prompt]').forEach(button => {
    button.addEventListener('click', () => {
      if (!question) return;
      question.value = button.dataset.heroPrompt;
      question.focus();
      question.setSelectionRange(question.value.length, question.value.length);
    });
  });
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const hero = document.querySelector('.sky-hero');
  const cards = [...document.querySelectorAll('.use-card, .journey-preview, .journey-choices, .device-pair')];
  let queued = false;
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
  function update() {
    if (hero) hero.style.setProperty('--hero-drift', -clamp(scrollY * .055, 0, 34) + 'px');
    cards.forEach((card, i) => {
      const rect = card.getBoundingClientRect();
      if (rect.bottom < -100 || rect.top > innerHeight + 100) return;
      const center = rect.top + rect.height / 2;
      const progress = clamp((innerHeight / 2 - center) / innerHeight, -1, 1);
      card.style.setProperty('--section-drift', (progress * (i % 2 ? 14 : 22)).toFixed(2) + 'px');
    });
    queued = false;
  }
  function schedule() {
    if (!queued) { queued = true; requestAnimationFrame(update); }
  }
  addEventListener('scroll', schedule, {passive:true});
  addEventListener('resize', schedule);
  schedule();
})();
