/**
 * 前端 API 配置文件
 *
 * 合并版架构：所有业务模块共用同一后端端口（默认 8000），
 * 通过 /api/<module>/** 路径区分模块。
 *
 * 切换后端地址时，**只需修改 API_BASE_URL 一处**。
 *
 * 前后端分离部署场景下，API 地址读取优先级：
 * 1. window.__API_BASE_URL__ （由 Nginx 或 HTML 模板注入）
 * 2. localStorage.__API_BASE_URL__ （用户自定义）
 * 3. 相对路径 '/api' （Nginx 反向代理场景）
 * 4. 默认值 'http://localhost:8000' （本地开发）
 */

function _resolveApiBaseUrl() {
    // 1. 优先读取 window.__API_BASE_URL__（由 Nginx 或 HTML 注入）
    if (typeof window !== 'undefined' && window.__API_BASE_URL__) {
        return window.__API_BASE_URL__;
    }

    // 2. 读取 localStorage（用户可通过设置页面自定义）
    try {
        const stored = localStorage.getItem('__API_BASE_URL__');
        if (stored) return stored;
    } catch (e) {
        // localStorage 不可用（如隐私模式）
    }

    // 3. 相对路径：前端通过 Nginx 反向代理 /api 到后端
    //    适用于前后端同域名部署场景
    if (typeof window !== 'undefined' && window.location.hostname !== 'localhost') {
        return '';  // 相对路径，走 Nginx 反向代理
    }

    // 4. 本地开发默认值
    return 'http://localhost:8000';
}

// 基础地址：根据部署环境自动解析
const API_BASE_URL = _resolveApiBaseUrl();

const API_CONFIG = {
    baseUrl: API_BASE_URL,

    // AI 设计助手
    design: {
        baseUrl: API_BASE_URL,
        endpoints: {
            extractParams: '/api/design/extract-params',
            saveDesign: '/api/design/save',
            listDesigns: '/api/design/list',
            getDesign: '/api/design',
            updateDesign: '/api/design',
            deleteDesign: '/api/design',
            getConfig: '/api/design/config',
            getFieldConfig: '/api/design/field-config',  // 新增：动态字段配置
        },
    },

    // 智能报价
    quotation: {
        baseUrl: API_BASE_URL,
        endpoints: {
            calculate: '/api/quotation/calculate',
            save: '/api/quotation/save',
            list: '/api/quotation/list',
            getQuotation: '/api/quotation',
            updateQuotation: '/api/quotation',
            deleteQuotation: '/api/quotation',
            getConfig: '/api/quotation/config',
            parseBom: '/api/quotation/parse-bom',
            generateApprovalReport: '/api/quotation/generate-approval-report',
            generateCostLockReport: '/api/quotation/generate-cost-lock-report',
            exportApproval: '/api/quotation/export-approval',
            exportCostLock: '/api/quotation/export-cost-lock',
            productSeries: '/api/quotation/product-series',
            seriesRates: '/api/quotation/series-rates',
            materialPrices: '/api/quotation/material-prices',
            deleteMaterialPrice: '/api/quotation/material-prices',
            deleteSeriesRate: '/api/quotation/series-rates',
            bomModels: '/api/quotation/bom-models',
            parseDbBom: '/api/quotation/parse-db-bom',
        },
    },

    // 智能订单
    order: {
        baseUrl: API_BASE_URL,
        endpoints: {
            extract: '/api/order/extract',
            parseFile: '/api/order/parse-file',
            parseText: '/api/order/parse-text',
            saveOrder: '/api/order/save',
            listOrders: '/api/order/list',
            getOrder: '/api/order',
            updateOrder: '/api/order',
            deleteOrder: '/api/order',
            exportOrder: '/api/order/export',
            getConfig: '/api/order/config',
        },
    },

    // 平台基础能力
    platform: {
        baseUrl: API_BASE_URL,
        endpoints: {
            info: '/api/platform/info',
            me: '/api/platform/me',
            login: '/api/platform/auth/login',
            listUsers: '/api/platform/users',
            createUser: '/api/platform/users',
            updateUser: '/api/platform/users',
            disableUser: '/api/platform/users',
            enableUser: '/api/platform/users',
            deleteUser: '/api/platform/users',
        },
    },

    // 生产计划
    production_plan: {
        baseUrl: API_BASE_URL,
        endpoints: {
            getConfig:         '/api/production_plan/config',
            downloadTemplate:  '/api/production_plan/template',
            importPlans:       '/api/production_plan/import',
            getCalendar:       '/api/production_plan/calendar',
            updateTaskDate:    '/api/production_plan/tasks',
            updateTaskSchedule:'/api/production_plan/tasks',
            listPlans:         '/api/production_plan/plans',
            getPlan:           '/api/production_plan/plans',
            exportPlans:       '/api/production_plan/plans/export',
            orderProgress:     '/api/production_plan/order-progress',
            clearAll:          '/api/production_plan/clear-all',
        },
    },

    // 生产报工
    production_report: {
        baseUrl: API_BASE_URL,
        endpoints: {
            workReportTasks:   '/api/production_report/work-report/tasks',
            submitReport:      '/api/production_report/work-report/report',
        },
    },

    // 设备管理
    equipment: {
        baseUrl: API_BASE_URL,
        endpoints: {
            config:      '/api/equipment/config',
            equipments:  '/api/equipment/equipments',
            templates:   '/api/equipment/templates',
        },
    },

    // 维保任务执行
    maintenance: {
        baseUrl: API_BASE_URL,
        endpoints: {
            generate:    '/api/maintenance/tasks/generate',
            tasks:       '/api/maintenance/tasks',
            workOrders:  '/api/maintenance/work-orders',
        },
    },
};

/**
 * 构建完整 URL
 * @param {string} service - 服务名 (design/quotation/order/platform)
 * @param {string} endpoint - 端点名称
 * @returns {string} 完整 URL
 */
function getApiUrl(service, endpoint) {
    const serviceConfig = API_CONFIG[service];
    if (!serviceConfig) {
        throw new Error(`服务 ${service} 未配置`);
    }
    const endpointConfig = serviceConfig.endpoints[endpoint];
    if (!endpointConfig) {
        throw new Error(`端点 ${endpoint} 未配置`);
    }
    return `${serviceConfig.baseUrl}${endpointConfig}`;
}

if (typeof module !== 'undefined' && module.exports) {
    module.exports = { API_CONFIG, API_BASE_URL, getApiUrl };
}
