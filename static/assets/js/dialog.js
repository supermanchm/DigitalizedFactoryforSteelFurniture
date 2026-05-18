/**
 * 自定义弹窗与全局 Toast（气泡样式，右上角）
 * 替换浏览器原生的 alert、confirm、prompt
 */

const TOAST_STYLES_ID = 'app-toast-styles';

function ensureToastContainer() {
  let container = document.getElementById('toastContainer');
  if (!container) {
    container = document.createElement('div');
    container.id = 'toastContainer';
    container.className = 'toast-container';
    document.body.appendChild(container);
  }
  return container;
}

function ensureToastStyles() {
  if (document.getElementById(TOAST_STYLES_ID)) return;
  const style = document.createElement('style');
  style.id = TOAST_STYLES_ID;
  style.textContent = `
    .toast-container {
      position: fixed;
      top: 24px;
      right: 24px;
      z-index: 100000;
      display: flex;
      flex-direction: column;
      gap: 10px;
      pointer-events: none;
    }
    .toast {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 12px 16px;
      border-radius: 12px;
      background: rgba(255, 255, 255, 0.96);
      border: 1px solid rgba(148, 163, 184, 0.16);
      box-shadow: 0 12px 32px rgba(15, 23, 42, 0.1);
      backdrop-filter: blur(14px);
      font-size: 13px;
      font-weight: 700;
      color: #0f172a;
      animation: appToastIn 0.3s ease;
      pointer-events: auto;
      max-width: min(420px, calc(100vw - 48px));
      line-height: 1.45;
      white-space: pre-wrap;
    }
    .toast.success {
      border-color: rgba(16, 185, 129, 0.24);
      color: #059669;
    }
    .toast.error {
      border-color: rgba(239, 68, 68, 0.24);
      color: #dc2626;
    }
    .toast.info {
      border-color: rgba(59, 130, 246, 0.24);
      color: #2563eb;
    }
    .toast.warning {
      border-color: rgba(245, 158, 11, 0.28);
      color: #d97706;
    }
    @keyframes appToastIn {
      from { opacity: 0; transform: translateX(24px); }
      to { opacity: 1; transform: translateX(0); }
    }
    @keyframes appToastOut {
      to { opacity: 0; transform: translateX(24px); }
    }
  `;
  document.head.appendChild(style);
}

/** 气泡提示：showToast('已保存', 'success') */
function showToast(message, type = 'success', timeout = 2500) {
  const typeMap = {
    ok: 'success',
    err: 'error',
    success: 'success',
    error: 'error',
    info: 'info',
    warning: 'warning',
  };
  const toastType = typeMap[type] || type || 'success';
  ensureToastStyles();
  const container = ensureToastContainer();
  const toast = document.createElement('div');
  toast.className = `toast ${toastType}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.animation = 'appToastOut 0.3s ease forwards';
    setTimeout(() => toast.remove(), 300);
  }, timeout);
}

function showSuccess(message) {
  showToast(message, 'success');
}

function showError(message) {
  showToast(message, 'error');
}

function showInfo(message) {
  showToast(message, 'info');
}

function showWarning(message) {
  showToast(message, 'warning');
}

// 确认对话框
function showConfirm(title, message, onConfirm, onCancel) {
  const existing = document.querySelector('.custom-dialog-overlay');
  if (existing) existing.remove();

  const overlay = document.createElement('div');
  overlay.className = 'custom-dialog-overlay';
  overlay.innerHTML = `
    <div class="custom-dialog">
      <div class="custom-dialog-header">
        <h3>${title}</h3>
      </div>
      <div class="custom-dialog-body">
        <p>${message}</p>
      </div>
      <div class="custom-dialog-footer">
        <button type="button" class="dialog-btn dialog-btn-cancel">取消</button>
        <button type="button" class="dialog-btn dialog-btn-confirm">确定</button>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  if (!document.getElementById('dialog-styles')) {
    const style = document.createElement('style');
    style.id = 'dialog-styles';
    style.textContent = `
      .custom-dialog-overlay {
        position: fixed;
        inset: 0;
        background: rgba(0, 0, 0, 0.7);
        z-index: 99999;
        display: flex;
        align-items: center;
        justify-content: center;
        animation: fadeIn 0.2s ease;
      }
      .custom-dialog {
        background: #1a1a2e;
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-radius: 16px;
        padding: 24px;
        min-width: 360px;
        max-width: 90vw;
        box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
        animation: scaleIn 0.3s ease;
      }
      .custom-dialog-header {
        padding-bottom: 16px;
        border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        margin-bottom: 16px;
      }
      .custom-dialog-header h3 {
        margin: 0;
        font-size: 18px;
        font-weight: 600;
        color: #fff;
      }
      .custom-dialog-body {
        padding: 12px 0;
        color: #a0a0a0;
        font-size: 15px;
        line-height: 1.6;
      }
      .custom-dialog-body p { margin: 0; }
      .custom-dialog-footer {
        display: flex;
        justify-content: flex-end;
        gap: 12px;
        padding-top: 20px;
      }
      .dialog-btn {
        padding: 10px 20px;
        border: none;
        border-radius: 8px;
        font-size: 14px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.3s;
      }
      .dialog-btn-cancel {
        background: rgba(255, 255, 255, 0.1);
        color: #fff;
      }
      .dialog-btn-cancel:hover { background: rgba(255, 255, 255, 0.2); }
      .dialog-btn-confirm {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: #fff;
      }
      .dialog-btn-confirm:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 20px rgba(102, 126, 234, 0.4);
      }
      @keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }
      @keyframes scaleIn {
        from { transform: scale(0.9); opacity: 0; }
        to { transform: scale(1); opacity: 1; }
      }
    `;
    document.head.appendChild(style);
  }

  overlay.querySelector('.dialog-btn-cancel').addEventListener('click', () => {
    overlay.remove();
    if (onCancel) onCancel();
  });
  overlay.querySelector('.dialog-btn-confirm').addEventListener('click', () => {
    overlay.remove();
    if (onConfirm) onConfirm();
  });
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) {
      overlay.remove();
      if (onCancel) onCancel();
    }
  });
  const escHandler = (e) => {
    if (e.key === 'Escape') {
      overlay.remove();
      document.removeEventListener('keydown', escHandler);
      if (onCancel) onCancel();
    }
  };
  document.addEventListener('keydown', escHandler);
}

function customConfirm(message, title = '确认操作') {
  return new Promise((resolve) => {
    showConfirm(title, message, () => resolve(true), () => resolve(false));
  });
}

function customAlert(message, title = '提示') {
  return new Promise((resolve) => {
    const existing = document.querySelector('.custom-dialog-overlay');
    if (existing) existing.remove();

    const overlay = document.createElement('div');
    overlay.className = 'custom-dialog-overlay';
    overlay.innerHTML = `
      <div class="custom-dialog">
        <div class="custom-dialog-header"><h3>${title}</h3></div>
        <div class="custom-dialog-body"><p>${message}</p></div>
        <div class="custom-dialog-footer">
          <button type="button" class="dialog-btn dialog-btn-confirm">确定</button>
        </div>
      </div>
    `;
    document.body.appendChild(overlay);

    const close = () => {
      overlay.remove();
      resolve();
    };
    overlay.querySelector('.dialog-btn-confirm').addEventListener('click', close);
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay) close();
    });
    const escHandler = (e) => {
      if (e.key === 'Escape') {
        document.removeEventListener('keydown', escHandler);
        close();
      }
    };
    document.addEventListener('keydown', escHandler);
  });
}
