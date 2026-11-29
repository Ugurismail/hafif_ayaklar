(function () {
  'use strict';

  const mimeTypes = {
    pdf: 'application/pdf',
    docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    json: 'application/json',
  };

  async function checkResponse(response) {
    if (response.redirected || response.status === 401 || response.status === 403) {
      throw new Error('Oturumunuzu ve indirme yetkinizi kontrol edip tekrar deneyin.');
    }
    const type = (response.headers.get('Content-Type') || '').split(';')[0].trim();
    if (!response.ok) {
      if (response.status === 503 && type === 'text/plain') {
        const message = (await response.text()).trim();
        if (message && message.length <= 500) throw new Error(message);
      }
      throw new Error('Dosya hazırlanamadı. Seçimleriniz korundu; lütfen tekrar deneyin.');
    }
    return type;
  }

  function jobUrl(value) {
    if (typeof value !== 'string' || !/^\/exports\/pdf\/[0-9a-f-]+\/(?:file\/)?$/.test(value)) {
      throw new Error('PDF indirme adresi doğrulanamadı.');
    }
    return value;
  }

  function waitForPoll(signal) {
    return new Promise((resolve, reject) => {
      if (signal?.aborted) return reject(new DOMException('Cancelled', 'AbortError'));
      const aborted = () => {
        clearTimeout(timer);
        reject(new DOMException('Cancelled', 'AbortError'));
      };
      const timer = setTimeout(() => {
        signal?.removeEventListener('abort', aborted);
        resolve();
      }, 2000);
      signal?.addEventListener('abort', aborted, {once: true});
    });
  }

  window.requestEntryDownload = async function ({url, format, body, signal, onProgress}) {
    if (format === 'pdf' && body) body.set('background', '1');
    let response = await fetch(url, {
      method: 'POST', body, signal, credentials: 'same-origin', cache: 'no-store',
    });
    let type = await checkResponse(response);
    if (format === 'pdf' && response.status === 202 && type === 'application/json') {
      const job = await response.json();
      const statusUrl = jobUrl(job.status_url);
      while (true) {
        response = await fetch(statusUrl, {signal, credentials: 'same-origin', cache: 'no-store'});
        if (await checkResponse(response) !== 'application/json') {
          throw new Error('PDF hazırlama durumu alınamadı.');
        }
        const state = await response.json();
        if (state.status === 'failed') throw new Error(state.message || 'PDF hazırlanamadı.');
        if (!['queued', 'running', 'ready'].includes(state.status)) throw new Error('PDF hazırlama durumu alınamadı.');
        if (onProgress && typeof state.message === 'string') onProgress(state.message);
        if (state.status === 'ready') {
          response = await fetch(jobUrl(state.download_url), {signal, credentials: 'same-origin', cache: 'no-store'});
          type = await checkResponse(response);
          break;
        }
        await waitForPoll(signal);
      }
    }
    const disposition = response.headers.get('Content-Disposition') || '';
    if (type !== mimeTypes[format] || !/^attachment\s*(;|$)/i.test(disposition)) {
      throw new Error('Sunucu bir indirme dosyası döndürmedi. Lütfen oturumunuzu kontrol edin.');
    }
    let filename = `entryler.${format}`;
    const extended = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    const quoted = disposition.match(/filename="([^"]+)"/i);
    try {
      filename = extended ? decodeURIComponent(extended[1]) : (quoted ? quoted[1] : filename);
    } catch (_) { /* Keep the fallback if the header is malformed. */ }
    filename = filename.replace(/[\\/\u0000-\u001f]/g, '_');
    const blob = await response.blob();
    if (!blob.size) throw new Error('İndirme dosyası boş geldi. Lütfen tekrar deneyin.');
    return {blob, filename};
  };
})();
