(function () {
  if (!document.body.classList.contains('landing-page')) return;

  document.documentElement.classList.add('js');
  const header = document.querySelector('.site-header');
  const hero = document.querySelector('[data-landing-hero]');
  const video = document.querySelector('[data-landing-video]');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function syncHeader() {
    if (!header || !hero) return;
    const usePaper = hero.getBoundingClientRect().bottom <= header.offsetHeight + 12;
    header.classList.toggle('landing-header-paper', usePaper);
  }

  let headerSyncScheduled = false;
  function scheduleHeaderSync() {
    if (headerSyncScheduled) return;
    headerSyncScheduled = true;
    window.requestAnimationFrame(function () {
      headerSyncScheduled = false;
      syncHeader();
    });
  }
  window.addEventListener('scroll', scheduleHeaderSync, { passive: true });
  window.addEventListener('resize', scheduleHeaderSync, { passive: true });
  syncHeader();

  if (hero && video) {
    const markReady = function () {
      hero.classList.add('media-ready');
      hero.classList.remove('media-failed');
    };
    const markFailed = function () {
      hero.classList.add('media-failed');
      hero.classList.remove('media-ready');
    };
    video.addEventListener('loadeddata', markReady, { once: true });
    video.addEventListener('error', markFailed, { once: true });
    if (video.readyState >= 2) markReady();
  }

  const revealSelectors = [
    '.daily-masthead',
    '.daily-topic',
    '.daily-attention',
    '.deep-library-heading',
    '#card-grid .card',
    '.brand-story-intro',
    '.brand-story-belief',
    '.brand-story-panel',
    '.landing-final-actions'
  ];
  const revealTargets = document.querySelectorAll(revealSelectors.join(','));
  revealTargets.forEach(function (element) { element.classList.add('landing-reveal-target'); });

  if (reducedMotion || !('IntersectionObserver' in window)) {
    revealTargets.forEach(function (element) { element.classList.add('is-visible'); });
    return;
  }

  const revealObserver = new IntersectionObserver(function (entries, observer) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      entry.target.classList.add('is-visible');
      observer.unobserve(entry.target);
    });
  }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });

  revealTargets.forEach(function (element) { revealObserver.observe(element); });
})();
