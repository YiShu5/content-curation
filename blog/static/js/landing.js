(function () {
  if (!document.body.classList.contains('landing-page')) return;

  document.documentElement.classList.add('js');
  const header = document.querySelector('.site-header');
  const hero = document.querySelector('[data-landing-hero]');
  const video = document.querySelector('[data-landing-video]');
  const source = document.querySelector('[data-landing-video-source]');
  const toggle = document.querySelector('[data-landing-video-toggle]');
  const toggleLabel = document.querySelector('[data-landing-video-label]');
  const toggleIcon = document.querySelector('[data-landing-video-icon]');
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
    let mediaFailed = false;
    const syncVideoControl = function () {
      if (!toggle) return;
      if (mediaFailed) {
        toggle.disabled = true;
        toggle.setAttribute('aria-pressed', 'false');
        toggle.setAttribute('aria-label', '背景视频不可用');
        if (toggleLabel) toggleLabel.textContent = '背景视频不可用';
        if (toggleIcon) toggleIcon.textContent = '×';
        return;
      }
      const playing = !video.paused && !video.ended;
      const label = playing ? '暂停背景视频' : '播放背景视频';
      toggle.disabled = false;
      toggle.setAttribute('aria-pressed', playing ? 'true' : 'false');
      toggle.setAttribute('aria-label', label);
      if (toggleLabel) toggleLabel.textContent = label;
      if (toggleIcon) toggleIcon.textContent = playing ? 'Ⅱ' : '▶';
    };
    const markReady = function () {
      if (mediaFailed) return;
      hero.classList.add('media-ready');
      syncVideoControl();
    };
    const markFailed = function () {
      mediaFailed = true;
      video.pause();
      hero.classList.add('media-failed');
      hero.classList.remove('media-ready');
      hero.classList.remove('media-user-enabled');
      syncVideoControl();
    };
    video.addEventListener('loadeddata', markReady, { once: true });
    video.addEventListener('error', markFailed, { once: true });
    if (source) source.addEventListener('error', markFailed, { once: true });
    video.addEventListener('play', syncVideoControl);
    video.addEventListener('pause', syncVideoControl);
    if (reducedMotion) video.pause();
    if (video.readyState >= 2) markReady();
    syncVideoControl();

    if (toggle) {
      toggle.addEventListener('click', function () {
        if (mediaFailed) return;
        if (!video.paused) {
          video.pause();
          return;
        }
        if (reducedMotion) hero.classList.add('media-user-enabled');
        const playRequest = video.play();
        if (playRequest && typeof playRequest.catch === 'function') {
          playRequest.catch(markFailed);
        }
      });
    }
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
