/**
 * 认证与权限守卫
 *
 * 无角色概念，每个用户直接维护 menu_permissions JSON。
 * 登录后后端返回 menu_permissions，前端缓存到 localStorage。
 */
const AUTH_TOKEN_KEY = "platform_token";
const AUTH_USER_KEY = "platform_user";
const AUTH_ROLE_KEY = "platform_role";

function getToken() {
  return localStorage.getItem(AUTH_TOKEN_KEY) || "";
}

function setAuth(token, userInfo) {
  localStorage.setItem(AUTH_TOKEN_KEY, token || "");
  localStorage.setItem(AUTH_USER_KEY, JSON.stringify(userInfo || {}));
  // 保存用户菜单权限
  if (userInfo && userInfo.menu_permissions) {
    localStorage.setItem(AUTH_ROLE_KEY, JSON.stringify(userInfo.menu_permissions));
  }
}

function clearAuth() {
  localStorage.removeItem(AUTH_TOKEN_KEY);
  localStorage.removeItem(AUTH_USER_KEY);
  localStorage.removeItem(AUTH_ROLE_KEY);
}

function getUser() {
  try {
    return JSON.parse(localStorage.getItem(AUTH_USER_KEY) || "{}");
  } catch (_err) {
    return {};
  }
}

function requireLogin() {
  if (getToken()) return true;
  const current = `${window.location.pathname}${window.location.search}`;
  const redirect = encodeURIComponent(current);
  window.location.href = `/common/login.html?redirect=${redirect}`;
  return false;
}

function authHeaders() {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/**
 * 加载用户菜单权限
 * 每次页面加载时请求后端 /me 接口，获取最新权限并同步账号状态
 */
async function loadUserPermissions() {
  const token = getToken();
  if (!token) return {};

  try {
    const resp = await fetch(getApiUrl('platform', 'me'), {
      headers: { ...authHeaders() }
    });

    if (resp.status === 401 || resp.status === 403) {
      // token 无效或账号被禁用，清除缓存并跳转登录
      clearAuth();
      window.location.href = '/common/login.html';
      return {};
    }

    const data = await resp.json();
    if (!data.success || !data.user) {
      console.error('[权限] /me 接口返回异常:', data);
      return {};
    }

    const user = data.user;
    // 同步更新用户信息和权限缓存
    setAuth(token, user);
    console.log('[权限] 已从后端刷新权限:', user.menu_permissions);
    return user.menu_permissions;
  } catch (e) {
    console.error('[权限] 加载权限失败（使用缓存）:', e);
    // 网络异常时降级使用缓存
    return JSON.parse(localStorage.getItem(AUTH_ROLE_KEY) || '{}');
  }
}

/**
 * 检查用户是否有某个菜单的权限
 * @param {string} menuCode - 菜单代码 (design/quotation/order/system)
 * @returns {boolean}
 */
function hasMenuPermission(menuCode) {
  // 首页始终可见，不需要权限
  if (menuCode === 'dashboard') {
    return true;
  }
  try {
    const cached = localStorage.getItem(AUTH_ROLE_KEY);
    // 无缓存或空权限时默认放行（兼容旧数据/初始化状态）
    if (!cached) return true;
    const permissions = JSON.parse(cached);
    if (!permissions || Object.keys(permissions).length === 0) return true;
    return permissions[menuCode] === true;
  } catch (_) {
    return true;
  }
}

/**
 * 根据权限显示/隐藏菜单项
 */
function applyMenuPermissions() {
  const elements = document.querySelectorAll('[data-menu]');
  elements.forEach(el => {
    // 占位模块（未上线）始终展示，不受权限隐藏
    if (el.getAttribute('data-placeholder') === 'true') {
      return;
    }
    const menuCode = el.getAttribute('data-menu');
    // 首页始终可见，跳过
    if (!menuCode || menuCode === 'dashboard') {
      return;
    }
    if (!hasMenuPermission(menuCode)) {
      el.style.display = 'none';
    }
  });
}

/**
 * 初始化权限控制（在页面加载时调用）
 */
async function initPermissions() {
  if (!getToken()) return;
  await loadUserPermissions();
  setTimeout(applyMenuPermissions, 0);
}
