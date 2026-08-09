(function () {
  const trigger = document.getElementById('cognitionClippingButton');
  const dialog = document.getElementById('cognitionShareDialog');
  const closeButton = document.getElementById('cognitionShareClose');
  const preview = document.getElementById('cognitionCardPreview');
  const downloadButton = document.getElementById('cognitionDownloadButton');
  const copyButton = document.getElementById('cognitionCopyButton');
  const nativeShareButton = document.getElementById('cognitionNativeShareButton');
  const errorMessage = document.getElementById('cognitionShareError');
  const copyFallback = document.getElementById('cognitionCopyFallback');
  const payloadNode = document.getElementById('cognitionSharePayload');
  if (!trigger || !dialog || !payloadNode) return;

  let payload = {};
  try {
    payload = JSON.parse(payloadNode.textContent || '{}');
  } catch (_error) {
    return;
  }

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const originalDownloadLabel = downloadButton ? downloadButton.textContent : '';
  const originalCopyLabel = copyButton ? copyButton.textContent : '';
  let shareFile = null;
  let sharePreparation = null;

  function track(kind, label, href) {
    fetch('/track', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        kind: kind,
        label: label,
        href: href,
        source: 'landing_cognition_clipping'
      }),
      keepalive: true
    }).catch(function () {});
  }

  async function copy(value) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(value);
    }
    const area = document.createElement('textarea');
    area.value = value;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    if (!ok) throw new Error('copy failed');
  }

  function showImageError() {
    if (errorMessage) errorMessage.hidden = false;
    if (preview) preview.hidden = true;
    if (downloadButton) {
      downloadButton.removeAttribute('href');
      downloadButton.setAttribute('aria-disabled', 'true');
    }
    if (nativeShareButton) nativeShareButton.hidden = true;
  }

  async function prepareNativeShare() {
    if (sharePreparation) return sharePreparation;
    if (!payload.imageUrl || typeof File === 'undefined' ||
        typeof navigator.canShare !== 'function' || typeof navigator.share !== 'function') {
      return null;
    }
    sharePreparation = fetch(payload.imageUrl)
      .then(function (response) {
        if (!response.ok) throw new Error('image unavailable');
        return response.blob();
      })
      .then(function (blob) {
        const file = new File([blob], payload.filename, { type: 'image/png' });
        if (!navigator.canShare({ files: [file] })) return null;
        shareFile = file;
        if (nativeShareButton) nativeShareButton.hidden = false;
        return file;
      })
      .catch(function () {
        shareFile = null;
        if (nativeShareButton) nativeShareButton.hidden = true;
        return null;
      });
    return sharePreparation;
  }

  trigger.addEventListener('click', function () {
    if (downloadButton) {
      downloadButton.textContent = originalDownloadLabel;
      downloadButton.classList.remove('is-success');
    }
    dialog.showModal();
    track('clip_open', payload.judgment || '今日认知剪报', payload.canonicalUrl || '');
    prepareNativeShare();
  });

  if (closeButton) {
    closeButton.addEventListener('click', function () {
      dialog.close();
    });
  }

  dialog.addEventListener('click', function (event) {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    const inside = event.clientX >= rect.left && event.clientX <= rect.right &&
      event.clientY >= rect.top && event.clientY <= rect.bottom;
    if (!inside) dialog.close();
  });

  dialog.addEventListener('close', function () {
    if (downloadButton) {
      downloadButton.textContent = originalDownloadLabel;
      downloadButton.classList.remove('is-success');
    }
    trigger.focus({ preventScroll: true });
  });

  if (preview) {
    preview.addEventListener('error', showImageError);
    if (preview.complete && preview.naturalWidth === 0) showImageError();
  }

  if (downloadButton) {
    downloadButton.addEventListener('click', function () {
      if (!downloadButton.hasAttribute('href')) return;
      downloadButton.textContent = '已开始保存';
      if (!reduceMotion) downloadButton.classList.add('is-success');
      track('clip_download', payload.judgment || '今日认知剪报', payload.imageUrl || '');
    });
  }

  if (copyButton) {
    copyButton.addEventListener('click', async function () {
      try {
        await copy(payload.shareText || '');
        copyButton.textContent = '文案已复制';
        if (!reduceMotion) copyButton.classList.add('is-success');
        track('clip_copy', payload.judgment || '今日认知剪报', payload.canonicalUrl || '');
      } catch (_error) {
        copyButton.textContent = '请复制下方文字';
        if (copyFallback) {
          copyFallback.hidden = false;
          copyFallback.focus();
          copyFallback.select();
        }
      }
      copyButton.dataset.defaultLabel = originalCopyLabel;
    });
  }

  if (nativeShareButton) {
    nativeShareButton.addEventListener('click', async function () {
      if (!shareFile) return;
      try {
        await navigator.share({
          title: '降噪 · 今日认知剪报',
          text: payload.shareText || '',
          files: [shareFile]
        });
        track('clip_share', payload.judgment || '今日认知剪报', payload.canonicalUrl || '');
      } catch (error) {
        if (!error || error.name !== 'AbortError') {
          nativeShareButton.textContent = '分享失败，请先保存剪报';
        }
      }
    });
  }
})();
