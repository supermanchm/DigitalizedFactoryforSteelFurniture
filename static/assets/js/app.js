/**
 * 通用 API 工具（全站复用）
 * showToast / showSuccess 等由 dialog.js 提供
 */

/** 将 FastAPI detail（string | array | object）转为可读文案 */
function apiErrorMessage(detail, fallback = '请求失败') {
  if (detail == null || detail === '') return fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const msg = detail
      .map((e) => {
        if (typeof e === 'string') return e;
        if (e && e.msg) return e.msg;
        if (e && e.message) return e.message;
        return '';
      })
      .filter(Boolean)
      .join('；');
    return msg || fallback;
  }
  if (typeof detail === 'object') {
    if (detail.msg) return detail.msg;
    if (detail.message) return detail.message;
  }
  return fallback;
}

/**
 * 校验 fetch 响应；失败时抛出 Error（文案已规范化）
 * @param {Response} response
 * @param {object} data - 已解析的 JSON
 * @param {string} fallback
 */
function assertApiOk(response, data, fallback = '请求失败') {
  const payload = data || {};
  if (!response.ok) {
    throw new Error(
      apiErrorMessage(payload.detail, payload.error || `${fallback}(${response.status})`)
    );
  }
  if (payload.success === false) {
    throw new Error(apiErrorMessage(payload.detail, payload.error || fallback));
  }
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  assertApiOk(response, data);
  return data;
}
